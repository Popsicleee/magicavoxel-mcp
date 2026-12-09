import numpy as np
import pytest
from pydantic import ValidationError

from magicavoxel_mcp.scene import Canvas
from magicavoxel_mcp.voxel_script import ScriptError


def test_boxes_clip_and_erase_without_overwrite():
    scene = Canvas.empty(7, 8, 9)
    assert scene.draw_box(4, 5, 6, 0, 1, 2, 9, hollow=True) == 98
    assert scene.grid[1, 2, 3] == 0
    assert scene.draw_box(0, 1, 2, 4, 5, 6, 12, overwrite=False) == 27
    assert scene.draw_box(-9, 2, 3, 1, 3, 4, 0, overwrite=False) == 8
    assert scene.grid[1, 2, 3] == 0
    assert scene.grid[5, 5, 6] == 0
    assert scene.info()["bounding_box"] == {"min": [0, 1, 2], "max": [4, 5, 6]}


def test_hollow_box_uses_unclipped_wall():
    scene = Canvas.empty(6, 6, 6)
    scene.draw_box(-3, 0, 0, 5, 5, 5, 17, hollow=True, wall_thickness=2)
    assert scene.grid[0, 2, 2] == 0
    assert scene.grid[4, 2, 2] == 17
    assert scene.grid[0, 1, 2] == 17


def test_sphere_matches_integer_distance_and_carves_out_center():
    scene = Canvas.empty(9, 10, 11)
    assert scene.draw_sphere(3, 5, 6, 2, 6) == 33
    assert scene.draw_sphere(3, 5, 6, 1, 0) == 7
    assert scene.grid[3, 5, 6] == 0 and scene.grid[3, 5, 8] == 6
    copy = Canvas.empty(*scene.grid.shape)
    assert copy.draw_sphere(3, 5, 6, 2, 6, hollow=True) == 26
    np.testing.assert_array_equal(copy.grid, scene.grid)
    assert scene.draw_sphere(0, 0, 0, 0, 1, hollow=True) == 1


@pytest.mark.parametrize(("axis", "endpoint", "ring"), [
    ("x", (6, 4, 8), (6, 4, 10)),
    ("y", (4, 6, 8), (4, 6, 10)),
    ("z", (4, 8, 6), (4, 10, 6)),
])
def test_cylinders_support_perpendicular_center_and_hollow_ends(axis, endpoint, ring):
    scene = Canvas.empty(9, 11, 13)
    assert scene.draw_cylinder(4, 8, 6, 3, 2, 4, axis) == 52
    assert scene.grid[endpoint] == 4 and scene.grid[ring] == 4
    scene = Canvas.empty(9, 11, 13)
    assert scene.draw_cylinder(4, 8, 6, 3, 2, 4, axis, hollow=True) == 32
    assert scene.grid[endpoint] == 0 and scene.grid[ring] == 4


def test_bresenham_is_connected_and_direction_independent():
    scene = Canvas.empty(10, 8, 9)
    assert scene.draw_line(8, 2, 2, 1, 6, 7, 2) == 8
    points = np.argwhere(scene.grid)
    np.testing.assert_array_equal(points[[0, -1]], [(1, 6, 7), (8, 2, 2)])
    assert (np.abs(np.diff(points, axis=0)) <= 1).all()
    assert scene.draw_line(1, 6, 7, 8, 2, 2, 2) == 0
    other = Canvas.empty(10, 8, 9)
    assert other.draw_line(-5, 3, 4, 14, 3, 4, 5, thickness=2) == 40
    assert np.all(other.grid[:, 3:5, 4:6] == 5)
    assert other.draw_line(0, 3, 4, 9, 3, 4, 0, thickness=2) == 40


def test_batch_validates_all_points_and_uses_last_value():
    scene = Canvas.empty(4, 3, 2)
    with pytest.raises(ValueError):
        scene.set_voxels([(0, 0, 1, 4), (4, 0, 1, 2)])
    assert scene.info()["voxel_count"] == 0
    assert scene.set_voxels([(0, 0, 1, 4), (0, 0, 1, 2), (3, 2, 0, 5)]) == 2
    assert scene.grid[0, 0, 1] == 2
    assert scene.set_voxels([(0, 0, 1, 7), (3, 2, 0, 0)], overwrite=False) == 1
    assert scene.grid[0, 0, 1] == 2


