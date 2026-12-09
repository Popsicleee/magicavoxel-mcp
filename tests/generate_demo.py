"""Build a 48³ lantern pavilion and render the four views used in the README."""

from enum import IntEnum
from pathlib import Path

from magicavoxel_mcp.renderer import render_png
from magicavoxel_mcp.scene import Canvas
from magicavoxel_mcp.vox_io import write_bytes, write_vox


class C(IntEnum):
    INK = 1
    BASALT = 2
    EDGE = 3
    TILE_SHADOW = 4
    TILE = 5
    TILE_LIGHT = 6
    WALNUT = 7
    COPPER = 8
    BRASS = 9
    GOLD = 10
    ROOF_DARK = 11
    ROOF_MID = 12
    ROOF = 13
    ROOF_LIGHT = 14
    ROOF_EDGE = 15
    AMBER_GLASS = 16
    JADE_GLASS = 17
    LANTERN = 18
    EMBER = 19
    CIRCUIT = 20
    LEAF_DARK = 21
    LEAF = 22
    LEAF_LIGHT = 23
    BARK = 24
    MOSS = 25
    WARM_TILE = 26


PALETTE = {
    C.INK: ("#1e293a", "diffuse"), C.BASALT: ("#2c4156", "diffuse"), C.EDGE: ("#546879", "metal"),
    C.TILE_SHADOW: ("#496477", "diffuse"), C.TILE: ("#668493", "diffuse"),
    C.TILE_LIGHT: ("#7b9ba8", "diffuse"), C.WALNUT: ("#754436", "diffuse"),
    C.COPPER: ("#b46d49", "metal"), C.BRASS: ("#db9d61", "metal"), C.GOLD: ("#ffd082", "metal"),
    C.ROOF_DARK: ("#183c48", "diffuse"), C.ROOF_MID: ("#27616a", "diffuse"),
    C.ROOF: ("#327b7c", "diffuse"), C.ROOF_LIGHT: ("#4b9d91", "diffuse"), C.ROOF_EDGE: ("#62afa4", "metal"),
    C.AMBER_GLASS: ("#f4a955", "glass"), C.JADE_GLASS: ("#5cbbc0", "glass"),
    C.LANTERN: ("#ffc965", "emit"), C.EMBER: ("#f7844c", "emit"), C.CIRCUIT: ("#4ce3d5", "emit"),
    C.LEAF_DARK: ("#335e4d", "diffuse"), C.LEAF: ("#5e8964", "diffuse"),
    C.LEAF_LIGHT: ("#8db177", "diffuse"), C.BARK: ("#654436", "diffuse"),
    C.MOSS: ("#3c6257", "diffuse"), C.WARM_TILE: ("#ab7759", "diffuse"),
}


def set_palette(scene: Canvas) -> None:
    edits = []
    for index, (color, kind) in PALETTE.items():
        edit = {"index": int(index), "hex": color, "material_type": kind}
        if kind == "emit":
            edit.update(emission=0.95, flux=3)
        elif kind == "glass":
            edit.update(roughness=0.12, ior=0.5)
        edits.append(edit)
    scene.set_palette(edits)


def platform(scene: Canvas) -> None:
    # 用对称掩码切出斜角基座，再叠铺面、勾缝和灯带。
    scene.run_script(f"""
        a = abs(2*X - 47)
        b = abs(2*Y - 49)
        inner = (a <= 35) & (b <= 33) & (a+b <= 58)
        outer = (a <= 37) & (b <= 35) & (a+b <= 62)
        grid[inner & (Z <= 2)] = {C.INK}
        grid[outer & (Z == 2)] = {C.BASALT}
        grid[outer & (Z == 3)] = {C.EDGE}
        grid[outer & (Z == 4)] = {C.INK}
        grid[outer & (Z == 5)] = {C.BASALT}
        grid[inner & (Z == 5)] = {C.TILE_SHADOW}
        pavers = inner & (Z == 5) & (X % 4 != 0) & (Y % 4 != 0)
        grid[pavers] = {C.TILE}
        grid[pavers & ((X//4 + 3*(Y//4)) % 4 == 0)] = {C.TILE_LIGHT}
        rim = outer & ~inner & (Z == 5)
        grid[rim] = {C.EDGE}
        grid[rim & ((X+Y) % 11 < 2)] = {C.CIRCUIT}
    """)
    box = scene.draw_box
    for tier in range(5):
        y = 2 + tier * 2
        box(16, y, 0, 31, y + 1, tier + 1, C.BASALT)
        box(17, y, tier + 1, 30, y + 1, tier + 1, C.TILE_LIGHT)
        box(18, y, tier + 1, 29, y, tier + 1, C.EDGE)
        for x in (16, 31):
            box(x, y, tier + 1, x, y, tier + 1, C.COPPER)
    box(17, 11, 5, 30, 14, 5, C.TILE_LIGHT)
    box(11, 13, 6, 36, 36, 6, C.INK)
    box(12, 14, 7, 35, 35, 7, C.WARM_TILE)
    box(18, 12, 6, 29, 13, 6, C.WALNUT)
    box(19, 13, 7, 28, 14, 7, C.BRASS)
    for x in (13, 34):
        box(x, 15, 7, x, 34, 7, C.WALNUT)
    for y in (15, 34):
        box(13, y, 7, 34, y, 7, C.WALNUT)


