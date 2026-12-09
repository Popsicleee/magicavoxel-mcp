"""Time 512-pixel quad previews without a hardware-dependent pytest assertion."""

from statistics import median
from time import perf_counter

import numpy as np

from magicavoxel_mcp.renderer import render_png
from magicavoxel_mcp.vox_io import DEFAULT_PALETTE


def main() -> None:
    for edge in (64, 128):
        x, y, z = np.ogrid[:edge, :edge, :edge]
        # 地形测试常规表面，棋盘格测试内部大量可见面时的开销。
        volumes = {
            "solid": np.full((edge, edge, edge), 42, dtype=np.uint8),
            "terrain": np.where(z < edge * (0.6 + 0.1 * np.cos(x / 8) * np.sin(y / 5)), 40 + z // 4, 0),
            "checkerboard": np.where((x + y + z) % 2, (x * 5 + y * 11 + z * 17) % 255 + 1, 0),
        }
        for name, volume in volumes.items():
            grid = volume.astype(np.uint8, copy=False)
            render_png(grid, DEFAULT_PALETTE, {})
            samples = []
            for _ in range(3):
                start = perf_counter()
                render_png(grid, DEFAULT_PALETTE, {})
                samples.append(perf_counter() - start)
            print(f"{edge}x{edge}x{edge} {name:12s} median {median(samples):.3f}s  max {max(samples):.3f}s")


if __name__ == "__main__":
    main()
