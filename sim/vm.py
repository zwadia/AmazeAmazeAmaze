"""Local stand-in for the Space Race Python-subset onboard VM (FLIGHT_VM_SPEC.md section 1).

`lint_source` rejects anything outside the documented grammar and
`load_controller` runs a linted script with only the documented builtins.
The linter is deliberately strict: syntax the spec does not list is rejected
even where the server might accept it. Ops and memory budgets are not emulated.
"""
from __future__ import annotations

import ast
import math
from pathlib import Path

MAX_SOURCE_BYTES = 24_576


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


VM_BUILTINS = {
    "abs": abs, "fabs": math.fabs, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2, "hypot": math.hypot,
    "exp": math.exp, "log": math.log, "log10": math.log10, "pow": pow, "floor": math.floor,
    "ceil": math.ceil, "round": round, "radians": math.radians, "degrees": math.degrees, "clamp": clamp,
    "min": min, "max": max, "sum": sum, "len": len, "int": int, "float": float, "bool": bool,
    "isnan": math.isnan, "isinf": math.isinf, "range": range,
}
_MATH_ATTRS = {"pi", "e", "tau"} | {name for name in VM_BUILTINS if hasattr(math, name)}

_FORBIDDEN = {
    "Lambda": "lambda", "ClassDef": "class", "Try": "try/except", "TryStar": "try/except*", "With": "with",
    "AsyncWith": "async with", "Global": "global", "Nonlocal": "nonlocal", "Delete": "del", "Assert": "assert",
    "Yield": "yield", "YieldFrom": "yield from", "AsyncFunctionDef": "async def", "AsyncFor": "async for",
    "Await": "await", "Raise": "raise", "ListComp": "list comprehension", "SetComp": "set comprehension",
    "DictComp": "dict comprehension", "GeneratorExp": "generator expression", "JoinedStr": "f-string",
    "Tuple": "tuple (use a list or dict)", "Set": "set literal", "Starred": "starred expression",
    "NamedExpr": "walrus operator", "Slice": "slice", "ImportFrom": "from-import (use 'import math')",
    "Match": "match statement", "AnnAssign": "annotated assignment",
}
_BIN_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
_AUG_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div)


class VmCompileError(Exception):
    pass


def lint_source(src, entry="step"):
    """Return a list of grammar violations, empty when the script is acceptable."""
    errors = []
    size = len(src.encode("utf-8"))
    if size > MAX_SOURCE_BYTES:
        errors.append(f"source is {size:,} bytes, over the {MAX_SOURCE_BYTES:,} byte limit")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return errors + [f"line {exc.lineno}: syntax error: {exc.msg}"]

    entry_defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == entry]
    if not entry_defs:
        errors.append(f"missing top-level entry point: def {entry}(telem, mem)")
    elif len(entry_defs[0].args.args) != 2:
        errors.append(f"line {entry_defs[0].lineno}: {entry} must take exactly two arguments (telem, mem)")

    defined = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            defined.add(node.name)
            defined.update(a.arg for a in node.args.args)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id)
        elif isinstance(node, ast.Import):
            defined.update(a.name for a in node.names if a.name == "math" and a.asname is None)

    def err(node, message):
        errors.append(f"line {getattr(node, 'lineno', 0)}: {message}")

    for node in ast.walk(tree):
        kind = type(node).__name__
        if kind in _FORBIDDEN:
            err(node, f"{_FORBIDDEN[kind]} is not in the VM grammar")
        elif isinstance(node, ast.Import):
            if any(a.name != "math" or a.asname for a in node.names):
                err(node, "only 'import math' is permitted")
        elif isinstance(node, ast.Compare):
            if any(isinstance(op, (ast.Is, ast.IsNot)) for op in node.ops):
                err(node, "'is' / 'is not' are not supported (use == None / != None)")
        elif isinstance(node, ast.AugAssign):
            if not isinstance(node.op, _AUG_OPS):
                err(node, "only += -= *= /= augmented assignments are supported")
        elif isinstance(node, ast.BinOp):
            if not isinstance(node.op, _BIN_OPS):
                err(node, f"operator {type(node.op).__name__} is not in the VM grammar")
        elif isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Invert):
                err(node, "operator ~ is not in the VM grammar")
        elif isinstance(node, ast.FunctionDef):
            a = node.args
            if node.decorator_list or a.defaults or a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs:
                err(node, f"def {node.name}: decorators, defaults and *args/**kwargs are not in the VM grammar")
            if node.returns or any(arg.annotation for arg in a.args):
                err(node, f"def {node.name}: type annotations are not in the VM grammar")
        elif isinstance(node, ast.Call):
            if node.keywords:
                err(node, "keyword arguments are not in the VM grammar")
            if not isinstance(node.func, (ast.Name, ast.Attribute)):
                err(node, "only calls to named functions are supported")
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "math":
                if node.attr not in _MATH_ATTRS:
                    err(node, f"math.{node.attr} is not a documented VM builtin")
            elif node.attr != "get":
                err(node, f".{node.attr}: only math.<name> and dict .get() are documented")
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id not in defined and node.id not in VM_BUILTINS:
                err(node, f"unknown name '{node.id}' (not a VM builtin)")
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, str, bool, type(None))):
                err(node, f"{type(node.value).__name__} literals are not in the VM grammar")
    return sorted(errors, key=lambda e: int(e.split(":")[0].removeprefix("line ")) if e.startswith("line ") else 0)


def _import_math_only(name, *args, **kwargs):
    if name != "math":
        raise ImportError(f"only 'import math' is permitted, not '{name}'")
    return math


def load_controller(path, entry="step"):
    """Lint and load a controller script, returning its entry-point function."""
    src = Path(path).read_text()
    errors = lint_source(src, entry)
    if errors:
        raise VmCompileError(f"{path}: " + "; ".join(errors))
    namespace = dict(VM_BUILTINS)
    namespace["__builtins__"] = {"__import__": _import_math_only}
    exec(compile(src, str(path), "exec"), namespace)
    return namespace[entry]
