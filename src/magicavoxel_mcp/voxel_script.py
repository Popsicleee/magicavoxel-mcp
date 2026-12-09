"""A bounded numeric DSL; never executes caller-supplied Python bytecode."""

from __future__ import annotations

import ast
import math
from textwrap import dedent
from typing import Callable

import numpy as np

MAX_SCRIPT_LENGTH = 8192
_MAX_NODES = 480
_MAX_LOCALS = 32
_MAX_WORK_BYTES = 512 * 1024**2

Numeric = np.ndarray | np.generic
Function = Callable[..., Numeric]

_BINARY: dict[type, Function] = {
    ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply,
    ast.Div: np.true_divide, ast.FloorDiv: np.floor_divide, ast.Mod: np.remainder,
    ast.Pow: np.float_power, ast.BitAnd: np.bitwise_and, ast.BitOr: np.bitwise_or, ast.BitXor: np.bitwise_xor,
}
_COMPARE: dict[type, Function] = {
    ast.Eq: np.equal, ast.NotEq: np.not_equal, ast.Lt: np.less,
    ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
}
_UNARY: dict[type, Function] = {ast.UAdd: np.positive, ast.USub: np.negative, ast.Invert: np.invert}
_MATH: dict[str, tuple[Function, int]] = {
    "abs": (np.abs, 1), "sin": (np.sin, 1), "cos": (np.cos, 1), "tan": (np.tan, 1),
    "sqrt": (np.sqrt, 1), "exp": (np.exp, 1), "log": (np.log, 1),
    "floor": (np.floor, 1), "ceil": (np.ceil, 1), "round": (np.rint, 1),
    "minimum": (np.minimum, 2), "maximum": (np.maximum, 2), "pow": (np.float_power, 2),
    "min": (np.minimum, 2), "max": (np.maximum, 2),
}
_ARRAY: dict[str, tuple[Function, int]] = {
    **_MATH, "rint": (np.rint, 1), "where": (np.where, 3), "clip": (np.clip, 3),
    "logical_and": (np.logical_and, 2), "logical_or": (np.logical_or, 2),
    "logical_not": (np.logical_not, 1),
}
_WIDEN = (np.add, np.subtract, np.multiply, np.floor_divide, np.remainder, np.negative)
_RESERVED = {"grid", "X", "Y", "Z", "np", "pi", *_MATH}


class ScriptError(ValueError):
    """Invalid or over-budget voxel script."""