def pavilion(scene: Canvas) -> None:
    box = scene.draw_box
    for x in (12, 34):
        for y in (14, 34):
            box(x - 1, y - 1, 7, x + 2, y + 2, 9, C.INK)
            box(x, y, 8, x + 1, y + 1, 24, C.WALNUT)
            for z in (9, 11, 21, 23):
                box(x - 1, y - 1, z, x + 2, y + 2, z, C.COPPER if z == 11 else C.BRASS)
            outward = y - 1 if y == 14 else y + 2
            box(x, outward, 13, x, outward, 18, C.COPPER)
            box(x + 1, outward, 14, x + 1, outward, 17, C.EMBER)
    # 连续檐梁包住四面，正面中央保留有层次的入口。
    for z, color in ((21, C.INK), (22, C.COPPER), (24, C.WALNUT), (25, C.ROOF_DARK)):
        box(11, 13, z, 36, 15, z, color)
        box(11, 34, z, 36, 36, z, color)
        box(11, 16, z, 13, 33, z, color)
        box(34, 16, z, 36, 33, z, color)
    for x in (19, 28):
        box(x, 13, 8, x, 15, 20, C.COPPER)
        box(x, 13, 10, x, 13, 17, C.BRASS)
    box(20, 14, 20, 27, 15, 20, C.WALNUT)
    box(20, 13, 20, 21, 13, 20, C.COPPER)
    box(26, 13, 20, 27, 13, 20, C.COPPER)
    box(21, 12, 21, 26, 13, 23, C.INK)
    box(22, 12, 22, 25, 12, 22, C.CIRCUIT)
    box(23, 12, 23, 24, 12, 23, C.GOLD)

    # 同一扇格窗按各自所在墙面投影，保留木格与玻璃的层次。
    def screen(lo: int, hi: int, fixed: int, along_x: bool, glass: C) -> None:
        def band(a: int, b: int, z1: int, z2: int, color: C) -> None:
            if along_x:
                box(a, fixed, z1, b, fixed, z2, color)
            else:
                box(fixed, a, z1, fixed, b, z2, color)

        band(lo, hi, 8, 20, C.WALNUT)
        band(lo + 1, hi - 1, 12, 19, glass)
        band(lo + 1, hi - 1, 13, 13, C.BRASS)
        band(lo + 1, hi - 1, 15, 15, C.COPPER)
        mid = (lo + hi) // 2
        band(mid, mid, 11, 19, C.ROOF_DARK)
        band(lo + 1, hi - 1, 10, 10, C.COPPER)
        band(lo, hi, 20, 20, C.INK)

    for lo, hi in ((14, 18), (29, 33)):
        screen(lo, hi, 14, True, C.AMBER_GLASS)
    for lo, hi in ((14, 19), (20, 27), (28, 33)):
        screen(lo, hi, 35, True, C.AMBER_GLASS if lo == 20 else C.JADE_GLASS)
    for x in (12, 35):
        for lo, hi in ((16, 21), (22, 27), (28, 33)):
            screen(lo, hi, x, False, C.JADE_GLASS if lo == 22 else C.AMBER_GLASS)
    for x in (16, 19, 28, 31):
        box(x, 14, 24, x, 14, 25, C.GOLD)
        box(x, 35, 24, x, 35, 25, C.GOLD)
    scene.draw_cylinder(23, 25, 8, 9, 4, C.INK)
    scene.draw_cylinder(23, 25, 9, 10, 3, C.BRASS)
    scene.draw_cylinder(23, 25, 11, 16, 2, C.LANTERN)
    scene.draw_cylinder(23, 25, 17, 17, 3, C.COPPER)
    box(23, 25, 18, 23, 25, 25, C.INK)


