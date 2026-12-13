"""Persist discovered game maps and associate completed local replay headers."""
import json
import re
import time
from datetime import datetime
from pathlib import Path
from threading import Lock

from .map_catalog import load_catalog, model_reference
from .map_recognizer import DISPLAY_NAMES

CATALOG_LOCK = Lock()
LEVEL_NAME = re.compile(rb'levels/([A-Za-z0-9_]+)\.bin')
REPLAY_NAME = re.compile(r'^#(\d{4}\.\d{2}\.\d{2} \d{2}\.\d{2}\.\d{2})\.wrpl$')


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def save_catalog_entry(catalog, digest, entry, *, overwrite=False):
    with CATALOG_LOCK:
        entries = load_catalog(catalog)
        if not overwrite and digest in entries and entries[digest].get('model'):
            return entries[digest]
        entries[digest] = entry
        atomic_json(catalog, entries)
        return entry


def replay_level(path):
    """Read only the bounded replay header and require a unique level identifier."""
    with path.open('rb') as stream:
        names = {item.decode('ascii') for item in LEVEL_NAME.findall(stream.read(8192))}
    return next(iter(names)) if len(names) == 1 else None


def replay_time(path):
    match = REPLAY_NAME.fullmatch(path.name)
    if not match:
        return None
    return datetime.strptime(match[1], '%Y.%m.%d %H.%M.%S').timestamp()


class MapAutoLearner:
    def __init__(self, catalog, game_dir, model_index, samples=None, journal=None):
        self.catalog = Path(catalog)
        self.game_dir = Path(game_dir)
        self.model_index = Path(model_index)
        self.samples = Path(samples or self.catalog.parent / 'map_samples')
        self.journal = Path(journal or self.catalog.parent / 'map_observations.json')
        self.observations = json.loads(self.journal.read_text(encoding='utf-8')) if self.journal.is_file() else []
        self.active = None

    def model_path(self, model_id):
        if not re.fullmatch(r'[A-Za-z0-9_]+', model_id):
            raise ValueError('Invalid map identifier')
        root = self.model_index.parent.resolve()
        index = json.loads(self.model_index.read_text(encoding='utf-8')) if self.model_index.is_file() else {}
        entry = index.get(model_id, {})
        path = (root / entry.get('model', model_id + '_preview.ply')).resolve()
        if path.parent != root:
            raise ValueError('Invalid model path')
        if entry.get('status') == 'ready' and path.is_file():
            return path
        source = self.game_dir / 'levels' / (model_id + '.bin')
        if not source.is_file():
            return None
        from .export_all_maps import preview_mesh, DEFAULT_DECODER
        from .terrain_preview import write_ply
        root.mkdir(parents=True, exist_ok=True)
        vertices, faces, lod, spacing = preview_mesh(source, DEFAULT_DECODER)
        path = root / (model_id + '_preview.ply')
        temporary = path.with_suffix('.ply.tmp')
        write_ply(temporary, vertices, faces)
        temporary.replace(path)
        stat = source.stat()
        index[model_id] = {'name': model_id, 'status': 'ready', 'model': path.name,
                           'vertices': len(vertices), 'faces': len(faces), 'lod': lod,
                           'spacing': spacing, 'bytes': path.stat().st_size,
                           'source_size': stat.st_size, 'source_mtime_ns': stat.st_mtime_ns}
        atomic_json(self.model_index, index)
        return path

    def register(self, digest, model_id, method, name=None, confidence=None, image_match=None):
        model = self.model_path(model_id)
        if model is None:
            return None
        entry = {'name': name or DISPLAY_NAMES.get(model_id, model_id), 'model': model_reference(self.catalog, model),
                 'model_id': model_id, 'method': method}
        if confidence is not None:
            entry['confidence'] = confidence
        if image_match:
            entry['image_match'] = {key: image_match[key] for key in
                                    ('texture', 'hash_type', 'reference_sha256', 'phash_distance',
                                     'dhash_distance', 'image_error')
                                    if key in image_match}
        return save_catalog_entry(self.catalog, digest, entry)

    def observe(self, digest, image, match=None, now=None, session_key=None):
        now = time.time() if now is None else now
        known = load_catalog(self.catalog).get(digest)
        # Track known maps too, so an adjacent replay cannot be assigned to a pending map.
        if self.active is None or self.active['sha256'] != digest or self.active.get('session_key') != session_key:
            self.active = {'sha256': digest, 'start': now, 'last': now, 'session_key': session_key}
            self.observations.append(self.active)
        else:
            self.active['last'] = now
        self.observations = [item for item in self.observations if now - item['last'] <= 7 * 86400]
        atomic_json(self.journal, self.observations)
        if known and known.get('model'):
            return known
        self.samples.mkdir(parents=True, exist_ok=True)
        sample = self.samples / (digest + ('.png' if image.startswith(b'\x89PNG') else '.jpg'))
        if not sample.exists():
            sample.write_bytes(image)
        if match:
            method = match.get('method', 'terrain')
            return self.register(digest, match['model_id'], method, match.get('name'),
                                 match.get('confidence'), image_match=match if method == 'image_hash' else None)
        return None

    def reconcile(self, now=None):
        """Use completed replay end times to resolve pending maps after a match."""
        now = time.time() if now is None else now
        catalog = load_catalog(self.catalog)
        pending = [item for item in self.observations if not catalog.get(item['sha256'], {}).get('model')]
        if not pending:
            return 0
        replays = self.game_dir / 'Replays'
        if not replays.is_dir():
            return 0
        found = 0
        evidence = {}
        earliest = min(item['start'] for item in pending)
        for path in sorted(replays.glob('#*.wrpl'), key=lambda p: p.name):
            ended = replay_time(path)
            if ended is None or ended > now or ended < earliest:
                continue
            # Require a replay end inside the observed interval or its short save delay.
            candidates = [item for item in self.observations if item['start'] <= ended <= item['last'] + 45]
            digests = {item['sha256'] for item in candidates}
            if len(digests) != 1:
                continue
            digest = next(iter(digests))
            if catalog.get(digest, {}).get('model'):
                continue
            model_id = replay_level(path)
            if model_id:
                evidence.setdefault(digest, set()).add(model_id)
        for digest, model_ids in evidence.items():
            if len(model_ids) != 1:
                continue
            entry = self.register(digest, next(iter(model_ids)), 'replay')
            if entry:
                catalog[digest] = entry
                found += 1
        return found
