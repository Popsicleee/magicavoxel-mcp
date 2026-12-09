from io import BytesIO
from itertools import product

import numpy as np
import pytest
from PIL import Image

from magicavoxel_mcp.renderer import _iso_buffer, _lookup, _orthographic_pixels, render_png
from magicavoxel_mcp.scene import Canvas


def test_isometric_depth_and_face_match_ray_box_intersections():
    grid = np.random.default_rng(832).integers(0, 4, (5, 4, 6), dtype=np.uint8)
    grid[grid == 1] = 0
    sx, sy, sz = grid.shape
    occupied = [tuple(p) for p in np.argwhere(grid != 0)]
    depth = _iso_buffer(grid)
    for i, j, side in product(range(-sz, sx), range(-sz, sy), range(2)):
        # 独立用射线与单位立方体的交点验证每个三角形的遮挡和可见法线。
        p, q = i + (1 + side) / 3, j + (2 - side) / 3
        max_t, expected, normal = -float("inf"), 0, None
        for x, y, z in occupied:
            entry = max(x - p, y - q, z)
            times = (x + 1 - p, y + 1 - q, z + 1)
            leave = min(times)
            if entry < leave and leave > max_t:
                max_t, expected = leave, grid[x, y, z]
                normal = (1, 2, 0)[times.index(leave)]
        key = int(depth[i + sz, j + sz, side])
        assert key & 255 == expected, (i, j, side)
        if expected:
            assert (key >> 12) & 3 == normal, (i, j, side)


def test_orthographic_front_looks_from_negative_y_and_top_from_positive_z():
    grid = np.zeros((3, 4, 5), dtype=np.uint8)
    grid[1, 0, 1], grid[1, 3, 1], grid[1, 0, 4] = 11, 22, 33
    front = _orthographic_pixels(grid, np.array([1.5]), np.array([-1.5]), "front")
    top = _orthographic_pixels(grid, np.array([1.5]), np.array([-0.5]), "top")
    assert int(front[0, 0]) & 255 == 11
    assert int(top[0, 0]) & 255 == 33


def test_material_lookup_emission_and_lighting():
    scene = Canvas.empty(1, 1, 1)
    scene.set_palette([{"index": 1, "hex": "#674339"},
                       {"index": 2, "hex": "#674339", "material_type": "emit", "flux": 3}])
    lighting = _lookup(scene.palette, scene.materials)
    side_index = 1 << 12
    assert (lighting[side_index | 2] > lighting[side_index | 1]).all()
    assert (lighting[1] > lighting[side_index | 1]).all()
    assert (lighting[15 << 8 | 1] > lighting[1]).all()


@pytest.mark.parametrize("view", ["quad", "iso_front_right", "iso_back_left", "front", "top"])
def test_preview_is_a_valid_nonempty_png(view):
    scene = Canvas.empty(17, 32, 18)
    scene.set_palette([{"index": 255, "hex": "#ff6622", "material_type": "emit"}])
    scene.draw_box(7, 15, 0, 12, 19, 3, 16)
    scene.draw_sphere(10, 16, 7, 3, 255)
    data = render_png(scene.grid, scene.palette, scene.materials, size=193, views=view)
    with Image.open(BytesIO(data)) as image:
        assert image.format == "PNG" and image.size == (193, 193)
        image.verify()
    with Image.open(BytesIO(data)) as image:
        colors = np.array(image, dtype=np.int16)
    assert ((colors[:, :, 0] - colors[:, :, 2]) > 80).sum() >= 5


def test_empty_preview_keeps_reference_and_labels():
    scene = Canvas.empty(1, 1, 1)
    data = render_png(scene.grid, scene.palette, scene.materials, size=128)
    with Image.open(BytesIO(data)) as image:
        assert len(image.getcolors(128 * 128)) > 10
