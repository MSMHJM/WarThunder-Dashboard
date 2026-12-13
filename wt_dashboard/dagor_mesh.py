"""Offline export of Dagor DBLD3x64 lndm v4 terrain for model viewing.

Format references: DagorEngine lmeshManager.cpp, dbldCheckIdx.cpp,
matVdataLoad.cpp and dag_shaderMesh.h. Oodle streams use a standalone ooz build.
"""
import argparse
import math
import struct
import subprocess
import tempfile
from pathlib import Path

from .inspect_dagor_level import inspect_header
from .terrain_preview import write_obj, write_ply
from .paths import TOOLS_DIR

DEFAULT_DECODER = TOOLS_DIR / 'unoodle.exe' if (TOOLS_DIR / 'unoodle.exe').is_file() else TOOLS_DIR / 'ooz.exe'


def block(data, offset, limit):
    if offset < 0 or offset + 4 > limit:
        raise ValueError('Truncated block header')
    packed, = struct.unpack_from('<I', data, offset)
    start = offset + 4
    end = start + (packed & 0x3fffffff)
    if end > limit:
        raise ValueError('Block exceeds its parent')
    return start, end, packed >> 30


def decompress_oodle(payload, decoder):
    if len(payload) < 4:
        raise ValueError('Truncated Oodle stream')
    expected, = struct.unpack_from('<I', payload)
    if not 0 < expected <= 512 * 1024 * 1024:
        raise ValueError('Invalid decompressed size')
    if not decoder.is_file():
        raise ValueError(f'Oodle decoder missing: {decoder}')
    with tempfile.TemporaryDirectory() as directory:
        input_path = Path(directory) / 'data.ooz'
        output_path = Path(directory) / 'data.raw'
        input_path.write_bytes(struct.pack('<Q', expected) + payload[4:])
        command = [str(decoder.resolve()), str(input_path)]
        if decoder.stem.lower() == 'unoodle':
            command += ['--length', str(expected), '--header', '8', '-o', str(output_path)]
        else:
            command.append(str(output_path))
        result = subprocess.run(command, capture_output=True, timeout=120, check=False)
        if result.returncode or not output_path.is_file() or output_path.stat().st_size != expected:
            raise ValueError(f'Oodle decoder failed (exit {result.returncode})')
        return output_path.read_bytes()


