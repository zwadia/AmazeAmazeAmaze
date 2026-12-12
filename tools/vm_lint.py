"""Static + dynamic linter for Space Race flight-VM (Python-subset) controllers.

    python tools/vm_lint.py gnc/ascent_leo.py            # static + budget run
    python tools/vm_lint.py gnc/ascent_leo.py --static   # grammar only

Static: source size, grammar whitelist from /docs/flight-vm (no is/lambda/class/
try/with/global/del/assert/yield, no //= %= **=, only `import math`, no
comprehensions/f-strings/tuples/kwargs/slices), undefined names, recursion,
required `def step(telem, mem)`.
Dynamic: runs the controller in the local RK4 sim (nominal + dispersed seeds) and
measures CPython bytecode ops per step / per flight as a proxy for VM ops, plus
persistent `mem` size and collection lengths. Exit code 1 on any violation.
"""
import argparse
import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sim"))

MAX_SRC = 24576
MAX_OPS_STEP = 4000
MAX_OPS_FLIGHT = 12_000_000
MAX_MEM = 65536
MAX_COLL = 256

VM_BUILTINS = {"abs", "fabs", "sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
               "hypot", "exp", "log", "log10", "pow", "floor", "ceil", "round", "radians",
               "degrees", "clamp", "min", "max", "sum", "len", "int", "float", "bool",
               "isnan", "isinf", "range", "True", "False", "None"}
MATH_ATTRS = {"pi", "e", "tau"} | VM_BUILTINS

ALLOWED = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign,
           ast.AugAssign, ast.If, ast.While, ast.For, ast.Break, ast.Continue, ast.Pass,
           ast.Expr, ast.Import, ast.alias, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare,
           ast.IfExp, ast.Call, ast.Constant, ast.Name, ast.Load, ast.Store, ast.Subscript,
           ast.Attribute, ast.List, ast.Dict,
           ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd,
           ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
           ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)
BAD_AUG = (ast.FloorDiv, ast.Mod, ast.Pow)


