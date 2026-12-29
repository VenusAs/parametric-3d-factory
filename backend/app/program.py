"""Small, auditable Python language for a CadQuery part. Run ONLY in the kernel jail."""

from __future__ import annotations

import ast
import io
import math
import re
from types import SimpleNamespace

import cadquery as cq

from .audit import check_design

MAX_SOURCE = 32_768
MAX_PARAMS = 32
MAX_BREP = 36 << 20
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,47}")
MATH = "pi tau e sqrt cos sin tan acos asin atan atan2 radians degrees floor ceil hypot fabs log exp copysign pow isclose".split()
CAD = "Workplane Vector Plane Location Solid Shape Edge Wire Face Compound Sketch Matrix".split()
METHODS = set(
    """
box cylinder sphere wedge cone circle ellipse rect polygon slot2D pushPoints
polarArray rarray eachpoint moveTo move lineTo line vLine hLine vLineTo hLineTo
polarLine polarLineTo polyline spline splineApprox parametricCurve bezier tangentArcPoint
threePointArc radiusArc sagittaArc arc ellipseArc close mirrorX mirrorY offset2D
extrude cutThruAll cutBlind revolve sweep twistExtrude loft interpPlate hole cboreHole
cskHole shell fillet chamfer clean split combine cut union intersect fuse add
workplane workplaneFromTagged transformed translate rotate rotateAboutCenter mirror
center centerOfBoundBox tag toPending end newObject copy val vals size item first last all
vertices edges wires faces shells solids compounds ancestors siblings largestDimension
toTuple toPnt toDir Center CenterOfBoundBox Area Volume Length BoundingBox
x y z xlen ylen zlen xmin xmax ymin ymax zmin zmax positionAt tangentAt normalAt
normalized multiply dot cross projectToPlane isValid Solids Faces Edges Wires outerWire
makeBox makeCone makeCylinder makeSphere makeTorus makeLine makePolygon makeCircle
makeThreePointArc makeSpline makeHelix makeLoft makePlane makeCompound assembleEdges
makeFromWires extrudeLinear extrudeLinearWithRotation assemble consolidateWires
sketch finalize placeSketch segment hull reset select delete trim face distribute
append extend reverse count index get items keys values
""".split()
) | set(MATH + CAD)
BUILTINS = {
    f.__name__: f
    for f in (
        abs,
        min,
        max,
        round,
        int,
        float,
        bool,
        range,
        enumerate,
        zip,
        len,
        sum,
        list,
        tuple,
        dict,
        reversed,
        sorted,
        all,
        any,
        pow,
        slice,
    )
}
NODES = (
    ast.Module,
    ast.Expr,
    ast.Assign,
    ast.AugAssign,
    ast.FunctionDef,
    ast.Return,
    ast.arguments,
    ast.arg,
    ast.If,
    ast.IfExp,
    ast.For,
    ast.Break,
    ast.Continue,
    ast.Pass,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Slice,
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Subscript,
    ast.Attribute,
    ast.Call,
    ast.keyword,
    ast.ListComp,
    ast.GeneratorExp,
    ast.comprehension,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.FloorDiv,
    ast.Not,
    ast.And,
    ast.Or,
    ast.USub,
    ast.UAdd,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.Is,
    ast.IsNot,
    ast.In,
    ast.NotIn,
    ast.Starred,
)


def is_count(key: str) -> bool:
    return (
        key.lower().startswith("num_")
        or key.lower().endswith(("_count", "_num"))
        or key.lower() in {"count", "n", "teeth", "sides"}
    )


class ProgramError(ValueError):
    pass


def validate_values(values: dict) -> None:
    if not isinstance(values, dict) or not 1 <= len(values) <= MAX_PARAMS:
        raise ProgramError(f"PARAMS must have 1..{MAX_PARAMS} literal numeric or boolean fields")
    for key, value in values.items():
        if not isinstance(key, str) or not IDENTIFIER.fullmatch(key):
            raise ProgramError(f"Invalid parameter name {key!r}. Use snake_case.")
        if type(value) not in (bool, int, float) or not (-10000 <= value <= 10000):
            raise ProgramError(f"Invalid value for {key}. Expected finite mm, degrees, count or bool.")


