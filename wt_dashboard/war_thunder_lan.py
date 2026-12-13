"""War Thunder local telemetry dashboard. Python 3, standard library only."""
import argparse
import http.client
import json
import socket
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from .terrain_preview import HTML as TERRAIN_HTML, read_mesh, sample_terrain
from .map_catalog import DEFAULT_CATALOG, image_digest, lookup, load_catalog, model_reference
from .map_auto_learner import MapAutoLearner, save_catalog_entry
from .paths import PACKAGE_DIR, TERRAIN_INDEX

SOURCE_PORT = 8111
PAGE = PACKAGE_DIR / 'web' / 'war_thunder_panel.html'
DATA_PATHS = {
    'state': ('/state', 0.03),
    'indicators': ('/indicators', 0.03),
    'map_info': ('/map_info.json', 1.5),
    'map_objects': ('/map_obj.json', 0.03),
    'mission': ('/mission.json', 1.5),
    'hud': ('/hudmsg?lastEvt=0&lastDmg=0', 2.0),
}


def game_get(path):
    conn = http.client.HTTPConnection('127.0.0.1', SOURCE_PORT, timeout=1.0)
    try:
        conn.request('GET', path, headers={'Accept-Encoding': 'identity'})
        response = conn.getresponse()
        body = response.read(16 * 1024 * 1024 + 1)
        if response.status != 200 or len(body) > 16 * 1024 * 1024:
            raise OSError('Invalid game response')
        return body, response.getheader('Content-Type', 'application/octet-stream')
    finally:
        conn.close()


def game_json(path):
    return json.loads(game_get(path)[0])


