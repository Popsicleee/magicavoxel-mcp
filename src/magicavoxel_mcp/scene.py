"""Z-up canvas storage, editing, and undo/redo history."""

from __future__ import annotations

import zlib
from collections import deque
from dataclasses import dataclass, field
from itertools import islice
from operator import index as integer_index
from typing import Annotated, Iterator, Literal, Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .vox_io import DEFAULT_PALETTE, RGBA, Materials, Size, VoxFormatError, VoxModel
from .voxel_script import execute_script

Axis = Literal["x", "y", "z"]
Transform = Literal["mirror_copy", "flip", "rotate_z"]
MaterialType = Literal["diffuse", "metal", "glass", "emit"]
Dimension = Annotated[int, Field(strict=True, ge=1, le=256)]
Coordinate = Annotated[int, Field(strict=True, ge=-4096, le=4096)]
Radius = Annotated[int, Field(strict=True, ge=0, le=512)]
ColorIndex = Annotated[int, Field(strict=True, ge=0, le=255)]
LineThickness = Annotated[int, Field(strict=True, ge=1, le=64)]
Channel = Annotated[int, Field(strict=True, ge=0, le=255)]
UnitFloat = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
DEFAULT_MAX_HISTORY = 20
_HEX = r"^#?(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$"
_AXES = {"x": 0, "y": 1, "z": 2}


class PaletteEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: Annotated[int, Field(strict=True, ge=1, le=255)]
    hex: Annotated[str, Field(pattern=_HEX)] | None = None
    rgb: tuple[Channel, Channel, Channel] | None = None
    material_type: MaterialType | None = None
    roughness: UnitFloat | None = None
    emission: UnitFloat | None = None
    flux: Annotated[int, Field(strict=True, ge=0, le=4)] | None = None
    ior: Annotated[float, Field(strict=True, ge=0, le=2, allow_inf_nan=False)] | None = None
    weight: UnitFloat | None = None

    @model_validator(mode="after")
    def validate_edit(self) -> PaletteEdit:
        # 单项只能提供一种颜色格式；材质也可以独立编辑。
        if self.hex is not None and self.rgb is not None:
            raise ValueError("Specify either hex or rgb, not both")
        if all(getattr(self, name) is None for name in type(self).model_fields if name != "index"):
            raise ValueError("Provide a color or at least one material property")
        return self

    def rgba(self) -> RGBA | None:
        if self.rgb is not None:
            return (*self.rgb, 255)
        if self.hex is not None:
            data = bytes.fromhex(self.hex.removeprefix("#"))
            return (*data, 255) if len(data) == 3 else tuple(data)
        return None

    def material(self, previous: dict[str, str] | None) -> dict[str, str] | None:
        overrides = {
            "_rough": self.roughness, "_emit": self.emission, "_flux": self.flux,
            "_ior": self.ior, "_weight": self.weight,
        }
        if self.material_type is None and all(value is None for value in overrides.values()):
            return previous
        kind = f"_{self.material_type}" if self.material_type else (previous or {}).get("_type", "_diffuse")
        # 切换材质类型时使用新类型的默认值，避免继承无关参数。
        defaults = {"_type": kind, "_weight": "1.0", "_rough": "0.5"}
        if kind == "_metal":
            defaults["_rough"] = "0.3"
        elif kind == "_glass":
            defaults.update(_rough="0.15", _ior="0.5")
        elif kind == "_emit":
            defaults.update(_emit="1.0", _flux="1")
        if previous is not None and previous.get("_type", "_diffuse") == kind:
            defaults.update(previous)
        defaults.update({key: str(value) for key, value in overrides.items() if value is not None})
        return defaults