def test_mirror_copies_air_and_preserves_center_then_flip_and_rotate():
    scene = Canvas.empty(5, 4, 3)
    scene.set_voxels([(4, 1, 2, 11), (2, 2, 1, 20), (0, 2, 0, 3)])
    scene.transform("mirror_copy", "x")
    assert scene.grid[0, 1, 2] == 11 and scene.grid[0, 2, 0] == 0 and scene.grid[2, 2, 1] == 20
    scene.transform("flip", "z")
    assert scene.grid[0, 1, 0] == 11
    scene.transform("rotate_z")
    assert scene.grid.shape == (4, 5, 3)
    assert scene.grid[2, 0, 0] == 11 and scene.grid[2, 4, 0] == 11
    with pytest.raises(ValueError):
        scene.transform("flip")


def test_crop_is_non_mutating_and_rebases_coordinates():
    scene = Canvas.empty(10, 8, 6)
    empty, origin = scene.to_vox(auto_crop=True)
    assert (empty.size, origin) == ((1, 1, 1), (0, 0, 0))
    scene.set_voxels([(4, 2, 4, 1), (6, 3, 5, 255)])
    tight, origin = scene.to_vox(auto_crop=True)
    assert (tight.size, origin) == ((3, 2, 2), (4, 2, 4))
    assert list(tight.iter_voxels()) == [(0, 0, 0, 1), (2, 1, 1, 255)]
    assert scene.grid.shape == (10, 8, 6) and scene.grid[4, 2, 4] == 1


def test_palette_editing_is_validated_and_keeps_other_fields():
    scene = Canvas.empty(2, 2, 2)
    scene.set_palette([{"index": 255, "hex": "#11223344", "material_type": "glass"}])
    scene.set_palette([{"index": 255, "rgb": [255, 0, 128], "roughness": 0.35}])
    assert scene.palette[255] == (255, 0, 128, 255)
    assert scene.materials[255] == {"_type": "_glass", "_weight": "1.0", "_rough": "0.35", "_ior": "0.5"}
    with pytest.raises(ValidationError):
        scene.set_palette([{"index": 255, "material_type": "emit"}, {"index": 0, "rgb": [1, 2, 3]}])
    assert scene.materials[255]["_type"] == "_glass"
    scene.set_palette([{"index": 255, "material_type": "emit", "flux": 3}])
    assert scene.materials[255]["_flux"] == "3" and "_ior" not in scene.materials[255]


def test_script_can_build_sdf_and_change_masked_grid():
    scene = Canvas.empty(12, 11, 10)
    changed = scene.run_script("""
        r2 = (X - 5)**2 + (Y - 6)**2 + (Z - 3)**2
        body = r2 <= 4
        grid[...] = np.where(body, 17, grid)
        grid[(X == 5) & (Y == 6)] = 0
        grid[0, 0, -1] = 200
        grid[1:3, 1, 1] = 12
    """)
    assert changed == 31
    assert scene.grid[5, 6, 3] == 0 and scene.grid[3, 6, 3] == 17
    assert scene.grid[0, 0, 9] == 200 and (scene.grid[1:3, 1, 1] == 12).all()
    assert scene.grid.dtype == np.uint8
    assert scene.run_script("grid = np.clip(grid + 1, 0, 255)") == scene.grid.size


@pytest.mark.parametrize("code", [
    "import math", "from pathlib import Path", "grid[:] = open('file')", "grid[:] = eval('1')",
    "grid[:] = np.load('file')", "f = np.__dict__", "x = grid.__class__", "grid[:] = np.zeros((99999999,))",
    "grid.fill(2)", "np.maximum(grid, 3, out=grid)", "X[:] = 2", "_x = 1",
    "for x in range(2):\n    grid[:] = x", "grid[:] = 256", "grid[:] = 0.5", "grid[:] = -1",
    "grid[100, 0, 0] = 1", "grid[:] = np.sqrt(-1)", "grid[:] = grid + 256",
    "a = " + "1+" * 300 + "2", "a = 1" + " " * 8192,
])
def test_bad_scripts_roll_back_all_changes(code):
    scene = Canvas.empty(4, 5, 6)
    scene.grid[2, 3, 4] = 7
    before = scene.grid.copy()
    with pytest.raises(ScriptError):
        scene.run_script(f"grid[:] = 5\n{code}")
    np.testing.assert_array_equal(scene.grid, before)


def test_script_prevents_expanding_past_canvas_elements():
    scene = Canvas.empty(2, 2, 2)
    with pytest.raises(ScriptError, match="more elements"):
        scene.run_script("a = grid[grid == 0]\nb = X + a")


def test_script_uses_canvas_dimensions_and_numpy_pi():
    scene = Canvas.empty(5, 2, 7)
    scene.run_script("limit = grid.shape[0] - 1\ngrid[(X == limit) & (Z <= floor(np.pi))] = 9")
    assert scene.info()["bounding_box"] == {"min": [4, 0, 0], "max": [4, 1, 3]}