class TelemetryCache:
    def __init__(self, catalog=DEFAULT_CATALOG, parallel=True, learner=None):
        self.lock = threading.Condition()
        self.stop = threading.Event()
        self.values = {key: None for key in DATA_PATHS}
        self.timestamps = {key: 0 for key in DATA_PATHS}
        self.metrics = {key: {'samples': 0, 'errors': 0, 'latency_ms': None,
                              'interval_ms': None, 'error': None} for key in DATA_PATHS}
        self.sequence = 0
        self.threads = []
        self.source_error = None
        self.catalog = catalog
        self.parallel = parallel
        self.learner = learner
        self.map_key = None
        self.map_image = None
        self.map_identity = None

    def start(self):
        groups = [('state',), ('indicators',), ('map_objects',),
                  ('map_info', 'mission', 'hud')] if self.parallel else [tuple(DATA_PATHS)]
        for keys in groups:
            worker = threading.Thread(target=self.collect, args=(keys,), daemon=True)
            self.threads.append(worker)
            worker.start()
        worker = threading.Thread(target=self.collect_map, daemon=True)
        self.threads.append(worker)
        worker.start()

    def notify(self):
        self.sequence += 1
        self.lock.notify_all()

    def collect(self, keys):
        due = dict.fromkeys(keys, 0.0)
        failures = dict.fromkeys(keys, 0)
        last_publish = 0.0
        while not self.stop.is_set():
            key = min(due, key=due.get)
            if self.stop.wait(max(0.0, due[key] - time.perf_counter())):
                break
            path, interval = DATA_PATHS[key]
            started = time.perf_counter()
            try:
                data = game_json(path)
                if key == 'hud' and isinstance(data, dict):
                    data = {name: items[-20:] if isinstance(items, list) else []
                            for name, items in data.items() if name in ('events', 'damage')}
                finished = time.perf_counter()
                with self.lock:
                    changed = self.values[key] != data or self.metrics[key]['error'] is not None
                    previous = self.timestamps[key]
                    metrics = self.metrics[key]
                    metrics['samples'] += 1
                    metrics['latency_ms'] = round((finished - started) * 1000, 1)
                    metrics['interval_ms'] = round((finished - previous) * 1000, 1) if previous else None
                    metrics['error'] = None
                    previous_map_key = self.current_map_key() if key == 'map_info' else None
                    self.values[key] = data
                    self.timestamps[key] = finished
                    if key == 'map_info' and previous_map_key != self.current_map_key():
                        self.map_key = None
                        self.map_identity = None
                        self.map_image = None
                    if key == 'state':
                        self.source_error = None
                    if changed or finished - last_publish >= 1.0:
                        self.notify()
                        last_publish = finished
                failures[key] = 0
                due[key] = max(started + interval, finished)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                failures[key] += 1
                with self.lock:
                    self.values[key] = None
                    self.timestamps[key] = 0
                    error = f'{type(exc).__name__}: {exc}'
                    self.metrics[key]['errors'] += 1
                    self.metrics[key]['error'] = error
                    if key == 'state':
                        self.source_error = error
                    if key == 'map_info':
                        self.map_key = None
                        self.map_identity = None
                        self.map_image = None
                    self.notify()
                due[key] = time.perf_counter() + max(interval, min(4.0, 0.5 * (2 ** min(failures[key], 3))))

    def current_map_key(self):
        info = self.values['map_info']
        if not isinstance(info, dict) or info.get('valid') is not True:
            return None
        return json.dumps([info.get(k) for k in ('map_generation', 'map_min', 'map_max', 'grid_size')], sort_keys=True)

    def collect_map(self):
        while not self.stop.is_set():
            with self.lock:
                key = self.current_map_key()
                if key != self.map_key:
                    self.map_key = key
                    self.map_image = None
                    self.map_identity = None
                    self.notify()
            if self.learner:
                try:
                    self.learner.reconcile()
                    if key is None:
                        self.learner.active = None
                except (OSError, ValueError, RuntimeError, TypeError):
                    pass
            if key is not None:
                try:
                    body, _ = game_get('/map.img')
                    digest = image_digest(body)
                    kind = 'image/png' if body.startswith(b'\x89PNG') else 'image/jpeg'
                    try:
                        name, registered_model = lookup(self.catalog, digest)
                        error = None
                    except (OSError, ValueError) as exc:
                        name, registered_model, error = None, None, str(exc)
                    identity = {'sha256': digest, 'name': name, 'error': error}
                    match = None
                    if registered_model is None and not error:
                        try:
                            from .map_image_catalog import match_reference
                            match = match_reference(body)
                            if match:
                                if name:
                                    match['name'] = name
                                identity.update(match)
                        except (ImportError, OSError, ValueError, TypeError, KeyError) as exc:
                            identity['error'] = str(exc)
                    if self.learner:
                        try:
                            entry = self.learner.observe(digest, body, match, session_key=key)
                            if entry:
                                identity.update({k: entry[k] for k in ('name', 'model_id', 'method', 'confidence') if k in entry})
                                identity['catalog_status'] = 'registered'
                            else:
                                identity['catalog_status'] = 'pending'
                        except (OSError, ValueError, RuntimeError, TypeError) as exc:
                            identity['learning_error'] = str(exc)
                    with self.lock:
                        if key == self.current_map_key():
                            if identity != self.map_identity:
                                self.map_identity = identity
                                self.notify()
                            self.map_image = (body, kind)
                except (OSError, ValueError, http.client.HTTPException):
                    pass
            self.stop.wait(3.0 if key is not None else 0.5)

    def snapshot(self, after=None):
        with self.lock:
            if after is not None:
                self.lock.wait_for(lambda: self.sequence != after or self.stop.is_set(), timeout=5)
            data = dict(self.values)
            data['timestamps'] = dict(self.timestamps)
            data['sequence'] = self.sequence
            data['source_error'] = self.source_error
            data['map_identity'] = self.map_identity if self.map_key == self.current_map_key() else None
            now = time.perf_counter()
            data['diagnostics'] = {key: {**metrics, 'age_ms': round((now - self.timestamps[key]) * 1000)
                                        if self.timestamps[key] else None,
                                        'target_ms': round(DATA_PATHS[key][1] * 1000)}
                                   for key, metrics in self.metrics.items()}
        objects = data.get('map_objects')
        data['player'] = next((obj for obj in objects if isinstance(obj, dict) and obj.get('icon') == 'Player'), None) if isinstance(objects, list) else None
        data['online'] = any(data[k] is not None for k in ('state', 'indicators', 'map_info'))
        return data

    def get_map_image(self, digest=None):
        with self.lock:
            if self.map_key != self.current_map_key() or not self.map_identity:
                return None
            if digest and digest != self.map_identity['sha256']:
                return None
            return self.map_image

    def close(self):
        self.stop.set()
        with self.lock:
            self.lock.notify_all()
        for thread in self.threads:
            thread.join(timeout=1.5)


