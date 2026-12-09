import asyncio
import base64
import sys
from io import BytesIO

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import ImageContent
from PIL import Image

from magicavoxel_mcp import server
from magicavoxel_mcp.scene import Canvas
from magicavoxel_mcp.vox_io import read_vox, write_vox


def test_files_and_canvas_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_workspace", tmp_path)
    monkeypatch.setattr(server, "_canvases", {})
    server.create_canvas(6, 6, 7)
    server.create_canvas(4, 5, 6, "other")
    server.draw_box(2, 3, 4, 5, 3, 5, 88)
    assert server.get_canvas_info("other")["voxel_count"] == 0
    for invalid in ("../escape.vox", str(tmp_path.parent / "outside.vox"), "wrong.png", "missing/sub.vox"):
        with pytest.raises(ValueError):
            server.save_vox(invalid)
    report = server.save_vox(str(tmp_path / "export.vox"), auto_crop=True)
    assert report["size"] == [4, 1, 2] and report["origin"] == [2, 3, 4]
    (tmp_path / "bad.vox").write_bytes(b"bad")
    with pytest.raises(ValueError):
        server.load_vox("bad.vox")
    assert server.get_canvas_info()["size"] == [6, 6, 7]
    assert server.load_vox("export.vox", "other")["voxel_count"] == 8


def test_loading_and_resetting_canvas_manage_history(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_workspace", tmp_path)
    monkeypatch.setattr(server, "_canvases", {})
    server.create_canvas(6, 5, 7)
    server.set_palette_colors([{"index": 9, "hex": "#f1aa57", "material_type": "metal"}])
    server.set_voxels_batch([(5, 4, 6, 9)])
    server.save_vox("original.vox")
    before = server.get_canvas_info()
    assert (before["undo_available"], before["redo_available"]) == (2, 0)

    incoming = Canvas.empty(3, 4, 2)
    incoming.set_palette([{"index": 9, "hex": "#227733ab", "material_type": "glass", "ior": 0.7}])
    incoming.set_voxels([(2, 3, 1, 9)])
    model, _ = incoming.to_vox()
    write_vox(tmp_path / "incoming.vox", model)
    server.load_vox("incoming.vox", "other")
    initial_other = server.get_canvas_info("other")
    assert (initial_other["undo_available"], initial_other["redo_available"]) == (0, 0)

    server.load_vox("incoming.vox")
    loaded = server.get_canvas_info()
    assert loaded == {**initial_other, "canvas_id": "default", "undo_available": 3}
    assert server.undo()["steps_applied"] == 1
    assert server.get_canvas_info() == {**before, "redo_available": 1}

    # 相同模型、损坏模型和只读操作都不能打断重做分支。
    server.load_vox("original.vox")
    (tmp_path / "invalid.vox").write_bytes(b"invalid")
    with pytest.raises(ValueError):
        server.load_vox("invalid.vox")
    server.render_preview(size=128)
    assert server.get_canvas_info() == {**before, "redo_available": 1}
    assert server.redo()["steps_applied"] == 1
    assert server.get_canvas_info() == loaded
    assert server.undo()["steps_applied"] == 1

    server.create_canvas(2, 2, 2)
    reset = server.get_canvas_info()
    assert reset["size"] == [2, 2, 2] and reset["voxel_count"] == 0
    assert (reset["undo_available"], reset["redo_available"]) == (0, 0)
    assert server.get_canvas_info("other") == initial_other


def test_mcp_stdio_schema_and_png_image(tmp_path):
    async def smoke():
        # 通过真实 stdio 客户端验证工具 schema、数据响应和 Image 内容块。
        spec = StdioServerParameters(command=sys.executable, args=["-m", "magicavoxel_mcp.server",
                                                                  "--workspace", str(tmp_path)])
        async with stdio_client(spec) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                assert set(tools) == {
                    "create_canvas", "load_vox", "save_vox", "get_canvas_info", "set_palette_colors", "draw_box",
                    "draw_sphere", "draw_cylinder", "draw_line", "set_voxels_batch", "transform_canvas",
                    "run_voxel_script", "render_preview", "undo", "redo",
                }
                assert tools["create_canvas"].inputSchema["properties"]["height"]["maximum"] == 256
                assert tools["undo"].inputSchema["properties"]["steps"]["minimum"] == 1
                assert tools["redo"].inputSchema["properties"]["steps"]["default"] == 1
                bad = await client.call_tool("create_canvas", {"width": True, "depth": 9, "height": 10})
                assert bad.isError
                made = await client.call_tool("create_canvas", {"width": 8, "depth": 9, "height": 10})
                assert not made.isError, made.content
                assert made.structuredContent["size"] == [8, 9, 10]
                palette = await client.call_tool("set_palette_colors", {
                    "colors": [{"index": 255, "rgb": [230, 125, 75], "material_type": "emit", "flux": 3}],
                })
                assert not palette.isError, palette.content
                points = await client.call_tool("set_voxels_batch", {"voxels": [[7, 8, 9, 255]]})
                assert not points.isError and points.structuredContent["changed_voxels"] == 1
                drawn = await client.call_tool("run_voxel_script", {"code": "grid[(Z == 2) & (X > 4)] = 255"})
                assert not drawn.isError and drawn.structuredContent["voxel_count"] == 28
                info = await client.call_tool("get_canvas_info", {})
                assert info.structuredContent["undo_available"] == 3
                assert info.structuredContent["redo_available"] == 0
                invalid = await client.call_tool("undo", {"steps": 0})
                assert invalid.isError
                undone = await client.call_tool("undo", {"steps": 30})
                assert not undone.isError
                assert undone.structuredContent["steps_applied"] == 3
                assert undone.structuredContent["voxel_count"] == 0
                assert undone.structuredContent["undo_available"] == 0
                assert undone.structuredContent["redo_available"] == 3
                assert "earliest" in undone.structuredContent["message"]
                nothing = await client.call_tool("undo", {})
                assert not nothing.isError and nothing.structuredContent["steps_applied"] == 0
                assert nothing.structuredContent["message"] == "Nothing to undo."
                redone = await client.call_tool("redo", {"steps": 30})
                assert not redone.isError
                assert redone.structuredContent["steps_applied"] == 3
                assert redone.structuredContent["voxel_count"] == 28
                assert redone.structuredContent["undo_available"] == 3
                assert redone.structuredContent["redo_available"] == 0
                assert "latest" in redone.structuredContent["message"]
                nothing = await client.call_tool("redo", {})
                assert not nothing.isError and nothing.structuredContent["message"] == "Nothing to redo."
                saved = await client.call_tool("save_vox", {"file_path": "scene.vox"})
                assert not saved.isError and read_vox(tmp_path / "scene.vox").materials[255]["_flux"] == "3"
                result = await client.call_tool("render_preview", {"size": 128, "save_path": "preview.png"})
                assert not result.isError, result.content
                png, = result.content
                assert isinstance(png, ImageContent) and png.mimeType == "image/png"
                data = base64.b64decode(png.data, validate=True)
                assert data == (tmp_path / "preview.png").read_bytes()
                with Image.open(BytesIO(data)) as image:
                    assert image.size == (128, 128)
                    image.verify()

    asyncio.run(asyncio.wait_for(smoke(), timeout=30))
