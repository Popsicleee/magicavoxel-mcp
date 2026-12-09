"""Strict, standard-library codec for a single MagicaVoxel model."""

from __future__ import annotations

import math
import os
import struct
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Iterable, Iterator

RGBA = tuple[int, int, int, int]
Size = tuple[int, int, int]
Materials = dict[int, dict[str, str]]
AIR: RGBA = (0, 0, 0, 0)

_VERSION = struct.Struct("<4sI")
_CHUNK = struct.Struct("<4sII")
_SIZE = struct.Struct("<III")
_COUNT = struct.Struct("<I")
_INT = struct.Struct("<i")
_VOXEL = struct.Struct("<BBBB")
_MAX_FILE_BYTES = 128 * 1024**2
_MAX_DICT_PAIRS = 1024
_MAX_STRING_BYTES = 4096


def _default_palette() -> tuple[RGBA, ...]:
    # 按 MagicaVoxel 规范生成色立方和四条色阶，索引 0 保留给空气。
    levels = (255, 204, 153, 102, 51, 0)
    ramp = (238, 221, 187, 170, 136, 119, 85, 68, 34, 17)
    colors = [(r, g, b, 255) for r, g, b in product(levels, repeat=3) if r or g or b]
    for r, g, b in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1)):
        colors.extend((r * v, g * v, b * v, 255) for v in ramp)
    return (AIR, *colors)


DEFAULT_PALETTE = _default_palette()


class VoxFormatError(ValueError):
    """The file is malformed or cannot be represented by a single canvas."""


@dataclass(slots=True)
class VoxModel:
    size: Size
    records: bytes = b""
    palette: tuple[RGBA, ...] = DEFAULT_PALETTE
    materials: Materials = field(default_factory=dict)

    @property
    def voxel_count(self) -> int:
        return len(self.records) // _VOXEL.size

    def iter_voxels(self) -> Iterator[tuple[int, int, int, int]]:
        return _VOXEL.iter_unpack(self.records)


def _validate_size(size: Size) -> None:
    if len(size) != 3 or any(type(d) is not int or not 1 <= d <= 256 for d in size):
        raise VoxFormatError("SIZE must contain three integer dimensions in 1..256")


def _validate_records(records: bytes, size: Size) -> None:
    # 按字节步长校验各列，避免为每个体素构造 Python 元组。
    if len(records) % 4 or len(records) // 4 > math.prod(size):
        raise VoxFormatError("Invalid XYZI record count for SIZE")
    if records and (0 in records[3::4] or any(
        max(records[axis::4]) >= extent for axis, extent in enumerate(size) if extent < 256
    )):
        raise VoxFormatError("XYZI contains an out-of-bounds coordinate or color index 0")


def _read_material(data: memoryview) -> tuple[int, dict[str, str]]:
    pos = 0

    def integer() -> int:
        nonlocal pos
        if pos + 4 > len(data):
            raise VoxFormatError("Truncated MATL dictionary")
        number = _INT.unpack_from(data, pos)[0]
        pos += 4
        return number

    def text() -> str:
        nonlocal pos
        length = integer()
        end = pos + length
        if not 0 <= length <= _MAX_STRING_BYTES or end > len(data):
            raise VoxFormatError("Invalid MATL string length")
        try:
            result = bytes(data[pos:end]).decode("ascii")
        except UnicodeDecodeError as exc:
            raise VoxFormatError("MATL strings must be ASCII") from exc
        pos = end
        return result

    index, pairs = integer(), integer()
    if not 0 <= pairs <= _MAX_DICT_PAIRS:
        raise VoxFormatError("Invalid MATL pair count")
    props: dict[str, str] = {}
    for _ in range(pairs):
        key, value = text(), text()
        if key in props:
            raise VoxFormatError("Duplicate MATL key")
        props[key] = value
    if pos != len(data):
        raise VoxFormatError("Unexpected bytes after MATL dictionary")
    return index, props


