"""Orthographic and isometric PNG previews with a triangle-lattice z-buffer."""

from __future__ import annotations

import io
import math
from typing import Annotated, Callable, Literal, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pydantic import Field

from .scene import bounds_of
from .vox_io import RGBA, Materials, Size

View = Literal["iso_front_right", "iso_back_left", "front", "top"]
Views = Literal["quad", "iso_front_right", "iso_back_left", "front", "top"]
PreviewSize = Annotated[int, Field(strict=True, ge=128, le=1536)]

_LABELS: dict[View, str] = {
    "iso_front_right": "Iso Front-Right", "iso_back_left": "Iso Back-Left",
    "front": "Front", "top": "Top",
}
_ROOT3 = math.sqrt(3)
_COLOR_MASK = (1 << 14) - 1
_PANEL = (242, 246, 251)
_FRAME = (224, 232, 242)
_PLATE = (231, 238, 246)
_GRID = (208, 220, 233)
_EDGE = (187, 203, 221)
Project = Callable[[float, float, float], tuple[float, float]]


def _height_scale(z, size: int):
    return 15 * z // (size - 1) if size > 1 else np.full_like(z, 15)


def _iso_buffer(grid: np.ndarray) -> np.ndarray:
    sx, sy, sz = grid.shape
    stride = sy + sz
    depth = np.zeros(((sx + sz) * stride * 2,), dtype=np.uint32)
    occupied = grid != 0
    slab = max(1, min(sx, 2_097_152 // (sy * sz)))
    for normal, axis in enumerate((2, 0, 1)):
        for start in range(0, sx, slab):
            area = occupied[start:start + slab].copy()
            count = min(area.shape[0], sx - start - 1)
            # 每个相机轴只提交朝向相机、且邻格为空的表面。
            if axis == 0 and count:
                area[:count] &= ~occupied[start + 1:start + 1 + count]
            elif axis == 1:
                area[:, :-1, :] &= ~area[:, 1:, :]
            elif axis == 2:
                area[:, :, :-1] &= ~area[:, :, 1:]
            a, b, c = np.nonzero(area)
            if not a.size:
                continue
            a += start
            # 沿 (1,1,1) 的射线越靠近相机，a+b+c 越大；低位存表面颜色和明暗。
            key = (((a + b + c) << 14) | (normal << 12) | (_height_scale(c, sz) << 8)).astype(np.uint32)
            key |= grid[a, b, c]
            p, q = a - c + sz, b - c + sz
            # 以 p=a-c、q=b-c 投影；每个表面恰好覆盖格点对角线划分的两个三角形。
            if axis == 2:
                address = ((p - 1) * stride + q - 1) * 2
                np.maximum.at(depth, address, key)
                np.maximum.at(depth, address + 1, key)
            elif axis == 0:
                address = (p * stride + q - 1) * 2
                np.maximum.at(depth, address, key)
                np.maximum.at(depth, address + 3, key)
            else:
                address = ((p - 1) * stride + q) * 2
                np.maximum.at(depth, address + 1, key)
                np.maximum.at(depth, address + 2 * stride, key)
    return depth.reshape(sx + sz, stride, 2)


def _iso_pixels(buffer: np.ndarray, shift: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    # 反投影每个屏幕采样点，选择所在三角形的最近表面，不按体素绘制顺序混色。
    p, q = (v[:, None] * _ROOT3 + u[None, :]) * 0.5, (v[:, None] * _ROOT3 - u[None, :]) * 0.5
    pf, qf = np.floor(p), np.floor(q)
    side = (p - pf > q - qf)
    i, j = pf.astype(np.int32) + shift, qf.astype(np.int32) + shift
    valid = (i >= 0) & (i < buffer.shape[0]) & (j >= 0) & (j < buffer.shape[1])
    result = np.zeros(i.shape, dtype=np.uint32)
    result[valid] = buffer[i[valid], j[valid], side[valid].astype(np.intp)]
    return result


def _orthographic_pixels(grid: np.ndarray, u: np.ndarray, v: np.ndarray, view: View) -> np.ndarray:
    # 从相机方向取每条正交射线上的首个非空格，即屏幕像素的最前深度。
    sz = grid.shape[2]
    if view == "top":
        nearest = sz - 1 - np.argmax(grid[:, :, ::-1] != 0, axis=2)
        colors = np.take_along_axis(grid, nearest[..., None], axis=2)[..., 0]
        height = nearest
        normal = 0
    else:
        nearest = np.argmax(grid != 0, axis=1)
        colors = np.take_along_axis(grid, nearest[:, None, :], axis=1)[:, 0, :]
        height = np.arange(sz, dtype=np.int32)[None, :]
        normal = 2
    mosaic = colors.astype(np.uint32) | (_height_scale(height, sz).astype(np.uint32) << 8) | (normal << 12)
    x, y = np.floor(u).astype(np.int32), np.floor(-v).astype(np.int32)
    in_x, in_y = (x >= 0) & (x < mosaic.shape[0]), (y >= 0) & (y < mosaic.shape[1])
    pixels = np.zeros((v.size, u.size), dtype=np.uint32)
    pixels[np.ix_(in_y, in_x)] = mosaic[x[in_x][None, :], y[in_y][:, None]]
    return pixels


def _prop(props: dict[str, str], key: str, default: float, upper: float = 1.0) -> float:
    try:
        value = float(props.get(key, default))
    except (TypeError, ValueError):
        return default
    return min(upper, max(0.0, value)) if math.isfinite(value) else default


def _lookup(palette: Sequence[RGBA], materials: Materials, back: bool = False) -> np.ndarray:
    rgb = np.asarray(palette, dtype=np.float32)[:, :3]
    normals = np.array((1.04, 0.65, 0.74) if back else (1.04, 0.78, 0.91), dtype=np.float32)
    heights = np.linspace(0.87, 1.0, 16, dtype=np.float32)
    shades = normals[:, None, None, None] * heights[None, :, None, None] * rgb[None, None, :, :]
    for index, props in materials.items():
        kind = props.get("_type", "_diffuse")
        weight = _prop(props, "_weight", 1.0)
        roughness = _prop(props, "_rough", 0.5)
        # 只近似可见高光和发光，不模拟折射、间接光或真实 PBR。
        if kind == "_emit" or "_emit" in props:
            emission = _prop(props, "_emit", 1.0 if kind == "_emit" else 0.0)
            amount = min(0.97, weight * emission * (0.62 + 0.12 * _prop(props, "_flux", 1.0, 4.0)))
            light = rgb[index] * 0.64 + np.array((255, 251, 240)) * 0.36
            shades[:, :, index] = shades[:, :, index] * (1 - amount) + light * amount
        elif kind in ("_metal", "_glass"):
            amount = 0.13 * weight * (1 - roughness)
            if kind == "_glass":
                amount *= 1 + _prop(props, "_ior", 0.5, 2.0) * 0.35
            highlight = normals[:, None, None] * np.array((184, 222, 243))
            shades[:, :, index] = shades[:, :, index] * (1 - amount) + highlight * amount
    # 低 14 位直接索引查色表，避免对每个像素重复求材质与光照。
    table = np.zeros((1 << 14, 3), dtype=np.uint8)
    table[:3 * 16 * 256] = np.clip(np.rint(shades), 0, 255).astype(np.uint8).reshape(-1, 3)
    return table


def _projector(view: View, size: Size) -> Project:
    sx, sy, _ = size
    if view == "front":
        return lambda x, y, z: (x, -z)
    if view == "top":
        return lambda x, y, z: (x, -y)
    if view == "iso_front_right":
        return lambda x, y, z: (x - (sy - y), (x + sy - y - 2 * z) / _ROOT3)
    return lambda x, y, z: (sx - x - y, (sx - x + y - 2 * z) / _ROOT3)


def _reference(draw: ImageDraw.ImageDraw, project: Project, view: View, size: Size,
               overhang: int, line: int) -> None:
    sx, sy, _ = size
    low, right, far = -overhang, sx + overhang, sy + overhang
    step = max(1, math.ceil(max(sx, sy) / 10))
    if view == "front":
        draw.line((project(low, 0, 0), project(right, 0, 0)), fill=_EDGE, width=line)
        for tick in range(0, sx + 1, step):
            draw.line((project(tick, 0, 0), project(tick, 0, -max(0.3, overhang / 2))), fill=_GRID, width=line)
        return
    corners = [project(x, y, 0) for x, y in ((low, low), (right, low), (right, far), (low, far))]
    draw.polygon(corners, fill=_PLATE)
    for x in range(0, sx + 1, step):
        draw.line((project(x, low, 0), project(x, far, 0)), fill=_GRID, width=line)
    for y in range(0, sy + 1, step):
        draw.line((project(low, y, 0), project(right, y, 0)), fill=_GRID, width=line)
    draw.line([*corners, corners[0]], fill=_EDGE, width=line)


def _tile(grid: np.ndarray, width: int, view: View, lookup: np.ndarray) -> Image.Image:
    ss = 2 if width <= 768 else 1
    pixels = width * ss
    card = Image.new("RGB", (pixels, pixels), _PANEL)
    padding, label_space = max(6, round(width * 0.056)) * ss, max(14, round(width * 0.092)) * ss
    sx, sy, sz = grid.shape
    overhang = max(1, round(max(sx, sy) * 0.07))
    project = _projector(view, grid.shape)
    heights = (0, sz) if view == "front" else (0,)
    coordinates = [project(x, y, z) for x in (-overhang, sx + overhang)
                   for y in (-overhang, sy + overhang) for z in heights]
    left, up = map(min, zip(*coordinates))
    right, down = map(max, zip(*coordinates))
    buffer = None
    if view in ("iso_front_right", "iso_back_left"):
        volume = grid[:, ::-1, :] if view == "iso_front_right" else grid[::-1, :, :]
        buffer = _iso_buffer(volume)
        # 按可见三角形和底板取景，避免空的包围盒角落挤小模型。
        p, q = np.nonzero(buffer[..., 0] | buffer[..., 1])
        if p.size:
            horizontal, vertical = p - q, p + q - 2 * sz
            left = min(left, horizontal.min() - 1)
            right = max(right, horizontal.max() + 1)
            up = min(up, vertical.min() / _ROOT3)
            down = max(down, (vertical.max() + 2) / _ROOT3)
    scale = min((pixels - 2 * padding) / (right - left), (pixels - padding - label_space) / (down - up))
    tx = pixels / 2 - scale * (left + right) / 2
    ty = (pixels - padding + label_space) / 2 - scale * (up + down) / 2

    def to_screen(x: float, y: float, z: float) -> tuple[float, float]:
        u, v = project(x, y, z)
        return tx + scale * u, ty + scale * v

    _reference(ImageDraw.Draw(card), to_screen, view, grid.shape, overhang, max(1, ss - 1))
    centers = np.arange(pixels, dtype=np.float64) + 0.5
    u, v = (centers - tx) / scale, (centers - ty) / scale
    if buffer is None:
        keys = _orthographic_pixels(grid, u, v, view)
    else:
        keys = _iso_pixels(buffer, sz, u, v)
    visible = (keys & 255) != 0
    colored = np.array(card)
    if visible.any():
        # 单采样宽的轮廓让亮色体素在浅底上也能分辨。
        edge = np.zeros_like(visible)
        edge[:-1] |= visible[1:]
        edge[1:] |= visible[:-1]
        edge[:, :-1] |= visible[:, 1:]
        edge[:, 1:] |= visible[:, :-1]
        colored[edge & ~visible] = (167, 182, 202)
        colored[visible] = lookup[keys[visible] & _COLOR_MASK]
    card = Image.fromarray(colored)
    if ss > 1:
        card = card.resize((width, width), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, width - 1, width - 1), outline=(205, 218, 233))
    label = _LABELS[view]
    inset = max(4, min(11, width // 24))
    font_size = max(6, min(14, round(width / 21)))
    font = ImageFont.load_default(size=font_size)
    while font_size > 5 and font.getlength(label) > width - 2 * inset:
        font_size -= 1
        font = ImageFont.load_default(size=font_size)
    draw.text((inset, inset), label, font=font, fill=(49, 72, 101), anchor="lt")
    return card


def render_png(grid: np.ndarray, palette: Sequence[RGBA], materials: Materials,
               size: int = 512, views: Views = "quad") -> bytes:
    """Render the requested Z-up view(s) into a square PNG of exactly size pixels."""
    if type(size) is not int or not 128 <= size <= 1536:
        raise ValueError("Preview size must be an integer in 128..1536")
    if views != "quad" and views not in _LABELS:
        raise ValueError("Expected quad, iso_front_right, iso_back_left, front or top")
    if grid.ndim != 3 or grid.dtype != np.uint8 or not all(1 <= n <= 256 for n in grid.shape):
        raise ValueError("Expected a uint8 Z-up volume with dimensions in 1..256")
    extent = bounds_of(grid)
    # 预览按占用边界取景，空画布仍渲染完整参考底板。
    if extent is not None:
        grid = grid[tuple(slice(lo, hi + 1) for lo, hi in zip(*extent))]
    if views == "quad":
        front = _lookup(palette, materials)
        back = _lookup(palette, materials, back=True)
        gutter = max(4, size // 64)
        width = (size - 3 * gutter) // 2
        sheet = Image.new("RGB", (size, size), _FRAME)
        for i, view in enumerate(_LABELS):
            x, y = gutter + (i % 2) * (width + gutter), gutter + (i // 2) * (width + gutter)
            sheet.paste(_tile(grid, width, view, back if view == "iso_back_left" else front), (x, y))
    else:
        sheet = _tile(grid, size, views, _lookup(palette, materials, back=views == "iso_back_left"))
    out = io.BytesIO()
    sheet.save(out, format="PNG", compress_level=3)
    return out.getvalue()