def _integer(value: int, name: str, low: int, high: int) -> int:
    try:
        if isinstance(value, (bool, np.bool_)):
            raise TypeError
        result = integer_index(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be an integer in {low}..{high}") from exc
    if not low <= result <= high:
        raise ValueError(f"{name} must be in {low}..{high}")
    return result


def _coordinate(value: int) -> int:
    return _integer(value, "Coordinates", -4096, 4096)


def _axis(axis: str | None) -> int:
    if axis not in _AXES:
        raise ValueError("Expected axis x, y or z")
    return _AXES[axis]


def bounds_of(grid: np.ndarray) -> tuple[Size, Size] | None:
    # 沿各轴投影求边界，不为所有非空体素分配坐标数组。
    x = np.flatnonzero(np.any(grid, axis=(1, 2)))
    if not x.size:
        return None
    y = np.flatnonzero(np.any(grid, axis=(0, 2)))
    z = np.flatnonzero(np.any(grid, axis=(0, 1)))
    return (int(x[0]), int(y[0]), int(z[0])), (int(x[-1]), int(y[-1]), int(z[-1]))


def _subgrid(low: Size, high: Size) -> tuple[slice, slice, slice]:
    return tuple(slice(a, b + 1) for a, b in zip(low, high))


def _region(grid: np.ndarray, low: Size, high: Size) -> tuple[slice, slice, slice] | None:
    start = tuple(max(a, 0) for a in low)
    end = tuple(min(b, extent - 1) for b, extent in zip(high, grid.shape))
    return None if any(a > b for a, b in zip(start, end)) else _subgrid(start, end)


def _paint_mask(target: np.ndarray, mask: np.ndarray | bool, color: int, overwrite: bool) -> np.ndarray:
    # 只更新命中的体素；显式擦除不受 overwrite 限制。
    changed = target != color if overwrite or color == 0 else target == 0
    changed &= mask
    return changed


def _bresenham(start: Size, end: Size) -> Iterator[Size]:
    # 沿主轴前进，分别用整数误差决定另外两轴何时迈步。
    point = list(start)
    distances = [abs(b - a) for a, b in zip(start, end)]
    signs = [1 if b >= a else -1 for a, b in zip(start, end)]
    dominant = max(range(3), key=distances.__getitem__)
    minor = [axis for axis in range(3) if axis != dominant]
    length = distances[dominant]
    error = [2 * distances[axis] - length for axis in minor]
    for step in range(length + 1):
        yield tuple(point)
        if step == length:
            break
        for i, axis in enumerate(minor):
            if error[i] >= 0:
                point[axis] += signs[axis]
                error[i] -= 2 * length
            error[i] += 2 * distances[axis]
        point[dominant] += signs[dominant]


@dataclass(frozen=True, slots=True)
class _Snapshot:
    size: Size
    compressed_grid: bytes
    palette: tuple[RGBA, ...]
    materials: tuple[tuple[int, tuple[tuple[str, str], ...]], ...]

    def unpack(self) -> tuple[np.ndarray, list[RGBA], Materials]:
        # 解压并重建可写网格和独立的材质字典，避免后续编辑影响历史记录。
        grid = np.frombuffer(zlib.decompress(self.compressed_grid), dtype=np.uint8).reshape(self.size).copy()
        return grid, list(self.palette), {index: dict(props) for index, props in self.materials}


@dataclass(slots=True)
class Canvas:
    grid: np.ndarray
    palette: list[RGBA] = field(default_factory=lambda: list(DEFAULT_PALETTE))
    materials: Materials = field(default_factory=dict)
    max_history: int = DEFAULT_MAX_HISTORY
    undo_stack: deque[_Snapshot] = field(init=False, repr=False, compare=False)
    redo_stack: deque[_Snapshot] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # 每块画布独立维护两个栈，满栈时由 deque 自动淘汰最早记录。
        self.undo_stack = deque(maxlen=self.max_history)
        self.redo_stack = deque(maxlen=self.max_history)

    @classmethod
    def empty(cls, width: int, depth: int, height: int, *, max_history: int = DEFAULT_MAX_HISTORY) -> Canvas:
        size = tuple(_integer(n, "Dimensions", 1, 256) for n in (width, depth, height))
        return cls(np.zeros(size, dtype=np.uint8), max_history=max_history)

    @classmethod
    def from_vox(cls, model: VoxModel) -> Canvas:
        canvas = cls.empty(*model.size)
        # XYZI 是紧凑字节记录，直接按列索引写入 Z-up 数组。
        records = np.frombuffer(model.records, dtype=np.uint8).reshape(-1, 4)
        x, y, z, index = records.T
        canvas.grid[x, y, z] = index
        if np.count_nonzero(canvas.grid) != model.voxel_count:
            raise VoxFormatError("XYZI contains duplicate coordinates")
        canvas.palette[:] = model.palette
        canvas.materials = {i: props.copy() for i, props in model.materials.items()}
        return canvas

    def load_model(self, model: VoxModel) -> None:
        # 先完整解析到临时画布；相同模型不产生新历史步。
        updated = self.from_vox(model)
        if (self.palette != updated.palette or self.materials != updated.materials
                or not np.array_equal(self.grid, updated.grid)):
            self._commit(grid=updated.grid, palette=updated.palette, materials=updated.materials)

    def _snapshot(self) -> _Snapshot:
        # 轻量压缩完整体素数组，颜色和材质存为不可变值。
        return _Snapshot(
            self.grid.shape,
            zlib.compress(self.grid.tobytes(), level=1),
            tuple(self.palette),
            tuple((index, tuple(props.items())) for index, props in self.materials.items()),
        )

    def _commit(self, *, grid: np.ndarray | None = None, palette: list[RGBA] | None = None,
                materials: Materials | None = None) -> None:
        # 调用方先完成验证和实际变更；快照成功后才替换状态并清空重做分支。
        if self.undo_stack.maxlen:
            self.undo_stack.append(self._snapshot())
        self.redo_stack.clear()
        if grid is not None:
            self.grid = grid
        if palette is not None:
            self.palette = palette
        if materials is not None:
            self.materials = materials

    def _move_history(self, steps: int, source: deque[_Snapshot], destination: deque[_Snapshot]) -> int:
        if isinstance(steps, (bool, np.bool_)) or not isinstance(steps, (int, np.integer)) or steps < 1:
            raise ValueError("Steps must be a positive integer")
        count = min(int(steps), len(source))
        if not count:
            return 0
        # 多步跳转只解压目标，跳过的快照按原顺序移入另一个栈。
        selected = list(islice(reversed(source), count))
        restored = selected[-1].unpack()
        current = self._snapshot()
        destination.append(current)
        destination.extend(selected[:-1])
        for _ in range(count):
            source.pop()
        self.grid, self.palette, self.materials = restored
        return count

    def undo(self, steps: int = 1) -> int:
        """Undo up to the requested number of edits and return the actual count."""
        return self._move_history(steps, self.undo_stack, self.redo_stack)

    def redo(self, steps: int = 1) -> int:
        """Redo up to the requested number of edits and return the actual count."""
        return self._move_history(steps, self.redo_stack, self.undo_stack)

    def to_vox(self, auto_crop: bool = False) -> tuple[VoxModel, Size]:
        grid, origin = self.grid, (0, 0, 0)
        if auto_crop:
            extent = bounds_of(grid)
            if extent is None:
                grid = grid[:1, :1, :1]
            else:
                origin, end = extent
                grid = grid[_subgrid(origin, end)]
        # 小批量拆解扁平索引，避免密集场景同时分配三份完整坐标列。
        volume = grid.ravel()
        records = np.empty((np.count_nonzero(volume), 4), dtype=np.uint8)
        cursor = 0
        for start in range(0, volume.size, 262_144):
            linear = start + np.flatnonzero(volume[start:start + 262_144])
            span = slice(cursor, cursor + linear.size)
            xy, z = np.divmod(linear, grid.shape[2])
            x, y = np.divmod(xy, grid.shape[1])
            records[span, 0], records[span, 1], records[span, 2] = x, y, z
            records[span, 3] = volume[linear]
            cursor += linear.size
        return VoxModel(grid.shape, records.tobytes(), tuple(self.palette), {
            i: props.copy() for i, props in self.materials.items()
        }), origin

    def info(self) -> dict:
        histogram = np.zeros(256, dtype=np.int64)
        volume = self.grid.ravel()
        for offset in range(0, volume.size, 262_144):
            histogram += np.bincount(volume[offset:offset + 262_144], minlength=256)
        indexes = np.flatnonzero(histogram[1:]).tolist()
        used = [i + 1 for i in indexes]
        extent = bounds_of(self.grid) if used else None
        return {
            "size": list(self.grid.shape),
            "voxel_count": int(histogram[1:].sum()),
            "bounding_box": {"min": list(extent[0]), "max": list(extent[1])} if extent else None,
            "used_colors": [{"index": i, "rgba": list(self.palette[i])} for i in used],
            "materials": [{"index": i, "properties": self.materials[i].copy()}
                          for i in used if i in self.materials],
        }

    def set_palette(self, colors: Sequence[PaletteEdit | dict]) -> int:
        edits = [edit if isinstance(edit, PaletteEdit) else PaletteEdit.model_validate(edit) for edit in colors]
        # 按批处理在副本上计算最终值，避免中途出错或重复项留下半成品。
        palette, materials = self.palette.copy(), self.materials.copy()
        for edit in edits:
            rgba, material = edit.rgba(), edit.material(materials.get(edit.index))
            if rgba is not None:
                palette[edit.index] = rgba
            if material is not None:
                materials[edit.index] = material
        if palette != self.palette or materials != self.materials:
            self._commit(palette=palette, materials=materials)
        return len({edit.index for edit in edits})

    def _paint_region(self, region: tuple[slice, slice, slice], mask: np.ndarray | bool,
                      color: int, overwrite: bool, axis: int = 2) -> int:
        volume = np.moveaxis(self.grid, axis, 2) if axis != 2 else self.grid
        changed = _paint_mask(volume[region], mask, color, overwrite)
        count = int(np.count_nonzero(changed))
        if count:
            # 只在需要写入时复制网格，提交之前不修改当前画布。
            updated = self.grid.copy()
            target = np.moveaxis(updated, axis, 2) if axis != 2 else updated
            np.copyto(target[region], color, where=changed)
            self._commit(grid=updated)
        return count

    def draw_box(self, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, color_index: int,
                 hollow: bool = False, wall_thickness: int = 1, overwrite: bool = True) -> int:
        color = _integer(color_index, "Color index", 0, 255)
        wall = _integer(wall_thickness, "Wall thickness", 1, 256)
        a, b = (_coordinate(x1), _coordinate(y1), _coordinate(z1)), (_coordinate(x2), _coordinate(y2), _coordinate(z2))
        low, high = tuple(map(min, zip(a, b))), tuple(map(max, zip(a, b)))
        region = _region(self.grid, low, high)
        if region is None:
            return 0
        mask = True
        if hollow:
            # 用原始边界判定墙面，裁切画布外部分时不额外封边。
            walls = []
            for span, lo, hi in zip(region, low, high):
                p = np.arange(span.start, span.stop, dtype=np.int32)
                walls.append((p - lo < wall) | (hi - p < wall))
            mask = walls[0][:, None, None] | walls[1][None, :, None] | walls[2][None, None, :]
        return self._paint_region(region, mask, color, overwrite)

    def draw_sphere(self, cx: int, cy: int, cz: int, radius: int, color_index: int,
                    hollow: bool = False, overwrite: bool = True) -> int:
        color = _integer(color_index, "Color index", 0, 255)
        radius = _integer(radius, "Radius", 0, 512)
        center = tuple(map(_coordinate, (cx, cy, cz)))
        region = _region(self.grid, tuple(p - radius for p in center), tuple(p + radius for p in center))
        if region is None:
            return 0
        x, y, z = [(np.arange(span.start, span.stop, dtype=np.int32) - p) ** 2 for span, p in zip(region, center)]
        r2 = x[:, None, None] + y[None, :, None] + z[None, None, :]
        mask = r2 <= radius**2
        if hollow and radius > 0:
            mask &= r2 > (radius - 1)**2
        return self._paint_region(region, mask, color, overwrite)

    def draw_cylinder(self, cx: int, cy: int, z1: int, z2: int, radius: int, color_index: int,
                      axis: Axis = "z", hollow: bool = False, overwrite: bool = True) -> int:
        color = _integer(color_index, "Color index", 0, 255)
        radius = _integer(radius, "Radius", 0, 512)
        cx, cy, z1, z2 = map(_coordinate, (cx, cy, z1, z2))
        axis_index = _axis(axis)
        volume = np.moveaxis(self.grid, axis_index, 2)
        # 移动轴向维度后，截面始终使用剩余两轴的 X/Y/Z 顺序。
        region = _region(volume, (cx - radius, cy - radius, min(z1, z2)),
                         (cx + radius, cy + radius, max(z1, z2)))
        if region is None:
            return 0
        a = (np.arange(region[0].start, region[0].stop, dtype=np.int32) - cx) ** 2
        b = (np.arange(region[1].start, region[1].stop, dtype=np.int32) - cy) ** 2
        r2 = a[:, None] + b[None, :]
        mask = r2 <= radius**2
        if hollow and radius > 0:
            mask &= r2 > (radius - 1)**2
        return self._paint_region(region, mask[:, :, None], color, overwrite, axis_index)

    def draw_line(self, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int, color_index: int,
                  thickness: int = 1, overwrite: bool = True) -> int:
        color = _integer(color_index, "Color index", 0, 255)
        diameter = _integer(thickness, "Line thickness", 1, 64)
        # 固定遍历方向，避免 Bresenham 误差平局时交换端点改变线形。
        start, end = sorted((tuple(map(_coordinate, (x1, y1, z1))), tuple(map(_coordinate, (x2, y2, z2)))))
        if diameter == 1:
            points = [(x, y, z, color) for x, y, z in _bresenham(start, end)
                      if 0 <= x < self.grid.shape[0] and 0 <= y < self.grid.shape[1] and 0 <= z < self.grid.shape[2]]
            return self.set_voxels(points, overwrite=overwrite)
        # 粗线沿线盖球形印章；偶数直径向正轴偏半个体素。
        low, high = -((diameter - 1) // 2), diameter // 2
        offsets = 2 * np.arange(low, high + 1, dtype=np.int32) - (1 - diameter % 2)
        squared = offsets**2
        stamp = squared[:, None, None] + squared[None, :, None] + squared[None, None, :] <= diameter**2
        changed = 0
        updated = self.grid
        for point in _bresenham(start, end):
            lower = tuple(p + low for p in point)
            region = _region(updated, lower, tuple(p + high for p in point))
            if region is not None:
                brush = stamp[tuple(slice(s.start - p, s.stop - p) for s, p in zip(region, lower))]
                mask = _paint_mask(updated[region], brush, color, overwrite)
                count = int(np.count_nonzero(mask))
                if count:
                    # 整条粗线共用一个暂存网格，重叠印章只计一次，历史也只记一步。
                    if updated is self.grid:
                        updated = self.grid.copy()
                    np.copyto(updated[region], color, where=mask)
                    changed += count
        if changed:
            self._commit(grid=updated)
        return changed

    def set_voxels(self, voxels: Sequence[tuple[int, int, int, int]], overwrite: bool = True) -> int:
        # 先校验整批坐标；同一点重复出现时以最后一个值为准。
        updates = {}
        for x, y, z, color in voxels:
            point = tuple(_integer(v, "Voxel coordinate", 0, n - 1) for v, n in zip((x, y, z), self.grid.shape))
            updates[point] = _integer(color, "Color index", 0, 255)
        if not updates:
            return 0
        coords = tuple(np.array(list(updates), dtype=np.intp).T)
        values = np.fromiter(updates.values(), dtype=np.uint8)
        before = self.grid[coords]
        changed = before != values
        if not overwrite:
            changed &= (before == 0) | (values == 0)
        count = int(np.count_nonzero(changed))
        if count:
            updated = self.grid.copy()
            updated[tuple(axis[changed] for axis in coords)] = values[changed]
            self._commit(grid=updated)
        return count

    def transform(self, action: Transform, axis: Axis | None = None) -> None:
        if action == "rotate_z":
            if axis not in (None, "z"):
                raise ValueError("rotate_z only accepts axis z")
            updated = np.rot90(self.grid, axes=(0, 1))
        elif action == "flip":
            updated = np.flip(self.grid, axis=_axis(axis))
        elif action == "mirror_copy":
            # 正半轴（包括空气）覆盖负半轴，奇数尺寸的中间切片不变。
            axis_index = _axis(axis)
            volume = np.moveaxis(self.grid, axis_index, 0)
            half = volume.shape[0] // 2
            if half and not np.array_equal(volume[:half], volume[-1:-half - 1:-1]):
                updated = self.grid.copy()
                np.moveaxis(updated, axis_index, 0)[:half] = volume[-1:-half - 1:-1]
                self._commit(grid=updated)
            return
        else:
            raise ValueError("Expected mirror_copy, flip or rotate_z")
        if not np.array_equal(self.grid, updated):
            self._commit(grid=updated.copy(order="C"))

    def run_script(self, code: str) -> int:
        # 仅在脚本完整通过校验后替换原画布，防止错误留下半成品。
        updated = execute_script(code, self.grid)
        changed = int(np.count_nonzero(updated != self.grid))
        if changed:
            self._commit(grid=updated)
        return changed
