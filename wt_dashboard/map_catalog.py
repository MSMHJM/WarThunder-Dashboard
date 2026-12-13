"""Identify map images and look up user-supplied terrain models by SHA-256."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from .paths import DATA_DIR

DEFAULT_CATALOG = DATA_DIR / 'map_catalog.json'


def image_digest(data):
    if not (data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff')):
        raise ValueError('地图响应不是 PNG 或 JPEG 图像')
    return hashlib.sha256(data).hexdigest()


def load_catalog(path):
    if not path.exists():
        return {}
    entries = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(entries, dict):
        raise ValueError('地图目录必须为 JSON 对象')
    for digest, entry in entries.items():
        if not re.fullmatch(r'[0-9a-f]{64}', digest) or not isinstance(entry, dict):
            raise ValueError('地图目录包含无效的 SHA-256 或条目')
        if not isinstance(entry.get('name'), str) or not entry['name'].strip():
            raise ValueError('地图名称不能为空')
        if 'model' in entry and not isinstance(entry['model'], str):
            raise ValueError('地形模型路径必须是字符串')
    return entries


def lookup(path, digest):
    entry = load_catalog(path).get(digest)
    if entry is None:
        return None, None
    model = (path.parent / entry['model']).resolve() if entry.get('model') else None
    return entry['name'], model


def model_reference(catalog, model):
    """Keep models under the catalog directory portable with the catalog."""
    catalog_dir = catalog.parent.resolve()
    model = model.resolve()
    if model.is_relative_to(catalog_dir):
        return model.relative_to(catalog_dir).as_posix()
    return model.as_posix()


def main():
    parser = argparse.ArgumentParser(description='根据游戏公开地图图像登记地图名称和本地模型')
    parser.add_argument('image', type=Path, help='从游戏公开地图接口保存的 PNG 或 JPEG')
    parser.add_argument('--name', help='地图名称，省略时只输出 SHA-256')
    parser.add_argument('--model', type=Path, help='与地图对应的本地 OBJ 或 ASCII PLY')
    parser.add_argument('--catalog', type=Path, default=DEFAULT_CATALOG)
    args = parser.parse_args()
    digest = image_digest(args.image.read_bytes())
    print(digest)
    if args.name:
        entries = load_catalog(args.catalog)
        entry = {'name': args.name.strip()}
        if not entry['name']:
            parser.error('地图名称不能为空')
        if args.model:
            if args.model.suffix.lower() not in ('.obj', '.ply') or not args.model.is_file():
                parser.error('模型必须是存在的 OBJ 或 ASCII PLY 文件')
            entry['model'] = model_reference(args.catalog, args.model)
        entries[digest] = entry
        temp = args.catalog.with_suffix(args.catalog.suffix + '.tmp')
        temp.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temp.replace(args.catalog)
        print(f'已登记 {entry["name"]}')
    elif args.model:
        parser.error('--model 需要同时指定 --name')


if __name__ == '__main__':
    main()
