"""Extract game map textures and build a perceptual-hash reference catalog."""
import argparse
import base64
import hashlib
import io
import json
import re
import struct
import zlib
from functools import lru_cache
from pathlib import Path

from PIL import Image
import numpy as np

from .dagor_mesh import DEFAULT_DECODER, decompress_oodle
from .paths import REFERENCE_DIR, TERRAIN_INDEX

DEFAULT_OUTPUT = REFERENCE_DIR
DEFAULT_INDEX = DEFAULT_OUTPUT / 'index.json'
MODEL_INDEX = TERRAIN_INDEX
ALIASES = {'avn_new_zealand': 'avn_new_zeland_cape', 'avg_maginot': 'avg_maginot_rework',
           'avg_lazzaro_italy': 'avg_lazzaro_italy_new_city'}


def image_features(image):
    rgb = image.convert('RGB')
    gray = np.asarray(rgb.convert('L').resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float64)
    basis = np.cos(np.pi * (np.arange(32) + .5)[None, :] * np.arange(8)[:, None] / 32)
    coefficients = basis @ gray @ basis.T
    threshold = np.median(coefficients.ravel()[1:])
    bits = coefficients.ravel() > threshold
    phash = f'{int("".join(str(int(bit)) for bit in bits), 2):016x}'
    difference = np.asarray(rgb.convert('L').resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (difference[:, 1:] > difference[:, :-1]).ravel()
    dhash = f'{int("".join(str(int(bit)) for bit in bits), 2):016x}'
    reduced = np.asarray(rgb.resize((32, 32), Image.Resampling.LANCZOS), dtype=np.uint8)
    return {'phash': phash, 'dhash': dhash, 'rgb32': base64.b64encode(reduced.tobytes()).decode('ascii')}


def entries_from_pack(path):
    data = path.read_bytes()
    if len(data) < 72 or data[:4] != b'DxP2':
        raise ValueError(f'Unsupported map archive: {path.name}')
    count, = struct.unpack_from('<H', data, 8)
    header_table = 16 + struct.unpack_from('<I', data, 32)[0]
    record_table = 16 + struct.unpack_from('<I', data, 48)[0]
    if header_table + count * 32 > len(data) or record_table + count * 24 > len(data):
        raise ValueError('Invalid map texture table')
    offset = 72
    for index in range(count):
        end = data.index(b'\0', offset)
        name = data[offset:end].decode('utf-8').split('*', 1)[0]
        offset = end + 1
        if not re.fullmatch(r'[A-Za-z0-9_$.-]+', name):
            raise ValueError(f'Invalid texture name {name}')
        start = header_table + index * 32
        header = data[start:start + 32]
        start = record_table + index * 24 + 12
        pos, size = struct.unpack_from('<II', data, start)
        if pos + size > len(data):
            raise ValueError(f'Invalid texture data {name}')
        yield name, header, data[pos:pos + size]


def decode_texture(header, payload, decoder=DEFAULT_DECODER):
    magic, fmt, flags, width, height, levels, hq, depth, bpp, lod, raw_size, packed_size = struct.unpack('<4s4sIHHBBHHHII', header)
    if magic != b'DDSx' or fmt not in (b'DXT1', b'DXT5') or not 0 < width <= 8192 or not 0 < height <= 8192:
        raise ValueError('Unsupported texture format')
    codec = flags & 0xe0000000
    if codec == 0x60000000:
        raw = decompress_oodle(struct.pack('<I', raw_size) + payload, decoder)
    elif codec == 0x20000000:
        import zstandard
        raw = zstandard.ZstdDecompressor().decompress(payload, max_output_size=raw_size)
    elif codec == 0x80000000:
        raw = zlib.decompress(payload)
    elif codec == 0:
        raw = payload
    else:
        raise ValueError(f'Unsupported texture compression {codec:#x}')
    if len(raw) != raw_size:
        raise ValueError('Unexpected decoded texture size')
    top_size = ((width + 3) // 4) * ((height + 3) // 4) * (8 if fmt == b'DXT1' else 16)
    if len(raw) < top_size:
        raise ValueError('Truncated top mipmap')
    pixels = raw[-top_size:] if flags & 0x40000 else raw[:top_size]
    dds = bytearray(128)
    dds[:4] = b'DDS '
    struct.pack_into('<7I', dds, 4, 124, 0x81007, height, width, top_size, 0, 1)
    struct.pack_into('<II4s', dds, 76, 32, 4, fmt)
    struct.pack_into('<I', dds, 108, 0x1000)
    return Image.open(io.BytesIO(dds + pixels)).convert('RGB')


def model_for_texture(name, models):
    stem = re.sub(r'_(?:tankmap|map)(?:_thumb)?(?:\$hq)?$', '', name)
    model_id = ALIASES.get(stem, stem)
    return model_id if model_id in models else None


def export_references(game_dir, output, model_index=MODEL_INDEX):
    models = json.loads(model_index.read_text(encoding='utf-8'))
    pack_dir = game_dir / 'content' / 'base' / 'res'
    packs = sorted(pack_dir.glob('locations_maps*.dxp.bin'))
    if not packs:
        raise ValueError('No map texture archives found')
    output.mkdir(parents=True, exist_ok=True)
    index = output / 'index.json'
    records = []
    for pack in packs:
        for name, header, payload in entries_from_pack(pack):
            image = decode_texture(header, payload)
            path = output / (name.replace('$', '_') + '.png')
            image.save(path)
            record = {'texture': name, 'archive': pack.name, 'model_id': model_for_texture(name, models),
                      'image': path.name, 'width': image.width, 'height': image.height,
                      'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), **image_features(image)}
            records.append(record)
            print(f'[{len(records)}] {name} {image.width}x{image.height} -> {record["model_id"]}', flush=True)
    temporary = index.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(records, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    temporary.replace(index)
    print(f'Exported {len(records)} map images, associated {len({r["model_id"] for r in records if r["model_id"]})} terrain models', flush=True)
    return records


@lru_cache(maxsize=2)
def load_reference_index(path, stamp):
    records = json.loads(path.read_text(encoding='utf-8'))
    for record in records:
        record['pixels'] = np.frombuffer(base64.b64decode(record['rgb32']), dtype=np.uint8).astype(np.int16)
    return records


def match_reference(image_bytes, reference_index=DEFAULT_INDEX):
    if not reference_index.is_file():
        return None
    records = load_reference_index(reference_index, reference_index.stat().st_mtime_ns)
    digest = hashlib.sha256(image_bytes).hexdigest()
    exact = [record for record in records if record['sha256'] == digest]
    if exact:
        model_ids = {record['model_id'] for record in exact}
        if len(model_ids) != 1 or None in model_ids:
            return None
        best = exact[0]
        return {'model_id': best['model_id'], 'method': 'image_hash', 'texture': best['texture'],
                'hash_type': 'sha256', 'reference_sha256': best['sha256']}

    with Image.open(io.BytesIO(image_bytes)) as image:
        features = image_features(image)
    pixels = np.frombuffer(base64.b64decode(features['rgb32']), dtype=np.uint8).astype(np.int16)
    phash, dhash = int(features['phash'], 16), int(features['dhash'], 16)
    ranked = []
    for record in records:
        pd = (phash ^ int(record['phash'], 16)).bit_count()
        dd = (dhash ^ int(record['dhash'], 16)).bit_count()
        error = float(np.abs(pixels - record['pixels']).mean())
        ranked.append((error + .25 * pd + .15 * dd, error, pd, dd, record))
    ranked.sort(key=lambda item: item[0])
    if not ranked:
        return None
    score, error, pd, dd, best = ranked[0]
    rival = next((item for item in ranked if item[4]['model_id'] != best['model_id']), None)
    if not best['model_id'] or error > 10 or pd > 12 or dd > 16 or (rival and rival[0] - score < 2):
        return None
    return {'model_id': best['model_id'], 'method': 'image_hash', 'texture': best['texture'],
            'hash_type': 'perceptual', 'reference_sha256': best['sha256'],
            'phash_distance': pd, 'dhash_distance': dd, 'image_error': round(error, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game_dir', type=Path)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    export_references(args.game_dir, args.output)


if __name__ == '__main__':
    main()