def static_lint(path, entry="step"):
    errs = []
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) > MAX_SRC:
        errs.append(f"source {len(raw)} B > {MAX_SRC} B")
    src = raw.decode("utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"line {e.lineno}: syntax error {e.msg}"], {}

    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    globals_ = set(funcs) | {"math"}
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    globals_.add(t.id)
        elif not isinstance(n, (ast.FunctionDef, ast.Import, ast.Assign, ast.Expr)):
            errs.append(f"line {n.lineno}: top-level {type(n).__name__} not allowed")

    if entry not in funcs:
        errs.append(f"missing `def {entry}(telem, mem):`")
    else:
        names = [a.arg for a in funcs[entry].args.args]
        if names != ["telem", "mem"]:
            errs.append(f"{entry} signature must be (telem, mem), got {names}")

    for node in ast.walk(tree):
        ln = getattr(node, "lineno", "?")
        if not isinstance(node, ALLOWED):
            errs.append(f"line {ln}: unsupported syntax {type(node).__name__}")
            continue
        if isinstance(node, ast.Compare) and any(isinstance(o, (ast.Is, ast.IsNot)) for o in node.ops):
            errs.append(f"line {ln}: `is`/`is not` unsupported; use == None")
        if isinstance(node, ast.AugAssign) and isinstance(node.op, BAD_AUG):
            errs.append(f"line {ln}: augmented {type(node.op).__name__}= unsupported")
        if isinstance(node, ast.Import):
            if [a.name for a in node.names] != ["math"] or node.names[0].asname:
                errs.append(f"line {ln}: only `import math` allowed")
        if isinstance(node, ast.FunctionDef):
            if node.decorator_list or node.args.defaults or node.args.vararg or node.args.kwarg \
                    or node.args.kwonlyargs or node.returns:
                errs.append(f"line {ln}: def {node.name}: decorators/defaults/varargs/annotations unsupported")
        if isinstance(node, ast.Call):
            if node.keywords:
                errs.append(f"line {ln}: keyword arguments unsupported")
            fn = node.func
            if isinstance(fn, ast.Name):
                if fn.id not in VM_BUILTINS and fn.id not in funcs:
                    errs.append(f"line {ln}: call to unknown function `{fn.id}`")
            elif isinstance(fn, ast.Attribute):
                ok = (isinstance(fn.value, ast.Name) and fn.value.id == "math" and fn.attr in MATH_ATTRS) \
                    or fn.attr == "get"
                if not ok:
                    errs.append(f"line {ln}: method call `.{fn.attr}()` unsupported (only d.get / math.*)")
            else:
                errs.append(f"line {ln}: indirect call unsupported")
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id == "math" and node.attr not in MATH_ATTRS:
            errs.append(f"line {ln}: math.{node.attr} not in VM builtins")
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            errs.append(f"line {ln}: slicing unsupported")
        if isinstance(node, ast.Constant) and isinstance(node.value, (bytes, complex)):
            errs.append(f"line {ln}: constant type {type(node.value).__name__} unsupported")
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if not isinstance(t, (ast.Name, ast.Subscript)):
                    errs.append(f"line {ln}: assignment target {type(t).__name__} unsupported")

    # undefined names per function (params + assigned locals + loop vars + globals + builtins)
    for fname, fn in funcs.items():
        local = {a.arg for a in fn.args.args}
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                local.add(n.id)
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                if n.id not in local and n.id not in globals_ and n.id not in VM_BUILTINS:
                    errs.append(f"line {n.lineno}: undefined name `{n.id}` in {fname}()")

    # recursion / call depth (max 16)
    graph = {k: {c.func.id for c in ast.walk(v) if isinstance(c, ast.Call)
                 and isinstance(c.func, ast.Name) and c.func.id in funcs} for k, v in funcs.items()}

    def depth(f, seen):
        if f in seen:
            errs.append(f"recursion via {' -> '.join(seen + [f])}")
            return 99
        return 1 + max([depth(g, seen + [f]) for g in graph[f]] or [0])
    d = depth(entry, []) if entry in funcs else 0
    if d > 16:
        errs.append(f"call depth {d} > 16")
    return errs, {"source_bytes": len(raw), "functions": sorted(funcs), "call_depth": d}


def coll_max(obj):
    if isinstance(obj, (list, dict)):
        vals = obj.values() if isinstance(obj, dict) else obj
        return max([len(obj)] + [coll_max(v) for v in vals])
    return 0


def dynamic_lint(path, seeds):
    import random
    from ascent_sim import make_sim

    errs = []
    worst = {"ops_step": 0, "ops_flight": 0, "mem_bytes": 0, "coll": 0}
    for seed in seeds:
        shear = 0.0 if seed is None else random.Random(seed * 7919).uniform(0.0, 45.0)
        sim = make_sim(path, seed=seed, live_shear=shear)
        inner = sim.ctrl
        counter = {"n": 0, "flight": 0, "max": 0}
        code_files = {os.path.abspath(path)}

        def tracer(frame, event, arg, code_files=code_files, counter=counter):
            if os.path.abspath(frame.f_code.co_filename) in code_files:
                frame.f_trace_opcodes = True
                if event == "opcode":
                    counter["n"] += 1
                return tracer
            return None

        def wrapped(telem, mem, inner=inner, counter=counter):
            counter["n"] = 0
            sys.settrace(tracer)
            try:
                out = inner(telem, mem)
            finally:
                sys.settrace(None)
            counter["flight"] += counter["n"]
            counter["max"] = max(counter["max"], counter["n"])
            worst["mem_bytes"] = max(worst["mem_bytes"], len(json.dumps(mem)))
            worst["coll"] = max(worst["coll"], coll_max(mem), coll_max(out))
            return out
        sim.ctrl = wrapped
        res = sim.run()
        if res["outcome"] != "success":
            errs.append(f"seed {seed}: flight {res['outcome']} ({res['diagnostic']})")
        worst["ops_step"] = max(worst["ops_step"], counter["max"])
        worst["ops_flight"] = max(worst["ops_flight"], counter["flight"])
    if worst["ops_step"] > MAX_OPS_STEP:
        errs.append(f"ops/step {worst['ops_step']} > {MAX_OPS_STEP}")
    if worst["ops_flight"] > MAX_OPS_FLIGHT:
        errs.append(f"ops/flight {worst['ops_flight']} > {MAX_OPS_FLIGHT}")
    if worst["mem_bytes"] > MAX_MEM:
        errs.append(f"mem {worst['mem_bytes']} B > {MAX_MEM} B")
    if worst["coll"] > MAX_COLL:
        errs.append(f"collection length {worst['coll']} > {MAX_COLL}")
    return errs, worst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("controller")
    ap.add_argument("--static", action="store_true")
    ap.add_argument("--entry", default="step", help="step (flight) or step_site (site autonomy)")
    a = ap.parse_args()
    if a.entry == "step_site":
        a.static = True   # dynamic budget run is flight-only; see tools/site_check.py
    errs, info = static_lint(a.controller, a.entry)
    print("static:", json.dumps(info))
    if not errs and not a.static:
        derrs, worst = dynamic_lint(a.controller, [None, 1000, 1001, 1002, 1003])
        errs += derrs
        print(f"dynamic (bytecode-op proxy): max ops/step {worst['ops_step']} / {MAX_OPS_STEP}, "
              f"max ops/flight {worst['ops_flight']} / {MAX_OPS_FLIGHT}, "
              f"max mem {worst['mem_bytes']} B / {MAX_MEM}, max collection {worst['coll']} / {MAX_COLL}")
    for e in errs:
        print("ERROR", e)
    print("PASS" if not errs else f"FAIL ({len(errs)} issue(s))")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
