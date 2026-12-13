"""Offline regression tests for map selection, telemetry and preview."""
import json
import struct
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from unittest.mock import patch

from datetime import datetime

from wt_dashboard.map_catalog import image_digest, lookup, load_catalog
from wt_dashboard.map_auto_learner import MapAutoLearner
from wt_dashboard.inspect_dagor_level import inspect_header
from wt_dashboard.war_thunder_lan import PanelHandler, TelemetryCache, TerrainPreview


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.catalog = self.root / 'maps.json'
        self.model = self.root / 'fixture.obj'
        self.model.write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n', encoding='utf-8')
        self.image = b'\x89PNG\r\n\x1a\nfixture'
        self.digest = image_digest(self.image)
        self.catalog.write_text(json.dumps({self.digest: {'name': 'Fixture', 'model': self.model.name}}), encoding='utf-8')

    def test_level_block_index(self):
        level = self.root / 'fixture.bin'
        editor = b'DaEditorX ver 5.0'
        version_block = b'eVER' + struct.pack('<I', len(editor)) + editor
        mesh_header = b'lmaplndm' + struct.pack('<I', 4)
        raw = (b'DBLD3x64' + struct.pack('<II', 0, len(version_block))
               + version_block + struct.pack('<I', len(mesh_header)) + mesh_header
               + struct.pack('<I', 4) + b'\0END')
        level.write_bytes(raw)
        info = inspect_header(level)
        self.assertEqual(info['terrain']['format'], 'lndm')
        self.assertEqual(info['terrain']['version'], 4)
        self.assertEqual(len(info['blocks']), 2)
        level.write_bytes(raw[:-1])
        with self.assertRaises(ValueError):
            inspect_header(level)

    def test_map_reference_hash_matches(self):
        import hashlib
        import io
        from PIL import Image, ImageDraw
        from wt_dashboard.map_image_catalog import image_features, match_reference

        image = Image.new('RGB', (128, 128), '#4b7b91')
        draw = ImageDraw.Draw(image)
        draw.polygon([(0, 0), (50, 0), (85, 75), (38, 128), (0, 128)], fill='#c18e47')
        draw.ellipse((60, 10, 111, 52), fill='#507c46')
        png = io.BytesIO()
        image.save(png, 'PNG')
        jpeg = io.BytesIO()
        image.resize((256, 256)).save(jpeg, 'JPEG', quality=85)
        reference = {'model_id': 'fixture', 'texture': 'fixture_map',
                     'sha256': hashlib.sha256(png.getvalue()).hexdigest(), **image_features(image)}
        index = self.root / 'references.json'
        index.write_text(json.dumps([reference]), encoding='utf-8')
        self.assertEqual(match_reference(png.getvalue(), index)['hash_type'], 'sha256')
        self.assertEqual(match_reference(jpeg.getvalue(), index)['model_id'], 'fixture')
        index.write_text(json.dumps([reference, {**reference, 'model_id': 'other'}]), encoding='utf-8')
        self.assertIsNone(match_reference(png.getvalue(), index))
        self.assertIsNone(match_reference(jpeg.getvalue(), index))

    def test_automatic_map_learning(self):
        index = self.root / 'index.json'
        index.write_text(json.dumps({'fixture': {'status': 'ready', 'model': self.model.name}}))
        learner = MapAutoLearner(self.catalog, self.root, index)
        digest = 'a' * 64
        entry = learner.observe(digest, self.image, {'model_id': 'fixture', 'name': 'Fixture', 'confidence': .95})
        self.assertEqual(entry['method'], 'terrain')
        self.assertEqual(entry['model'], self.model.name)
        restarted = MapAutoLearner(self.catalog, self.root, index)
        self.assertEqual(restarted.observe(digest, self.image)['model_id'], 'fixture')

    def test_map_learning_from_replay(self):
        index = self.root / 'index.json'
        index.write_text(json.dumps({'fixture': {'status': 'ready', 'model': self.model.name}}))
        learner = MapAutoLearner(self.catalog, self.root, index)
        now = datetime(2026, 12, 6, 20, 0).timestamp()
        digest = 'b' * 64
        self.assertIsNone(learner.observe(digest, self.image, now=now, session_key='1'))
        learner.observe(digest, self.image, now=now + 20, session_key='1')
        self.assertTrue((learner.samples / (digest + '.png')).is_file())
        self.assertNotIn(digest, load_catalog(self.catalog))
        replay_dir = self.root / 'Replays'
        replay_dir.mkdir()
        (replay_dir / '#2026.12.06 20.00.22.wrpl').write_bytes(b'levels/fixture.bin')
        restarted = MapAutoLearner(self.catalog, self.root, index)
        self.assertEqual(restarted.reconcile(now + 25), 1)
        self.assertEqual(load_catalog(self.catalog)[digest]['method'], 'replay')
        self.assertEqual(restarted.reconcile(now + 30), 0)

    def test_catalog(self):
        self.assertEqual(lookup(self.catalog, self.digest), ('Fixture', self.model))
        self.assertEqual(lookup(self.catalog, '0' * 64), (None, None))
        with self.assertRaises(ValueError):
            image_digest(b'invalid')

    def test_preview_switch_and_reload(self):
        preview = TerrainPreview(catalog=self.catalog)
        identity = {'sha256': self.digest, 'name': 'Fixture'}
        first, _ = preview.refresh()
        self.assertEqual(first['source'], 'sample')
        second, page = preview.refresh(identity)
        self.assertEqual(second['source'], 'matched')
        self.assertIn(b'Fixture', page)
        self.assertGreater(second['version'], first['version'])
        self.assertEqual(preview.refresh(identity)[0]['version'], second['version'])
        self.model.write_text('invalid model', encoding='utf-8')
        failed, cached = preview.refresh(identity)
        self.assertTrue(failed['error'])
        self.assertEqual(cached, page)
        unknown, _ = preview.refresh({'sha256': '0' * 64})
        self.assertEqual(unknown['source'], 'sample')
        self.assertGreater(unknown['version'], second['version'])

    def test_map_cache_and_diagnostics(self):
        cache = TelemetryCache(self.catalog)
        self.addCleanup(cache.close)
        def game_json(path):
            if path == '/map_info.json':
                return {'valid': True, 'map_generation': 1}
            if path == '/map_obj.json':
                return [{'icon': 'Player', 'x': 0.5, 'y': 0.5}]
            return {'valid': True}
        with patch('wt_dashboard.war_thunder_lan.game_json', side_effect=game_json), \
             patch('wt_dashboard.war_thunder_lan.game_get', return_value=(self.image, 'image/png')):
            cache.start()
            deadline = time.monotonic() + 4
            while not cache.snapshot()['map_identity'] and time.monotonic() < deadline:
                time.sleep(0.05)
            data = cache.snapshot()
            self.assertEqual(data['map_identity']['name'], 'Fixture')
            self.assertEqual(cache.get_map_image(self.digest), (self.image, 'image/png'))
            self.assertIsNone(cache.get_map_image('0' * 64))
            self.assertGreater(data['diagnostics']['state']['samples'], 0)
            self.assertIsNotNone(data['diagnostics']['state']['age_ms'])
            self.assertEqual(data['player']['x'], 0.5)
            cache.close()
        with cache.lock:
            cache.values['map_info'] = {'valid': False}
        self.assertIsNone(cache.snapshot()['map_identity'])
        self.assertIsNone(cache.get_map_image())
    def test_selected_terrain(self):
        index = self.root / 'index.json'
        index.write_text(json.dumps({'fixture': {'name': 'Fixture', 'status': 'ready', 'model': self.model.name, 'vertices': 3, 'faces': 1}, 'failed': {'status': 'error'}}), encoding='utf-8')
        preview = TerrainPreview(catalog=self.catalog, model_index=index)
        self.assertEqual(preview.models()['ready'], 1)
        self.assertEqual(preview.models()['failed'], 1)
        info, page = preview.refresh(selection='fixture')
        self.assertEqual(info['source'], 'selected')
        self.assertIn(b'Fixture', page)
        self.assertEqual(preview.refresh(selection='fixture')[0]['version'], info['version'])
        self.assertEqual(preview.refresh()[0]['source'], 'sample')
        with self.assertRaises(ValueError):
            preview.refresh(selection='failed')
        with self.assertRaises(ValueError):
            preview.refresh(selection='../fixture')

    def test_http_routes(self):
        cache = TelemetryCache(self.catalog)
        with cache.lock:
            cache.values['map_info'] = {'valid': True, 'map_generation': 2}
            cache.map_key = cache.current_map_key()
            cache.map_identity = {'sha256': self.digest, 'name': 'Fixture', 'error': None}
            cache.map_image = (self.image, 'image/png')
        server = ThreadingHTTPServer(('127.0.0.1', 0), PanelHandler)
        server.telemetry = cache
        server.terrain = TerrainPreview(catalog=self.catalog)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base + '/', timeout=2) as response:
                self.assertIn(b'EventSource', response.read())
            with urlopen(base + '/api/terrain-version', timeout=2) as response:
                self.assertEqual(json.load(response)['source'], 'matched')
            with urlopen(base + '/api/map?g=' + self.digest, timeout=2) as response:
                self.assertEqual(response.read(), self.image)
            with self.assertRaises(HTTPError) as exc:
                urlopen(base + '/api/map?g=' + '0' * 64, timeout=2)
            self.assertEqual(exc.exception.code, 503)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
