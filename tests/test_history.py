import zlib

import numpy as np
import pytest

from magicavoxel_mcp.scene import Canvas
from magicavoxel_mcp.voxel_script import ScriptError


def test_multistep_history_restores_script_voxels_and_rotated_dimensions():
    canvas = Canvas.empty(5, 4, 3)
    canvas.set_voxels([(4, 1, 2, 11)])
    drawn = canvas.grid.copy()
    canvas.run_script("grid[2, 0, 1] = 9")
    scripted = canvas.grid.copy()
    canvas.transform("rotate_z")
    rotated = canvas.grid.copy()
    assert rotated.shape == (4, 5, 3)

    assert canvas.undo(2) == 2
    np.testing.assert_array_equal(canvas.grid, drawn)
    assert (len(canvas.undo_stack), len(canvas.redo_stack)) == (1, 2)
    assert canvas.redo() == 1
    np.testing.assert_array_equal(canvas.grid, scripted)
    assert canvas.redo(9) == 1
    np.testing.assert_array_equal(canvas.grid, rotated)
    assert canvas.redo() == 0
    assert canvas.undo(9) == 3
    assert canvas.grid.shape == (5, 4, 3) and not canvas.grid.any()
    assert canvas.undo() == 0
    assert canvas.redo(3) == 3
    np.testing.assert_array_equal(canvas.grid, rotated)


@pytest.mark.parametrize(("method", "args", "kwargs"), [
    ("draw_box", (1, 1, 1, 4, 4, 4, 8), {"hollow": True}),
    ("draw_sphere", (3, 2, 3, 2, 8), {}),
    ("draw_cylinder", (3, 2, 1, 4, 2, 8), {"axis": "y"}),
    ("draw_line", (1, 1, 1, 4, 4, 4, 8), {}),
    ("draw_line", (1, 1, 1, 4, 4, 4, 8), {"thickness": 3}),
    ("set_voxels", ([(1, 2, 3, 8), (4, 4, 4, 8)],), {}),
])
def test_each_brush_records_one_step(method, args, kwargs):
    canvas = Canvas.empty(8, 8, 8)
    brush = getattr(canvas, method)
    assert brush(*args, **kwargs) > 0
    painted = canvas.grid.copy()
    assert brush(*args, **kwargs) == 0
    assert len(canvas.undo_stack) == 1
    assert canvas.undo() == 1 and not canvas.grid.any()
    assert canvas.redo() == 1
    np.testing.assert_array_equal(canvas.grid, painted)


def test_only_a_new_change_discards_redo_branch():
    canvas = Canvas.empty(5, 5, 5)
    canvas.set_voxels([(2, 2, 2, 9)])
    canvas.set_voxels([(4, 4, 4, 13)])
    assert canvas.undo() == 1
    undo_before, redo_before = tuple(canvas.undo_stack), tuple(canvas.redo_stack)
    color = canvas.palette[9][:3]
    assert canvas.set_palette([{"index": 9, "hex": "#abc123"}, {"index": 9, "rgb": color}]) == 1
    assert canvas.set_voxels([(2, 2, 2, 7), (2, 2, 2, 9)]) == 0
    assert canvas.draw_box(-4, -4, -4, -1, -1, -1, 7) == 0
    assert canvas.draw_box(2, 2, 2, 2, 2, 2, 7, overwrite=False) == 0
    assert canvas.draw_line(0, 0, 0, 4, 0, 0, 0, thickness=2) == 0
    assert canvas.run_script("grid[:] = grid") == 0
    canvas.transform("flip", "x")
    canvas.transform("rotate_z")
    canvas.transform("mirror_copy", "z")
    assert (tuple(canvas.undo_stack), tuple(canvas.redo_stack)) == (undo_before, redo_before)

    assert canvas.draw_sphere(1, 1, 1, 0, 19) == 1
    assert len(canvas.undo_stack) == 2 and canvas.redo() == 0
    assert canvas.grid[1, 1, 1] == 19 and canvas.grid[4, 4, 4] == 0