def check(tree: ast.Module, header: ast.Assign):
    funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    for index, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", "?")
        if index > 6000 or not isinstance(node, NODES):
            raise ProgramError(f"Line {line}: unsupported syntax {type(node).__name__}")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (str, bytes)) and len(node.value) > 2048:
                raise ProgramError("String literal too long")
        if isinstance(node, ast.Attribute):
            if node.attr not in METHODS or not isinstance(node.ctx, ast.Load):
                raise ProgramError(f"Line {line}: .{node.attr} is not available in the CAD sandbox")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Lambda):
                raise ProgramError(f"Line {node.func.lineno}: unsupported syntax Lambda")
            if isinstance(node.func, ast.Name):
                if node.func.id not in BUILTINS and node.func.id not in funcs:
                    raise ProgramError(f"Line {line}: calling {node.func.id} is not supported")
            elif not isinstance(node.func, ast.Attribute):
                raise ProgramError(f"Line {line}: indirect calls are not supported")
        if isinstance(node, ast.FunctionDef):
            if (
                node.decorator_list
                or node.returns
                or node.name.startswith("_")
                or node.name in {"cq", "math", "PARAMS"}
            ):
                raise ProgramError(f"Line {line}: use plain helper functions")
        if isinstance(node, ast.arg) and (
            node.annotation or node.arg.startswith("_") or node.arg in {"cq", "math", "PARAMS"}
        ):
            raise ProgramError(f"Line {line}: invalid function argument")
        if isinstance(node, ast.keyword) and (not node.arg or node.arg.startswith("_")):
            raise ProgramError(f"Line {line}: unsupported keyword")
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            raise ProgramError(f"Line {line}: do not mutate containers or PARAMS")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") and node.id != "_":
                raise ProgramError(
                    f"Line {line}: private names are forbidden: {node.id[:64]!r}. "
                    "Use ordinary local identifiers beginning with a letter."
                )
            if (
                isinstance(node.ctx, ast.Store)
                and node.id in {"cq", "math", "PARAMS"}
                and node is not header.targets[0]
            ):
                raise ProgramError(f"Line {line}: reserved name {node.id}")


def render_header(values: dict) -> str:
    return "PARAMS = {\n" + "".join(f'    "{key}": {value!r},\n' for key, value in values.items()) + "}"


def normalize_output(source: str, tree: ast.Module) -> str:
    """Translate a single terminal CQ-editor display marker into the output name.

    Only a standalone reference to an assigned variable can mark the output.
    Never execute a display function, evaluate a display argument or discard
    an ambiguous second output. All other syntax still goes through check().
    """
    if not tree.body or not isinstance(end := tree.body[-1], ast.Expr) or end.col_offset != 0:
        return source
    call = end.value
    if not (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "show_object"
        and len(call.args) == 1
        and not call.keywords
        and isinstance(arg := call.args[0], ast.Name)
        and IDENTIFIER.fullmatch(arg.id)
    ):
        return source
    assigned = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    if arg.id not in assigned or "show_object" in assigned or (arg.id != "result" and "result" in assigned):
        return source
    if any(isinstance(n, ast.FunctionDef) and n.name == "show_object" for n in ast.walk(tree)):
        return source
    lines = source.split("\n")
    lines[end.lineno - 1 : end.end_lineno] = [] if arg.id == "result" else [f"result = {arg.id}"]
    return "\n".join(lines)


