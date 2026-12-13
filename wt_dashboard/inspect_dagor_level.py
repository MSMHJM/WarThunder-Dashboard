"""Inspect the public identifying header of a Dagor level container.

Usage: python inspect_dagor_level.py path/to/level.bin [another.bin ...]
"""
import argparse
import json
import struct
from pathlib import Path


def inspect_header(path):
    size = path.stat().st_size
    with path.open('rb') as stream:
        header = stream.read(24)
        if len(header) != 24:
            raise ValueError('文件头不完整')
        signature = header[:8]
        if signature != b'DBLD3x64':
            raise ValueError('未识别的关卡文件标识')
        if header[16:20] != b'eVER':
            raise ValueError('未找到已识别的编辑器版本字段')
        length, = struct.unpack_from('<I', header, 20)
        data_offset = 16 + struct.unpack_from('<I', header, 12)[0]
        if not 1 <= length <= 256 or not 24 + length <= data_offset <= size:
            raise ValueError('异常的版本字符串长度或数据区偏移')
        editor = stream.read(length)
        if len(editor) != length:
            raise ValueError('版本字符串不完整')
        editor = editor.rstrip(b'\0').decode('ascii', errors='replace')
        blocks = []
        terrain = None
        offset = data_offset
        while offset < size:
            stream.seek(offset)
            block_header = stream.read(8)
            if len(block_header) != 8:
                raise ValueError(f'块头不完整：{offset:#x}')
            packed, raw_tag = struct.unpack('<I4s', block_header)
            block_size = packed & 0x3fffffff
            end = offset + 4 + block_size
            if block_size < 4 or end > size:
                raise ValueError(f'块长度越界：{offset:#x}')
            tag = raw_tag.strip(b'\0').decode('ascii', errors='replace')
            entry = {'tag': tag, 'offset': offset, 'payload_offset': offset + 8,
                     'payload_size': block_size - 4, 'flags': packed >> 30}
            blocks.append(entry)
            if raw_tag == b'lmap' and block_size >= 12:
                marker, version = struct.unpack('<4sI', stream.read(8))
                terrain = {**entry, 'format': marker.decode('ascii', errors='replace'),
                           'version': version}
            offset = end
            if raw_tag == b'\0END':
                if offset != size:
                    raise ValueError('结束块之后存在未识别的数据')
                break
        if not blocks or blocks[-1]['tag'] != 'END':
            raise ValueError('未找到关卡结束块')
    return {
        'file': str(path),
        'size_bytes': size,
        'signature': signature.decode('ascii'),
        'editor': editor,
        'data_offset': data_offset,
        'blocks': blocks,
        'terrain': terrain,
        'mesh_extracted': False,
    }


def main():
    parser = argparse.ArgumentParser(description='检查 Dagor 关卡资源文件头')
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args()
    failed = False
    for path in args.files:
        try:
            print(json.dumps(inspect_header(path), ensure_ascii=False))
        except (OSError, ValueError) as exc:
            failed = True
            print(json.dumps({'file': str(path), 'error': str(exc)}, ensure_ascii=False))
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