def roof(scene: Canvas) -> None:
    # 两层屋面用高度场构造；角部抬高，接缝颜色沿屋脊走向排布。
    scene.run_script(f"""
        a = abs(2*X - 47)
        b = abs(2*Y - 49)
        domain = (a <= 33) & (b <= 31) & (a+b <= 61)
        pitch = np.maximum(a-5, b)
        lift = floor(np.clip((a+b-48)/5, 0, 3))
        elevation = 26 + floor(9 * np.clip((31-pitch)/31, 0, 1)**1.55) + lift
        grid[domain & (Z == elevation-1)] = {C.ROOF_DARK}
        top = domain & (Z == elevation)
        grid[top] = {C.ROOF}
        rib = np.where(a-5 >= b, Y % 4 == 2, X % 4 == 3)
        grid[top & rib] = {C.ROOF_MID}
        grid[top & (a+b >= 55)] = {C.ROOF_LIGHT}
        edge = (a >= 32) | (b >= 30) | (a+b >= 60)
        grid[top & edge] = {C.ROOF_EDGE}
        grid[domain & edge & (Z == elevation-1)] = {C.COPPER}
    """)
    box = scene.draw_box
    for x, y, dx, dy in ((8, 10, 1, 1), (39, 10, -1, 1), (8, 39, 1, -1), (39, 39, -1, -1)):
        scene.draw_line(x, y, 31, x + dx * 4, y + dy * 4, 27, C.BRASS)
        box(x, y, 30, x, y, 32, C.COPPER)
        box(x, y, 33, x, y, 33, C.GOLD)
    box(16, 24, 33, 31, 25, 34, C.ROOF_DARK)
    box(18, 24, 35, 29, 25, 35, C.COPPER)
    box(19, 20, 34, 28, 29, 35, C.INK)
    box(20, 21, 35, 27, 28, 39, C.WALNUT)
    box(21, 21, 36, 26, 28, 38, C.LANTERN)
    box(20, 22, 36, 27, 27, 38, C.JADE_GLASS)
    for x in (22, 25):
        box(x, 21, 36, x, 21, 38, C.COPPER)
        box(x, 28, 36, x, 28, 38, C.COPPER)
    for y in (23, 26):
        box(20, y, 36, 20, y, 38, C.COPPER)
        box(27, y, 36, 27, y, 38, C.COPPER)
    scene.run_script(f"""
        a = abs(2*X-47)
        b = abs(2*Y-49)
        cap = (a <= 13) & (b <= 13) & (a+b <= 22)
        zcap = 39 + floor((13-np.maximum(a,b))/4)
        grid[cap & (Z == zcap)] = {C.ROOF_LIGHT}
        grid[cap & (Z == zcap-1)] = {C.ROOF_DARK}
        grid[cap & ((a >= 12) | (b >= 12)) & (Z == zcap)] = {C.BRASS}
    """)
    box(21, 24, 42, 26, 25, 42, C.COPPER)
    box(23, 24, 43, 24, 25, 44, C.GOLD)
    scene.set_voxels([(23, 24, 45, C.CIRCUIT), (24, 25, 45, C.CIRCUIT)])


def fixtures_and_planters(scene: Canvas) -> None:
    box = scene.draw_box
    for x in (9, 38):
        y = 12
        box(x - 2, y - 2, 6, x + 2, y + 2, 6, C.EDGE)
        box(x - 1, y - 1, 7, x + 1, y + 1, 7, C.INK)
        box(x, y, 8, x, y, 11, C.COPPER)
        box(x - 2, y - 2, 12, x + 2, y + 2, 12, C.INK)
        box(x - 1, y - 1, 13, x + 1, y + 1, 16, C.AMBER_GLASS)
        for i, j in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            box(x + i, y + j, 13, x + i, y + j, 16, C.COPPER)
        for i, j in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            box(x + i, y + j, 14, x + i, y + j, 15, C.LANTERN)
        box(x - 2, y - 2, 17, x + 2, y + 2, 17, C.ROOF_MID)
        box(x - 1, y - 1, 18, x + 1, y + 1, 18, C.ROOF_LIGHT)
        box(x, y, 19, x, y, 19, C.GOLD)
    for x, y in ((9, 37), (38, 37)):
        box(x - 2, y - 2, 6, x + 2, y + 2, 6, C.INK)
        box(x - 2, y - 2, 7, x + 2, y + 2, 7, C.EDGE)
        box(x - 1, y - 1, 7, x + 1, y + 1, 7, C.MOSS)
        box(x, y, 8, x, y, 11, C.BARK)
        for dx, dy, z in ((-2, 0, 13), (0, 1, 15), (2, -1, 12)):
            scene.draw_line(x, y, 10, x + dx, y + dy, z, C.BARK)
            scene.draw_sphere(x + dx, y + dy, z, 2, C.LEAF_DARK)
            scene.draw_sphere(x + dx, y + dy, z + 1, 2, C.LEAF)
            scene.set_voxels([(x + dx, y + dy, z + 3, C.LEAF_LIGHT),
                              (x + dx + 1, y + dy, z + 2, C.LEAF_LIGHT)])
    for x in (7, 40):
        for y in (22, 29):
            box(x - 1, y - 1, 6, x + 1, y + 1, 6, C.BASALT)
            box(x, y, 6, x, y, 6, C.CIRCUIT)


def main() -> None:
    scene = Canvas.empty(48, 48, 48)
    set_palette(scene)
    platform(scene)
    pavilion(scene)
    roof(scene)
    fixtures_and_planters(scene)
    destination = Path(__file__).resolve().parents[1] / "examples"
    destination.mkdir(exist_ok=True)
    model, _ = scene.to_vox()
    write_vox(destination / "demo_scene.vox", model)
    write_bytes(destination / "demo_preview.png", render_png(scene.grid, scene.palette, scene.materials, size=1024))
    print(f"{model.voxel_count:,} voxels -> {destination}")


if __name__ == "__main__":
    main()
