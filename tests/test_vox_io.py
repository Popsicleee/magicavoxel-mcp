"""File layout tests use independently packed fixtures as well as round trips."""

import struct

import numpy as np
import pytest

from magicavoxel_mcp.scene import Canvas
from magicavoxel_mcp.vox_io import (
    AIR, DEFAULT_PALETTE, VoxFormatError, VoxModel, decode_vox, encode_vox, read_vox, write_vox,
)


def chunk(kind, payload=b"", children=b""):
    return struct.pack("<4sII", kind, len(payload), len(children)) + payload + children


def material(index, *pairs):
    strings = [s for pair in pairs for s in pair]
    return struct.pack("<ii", index, len(pairs)) + b"".join(struct.pack("<i", len(s)) + s for s in strings)


def vox(*chunks, version=150):
    return struct.pack("<4sI", b"VOX ", version) + chunk(b"MAIN", children=b"".join(chunks))


def children(data):
    # 独立读取导出文件头，校验每个块的布局和实际长度。
    assert struct.unpack_from("<4sI4sII", data) == (b"VOX ", 150, b"MAIN", 0, len(data) - 20)
    at = 20
    while at < len(data):
        kind, content, nested = struct.unpack_from("<4sII", data, at)
        assert nested == 0
        at += 12
        yield kind, data[at:at + content]
        at += content
    assert at == len(data)


_BASE = (chunk(b"SIZE", struct.pack("<III", 2, 3, 4)), chunk(b"XYZI", struct.pack("<I", 0)))


def test_round_trip_and_independent_byte_offsets(tmp_path):
    canvas = Canvas.empty(256, 4, 7)
    canvas.set_palette([
        {"index": 1, "hex": "#12345678", "material_type": "diffuse", "roughness": 0.4},
        {"index": 8, "rgb": [77, 88, 99], "material_type": "metal", "roughness": 0.2, "weight": 0.75},
        {"index": 12, "hex": "#506070", "material_type": "glass", "ior": 0.5},
        {"index": 255, "hex": "#ffbb2b", "material_type": "emit", "emission": 0.8, "flux": 4},
    ])
    points = [(0, 0, 0, 1), (12, 3, 6, 8), (51, 1, 4, 12), (255, 2, 6, 255)]
    canvas.set_voxels(points + [(1, 1, 1, 0)])
    model, origin = canvas.to_vox()
    path = tmp_path / "round_trip.vox"
    write_vox(path, model)
    assert origin == (0, 0, 0)
    blocks = list(children(path.read_bytes()))
    blocks_by_name = dict(blocks)
    assert list(name for name, _ in blocks) == [b"SIZE", b"XYZI", b"RGBA"] + [b"MATL"] * 4
    assert blocks_by_name[b"SIZE"] == struct.pack("<III", 256, 4, 7)
    assert blocks_by_name[b"XYZI"] == struct.pack("<I", 4) + b"".join(bytes(p) for p in points)
    rgba = blocks_by_name[b"RGBA"]
    assert len(rgba) == 1024
    assert list(rgba[:4]) == [0x12, 0x34, 0x56, 0x78]
    assert list(rgba[7 * 4:8 * 4]) == [77, 88, 99, 255]
    assert list(rgba[254 * 4:255 * 4]) == [255, 187, 43, 255]
    assert rgba[-4:] == bytes(4)
    assert blocks[-1][1] == material(255, (b"_type", b"_emit"), (b"_weight", b"1.0"),
                                    (b"_rough", b"0.5"), (b"_emit", b"0.8"), (b"_flux", b"4"))
    recovered = read_vox(path)
    assert recovered == model
    assert list(recovered.iter_voxels()) == points
    assert recovered.materials[12]["_ior"] == "0.5"
    assert np.array_equal(Canvas.from_vox(recovered).grid, canvas.grid)


