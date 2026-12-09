# magicavoxel-mcp

[English](README.md) | 简体中文

面向 MagicaVoxel 的本地 MCP 服务。让 AI 搭建和编辑体素模型，从四个角度检查效果，再导出 `.vox` 文件。坐标系为 **X** 左右、**Y** 前后（负 Y 为正面）、**Z** 向上。

| MCP 预览 | MagicaVoxel 渲染 |
| --- | --- |
| ![灯笼亭的两个等距视图、正视图和俯视图](examples/demo_preview.png) | ![MagicaVoxel 路径追踪渲染效果](examples/demo_render.png) |

[GitHub 仓库](https://github.com/Popsicleee/magicavoxel-mcp) · [下载示例模型（48 × 48 × 48）](examples/demo_scene.vox)

## 功能

- 15 个工具，支持独立的内存画布、几何体绘制、挖空、调色板编辑、镜像和批量写入体素。
- 每个画布可撤销和重做，最多保留 20 个压缩快照，覆盖体素、尺寸、调色板和材质。
- 用受限的 NumPy 风格脚本编写掩码和有符号距离场。不执行 Python 字节码，也不开放完整的 NumPy API。
- 导出单模型 `.vox` v150，使用从 1 开始编号的调色板，支持 `MATL` 漫反射、金属、玻璃和自发光材质。可导入 v150 和 v200。
- 在对话中返回 PNG 预览，带深度遮挡、方向光明暗、自发光高亮和参考网格，无需外部渲染器。

## 安装与配置

先安装 [uv](https://docs.astral.sh/uv/) 和 [Git](https://git-scm.com/)，并确保客户端能通过 `PATH` 找到它们。服务需要 Python 3.10 或更新版本，可由 uv 管理。客户端须支持通过 stdio 连接本地 MCP 服务；如果要在对话里看预览，还需支持显示图片工具结果。项目尚未发布到 PyPI。

### 方式一：交给 AI Agent 自动配置

将这段话发给 Cursor、Claude Code、Codex，或其他能修改 MCP 客户端配置的 Agent：

```text
请将 https://github.com/Popsicleee/magicavoxel-mcp 加到我当前的 MCP 客户端，保留已有配置。
先确认 uv 已安装，然后使用这条命令启动：
uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
用 --workspace 指向我的项目目录。配置好后，确认能列出该服务的 15 个工具。
```

### 方式二：用 `uvx` 直连 GitHub（推荐，无需克隆）

已安装 uv 的话，将以下条目合并到客户端的 `mcpServers` JSON 配置中，例如 Cursor 的 MCP 配置：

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

使用命令行客户端时，执行对应的一行即可：

**[Claude Code](https://code.claude.com/docs/en/mcp)**

```sh
claude mcp add --transport stdio magicavoxel -- uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
```

**[Codex CLI](https://developers.openai.com/codex/mcp)**

```sh
codex mcp add magicavoxel -- uvx --from git+https://github.com/Popsicleee/magicavoxel-mcp magicavoxel-mcp
```

### 方式三：手动克隆到本地（适合开发和离线使用）

```sh
git clone https://github.com/Popsicleee/magicavoxel-mcp.git
cd magicavoxel-mcp
uv sync
```

将下面的占位路径替换为项目的绝对路径。Windows 上可以直接用正斜杠，例如 `C:/projects/magicavoxel-mcp`；如果使用反斜杠，要在 JSON 中写成 `\\`。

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

首次同步依赖时可能需要联网。环境准备好后，可在 `run` 前加上 `--offline`，禁止联网。

### 文件工作区

默认使用服务进程的工作目录。要改到其他已存在的目录，可在 `args` 中的 `magicavoxel-mcp` 后追加 `"--workspace", "/absolute/path/to/workspace"`，或为服务设置 `MAGICAVOXEL_MCP_ROOT` 环境变量。文件工具接受相对路径，也接受工作区内的绝对路径。输出文件的父目录必须已存在；同名文件会在写入完成后被替换。

每个服务进程最多在内存中保留 16 个画布。要在服务关闭后保留模型，请用 `save_vox` 导出。

## 快速上手示例

连接 MCP 后，可以把下面的指令发给 AI：

**带发光窗户的小木屋**

```text
新建一个名为 cabin 的 48 × 48 × 48 画布。做一座带斜屋顶、门廊和暖色发光窗户的小木屋。
先调用 render_preview，从两个等距角度检查屋顶和窗户。修好缝隙后，再导出 cabin.vox。
```

**赛博风中继塔**

```text
在名为 relay 的 64 × 48 × 64 画布上做一座赛博风中继塔，使用深色金属框架和青色灯带。
先调用 render_preview 检查轮廓和各层间距。调整后开启 auto_crop，导出 relay.vox。
```

**试改一处，再决定是否保留**

```text
在第一个示例的 cabin 画布上把烟囱加高。调用 render_preview 检查比例；如果显得太高，
就撤销这次修改，再看一次预览。最后另存为 cabin_variant.vox。
```

### 小技巧

把导出的 `.vox` 拖进免费的 [MagicaVoxel](https://ephtracy.github.io/)，切到 **Render** 就能用路径追踪渲染。要反复看修改效果，可以把 MagicaVoxel 的 `vox/` 目录设为 MCP 的文件工作区，直接导出到那里。每次保存后，在 MagicaVoxel 里重新打开同名文件即可。

## 工具速查

下表按服务端的参数顺序列出默认值。传 MCP JSON 时，`True`、`False`、`None` 对应 `true`、`false`、`null`。

画布每个轴的尺寸范围为 `1..256`，坐标从 0 开始。绘制时包含两个端点，超出画布的部分会被裁掉。绘制原语的坐标参数范围为 `-4096..4096`，球体和圆柱的半径为 `0..512`。`overwrite=False` 时只绘制空位；`color_index=0` 始终表示擦除。

| 签名 | 用途 |
| --- | --- |
| `create_canvas(width, depth, height,`<br>`canvas_id="default")` | 新建或重置画布，清空历史。宽、深、高分别对应 X、Y、Z。 |
| `load_vox(file_path, canvas_id="default")` | 载入单个模型及其调色板与材质。向已有画布载入不同模型后，可以撤销。 |
| `save_vox(file_path, canvas_id="default",`<br>`auto_crop=False)` | 导出 v150。裁切会将导出模型移到 `(0, 0, 0)`，返回原起点 `origin`，不修改画布。空画布裁切后导出为 `1×1×1`。 |
| `get_canvas_info(canvas_id="default")` | 查询 XYZ 尺寸、体素数、含端点的包围盒（空时为 `null`）、已用颜色及其材质，以及 `undo_available` / `redo_available`。 |
| `undo(steps=1, canvas_id="default")` | 最多撤销 `steps` 步，返回画布统计、历史步数、实际执行步数 `steps_applied` 和提示。 |
| `redo(steps=1, canvas_id="default")` | 最多重做 `steps` 步，返回字段同 `undo`。 |
| `set_palette_colors(colors, canvas_id="default")` | 每项提供 `index`（`1..255`），颜色用 `hex`（`#RRGGBB` 或 `#RRGGBBAA`）或 `rgb`，并可附带材质属性。也可以只改材质。 |
| `draw_box(x1, y1, z1, x2, y2, z2, color_index,`<br>`hollow=False, wall_thickness=1,`<br>`canvas_id="default", overwrite=True)` | 绘制包含边界的长方体。空心模式只画六面墙。 |
| `draw_sphere(cx, cy, cz, radius, color_index,`<br>`hollow=False, canvas_id="default", overwrite=True)` | 绘制实心球或径向厚度为一个体素的球壳。 |
| `draw_cylinder(cx, cy, z1, z2, radius, color_index,`<br>`axis="z", hollow=False, canvas_id="default",`<br>`overwrite=True)` | 绘制圆柱。空心圆柱两端不封口。轴向参数见下文。 |
| `draw_line(x1, y1, z1, x2, y2, z2, color_index,`<br>`thickness=1, canvas_id="default", overwrite=True)` | 用 Bresenham 算法绘制三维线段。使用球形笔刷，直径为 `1..64`。 |
| `set_voxels_batch(voxels, canvas_id="default",`<br>`overwrite=True)` | 批量写入最多 250,000 条 `[x,y,z,index]`。有坐标越界则整批拒绝；同一坐标以最后一条为准。 |
| `transform_canvas(action, axis=None,`<br>`canvas_id="default")` | `mirror_copy` 将坐标较大的一半（含空气）镜像到另一半，尺寸为奇数时保留中间切片；`flip` 沿轴翻转。两者均须指定 `x`、`y` 或 `z`。`rotate_z` 绕 Z 轴转 +90°，交换宽和深。 |
| `run_voxel_script(code, canvas_id="default")` | 用数组表达式建模，返回变更的体素数和画布统计。执行出错不会改变画布。 |
| `render_preview(canvas_id="default", size=512,`<br>`views="quad", save_path=None)` | 返回方形 PNG（`128..1536` 像素），也可指定路径保存。`quad` 为四视图；单视图可选 `iso_front_right`、`iso_back_left`、`front` 和 `top`。预览取景不修改画布。 |

**圆柱轴向：** `z1`、`z2` 指定沿 `axis` 的区间。`(cx, cy)` 在 `z` 轴下对应 `(X, Y)`，在 `y` 轴下对应 `(X, Z)`，在 `x` 轴下对应 `(Y, Z)`。

**材质参数：** `material_type` 可设为 `diffuse`、`metal`、`glass` 或 `emit`。`roughness`、`emission`、`weight` 的范围为 `0..1`；`flux` 为 `0..4` 的整数；`ior` 为 `0..2` 的偏移量（实际折射率为 `1 + ior`）。预览中所有非空体素均按不透明处理，玻璃也一样；导出的 `.vox` 会保留调色板的 Alpha 通道。自发光只高亮表面，不会照亮周围体素。

### 编辑历史

每个画布在内存中保留最近 20 步。只有成功且实际改变画布的编辑才会清空重做历史。新建或重置画布会清空历史；导出、预览和执行出错不影响历史。`undo`、`redo` 的 `steps` 必须是正整数，超出可用步数时会停在最早或最新的保留状态。没有可操作的记录时，返回 `steps_applied: 0` 和提示，不会报错。历史不会写入 `.vox` 文件。

### 体素脚本

`grid[x,y,z]` 是 `uint8` 数组，`grid.shape` 给出尺寸，`X`、`Y`、`Z` 是可广播的坐标数组。以下示例用于 `48×48×48` 的画布：

```python
r = sqrt((X - 24)**2 + (Y - 24)**2)
wall = (r >= 13) & (r <= 14) & (Z < 20)
grid[wall] = 37
grid[(r < 14) & (Z == 20)] = 5
grid[22:27, :13, :8] = 0
```

支持基本索引、切片、省略号和单个可广播的布尔掩码。用 `&`、`|`、`~` 组合比较式时，给比较式加上括号。可用 `np.where`、`np.clip`、`np.logical_and`、`np.logical_or`、`np.logical_not`，以及 `abs`、`sin`、`cos`、`tan`、`sqrt`、`exp`、`log`、`floor`、`ceil`、`round`、`min`、`max`、`minimum`、`maximum`、`pow` 等数学函数（也支持 `np.` 前缀）。圆周率可写作 `pi` 或 `np.pi`。脚本只允许数值表达式和赋值，不能导入模块、使用循环、调用任意函数或数组方法，也不能访问文件或网络。写入网格的值必须是 `0..255` 的整数。脚本最多 8,192 字符，计算量也有限制。

### 文件格式范围

每个画布对应一个模型，使用该模型的局部坐标。暂不支持多模型 `.vox`，遇到这类文件会拒绝加载，不会只读其中一部分。编辑器里的场景变换、图层、调色板显示顺序等非模型数据不会在导入再导出时保留。`RGBA` 和 ASCII `MATL` 字典会保留，包括未知的材质属性。文件缺少 `RGBA` 时，使用 MagicaVoxel 默认调色板。

## 本地开发

```sh
uv sync
uv run pytest
uv run python tests/generate_demo.py
uv build
```

生成脚本会写入 `examples/demo_scene.vox` 和 `examples/demo_preview.png`。运行 `uv run python tests/benchmark_preview.py` 可测试 64³ 和 128³ 画布生成 512 像素四视图的耗时。

格式参考：[MagicaVoxel VOX 规范](https://github.com/ephtracy/voxel-model/blob/master/MagicaVoxel-file-format-vox.txt) 和 [VOX 扩展规范](https://github.com/ephtracy/voxel-model/blob/master/MagicaVoxel-file-format-vox-extension.txt)。

## 开发路线图

- 支持多对象场景图（`nTRN`、`nGRP`、`nSHP`）。
- 将 2D 像素画和高度图转换成体素。
- 增加沿 Z 轴的切片预览。
- 全局替换颜色和材质。

## 参与贡献

较大的改动可以先开 Issue 讨论。提交 PR 前请运行 `uv run pytest`，并在适用时补充回归测试。修改渲染器时，请附上改动前后的预览图。

## 许可证

[MIT 许可证](LICENSE) · Copyright © 2026 Popsicleee.