def test_palette_and_material_history_restores_unused_slots_and_properties():
    canvas = Canvas.empty(3, 3, 3)
    initial = canvas.palette[255]
    canvas.set_palette([{"index": 255, "hex": "#11223344", "material_type": "glass", "ior": 0.6}])
    glass = canvas.materials[255].copy()
    canvas.set_palette([{"index": 255, "hex": "#cc9440"}])
    canvas.set_palette([{"index": 255, "material_type": "emit", "flux": 3}])
    emit = canvas.materials[255].copy()

    assert canvas.undo(2) == 2
    assert canvas.palette[255] == (17, 34, 51, 68) and canvas.materials[255] == glass
    assert canvas.undo() == 1 and canvas.palette[255] == initial and 255 not in canvas.materials
    assert canvas.redo(2) == 2
    assert canvas.palette[255] == (204, 148, 64, 255) and canvas.materials[255] == glass
    assert canvas.redo() == 1 and canvas.materials[255] == emit


def test_errors_leave_grid_palette_and_both_stacks_untouched():
    canvas = Canvas.empty(5, 5, 5)
    canvas.set_palette([{"index": 7, "hex": "#ee9922", "material_type": "metal"}])
    canvas.set_voxels([(2, 2, 2, 7)])
    assert canvas.undo() == 1
    before, _ = canvas.to_vox()
    depth = (tuple(canvas.undo_stack), tuple(canvas.redo_stack))

    # 脚本第一行写入暂存网格，第二行失败时整次操作应回滚。
    with pytest.raises(ScriptError):
        canvas.run_script("grid[:] = 7\ngrid[0, 0, 0] = 256")
    with pytest.raises(ValueError):
        canvas.set_voxels([(2, 2, 2, 5), (5, 2, 2, 3)])
    with pytest.raises(ValueError):
        canvas.set_palette([{"index": 7, "material_type": "glass"}, {"index": 0, "hex": "#111111"}])
    with pytest.raises(ValueError):
        canvas.transform("rotate_z", "x")
    with pytest.raises(ValueError):
        canvas.undo(0)

    assert canvas.to_vox()[0] == before
    assert (tuple(canvas.undo_stack), tuple(canvas.redo_stack)) == depth
    assert canvas.redo() == 1 and canvas.grid[2, 2, 2] == 7


def test_snapshot_failure_does_not_commit_an_edit(monkeypatch):
    canvas = Canvas.empty(5, 5, 5)
    canvas.set_voxels([(4, 4, 4, 3)])
    assert canvas.undo() == 1
    depth = (tuple(canvas.undo_stack), tuple(canvas.redo_stack))

    def fail(*args, **kwargs):
        raise zlib.error("snapshot failed")

    with monkeypatch.context() as patch:
        patch.setattr(zlib, "compress", fail)
        with pytest.raises(zlib.error):
            canvas.draw_line(1, 1, 1, 3, 3, 3, 9, thickness=2)
        with pytest.raises(zlib.error):
            canvas.redo()
    assert not canvas.grid.any()
    assert (tuple(canvas.undo_stack), tuple(canvas.redo_stack)) == depth
    assert canvas.redo() == 1 and canvas.grid[4, 4, 4] == 3


@pytest.mark.parametrize("configured_limit", [None, 3])
def test_history_evicts_oldest_state_at_capacity(configured_limit):
    options = {"max_history": configured_limit} if configured_limit else {}
    canvas = Canvas.empty(1, 1, 1, **options)
    limit = configured_limit or 20
    assert canvas.max_history == limit
    for color in range(1, limit + 5):
        canvas.set_voxels([(0, 0, 0, color)])
    assert len(canvas.undo_stack) == limit
    assert canvas.undo(100) == limit and canvas.grid.item() == 4
    assert len(canvas.redo_stack) == limit and not canvas.undo_stack
    assert canvas.redo(100) == limit and canvas.grid.item() == limit + 4
    assert len(canvas.undo_stack) == limit and not canvas.redo_stack


def test_large_voxel_snapshots_store_zlib_bytes():
    canvas = Canvas.empty(256, 256, 256)
    canvas.set_voxels([(255, 255, 255, 31)])
    compressed = canvas.undo_stack[-1].compressed_grid
    assert isinstance(compressed, bytes) and len(compressed) < canvas.grid.nbytes // 10
    assert zlib.decompress(compressed) == bytes(canvas.grid.nbytes)
    assert canvas.undo() == 1 and not canvas.grid.any() and canvas.grid.flags.writeable
    assert canvas.redo() == 1 and canvas.grid[255, 255, 255] == 31
