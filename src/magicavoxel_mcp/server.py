"""The stdio entry point and public MCP tools."""

from __future__ import annotations

import argparse
import os
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations
from pydantic import Field

from .renderer import PreviewSize, Views, render_png
from .scene import (
    Axis, Canvas, ColorIndex, Coordinate, Dimension, LineThickness, PaletteEdit, Radius, Transform,
)
from .voxel_script import MAX_SCRIPT_LENGTH
from .vox_io import read_vox, write_bytes, write_vox

mcp = FastMCP(
    "magicavoxel-mcp",
    instructions="Edit local MagicaVoxel models. X is left/right, Y is front/back, and Z is up. "
                 "Front views look from negative Y. Color index 0 erases; 1..255 are palette slots. "
                 "Use render_preview to inspect a canvas before exporting it.",
)

CanvasId = Annotated[str, Field(min_length=1, max_length=64)]
FilePath = Annotated[str, Field(min_length=1, max_length=4096)]
PaletteEdits = Annotated[list[PaletteEdit], Field(max_length=255)]
Voxels = Annotated[list[tuple[Coordinate, Coordinate, Coordinate, ColorIndex]], Field(max_length=250_000)]
ScriptCode = Annotated[str, Field(min_length=1, max_length=MAX_SCRIPT_LENGTH)]
HistorySteps = Annotated[int, Field(strict=True, ge=1)]

_canvases: dict[str, Canvas] = {}
_workspace: Path | None = None
_MAX_CANVASES = 16


def _canvas(canvas_id: str) -> Canvas:
    if canvas_id not in _canvases:
        raise ValueError(f"Canvas {canvas_id!r} does not exist. Create or load it first.")
    return _canvases[canvas_id]


def _check_capacity(canvas_id: str) -> None:
    if canvas_id not in _canvases and len(_canvases) >= _MAX_CANVASES:
        raise ValueError(f"At most {_MAX_CANVASES} canvas IDs are allowed per server process")


def _path(file_path: str, suffix: str, *, read: bool = False) -> Path:
    root = _workspace or Path.cwd().resolve()
    path = (root / file_path).resolve()
    # 相对路径从工作区解析，符号链接解析后仍须留在该目录内。
    if not path.is_relative_to(root) or path.suffix.lower() != suffix:
        raise ValueError(f"Expected a {suffix} path inside the workspace")
    if read and not path.is_file():
        raise ValueError("The requested file does not exist or is not a regular file")
    if not read and (not path.parent.is_dir() or (path.exists() and not path.is_file())):
        raise ValueError("The destination must be a file in an existing directory")
    return path


def _info(canvas_id: str, *, include_history: bool = False) -> dict[str, Any]:
    canvas = _canvas(canvas_id)
    info = {"canvas_id": canvas_id, **canvas.info()}
    if include_history:
        info.update(undo_available=len(canvas.undo_stack), redo_available=len(canvas.redo_stack))
    return info


def _changed(canvas_id: str, count: int) -> dict[str, Any]:
    return {"canvas_id": canvas_id, "changed_voxels": count}