def vertex_buffers(raw, header_size, count):
    if header_size < 32 or header_size > len(raw):
        raise ValueError('Invalid vertex header size')
    offset, stored_count = struct.unpack_from('<II', raw, 16)
    if stored_count != count or not 0 < count <= 64 or offset + count * 32 > header_size:
        raise ValueError('Invalid vertex buffer table')
    buffers = []
    cursor = header_size
    for index in range(count):
        vertices, stride_info, index_info, flags = struct.unpack_from('<4I', raw, offset + index * 32)
        stride = stride_info & 255
        index_bytes = index_info & 0xfffffff
        if flags & 0x200:
            raise ValueError('Packed index buffers are not supported')
        index_stride = 4 if flags & 0x40 else 2
        end_vertices = cursor + vertices * stride
        end_indices = end_vertices + index_bytes
        if not stride or end_indices > len(raw) or index_bytes % index_stride:
            raise ValueError('Invalid vertex/index buffer length')
        buffers.append((vertices, stride, cursor, end_vertices, index_bytes // index_stride, index_stride))
        cursor = end_indices
    if cursor != len(raw):
        raise ValueError('Unexpected bytes after vertex buffers')
    return buffers


def export_mesh(path, lod=0, decoder=DEFAULT_DECODER):
    info = inspect_header(path)['terrain']
    if not info or info['format'] != 'lndm' or info['version'] != 4:
        raise ValueError('Expected lndm v4 terrain')
    with path.open('rb') as stream:
        stream.seek(info['payload_offset'])
        data = stream.read(info['payload_size'])
    if len(data) < 52:
        raise ValueError('Truncated land mesh header')
    signature, version, grid, cell, width, height, origin_x, origin_z, tiled, mesh_rel, detail_rel, tile_rel, ray_rel = struct.unpack_from('<4sI2f9i', data)
    mesh_offset, detail_offset = 36 + mesh_rel, 36 + detail_rel
    if not (math.isfinite(cell) and cell > 0 and 0 < width * height <= 65536 and width > 0 and height > 0 and 52 <= mesh_offset < detail_offset <= len(data)):
        raise ValueError('Invalid terrain dimensions or offsets')
    texture_count, material_count, count, header_flags = struct.unpack_from('<4I', data, mesh_offset)
    if header_flags & 0xe0000000 != 0xc0000000:
        raise ValueError('Unsupported vertex stream encoding')
    header_size = header_flags & 0x3fffffff
    texture_size, = struct.unpack_from('<I', data, mesh_offset + 16)
    compressed_start, compressed_end, codec = block(data, mesh_offset + 20 + texture_size, detail_offset)
    if codec == 2:
        raw = decompress_oodle(data[compressed_start:compressed_end], decoder)
    elif codec == 1:
        import zstandard
        raw = zstandard.ZstdDecompressor().decompress(data[compressed_start:compressed_end], max_output_size=512 * 1024 * 1024)
    else:
        raise ValueError(f'Unsupported vertex stream codec {codec}')
    buffers = vertex_buffers(raw, header_size, count)
    cells_start, cells_end, _ = block(data, compressed_end, detail_offset)
    if cells_end != detail_offset:
        raise ValueError('Cell data does not end at detail-data offset')
    cell_groups = []
    cursor = cells_start
    for index in range(width * height):
        start, end, _ = block(data, cursor, cells_end)
        land_start, land_end, _ = block(data, start, end)
        lod_cursor = land_start
        chosen = None
        for level in range(lod + 1):
            if lod_cursor >= land_end:
                break
            start_mesh, end_mesh, _ = block(data, lod_cursor, land_end)
            if level == lod:
                chosen = (start_mesh, end_mesh)
            lod_cursor = end_mesh
        cell_groups.append(chosen)
        cursor = end
    bounds_start, bounds_end, _ = block(data, cursor, cells_end)
    if bounds_end != cells_end or bounds_end - bounds_start != width * height * 28:
        raise ValueError('Unexpected cell bounding table')
    bounds = list(struct.iter_unpack('<6f', data[bounds_start:bounds_start + width * height * 24]))
    if any(not all(map(math.isfinite, entry)) for entry in bounds):
        raise ValueError('Invalid cell bounding box')
    min_y = min(b[1] for b in bounds)
    max_y = max(b[4] for b in bounds)
    y_offset = (min_y + max_y) / 2
    y_scale = (max_y - min_y) / (2 * 32767)
    vertices, faces = [], []
    for cell_id, chosen in enumerate(cell_groups):
        if chosen is None or chosen[0] == chosen[1]:
            continue
        start, end = chosen
        if end - start < 16:
            raise ValueError('Truncated shader mesh')
        elements_offset, elements_count = struct.unpack_from('<II', data, start)
        if elements_offset + elements_count * 48 > end - start:
            raise ValueError('Invalid shader mesh element table')
        local_vertices = {}
        cell_x = cell_id % width + origin_x + 0.5
        cell_z = cell_id // width + origin_z + 0.5
        for i in range(elements_count):
            _, _, buffer_id, _, first_vertex, num_vertices, first_index, num_faces, base_vertex = struct.unpack_from('<3Q6i', data, start + elements_offset + i * 48)
            if buffer_id >= len(buffers) or min(first_vertex, num_vertices, first_index, num_faces, base_vertex) < 0:
                raise ValueError('Invalid mesh element')
            vertex_count, stride, vb, ib, index_count, index_stride = buffers[buffer_id]
            if stride != 8 or first_index + num_faces * 3 > index_count or first_vertex + num_vertices > vertex_count:
                raise ValueError('Unsupported or invalid terrain element')
            index_format = '<3H' if index_stride == 2 else '<3I'
            for f in range(num_faces):
                indices = struct.unpack_from(index_format, raw, ib + (first_index + f * 3) * index_stride)
                face = []
                for vertex_index in indices:
                    vertex_index += base_vertex
                    if not first_vertex <= vertex_index < first_vertex + num_vertices:
                        raise ValueError(f'Index outside element in cell {cell_id}')
                    key = (buffer_id, vertex_index)
                    if key not in local_vertices:
                        x, y, z, _ = struct.unpack_from('<4h', raw, vb + vertex_index * stride)
                        local_vertices[key] = len(vertices)
                        vertices.append([cell * (cell_x + x / 65534), y_offset + y * y_scale,
                                         cell * (cell_z + z / 65534)])
                    face.append(local_vertices[key])
                faces.append(face)
    if not faces:
        raise ValueError(f'No terrain geometry at LOD {lod}')
    return vertices, faces


def simplify(vertices, faces, spacing):
    """Cluster nearby vertices in XZ while averaging their heights for preview."""
    if spacing <= 0:
        raise ValueError('Spacing must be positive')
    groups, mapping = {}, []
    totals = []
    for x, y, z in vertices:
        key = (round(x / spacing), round(z / spacing))
        if key not in groups:
            groups[key] = len(totals)
            totals.append([0.0, 0.0, 0.0, 0])
        index = groups[key]
        total = totals[index]
        total[0] += x
        total[1] += y
        total[2] += z
        total[3] += 1
        mapping.append(index)
    reduced_vertices = [[x / count, y / count, z / count] for x, y, z, count in totals]
    reduced_faces, seen = [], set()
    for face in faces:
        mapped = [mapping[i] for i in face]
        key = tuple(sorted(mapped))
        if len(set(mapped)) == 3 and key not in seen:
            reduced_faces.append(mapped)
            seen.add(key)
    return reduced_vertices, reduced_faces


def main():
    parser = argparse.ArgumentParser(description='Export an offline Dagor terrain mesh')
    parser.add_argument('level', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--lod', type=int, default=0, choices=(0, 1))
    parser.add_argument('--decoder', type=Path, default=DEFAULT_DECODER)
    parser.add_argument('--spacing', type=float, help='Optional preview vertex clustering in metres')
    args = parser.parse_args()
    vertices, faces = export_mesh(args.level, args.lod, args.decoder)
    print(f'Original LOD {args.lod}: {len(vertices)} vertices, {len(faces)} triangles')
    if args.spacing:
        vertices, faces = simplify(vertices, faces, args.spacing)
    if args.output.suffix.lower() == '.obj':
        write_obj(args.output, vertices, faces)
    elif args.output.suffix.lower() == '.ply':
        write_ply(args.output, vertices, faces)
    else:
        parser.error('Output must end in .obj or .ply')
    print(f'Exported {len(vertices)} vertices, {len(faces)} triangles to {args.output}')


if __name__ == '__main__':
    main()