class TerrainPreview:
    def __init__(self, obj_path=None, catalog=DEFAULT_CATALOG, model_index=None):
        self.obj_path = obj_path
        self.catalog = catalog
        self.model_index = model_index or TERRAIN_INDEX
        self.selected_cache = {}
        self.lock = threading.Lock()
        self.source_stamp = None
        self.source_path = None
        self.version = 0
        self.error = None
        self.source = 'sample'
        self.sample = sample_terrain()
        self.set_model('自建测试地形', *self.sample)

    def set_model(self, name, vertices, faces):
        if len(faces) > 100000:
            raise ValueError('预览器支持至多 100000 个三角面')
        model = {'name': name, 'vertices': vertices, 'faces': faces}
        encoded = json.dumps(model, ensure_ascii=True, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
        self.page = TERRAIN_HTML.replace('__MODEL__', encoded).encode('utf-8')
        self.name = name
        self.version += 1

    def models(self):
        if not self.model_index.is_file():
            return {'models': [], 'ready': 0, 'failed': 0}
        entries = json.loads(self.model_index.read_text(encoding='utf-8'))
        models = []
        for key, entry in sorted(entries.items()):
            if entry.get('status') != 'ready':
                continue
            models.append({'id': key, 'name': entry.get('name', key),
                           'vertices': entry['vertices'], 'faces': entry['faces']})
        return {'models': models, 'ready': len(models),
                'failed': sum(entry.get('status') == 'error' for entry in entries.values())}

    def refresh_selected(self, selection, identity):
        entries = json.loads(self.model_index.read_text(encoding='utf-8'))
        entry = entries.get(selection)
        if not entry or entry.get('status') != 'ready':
            raise ValueError('Unknown or unavailable terrain model')
        root = self.model_index.parent.resolve()
        path = (root / entry['model']).resolve()
        if path.parent != root or path.suffix.lower() not in ('.obj', '.ply'):
            raise ValueError('Invalid terrain model path')
        info = path.stat()
        stamp = (info.st_mtime_ns, info.st_size)
        with self.lock:
            cached = self.selected_cache.get(selection)
            if cached is None or cached[0] != stamp:
                vertices, faces = read_mesh(path)
                if len(faces) > 100000:
                    raise ValueError('Terrain model exceeds preview limit')
                model = {'name': entry.get('name', selection), 'vertices': vertices, 'faces': faces}
                encoded = json.dumps(model, ensure_ascii=True, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
                page = TERRAIN_HTML.replace('__MODEL__', encoded).encode('utf-8')
                cached = (stamp, page)
                self.selected_cache[selection] = cached
                while len(self.selected_cache) > 4:
                    del self.selected_cache[next(iter(self.selected_cache))]
            return {'version': f'{selection}:{stamp[0]}:{stamp[1]}', 'name': entry.get('name', selection),
                    'error': None, 'source': 'selected', 'map': identity}, cached[1]

    def refresh(self, identity=None, selection=None):
        if selection:
            return self.refresh_selected(selection, identity)
        if self.obj_path is None and identity and identity.get('model_id'):
            try:
                info, page = self.refresh_selected(identity['model_id'], identity)
                return {**info, 'source': 'matched', 'name': identity.get('name') or info['name']}, page
            except (OSError, ValueError):
                pass
        with self.lock:
            path, source, name = self.obj_path, 'manual', None
            error = None
            if path is None and identity:
                try:
                    name, path = lookup(self.catalog, identity['sha256'])
                    source = 'matched'
                except (OSError, ValueError) as exc:
                    error = str(exc)
            if path is not None:
                try:
                    info = path.stat()
                    stamp = (path, info.st_mtime_ns, info.st_size, name)
                    if stamp != self.source_stamp:
                        vertices, faces = read_mesh(path)
                        self.set_model(name or path.name, vertices, faces)
                        self.source_stamp = stamp
                        self.source_path = path
                    self.source = source
                except (OSError, ValueError) as exc:
                    error = str(exc)
                    if self.source_path != path:
                        path = None
            if path is None and self.source != 'sample':
                self.set_model('自建测试地形', *self.sample)
                self.source_stamp = self.source_path = None
                self.source = 'sample'
            self.error = error
            return {'version': self.version, 'name': self.name, 'error': self.error,
                    'source': self.source, 'map': identity}, self.page


class PanelHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path == '/':
            self.reply(200, 'text/html; charset=utf-8', PAGE.read_bytes())
        elif path == '/api/terrain-models':
            try:
                data = self.server.terrain.models()
                self.reply(200, 'application/json; charset=utf-8', json.dumps(data).encode())
            except (OSError, ValueError):
                self.send_error(503, 'Terrain index unavailable')
        elif path in ('/terrain-preview', '/api/terrain-version'):
            selection = parse_qs(url.query).get('model', [None])[0]
            try:
                info, page = self.server.terrain.refresh(self.server.telemetry.snapshot()['map_identity'], selection)
                if path == '/terrain-preview':
                    self.reply(200, 'text/html; charset=utf-8', page)
                else:
                    self.reply(200, 'application/json; charset=utf-8', json.dumps(info).encode())
            except (OSError, ValueError):
                self.send_error(404, 'Terrain model unavailable')
        elif path == '/api/telemetry':
            data = self.server.telemetry.snapshot()
            self.reply(200, 'application/json; charset=utf-8', json.dumps(data).encode())
        elif path == '/api/events':
            self.events()
        elif path == '/api/map':
            digest = parse_qs(url.query).get('g', [None])[0]
            image = self.server.telemetry.get_map_image(digest)
            if image:
                self.reply(200, image[1], image[0])
            else:
                self.send_error(503, 'Map unavailable')
        else:
            self.send_error(404)

    def do_POST(self):
        if urlsplit(self.path).path != '/api/terrain-bind':
            self.send_error(404)
            return
        if self.headers.get('X-Dashboard-Action') != 'bind-map':
            self.send_error(403)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 2048:
                raise ValueError('Invalid request length')
            request = json.loads(self.rfile.read(size))
            selection = request.get('model')
            digest = request.get('sha256')
            terrain = self.server.terrain
            identity = self.server.telemetry.snapshot()['map_identity']
            if not identity or identity.get('sha256') != digest:
                raise ValueError('Current map changed')
            info, _ = terrain.refresh_selected(selection, identity)
            selected = json.loads(terrain.model_index.read_text(encoding='utf-8'))[selection]
            path = (terrain.model_index.parent / selected['model']).resolve()
            save_catalog_entry(terrain.catalog, digest, {'name': info['name'], 'model': model_reference(terrain.catalog, path), 'model_id': selection, 'method': 'manual'}, overwrite=True)
            self.reply(200, 'application/json', b'{"ok":true}')
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.send_error(400, 'Map binding failed')

    def events(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache, no-transform')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        self.connection.settimeout(5)
        previous = None
        try:
            while not self.server.telemetry.stop.is_set():
                data = self.server.telemetry.snapshot(after=previous)
                previous = data['sequence']
                message = 'data: ' + json.dumps(data, separators=(',', ':')) + '\n\n'
                self.wfile.write(message.encode('utf-8'))
                self.wfile.flush()
        except OSError:
            pass

    def reply(self, status, kind, data):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_):
        pass


def local_addresses():
    try:
        return sorted({r[4][0] for r in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                       if not r[4][0].startswith('127.')})
    except OSError:
        return []


def main():
    parser = argparse.ArgumentParser(description='战雷飞行仪表盘')
    parser.add_argument('--port', type=int, default=8112)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--terrain-obj', '--terrain-model', type=Path, help='要预览并自动重载的自建 OBJ 或 ASCII PLY 三角网格')
    parser.add_argument('--map-catalog', type=Path, default=DEFAULT_CATALOG, help='map name and model catalog')
    parser.add_argument('--game-dir', type=Path, default=Path(r'E:\SteamLibrary\steamapps\common\War Thunder'), help='installed game directory for automatic map learning')
    parser.add_argument('--serial-telemetry', action='store_true', help='use serial polling for compatibility')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.port == SOURCE_PORT:
        parser.error('请选择有效且不同于 8111 的端口')
    if not PAGE.is_file():
        parser.error(f'缺少仪表盘页面 {PAGE.name}')
    try:
        server = ThreadingHTTPServer(('0.0.0.0', args.port), PanelHandler)
    except OSError as exc:
        parser.exit(1, f'无法监听端口 {args.port}: {exc}\n')
    catalog = args.map_catalog.resolve()
    server.terrain = TerrainPreview(args.terrain_obj.resolve() if args.terrain_obj else None, catalog)
    learner = MapAutoLearner(catalog, args.game_dir, server.terrain.model_index)
    server.telemetry = TelemetryCache(catalog, parallel=not args.serial_telemetry, learner=learner)
    server.telemetry.start()
    url = f'http://127.0.0.1:{args.port}/'
    print(f'战雷飞行仪表盘已启动\n本机访问 {url}')
    for ip in local_addresses():
        print(f'局域网访问 http://{ip}:{args.port}/')
    print('按 Ctrl+C 停止')
    if not args.no_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.telemetry.close()
        server.server_close()


if __name__ == '__main__':
    main()
