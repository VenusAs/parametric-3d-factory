"""Conservative static checks on the AST that has already passed the sandbox allowlist.

These diagnostics catch common cases where a valid solid would hide an ineffective
slider or an incorrect angle. They do not prove that a part matches its intended use.
"""

from __future__ import annotations

import ast
from collections import defaultdict


def used_parameters(body: list[ast.stmt]) -> set[str] | None:
    """Backward reachability through assignments, loops, helpers and guarded branches.

    Treat a whole control-flow statement as one block. When keys are looked up
    dynamically or PARAMS is passed to a function, do not infer that a key is unused.
    """
    dependencies: dict[str, set[str]] = defaultdict(set)
    reads: dict[str, set[str]] = defaultdict(set)
    for statement in body:
        items = list(ast.walk(statement))
        names = {n.id for n in items if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        controls = {
            n for n in items if isinstance(n, ast.Name) and n.id == "PARAMS" and isinstance(n.ctx, ast.Load)
        }
        direct = {
            n.value: n.slice.value
            for n in items
            if isinstance(n, ast.Subscript)
            and n.value in controls
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)
        }
        if controls != set(direct):
            return None
        writes = {n.id for n in items if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        writes.update(n.name for n in items if isinstance(n, ast.FunctionDef))
        # The supported Python subset permits mutation through list methods.
        writes.update(
            n.func.value.id
            for n in items
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.attr in {"append", "extend", "reverse"}
        )
        for name in writes:
            dependencies[name].update(names)
            reads[name].update(direct.values())
    reachable = {"result"}
    stack = ["result"]
    while stack:
        node = stack.pop()
        more = dependencies[node] - reachable
        reachable.update(more)
        stack.extend(more)
    return set().union(*(reads[n] for n in reachable))


def check_design(body: list[ast.stmt], params: dict) -> list[str]:
    problems = []
    used = used_parameters(body)
    if used is not None and (unused := set(params) - used):
        problems.append(
            "Unused PARAMS: "
            + ", ".join(sorted(unused))
            + ". Feed every control to result. A separate unused solid does not change result."
        )
    # Only flag unambiguous conversions, not trigonometric calculations inside profiles.
    radians = set()

    def in_radians(node):
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "radians"
        ) or (isinstance(node, ast.Name) and node.id in radians)

    for statement in body:
        for node in ast.walk(statement):
            if (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == "PARAMS"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
                and node.slice.value not in params
            ):
                problems.append(
                    f"Line {node.lineno}: undeclared control PARAMS[{node.slice.value!r}]. Read only the supplied keys."
                )
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            method = node.func.attr
            if method in {"move", "moveTo"} and (
                len(node.args) > 2 or any(isinstance(arg, (ast.Tuple, ast.List)) for arg in node.args)
            ):
                problems.append(
                    f"Line {node.lineno}: invalid arguments in {method}. Use two numeric XY offsets or translate((x,y,z)) after creating a solid."
                )
            index = {"twistExtrude": 1, "rotate": 2, "rotateAboutCenter": 1, "revolve": 0}.get(method)
            if index is None:
                continue
            angle = (
                node.args[index]
                if len(node.args) > index
                else next((kw.value for kw in node.keywords if kw.arg == "angleDegrees"), None)
            )
            if in_radians(angle):
                problems.append(
                    f"Line {node.lineno}: {method} expects degrees. Pass the _deg value directly without math.radians."
                )
        if isinstance(statement, ast.Assign):
            converted = in_radians(statement.value)
            for target in statement.targets:
                if isinstance(target, ast.Name):
                    if converted:
                        radians.add(target.id)
                    else:
                        radians.discard(target.id)
    return problems
