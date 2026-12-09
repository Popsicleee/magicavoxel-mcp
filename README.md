# magicavoxel-mcp

English | [简体中文](README_zh.md)

A local MCP server for building and editing MagicaVoxel models, checking them from four angles, and exporting `.vox` files. **X** is left/right, **Y** is front/back (front is negative Y), and **Z** is up.

| MCP preview | MagicaVoxel render |
| --- | --- |
| ![Lantern pavilion in two isometric views, front, and top](examples/demo_preview.png) | ![Lantern pavilion path-traced in MagicaVoxel](examples/demo_render.png) |

[GitHub repository](https://github.com/Popsicleee/magicavoxel-mcp) · [Download the example model (48 × 48 × 48)](examples/demo_scene.vox)

## Features

- 15 tools for independent in-memory canvases, shapes, cutouts, palette edits, symmetry, and batch voxel placement.
- Undo and redo with up to 20 compressed snapshots per canvas, including voxels, dimensions, palette, and materials.
- A bounded NumPy-style DSL for masks and signed-distance modeling. It does not run Python bytecode or expose the full NumPy API.
- Single-model `.vox` v150 exports with a one-based palette and diffuse, metal, glass, and emissive `MATL` properties. Imports support v150 and v200.
- In-chat PNG previews with depth occlusion, directional shading, emission highlights, and a reference grid. No external renderer is required.

## Installation & Configuration

Install [uv](https://docs.astral.sh/uv/) and [Git](https://git-scm.com/), and make sure they are on your client's `PATH`. The server requires Python 3.10 or newer, which uv can manage. Use a client with local MCP support over stdio; to see previews in chat, it must also display image tool results. The project is not published on PyPI.

### Option 1: Let Your AI Agent Install It

Copy this prompt into Cursor, Claude Code, Codex, or another agent that can configure your MCP client:

```text
Set up https://github.com/Popsicleee/magicavoxel-mcp in my current MCP client without replacing existing entries.
Check that uv is installed, then use this launch command:
uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
Set --workspace to my project folder. Verify that the server lists 15 tools.
```

### Option 2: Zero-Clone via `uvx` (Recommended)

With uv installed, add this entry to a client that uses `mcpServers` JSON, such as Cursor:

```json
{
  "mcpServers": {
    "magicavoxel": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Popsicleee/magicavoxel-mcp", "magicavoxel-mcp"]
    }
  }
}
```

For CLI clients, run the command for your client:

**[Claude Code](https://code.claude.com/docs/en/mcp)**

```sh
claude mcp add --transport stdio magicavoxel -- uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
```

**[Codex CLI](https://developers.openai.com/codex/mcp)**

```sh
codex mcp add magicavoxel -- uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
```

### Option 3: Manual Local Clone

```sh
git clone https://github.com/Popsicleee/magicavoxel-mcp.git
cd magicavoxel-mcp
uv sync
```

Replace the placeholder with the absolute path to the checkout. On Windows, use forward slashes (for example, `C:/projects/magicavoxel-mcp`) or escape backslashes as `\\` in JSON.

```json
{
  "mcpServers": {
    "magicavoxel": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/magicavoxel-mcp", "run", "magicavoxel-mcp"]
    }
  }
}
```

The initial sync may need network access. Once the environment is ready, you can add `--offline` before `run` to disable network access.

### File workspace

The server uses its working directory by default. To choose another existing directory, append `"--workspace", "/absolute/path/to/workspace"` after `magicavoxel-mcp` in `args`, or set `MAGICAVOXEL_MCP_ROOT` in the server environment. File tools accept relative paths and absolute paths inside that workspace. Output parent directories must already exist. Saving to an existing filename replaces it after the write completes.

The server keeps up to 16 canvas IDs in memory for the lifetime of the process. Use `save_vox` to keep a model after the server stops.

## Quick Example Prompts

Paste one of these into a connected client:

**Cabin with glowing windows**

```text
Create a 48 × 48 × 48 canvas named cabin. Build a timber cabin with a pitched roof, a porch, and warm emissive windows.
Call render_preview and check the roof and windows from both isometric views. Fix any gaps, then save as cabin.vox.
```

**Cyberpunk relay tower**

```text
On a 64 × 48 × 64 canvas named relay, build a cyberpunk relay tower with a dark metal frame and cyan light strips.
Call render_preview to check the silhouette and clearances. Make any needed edits, then save as relay.vox with auto_crop enabled.
```

**Try an edit without losing the previous version**

```text
On the cabin canvas from the first example, try a taller chimney. Call render_preview to check its proportions.
If it looks oversized, undo that edit and preview again. Save the final model as cabin_variant.vox.
```

### Workflow Tip

Drag an exported `.vox` into the free [MagicaVoxel](https://ephtracy.github.io/) editor and switch to **Render** for a path-traced image. For repeated checks, set MagicaVoxel's `vox/` directory as the MCP workspace, export there, and reopen the file in MagicaVoxel after each save.

## Tool Reference

The signatures below show server argument order and defaults. In MCP JSON, use `true`, `false`, and `null` for `True`, `False`, and `None`.

Canvas dimensions are `1..256` per axis. Coordinates are zero-based. Brush endpoints are inclusive, and brushes clip at the canvas boundary. Primitive coordinates must be in `-4096..4096`; sphere and cylinder radii are `0..512`. `overwrite=False` paints only air; `color_index=0` always erases.

| Signature | Behavior |
| --- | --- |
| `create_canvas(width, depth, height,`<br>`canvas_id="default")` | Create or reset a canvas and clear its history. Width, depth, and height map to X, Y, and Z. |
| `load_vox(file_path, canvas_id="default")` | Load one model with its palette and materials. Loading a different model into an existing canvas is undoable. |
| `save_vox(file_path, canvas_id="default",`<br>`auto_crop=False)` | Export v150. Cropping shifts the saved bounds to `(0, 0, 0)`, reports the old `origin`, and leaves the canvas unchanged. An empty cropped export is `1×1×1`. |
| `get_canvas_info(canvas_id="default")` | Get XYZ size, occupied count, inclusive bounds (or `null`), used colors and their materials, and `undo_available` / `redo_available`. |
| `undo(steps=1, canvas_id="default")` | Undo up to `steps` edits. Returns canvas stats, history counts, `steps_applied`, and a message. |
| `redo(steps=1, canvas_id="default")` | Redo up to `steps` edits. Returns the same fields as `undo`. |
| `set_palette_colors(colors, canvas_id="default")` | Edit entries with `index` (`1..255`), `hex` (`#RRGGBB` or `#RRGGBBAA`) or `rgb`, and optional material properties. Material-only edits are allowed. |
| `draw_box(x1, y1, z1, x2, y2, z2, color_index,`<br>`hollow=False, wall_thickness=1,`<br>`canvas_id="default", overwrite=True)` | Paint an inclusive box. Hollow boxes have six walls. |
| `draw_sphere(cx, cy, cz, radius, color_index,`<br>`hollow=False, canvas_id="default", overwrite=True)` | Paint a solid sphere or a one-voxel radial shell. |
| `draw_cylinder(cx, cy, z1, z2, radius, color_index,`<br>`axis="z", hollow=False, canvas_id="default",`<br>`overwrite=True)` | Paint a cylinder. Hollow cylinders have open ends. See the axis mapping below. |
| `draw_line(x1, y1, z1, x2, y2, z2, color_index,`<br>`thickness=1, canvas_id="default", overwrite=True)` | Paint a 3D Bresenham line using a spherical brush with a diameter of `1..64`. |
| `set_voxels_batch(voxels, canvas_id="default",`<br>`overwrite=True)` | Write up to 250,000 `[x,y,z,index]` entries. An invalid coordinate rejects the whole batch; the last entry wins for duplicate positions. |
| `transform_canvas(action, axis=None,`<br>`canvas_id="default")` | `mirror_copy` reflects the high half, including air, onto the low half and keeps an odd center slice. `flip` reverses an axis. Both require `x`, `y`, or `z`. `rotate_z` turns +90° and swaps width and depth. |
| `run_voxel_script(code, canvas_id="default")` | Build with array expressions. Returns the number of changed voxels and canvas stats. An error leaves the canvas untouched. |
| `render_preview(canvas_id="default", size=512,`<br>`views="quad", save_path=None)` | Return a square PNG (`128..1536` px), optionally saving it. `quad` is the four-view layout; single views are `iso_front_right`, `iso_back_left`, `front`, and `top`. Framing does not change the canvas. |

**Cylinder axes:** `z1` and `z2` select the interval along `axis`. The `(cx, cy)` pair maps to `(X, Y)` for `z`, `(X, Z)` for `y`, and `(Y, Z)` for `x`.

**Materials:** `material_type` accepts `diffuse`, `metal`, `glass`, or `emit`. `roughness`, `emission`, and `weight` accept `0..1`; `flux` is an integer in `0..4`; `ior` is an offset in `0..2` (actual IOR is `1 + ior`). Previews treat occupied voxels as opaque, including glass. Palette alpha is preserved in `.vox` exports. Emission highlights a surface in the preview but does not light neighboring voxels.

### Edit history

Each canvas keeps its last 20 edits in memory. Only a successful edit that changes the canvas clears redo history. Creating or resetting a canvas starts fresh; exporting, previewing, and errors leave history intact. `undo` and `redo` take a positive integer `steps` and stop at the oldest or newest retained state. An empty stack returns `steps_applied: 0` with a message instead of an error. History is not written to `.vox` files.

### Voxel scripts

Use `grid[x,y,z]` as a `uint8` array, `grid.shape` for dimensions, and `X`, `Y`, `Z` as broadcastable coordinates. For example, in a `48×48×48` canvas:

```python
r = sqrt((X - 24)**2 + (Y - 24)**2)
wall = (r >= 13) & (r <= 14) & (Z < 20)
grid[wall] = 37
grid[(r < 14) & (Z == 20)] = 5
grid[22:27, :13, :8] = 0
```

The DSL supports basic indexing, slices, ellipsis, and a single broadcastable Boolean mask. Use `&`, `|`, and `~` with parenthesized comparisons. It provides `np.where`, `np.clip`, `np.logical_and`, `np.logical_or`, `np.logical_not`, and the math functions `abs`, `sin`, `cos`, `tan`, `sqrt`, `exp`, `log`, `floor`, `ceil`, `round`, `min`, `max`, `minimum`, `maximum`, and `pow` (also available with `np.`). Use `pi` or `np.pi` for π. Only numeric expressions and assignments are allowed: no imports, loops, arbitrary calls, array methods, or file or network access. Grid writes require integer values in `0..255`. Scripts are limited to 8,192 characters and a numeric work budget.

### File scope

A canvas represents one model in its local coordinates. Multi-model `.vox` files are rejected rather than partially loaded. Editor scene transforms, layers, palette display order, and other non-model chunks are not round-tripped. `RGBA` and ASCII `MATL` dictionaries are preserved, including unknown material properties. Imports without `RGBA` use the default MagicaVoxel palette.

## Development

```sh
uv sync
uv run pytest
uv run python tests/generate_demo.py
uv build
```

The generator writes `examples/demo_scene.vox` and `examples/demo_preview.png`. Run `uv run python tests/benchmark_preview.py` to time 512-pixel quad previews on 64³ and 128³ canvases.

Format references: [MagicaVoxel VOX specification](https://github.com/ephtracy/voxel-model/blob/master/MagicaVoxel-file-format-vox.txt) and [VOX extensions](https://github.com/ephtracy/voxel-model/blob/master/MagicaVoxel-file-format-vox-extension.txt).

## Roadmap

- Multi-object scene graph support (`nTRN`, `nGRP`, `nSHP`).
- Voxelization of 2D pixel art and heightmaps.
- Z-slice cross-section previews.
- Global color and material swaps.

## Contributing

Open an issue to discuss larger changes. For a pull request, include a regression test where applicable and run `uv run pytest`. For renderer changes, include before-and-after previews.

## License

[MIT License](LICENSE) · Copyright © 2026 Popsicleee.