class _Interpreter:
    def __init__(self, grid: np.ndarray):
        self.grid = grid.copy()
        self.values: dict[str, Numeric] = {"grid": self.grid, "pi": np.float64(np.pi)}
        for axis, name in enumerate("XYZ"):
            shape = [1, 1, 1]
            shape[axis] = grid.shape[axis]
            self.values[name] = np.arange(grid.shape[axis], dtype=np.int32).reshape(shape)
        self.bytes = 0

    def charge(self, shape: tuple[int, ...], itemsize: int) -> None:
        # 计算前限制广播规模和累计工作量，限制临时数组总开销。
        elements = math.prod(shape)
        if elements > max(3, self.grid.size):
            raise ScriptError("An expression broadcasts to more elements than the canvas")
        self.bytes += elements * itemsize
        if self.bytes > _MAX_WORK_BYTES:
            raise ScriptError("Script exceeds its numeric work budget")

    def operation(self, fn: Function, args: list[Numeric], boolean: bool = False) -> Numeric:
        shape = np.broadcast_shapes(*(arg.shape for arg in args))
        self.charge(shape, 1 if boolean else 8)
        if fn in _WIDEN and all(arg.dtype.kind in "iub" for arg in args):
            # 避免对 uint8 网格做计算时颜色值提前回绕。
            return fn(*args, dtype=np.int64)
        return fn(*args)

    def index(self, node: ast.expr, value: np.ndarray):
        def basic(item: ast.expr):
            if isinstance(item, ast.Slice):
                return slice(*(None if t is None else basic(t) for t in (item.lower, item.upper, item.step)))
            if isinstance(item, ast.Constant) and item.value is Ellipsis:
                return Ellipsis
            index = self.expr(item)
            if index.ndim == 0 and index.dtype.kind in "iu":
                return int(index)
            raise ScriptError("Expected an integer index, slice or ellipsis")

        if isinstance(node, ast.Tuple):
            return tuple(basic(part) for part in node.elts)
        if not isinstance(node, ast.Slice) and not (isinstance(node, ast.Constant) and node.value is Ellipsis):
            result = self.expr(node)
            if result.ndim > 0 and result.dtype.kind == "b":
                # X/Y/Z 是稀疏坐标；单个布尔掩码可自动广播至目标形状。
                return np.broadcast_to(result, value.shape)
            if result.ndim == 0 and result.dtype.kind in "iu":
                return int(result)
            raise ScriptError("Expected a basic index or a boolean mask")
        return basic(node)

    def expr(self, node: ast.expr) -> Numeric:
        if isinstance(node, ast.Constant):
            value = node.value
            if type(value) is bool:
                return np.bool_(value)
            if type(value) is int and abs(value) <= 1_000_000_000:
                return np.int32(value)
            if type(value) is float and math.isfinite(value):
                return np.float64(value)
            raise ScriptError("Only finite numbers and booleans are allowed as literals")
        if isinstance(node, ast.Name):
            if node.id in self.values:
                return self.values[node.id]
            raise ScriptError(f"Unknown variable: {node.id}")
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            return self.operation(_BINARY[type(node.op)], [self.expr(node.left), self.expr(node.right)])
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return self.operation(_UNARY[type(node.op)], [self.expr(node.operand)])
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARE:
            return self.operation(_COMPARE[type(node.ops[0])], [self.expr(node.left), self.expr(node.comparators[0])], True)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if (node.value.id, node.attr) == ("np", "pi"):
                return self.values["pi"]
            if (node.value.id, node.attr) == ("grid", "shape"):
                # 仅构造画布尺寸值，不把属性访问交给调用方表达式。
                return np.asarray(self.grid.shape, dtype=np.int32)
        if isinstance(node, ast.Subscript):
            value = self.expr(node.value)
            if not isinstance(value, np.ndarray):
                raise ScriptError("Only arrays can be indexed")
            key = self.index(node.slice, value)
            if isinstance(key, np.ndarray):
                self.charge(value.shape, value.itemsize)
            return value[key]
        if isinstance(node, ast.Call):
            # 只解析固定的函数名；不读取 NumPy 模块或数组对象的属性。
            target = node.func
            if isinstance(target, ast.Name):
                entry = _MATH.get(target.id)
            elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "np":
                entry = _ARRAY.get(target.attr)
            else:
                entry = None
            if entry is None or node.keywords or len(node.args) != entry[1]:
                raise ScriptError("Only listed math functions with positional arguments are allowed")
            fn, _ = entry
            return self.operation(fn, [self.expr(arg) for arg in node.args])
        raise ScriptError(f"Unsupported expression: {type(node).__name__}")

    def assign_grid(self, key, data: Numeric) -> None:
        if isinstance(key, np.ndarray):
            self.charge(self.grid.shape, 1)
        else:
            self.charge(self.grid[key].shape, 1)
        # 验证范围和整数性后才允许转换为 uint8，拒绝静默截断。
        if data.size:
            lo, hi = data.min(), data.max()
            if not (0 <= lo <= hi <= 255):
                raise ScriptError("Grid colors must be integers in 0..255")
            if data.dtype.kind == "f":
                self.charge(data.shape, data.itemsize + 1)
                if not np.equal(data, np.floor(data)).all():
                    raise ScriptError("Grid colors must be integers in 0..255")
        self.grid[key] = data

    def statement(self, statement: ast.stmt) -> None:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
            raise ScriptError("Only single-target assignments are allowed")
        target = statement.targets[0]
        if isinstance(target, ast.Name):
            if target.id == "grid":
                self.assign_grid(Ellipsis, self.expr(statement.value))
                return
            if target.id in _RESERVED or target.id.startswith("_") or not target.id.isascii():
                raise ScriptError(f"Cannot assign to {target.id}")
            if target.id not in self.values and len(self.values) >= _MAX_LOCALS + 5:
                raise ScriptError("Too many local variables")
            self.values[target.id] = self.expr(statement.value)
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == "grid":
            self.assign_grid(self.index(target.slice, self.grid), self.expr(statement.value))
        else:
            raise ScriptError("Assign to a local name or to grid only")


def execute_script(code: str, grid: np.ndarray) -> np.ndarray:
    """Evaluate bounded assignments against a private copy of the uint8 grid."""
    if not isinstance(code, str) or not 0 < len(code) <= MAX_SCRIPT_LENGTH:
        raise ScriptError(f"Script must contain 1..{MAX_SCRIPT_LENGTH} characters")
    try:
        module = ast.parse(dedent(code).strip(), mode="exec")
    except (SyntaxError, RecursionError) as exc:
        raise ScriptError(f"Invalid script syntax: {exc}") from exc
    if not module.body or sum(1 for _ in ast.walk(module)) > _MAX_NODES:
        raise ScriptError("Script is empty or exceeds its syntax budget")
    interpreter = _Interpreter(grid)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        for statement in module.body:
            try:
                interpreter.statement(statement)
            except (TypeError, ValueError, IndexError, ArithmeticError, RecursionError) as exc:
                raise ScriptError(f"Line {statement.lineno}: {exc}") from exc
    return interpreter.grid
