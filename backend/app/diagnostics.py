"""Extract bounded, non-design diagnostics for logs and the repair prompt.

Never send arbitrary exception text, program identifiers, source or dimensions
to the shared service log. Only fixed categories and part.py locations leave
the user's session.
"""

import re
from types import TracebackType

_FRAME = re.compile(r'(?m)^\s*File "part\.py", line ([1-9]\d{0,4})\b')
_CHECK = re.compile(r"\bLine ([1-9]\d{0,4}): ")
_OPERATIONS = re.compile(
    r'(?m)^\s*File "(?!part\.py")[^"]+", line \d+, in '
    r"(fillet|chamfer|cut|union|fuse|shell|loft|sweep|extrude|revolve|makeBox)\b"
)


def script_lines(trace: str) -> list[int]:
    """Runtime frames use part.py. The AST safety and design checks use Line N."""
    locations = _FRAME.findall(trace)
    if not locations and "ProgramError:" in trace:
        locations = _CHECK.findall(trace.split("ProgramError:", 1)[1])
    return list(dict.fromkeys(map(int, locations)))[:12]


def service_frames(tb: TracebackType | None) -> str:
    """Locate unhandled service faults without exception text or locals."""
    positions = []
    while tb:
        module = tb.tb_frame.f_globals.get("__name__")
        if isinstance(module, str) and re.fullmatch(r"app\.[a-z_]{1,32}", module):
            positions.append(f"{module}:{tb.tb_lineno}")
        tb = tb.tb_next
    return ",".join(positions[-8:]) or "-"


def category(trace: str, stage: int) -> str:
    if stage < 3:
        return "planning" if stage == 1 else "generation"
    if "OCCT evaluator exited" in trace or "CAD worker timed out or exited" in trace:
        return "kernel_exit"
    if "Expected one fused solid" in trace:
        return "solid_count"
    if "Unused PARAMS:" in trace:
        return "unused_parameter"
    if "in makeBox" in trace and "Standard_DomainError" in trace:
        return "box_dimensions"
    if "SyntaxError:" in trace or "IndentationError:" in trace:
        return "syntax"
    if "ProgramError:" in trace:
        if "CAD sandbox" in trace or "not supported" in trace or "unsupported syntax" in trace:
            return "unsupported_operation"
        if "PARAMS" in trace or "engineering parameters" in trace or "undeclared control" in trace:
            return "parameters"
        if "B-Rep" in trace:
            return "topology"
        return "program"
    if "STL contains self-intersecting faces" in trace:
        return "mesh_intersection"
    if re.search(r"self-interference|self-intersect|non-manifold|short edge|invalid B-Rep", trace, re.I):
        return "topology"
    if match := _OPERATIONS.search(trace):
        return match[1]
    for name in ("NameError", "AttributeError", "TypeError", "KeyError", "ValueError", "ZeroDivisionError"):
        if "\n" + name + ":" in trace:
            return name
    return "geometry" if stage == 3 else "inspection"


def diagnostic(trace: str, stage: int) -> dict:
    lines = script_lines(trace)
    return {"reason": category(trace, stage), "line": lines[-1] if lines else None}


def failing_statements(code: str, trace: str) -> list[str]:
    """Give the worker the relevant lines even for truncated or repeated programs."""
    rows = code.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [f"Line {n}: {rows[n - 1][:360]}" for n in script_lines(trace) if n <= len(rows)]