def decode_vox(data: bytes) -> VoxModel:
    """Decode v150 or v200; ignore non-model scene metadata and extra chunks."""
    if not 20 <= len(data) <= _MAX_FILE_BYTES:
        raise VoxFormatError("Invalid VOX file length")
    signature, version = _VERSION.unpack_from(data)
    if signature != b"VOX " or version not in (150, 200):
        raise VoxFormatError("Expected VOX version 150 or 200")
    kind, content_size, children_size = _CHUNK.unpack_from(data, _VERSION.size)
    if kind != b"MAIN" or content_size or 20 + children_size != len(data):
        raise VoxFormatError("MAIN does not match the file length")

    size: Size | None = None
    records: bytes | None = None
    palette = DEFAULT_PALETTE
    materials: Materials = {}
    seen: set[bytes] = set()
    view = memoryview(data)
    pos = 20
    while pos < len(data):
        if len(data) - pos < _CHUNK.size:
            raise VoxFormatError("Truncated chunk header")
        kind, content_size, children_size = _CHUNK.unpack_from(data, pos)
        start = pos + _CHUNK.size
        end = start + content_size
        pos = end + children_size
        # 先检查整块边界，再跳过未知块及其子块，避免读取偏移错位。
        if pos > len(data):
            raise VoxFormatError("Chunk extends past MAIN")
        if kind not in (b"PACK", b"SIZE", b"XYZI", b"RGBA", b"MATL"):
            continue
        if children_size:
            raise VoxFormatError(f"{kind!r} must not contain child chunks")
        if kind != b"MATL" and kind in seen:
            raise VoxFormatError(f"Duplicate {kind!r}; only one model per canvas is supported")
        seen.add(kind)

        payload = view[start:end]
        if kind == b"PACK":
            if len(payload) != _COUNT.size or _COUNT.unpack(payload)[0] != 1:
                raise VoxFormatError("Only one model per canvas is supported")
        elif kind == b"SIZE":
            if len(payload) != _SIZE.size:
                raise VoxFormatError("SIZE must be 12 bytes")
            size = _SIZE.unpack(payload)
            _validate_size(size)
        elif kind == b"XYZI":
            if size is None or len(payload) < _COUNT.size:
                raise VoxFormatError("XYZI requires a preceding SIZE and a record count")
            count = _COUNT.unpack_from(payload)[0]
            if count > math.prod(size) or len(payload) != 4 + count * 4:
                raise VoxFormatError("XYZI byte length does not match the record count")
            records = bytes(payload[4:])
            _validate_records(records, size)
        elif kind == b"RGBA":
            if len(payload) != 1024:
                raise VoxFormatError("RGBA must be 1024 bytes")
            # 文件槽 i-1 对应颜色 i；忽略文件末尾的保留槽。
            palette = (AIR, *_VOXEL.iter_unpack(payload[:1020]))
        else:
            index, props = _read_material(payload)
            # v200 编辑器文件可能包含保留的调色板槽材质，画布不使用这些槽。
            if version == 200 and index in (0, 256):
                continue
            if not 1 <= index <= 255 or index in materials:
                raise VoxFormatError("Invalid or duplicate MATL color index")
            materials[index] = props

    if size is None or records is None:
        raise VoxFormatError("Missing SIZE or XYZI")
    return VoxModel(size, records, palette, materials)


def _encode_material(index: int, props: dict[str, str]) -> bytes:
    if type(index) is not int or not 1 <= index <= 255:
        raise VoxFormatError("MATL color index must be in 1..255")
    if len(props) > _MAX_DICT_PAIRS:
        raise VoxFormatError("Too many MATL pairs")
    parts = [_INT.pack(index), _INT.pack(len(props))]
    for key, value in props.items():
        for text in (key, value):
            if not isinstance(text, str) or not text.isascii() or len(text) > _MAX_STRING_BYTES:
                raise VoxFormatError("MATL keys and values must be bounded ASCII strings")
            encoded = text.encode("ascii")
            parts.extend((_INT.pack(len(encoded)), encoded))
    return b"".join(parts)


def _encoded_parts(model: VoxModel) -> tuple[bytes, ...]:
    _validate_size(model.size)
    _validate_records(model.records, model.size)
    if len(model.palette) != 256 or model.palette[0] != AIR:
        raise VoxFormatError("Expected a 256-entry palette with transparent air at index 0")
    try:
        # 只写入颜色 1..255，再补上独立的 4 字节保留槽。
        rgba = b"".join(_VOXEL.pack(*color) for color in model.palette[1:]) + b"\0" * 4
    except (struct.error, TypeError) as exc:
        raise VoxFormatError("Palette colors must contain four uint8 channels") from exc
    parts = [
        _CHUNK.pack(b"SIZE", 12, 0), _SIZE.pack(*model.size),
        _CHUNK.pack(b"XYZI", 4 + len(model.records), 0), _COUNT.pack(model.voxel_count), model.records,
        _CHUNK.pack(b"RGBA", len(rgba), 0), rgba,
    ]
    for index, props in model.materials.items():
        payload = _encode_material(index, props)
        parts.extend((_CHUNK.pack(b"MATL", len(payload), 0), payload))
        if sum(map(len, parts)) + 20 > _MAX_FILE_BYTES:
            raise VoxFormatError("VOX file exceeds the size limit")
    # 用真实字节数填 MAIN，内容为空，不重复拷贝可能很大的 XYZI 数据。
    return (_VERSION.pack(b"VOX ", 150), _CHUNK.pack(b"MAIN", 0, sum(map(len, parts))), *parts)


def encode_vox(model: VoxModel) -> bytes:
    """Encode a v150 model as bytes."""
    return b"".join(_encoded_parts(model))


def read_vox(path: str | Path) -> VoxModel:
    """Read a bounded VOX file."""
    with Path(path).open("rb") as file:
        if os.fstat(file.fileno()).st_size > _MAX_FILE_BYTES:
            raise VoxFormatError("VOX file exceeds the size limit")
        return decode_vox(file.read(_MAX_FILE_BYTES + 1))


def _write_parts(path: Path, parts: Iterable[bytes]) -> None:
    temporary: Path | None = None
    try:
        # 先在同一目录写完整文件，再替换目标，失败时保留原文件。
        file: BinaryIO
        with NamedTemporaryFile(dir=path.parent, prefix=".magicavoxel-", delete=False) as file:
            temporary = Path(file.name)
            file.writelines(parts)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_bytes(path: str | Path, data: bytes) -> None:
    """Write a complete binary result before replacing the requested path."""
    _write_parts(Path(path), (data,))


def write_vox(path: str | Path, model: VoxModel) -> None:
    """Write a v150 model to a local file."""
    _write_parts(Path(path), _encoded_parts(model))