def test_import_fixture_separates_air_and_last_reserved_slot():
    rgba = bytes((7, 8, 9, 17)) + bytes(252 * 4) + bytes((1, 2, 3, 4, 44, 55, 66, 77, 88, 99, 11, 22))
    data = vox(chunk(b"PACK", struct.pack("<I", 1)), _BASE[0],
               chunk(b"XYZI", struct.pack("<I", 2) + bytes((1, 1, 3, 1, 0, 0, 2, 255))),
               chunk(b"RGBA", rgba), chunk(b"JUNK", b"metadata", chunk(b"SIZE")),
               chunk(b"MATL", material(0)), chunk(b"MATL", material(255, (b"_type", b"_glass"),
                   (b"_ior", b"0.5"), (b"_unknown_property", b"kept"))), version=200)
    model = decode_vox(data)
    assert model.palette[0] == AIR
    assert model.palette[1] == (7, 8, 9, 17)
    assert model.palette[254] == (1, 2, 3, 4)
    assert model.palette[255] == (44, 55, 66, 77)
    assert model.materials == {255: {"_type": "_glass", "_ior": "0.5", "_unknown_property": "kept"}}
    assert decode_vox(encode_vox(model)) == model


def test_default_palette_and_empty_model():
    result = decode_vox(vox(*_BASE))
    assert result.palette == DEFAULT_PALETTE
    assert len(result.palette) == 256
    assert result.palette[1] == (255, 255, 255, 255)
    assert result.palette[2] == (255, 255, 204, 255)
    assert result.palette[-1] == (17, 17, 17, 255)
    assert result.voxel_count == 0
    assert list(result.iter_voxels()) == []


@pytest.mark.parametrize("bad_file", [
    b"not a vox file",
    vox(*_BASE, version=159),
    vox(*_BASE) + b"trailing",
    vox(*_BASE)[:-1],
    vox(chunk(b"SIZE", struct.pack("<III", 0, 3, 4)), _BASE[1]),
    vox(chunk(b"SIZE", struct.pack("<III", 2, 257, 4)), _BASE[1]),
    vox(chunk(b"SIZE", bytes(13)), _BASE[1]),
    vox(*reversed(_BASE)),
    vox(_BASE[0]),
    vox(*_BASE, chunk(b"RGBA", bytes(1023))),
    vox(*_BASE, chunk(b"PACK", struct.pack("<I", 2))),
    vox(*_BASE, *_BASE),
    vox(_BASE[0], chunk(b"XYZI", struct.pack("<I", 2) + bytes((0, 0, 0, 1)))),
    vox(_BASE[0], chunk(b"XYZI", struct.pack("<I", 1) + bytes((2, 0, 0, 1)))),
    vox(_BASE[0], chunk(b"XYZI", struct.pack("<I", 1) + bytes((0, 0, 0, 0)))),
    vox(*_BASE, struct.pack("<4sII", b"JUNK", 0, 50)),
    vox(*_BASE, chunk(b"MATL", material(0))),
    vox(*_BASE, chunk(b"MATL", material(256))),
    vox(*_BASE, chunk(b"MATL", material(1, (b"_type", b"\xff")))),
    vox(*_BASE, chunk(b"MATL", struct.pack("<iii", 1, 1, -1))),
    vox(*_BASE, chunk(b"MATL", material(1) + bytes(1))),
])
def test_rejects_malformed_data(bad_file):
    with pytest.raises(VoxFormatError):
        decode_vox(bad_file)


def test_invalid_save_does_not_touch_existing_file(tmp_path):
    path = tmp_path / "preserve.vox"
    path.write_bytes(b"old contents")
    with pytest.raises(VoxFormatError):
        write_vox(path, VoxModel((1, 1, 1), bytes((0, 0, 0, 0))))
    assert path.read_bytes() == b"old contents"
    assert list(tmp_path.iterdir()) == [path]


def test_duplicate_coordinates_cannot_load_into_canvas():
    model = decode_vox(vox(_BASE[0], chunk(b"XYZI", struct.pack("<I", 2) + bytes((0, 1, 2, 8, 0, 1, 2, 9)))))
    with pytest.raises(VoxFormatError, match="duplicate"):
        Canvas.from_vox(model)


def test_encode_uses_correct_coordinates_across_volume_batches():
    canvas = Canvas.empty(73, 71, 69)
    volume = canvas.grid.ravel()
    volume[[0, 262_143, 262_144, volume.size - 1]] = [1, 5, 10, 255]
    model, _ = canvas.to_vox()
    assert model.voxel_count == 4
    np.testing.assert_array_equal(Canvas.from_vox(decode_vox(encode_vox(model))).grid, canvas.grid)