def parse(source: str, overrides: dict, expected: dict | None = None):
    if not isinstance(source, str) or len(source) > MAX_SOURCE:
        raise ProgramError("Missing or oversized CadQuery script")
    # Keep leading blank lines. Diagnostics refer to the submitted editor text.
    source = source.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"
    tree = ast.parse(source, filename="part.py")
    normalized = normalize_output(source, tree)
    if normalized != source:
        source = normalized
        tree = ast.parse(source, filename="part.py")
    # Imports are declarations only. No generated code gets an import hook.
    body = []
    for n in tree.body:
        if isinstance(n, ast.Import):
            for alias in n.names:
                if (alias.name, alias.asname) not in {("cadquery", "cq"), ("math", None)}:
                    raise ProgramError("Only import cadquery as cq and import math are allowed")
        elif (
            isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
        ):
            continue
        else:
            body.append(n)
    tree.body = body
    if (
        not body
        or not isinstance(h := body[0], ast.Assign)
        or len(h.targets) != 1
        or not isinstance(h.targets[0], ast.Name)
        or h.targets[0].id != "PARAMS"
        or not isinstance(h.value, ast.Dict)
    ):
        raise ProgramError("First assignment must be PARAMS = {...} with literal values")
    check(tree, h)
    try:
        params = ast.literal_eval(h.value)
    except (ValueError, TypeError, SyntaxError) as error:
        raise ProgramError(
            "PARAMS must contain literal numbers or booleans only. "
            "Move arithmetic, variables and derived dimensions below the dictionary."
        ) from error
    validate_values(params)
    if len(params) != len(h.value.keys):
        raise ProgramError("Duplicate PARAMS keys")
    if expected is not None:
        validate_values(expected)
        if set(params) != set(expected):
            raise ProgramError(f"Use exactly these engineering parameters: {render_header(expected)}")
        # The spec, including mm conversions, is authoritative over a second model response.
        params = dict(expected)
    validate_values(overrides or params)
    for key, value in overrides.items():
        if key not in params or (type(value) is bool) != (type(params[key]) is bool):
            raise ProgramError(f"Unknown parameter or wrong type for {key}")
        params[key] = value
    for key, value in params.items():
        if is_count(key):
            if type(value) is bool or int(value) != value or not 0 <= value <= 500:
                raise ProgramError(f"{key} must be an integer in 0..500")
            params[key] = int(value)
    validate_values(params)
    if not any(
        isinstance(n, ast.Name) and n.id == "PARAMS" and isinstance(n.ctx, ast.Load) for n in ast.walk(tree)
    ):
        raise ProgramError("The model must read PARAMS, not fixed geometry")
    if issues := check_design(body[1:], params):
        raise ProgramError(" ".join(issues))
    # AST columns are UTF-8 byte offsets. Replace just the dictionary, never
    # assignments following it on the same line or a trailing comment.
    lines = source.encode().split(b"\n")
    value = h.value
    prefix = lines[value.lineno - 1][: value.col_offset]
    suffix = lines[value.end_lineno - 1][value.end_col_offset :]
    literal = render_header(params).split(" = ", 1)[1].encode()
    lines[value.lineno - 1 : value.end_lineno] = [prefix + literal + suffix]
    code = b"\n".join(lines).decode()
    if not any(
        isinstance(n, ast.Import) and any(a.name == "cadquery" for a in n.names)
        for n in ast.parse(code).body
    ):
        code = "import cadquery as cq\n" + code
    if "math." in code and not any(
        isinstance(n, ast.Import) and any(a.name == "math" for a in n.names) for n in ast.parse(code).body
    ):
        code = "import math\n" + code
    # Validate the canonical export separately. Running that reformatted tree
    # would shift part.py frames by the injected imports and dictionary rows.
    final = ast.parse(code, filename="part.py")
    final.body = [n for n in final.body if not isinstance(n, ast.Import)]
    new_header = next(n for n in final.body if isinstance(n, ast.Assign))
    check(final, new_header)
    # Both trees passed the same allowlist. Only transplant the validated
    # parameter literal, keeping the original locations of every operation.
    h.value = new_header.value
    return code, params, tree


def describe_solids(solids: list) -> str:
    """Report separated bodies to the modeller before re-centering the result."""
    rows = []
    for i, solid in enumerate(solids[:10], start=1):
        b = solid.BoundingBox()
        rows.append(
            f"{i}. X[{b.xmin:.5g},{b.xmax:.5g}] Y[{b.ymin:.5g},{b.ymax:.5g}] Z[{b.zmin:.5g},{b.zmax:.5g}]"
        )
    if not rows:
        return ""
    return "Actual component bounds (mm) in script coordinates:\n" + "\n".join(rows) + "\n"


def evaluate(payload: dict, validated: dict | None = None) -> tuple[dict, bytes]:
    code, params, tree = parse(payload["code"], payload.get("params", {}), payload.get("expected"))
    if validated is not None:
        validated["params"] = params
        # Tunings start from the exported, normalized parent. For recovery
        # keep the checked header with the values that actually failed.
        if payload.get("params"):
            validated["source"] = code
    scope = {
        "__builtins__": BUILTINS,
        "cq": SimpleNamespace(**{k: getattr(cq, k) for k in CAD}),
        "math": SimpleNamespace(**{k: getattr(math, k) for k in MATH}),
    }
    exec(compile(tree, "part.py", "exec"), scope, scope)
    obj = scope.get("result")
    if isinstance(obj, cq.Workplane):
        values = obj.vals()
    elif isinstance(obj, cq.Shape):
        values = [obj]
    else:
        raise ProgramError("Assign the final cq.Workplane or cq.Shape to result")
    if not values or any(not isinstance(v, cq.Shape) for v in values):
        raise ProgramError("Expected a solid result, received empty geometry or points")
    solids = [s for v in values for s in v.Solids()]
    if len(solids) != 1 or len(values) != 1:
        raise ProgramError(
            describe_solids(solids)
            + f"Expected one fused solid. Found {len(solids)} solids. Overlap components, then union."
        )
    if len(values[0].Faces()) != len(solids[0].Faces()) or not values[0].isValid():
        raise ProgramError(
            "OCCT B-Rep check failed. Remove detached surfaces, check booleans and fillet radii."
        )
    solid = solids[0]
    if solid.Volume() <= 0 or len(solid.Faces()) > 8000:
        raise ProgramError("Invalid volume or excessive B-Rep face count")
    stream = io.BytesIO()
    solid.exportBin(stream)
    if not 16 < stream.tell() <= MAX_BREP:
        raise ProgramError("B-Rep data out of bounds")
    return {"code": code, "params": params}, stream.getvalue()
