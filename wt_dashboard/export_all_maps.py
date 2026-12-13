"""Export offline preview meshes from an installed War Thunder levels directory."""
import argparse
import json
import time
from pathlib import Path

from .dagor_mesh import DEFAULT_DECODER, export_mesh, simplify
from .paths import TERRAIN_DIR
from .terrain_preview import write_ply

DEFAULT_OUTPUT = TERRAIN_DIR
MAX_FACES = 100000
TARGET_FACES = 12000


def write_index(path, entries):
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for attempt in range(20):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.15)


def preview_mesh(path, decoder):
    try:
        vertices, faces = export_mesh(path, lod=1, decoder=decoder)
        lod = 1
    except ValueError as exc:
        if 'No terrain geometry at LOD' not in str(exc):
            raise
        vertices, faces = export_mesh(path, lod=0, decoder=decoder)
        lod = 0
    span = max(max(p[axis] for p in vertices) - min(p[axis] for p in vertices) for axis in (0, 2))
    spacing = 0.0
    if len(faces) > TARGET_FACES:
        spacing = max(span / 128, 1.0)
        while True:
            reduced_vertices, reduced_faces = simplify(vertices, faces, spacing)
            if not reduced_faces:
                raise ValueError('Preview simplification removed every triangle')
            if len(reduced_faces) <= TARGET_FACES:
                vertices, faces = reduced_vertices, reduced_faces
                break
            spacing *= 1.25
    if not faces or len(faces) > MAX_FACES:
        raise ValueError('Preview face count outside supported range')
    return vertices, faces, lod, spacing


def batch_export(levels, output, decoder):
    output.mkdir(parents=True, exist_ok=True)
    index = output / 'index.json'
    existing = json.loads(index.read_text(encoding='utf-8')) if index.exists() else {}
    paths = sorted(levels.glob('*.bin'))
    entries = {key: entry for key, entry in existing.items() if key in {path.stem for path in paths}}
    for number, path in enumerate(paths, 1):
        source = path.stat()
        destination = output / (path.stem + '_preview.ply')
        old = entries.get(path.stem, {})
        if (old.get('status') == 'ready'
                and 0 < old.get('faces', 0) <= TARGET_FACES
                and old.get('source_size') == source.st_size
                and old.get('source_mtime_ns') == source.st_mtime_ns
                and destination.is_file()
                and destination.stat().st_size == old.get('bytes')):
            print(f'[{number}/{len(paths)}] {path.stem}: cached', flush=True)
            continue
        entry = {'name': path.stem, 'source_size': source.st_size, 'source_mtime_ns': source.st_mtime_ns}
        try:
            vertices, faces, lod, spacing = preview_mesh(path, decoder)
            temporary = destination.with_suffix('.ply.tmp')
            write_ply(temporary, vertices, faces)
            temporary.replace(destination)
            entry.update(status='ready', model=destination.name, vertices=len(vertices), faces=len(faces), lod=lod, spacing=spacing, bytes=destination.stat().st_size)
            print(f'[{number}/{len(paths)}] {path.stem}: {len(vertices)} vertices, {len(faces)} faces', flush=True)
        except (ValueError, OSError, RuntimeError, TimeoutError) as exc:
            entry.update(status='error', error=str(exc))
            print(f'[{number}/{len(paths)}] {path.stem}: ERROR {exc}', flush=True)
        entries[path.stem] = entry
        write_index(index, entries)
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('levels', type=Path)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--decoder', type=Path, default=DEFAULT_DECODER)
    args = parser.parse_args()
    if not args.levels.is_dir():
        parser.error('Level directory does not exist')
    entries = batch_export(args.levels, args.output, args.decoder)
    ready = sum(entry['status'] == 'ready' for entry in entries.values())
    print(f'Exported {ready}/{len(entries)} maps', flush=True)
    return int(ready != len(entries))


if __name__ == '__main__':
    raise SystemExit(main())