@mcp.tool()
def create_canvas(width: Dimension, depth: Dimension, height: Dimension, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Create or reset a canvas and its history. Width=X, depth=Y, height=Z (up); each is 1..256."""
    _check_capacity(canvas_id)
    # 先验证并分配 Z-up 网格，再注册或替换画布。
    _canvases[canvas_id] = Canvas.empty(width, depth, height)
    return _info(canvas_id)


@mcp.tool()
def load_vox(file_path: FilePath, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Load a single-model .vox (local Z-up coordinates, palette, MATL) into a canvas.

    Paths are relative to the workspace or absolute within it. This replaces the canvas
    only on success. A change to an existing canvas can be undone. Multi-model files
    cannot be flattened by this tool.
    """
    _check_capacity(canvas_id)
    model = read_vox(_path(file_path, ".vox", read=True))
    # 首次载入没有旧状态；再次载入在原画布上提交，以保留历史。
    if canvas_id in _canvases:
        _canvas(canvas_id).load_model(model)
    else:
        _canvases[canvas_id] = Canvas.from_vox(model)
    return _info(canvas_id)


@mcp.tool()
def save_vox(file_path: FilePath, canvas_id: CanvasId = "default", auto_crop: bool = False) -> dict[str, Any]:
    """Export Z-up .vox v150 in the workspace, replacing the named file if present.

    auto_crop rebases the occupied box to (0,0,0) in the file and reports the old origin.
    An empty cropped export is 1x1x1. The live canvas is not changed.
    """
    canvas = _canvas(canvas_id)
    path = _path(file_path, ".vox")
    model, origin = canvas.to_vox(auto_crop)
    # 仅写导出模型，裁切后仍保留原画布尺寸和坐标。
    write_vox(path, model)
    return {"canvas_id": canvas_id, "path": str(path), "size": list(model.size),
            "origin": list(origin), "voxel_count": model.voxel_count}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_canvas_info(canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Get size, voxel count, inclusive bounds, used colors, materials, and available undo/redo steps."""
    return _info(canvas_id, include_history=True)


def _apply_history(action: Literal["undo", "redo"], steps: int, canvas_id: str) -> dict[str, Any]:
    canvas = _canvas(canvas_id)
    applied = canvas.undo(steps) if action == "undo" else canvas.redo(steps)
    # 将空栈和超出可用步数视为正常结果，明确报告实际移动的步数。
    if not applied:
        message = f"Nothing to {action}."
    else:
        verb = "Undid" if action == "undo" else "Redid"
        if applied < steps:
            boundary = "earliest" if action == "undo" else "latest"
            message = f"{verb} {applied} of {steps} requested steps; reached the {boundary} retained state."
        else:
            unit = "step" if applied == 1 else "steps"
            message = f"{verb} {applied} {unit}."
    return {**_info(canvas_id, include_history=True), "steps_applied": applied, "message": message}


@mcp.tool()
def undo(steps: HistorySteps = 1, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Undo up to steps edits on an existing canvas, restoring dimensions, voxels, palette and materials.

    Returns canvas statistics, steps_applied and remaining history. Stops at the oldest
    retained state or reports that there is nothing to undo.
    """
    return _apply_history("undo", steps, canvas_id)


@mcp.tool()
def redo(steps: HistorySteps = 1, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Redo up to steps undone edits on an existing canvas, restoring the complete state.

    Returns canvas statistics, steps_applied and remaining history. Stops at the newest
    retained state or reports that there is nothing to redo.
    """
    return _apply_history("redo", steps, canvas_id)


@mcp.tool()
def set_palette_colors(colors: PaletteEdits, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Edit palette indexes 1..255 with hex RRGGBB/RRGGBBAA or an RGB triplet.

    Material-only edits are allowed. material_type: diffuse/metal/glass/emit.
    roughness, emission and weight are 0..1; flux is an integer 0..4; ior is the
    offset 0..2 (actual IOR is 1+ior). Existing voxel indexes are not changed.
    """
    updated = _canvas(canvas_id).set_palette(colors)
    return {"canvas_id": canvas_id, "updated_colors": updated}


@mcp.tool()
def draw_box(x1: Coordinate, y1: Coordinate, z1: Coordinate, x2: Coordinate, y2: Coordinate, z2: Coordinate,
             color_index: ColorIndex, hollow: bool = False, wall_thickness: Dimension = 1,
             canvas_id: CanvasId = "default", overwrite: bool = True) -> dict[str, Any]:
    """Paint an inclusive Z-up box, clipping to the canvas. Hollow draws six walls.

    overwrite=false paints only air; color_index=0 always erases the brush volume.
    """
    return _changed(canvas_id, _canvas(canvas_id).draw_box(
        x1, y1, z1, x2, y2, z2, color_index, hollow, wall_thickness, overwrite))


@mcp.tool()
def draw_sphere(cx: Coordinate, cy: Coordinate, cz: Coordinate, radius: Radius, color_index: ColorIndex,
                hollow: bool = False, canvas_id: CanvasId = "default", overwrite: bool = True) -> dict[str, Any]:
    """Paint a clipped sphere in X/Y/Z around a voxel center. Hollow uses a one-voxel radial shell.

    overwrite=false paints only air; color_index=0 always erases.
    """
    return _changed(canvas_id, _canvas(canvas_id).draw_sphere(cx, cy, cz, radius, color_index, hollow, overwrite))


@mcp.tool()
def draw_cylinder(cx: Coordinate, cy: Coordinate, z1: Coordinate, z2: Coordinate, radius: Radius,
                  color_index: ColorIndex, axis: Axis = "z", hollow: bool = False,
                  canvas_id: CanvasId = "default", overwrite: bool = True) -> dict[str, Any]:
    """Paint a clipped cylinder. z1/z2 are inclusive coordinates along axis (z by default, Z is up).

    cx/cy are its perpendicular centers: (X,Y) for z, (X,Z) for y, (Y,Z) for x.
    Hollow leaves both ends open. overwrite=false paints only air; color_index=0 always erases.
    """
    return _changed(canvas_id, _canvas(canvas_id).draw_cylinder(
        cx, cy, z1, z2, radius, color_index, axis, hollow, overwrite))


@mcp.tool()
def draw_line(x1: Coordinate, y1: Coordinate, z1: Coordinate, x2: Coordinate, y2: Coordinate, z2: Coordinate,
              color_index: ColorIndex, thickness: LineThickness = 1, canvas_id: CanvasId = "default",
              overwrite: bool = True) -> dict[str, Any]:
    """Paint a clipped 3D Bresenham line including both endpoints. Thickness is brush diameter (1..64).

    Z is up. overwrite=false paints only air; color_index=0 always erases.
    """
    return _changed(canvas_id, _canvas(canvas_id).draw_line(
        x1, y1, z1, x2, y2, z2, color_index, thickness, overwrite))


@mcp.tool()
def set_voxels_batch(voxels: Voxels, canvas_id: CanvasId = "default", overwrite: bool = True) -> dict[str, Any]:
    """Write up to 250,000 [x,y,z,index] records in Z-up coordinates; reject an out-of-bounds batch.

    For repeated positions, the last record wins. Index 0 erases, even with overwrite=false.
    """
    return _changed(canvas_id, _canvas(canvas_id).set_voxels(voxels, overwrite))


@mcp.tool()
def transform_canvas(action: Transform, axis: Axis | None = None, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Transform the canvas. flip reverses an axis; mirror_copy copies its high half (including air) to its low half.

    Those actions require x/y/z. rotate_z turns +90 degrees around Z (up), mapping
    (x,y,z) to (depth-1-y,x,z) and swapping width/depth; axis may be omitted.
    """
    _canvas(canvas_id).transform(action, axis)
    return _info(canvas_id)


@mcp.tool()
def run_voxel_script(code: ScriptCode, canvas_id: CanvasId = "default") -> dict[str, Any]:
    """Run a restricted NumPy-shaped DSL transactionally on grid[sx, sy, sz] (uint8, Z-up).

    Assign to grid[mask], grid[slices] or grid[...] using X,Y,Z broadcast coordinates, grid.shape,
    arithmetic, comparisons, &, |, ~, and whitelisted functions such as np.sqrt,
    np.sin, np.floor, np.clip and np.where(mask, yes, no). E.g. grid[(Z < 4) & (X > 2)] = 9.
    Only assignments are allowed; no imports, Python execution, loops, array methods,
    IO or network access. Returns the updated statistics and number of changed voxels.
    """
    changed = _canvas(canvas_id).run_script(code)
    return {**_info(canvas_id), "changed_voxels": changed}


@mcp.tool(structured_output=False)
def render_preview(canvas_id: CanvasId = "default", size: PreviewSize = 512, views: Views = "quad",
                   save_path: FilePath | None = None) -> Image:
    """Return a square PNG image of the Z-up canvas, optionally writing the same PNG in the workspace.

    size is the full image edge (128..1536 pixels). quad shows Iso Front-Right,
    Iso Back-Left, Front and Top. Request iso_front_right, iso_back_left, front
    or top for one view. Front faces negative Y. Previews fit the occupied bounds.
    """
    canvas = _canvas(canvas_id)
    path = _path(save_path, ".png") if save_path is not None else None
    # MCP 的 Image 内容块直接携带 PNG，避免把图像编码成工具文案。
    data = render_png(canvas.grid, canvas.palette, canvas.materials, size, views)
    if path is not None:
        write_bytes(path, data)
    return Image(data=data, format="png")


def main() -> None:
    global _workspace
    parser = argparse.ArgumentParser(description="Run the MagicaVoxel MCP server over stdio.")
    parser.add_argument("--version", action="version", version=version("magicavoxel-mcp"))
    parser.add_argument("--workspace", type=Path, default=os.environ.get("MAGICAVOXEL_MCP_ROOT") or Path.cwd(),
                        help="Existing directory for .vox and preview .png files (default: current directory)")
    args = parser.parse_args()
    _workspace = args.workspace.expanduser().resolve()
    if not _workspace.is_dir():
        parser.error("workspace must be an existing directory")
    # 通过标准输入输出运行 MCP，文件访问由工作区参数约束。
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
