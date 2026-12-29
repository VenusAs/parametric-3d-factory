"""Load-bearing intent and measured DFM risk. Never infer a load rating from wall thickness."""

import re
import unicodedata
from math import ceil

from .units import measures

WALL_LIMIT = 1.2  # mm, the existing DFM sampling threshold, not a material strength
THIN = re.compile(
    r"薄如(?:蝉翼|纸)|蝉翼般|纸片般|薄得像(?:蝉翼|纸)|超薄|极薄|薄壁|尽量薄|越薄越好|很薄|轻薄|"
    r"paper[- ]?thin|ultra[- ]?thin|thin[- ]?wall|as thin as",
    re.I,
)
LOAD = re.compile(
    r"挂重|吊重|挂载|重物|重载|承重|承载|负重|负载|载荷|挂(?:住|上|起|着)?\s*\d|"
    r"承受\s*\d+\s*(?:N\b|牛顿)|heavy|load[- ]?bearing|support\s+(?:a\s+)?\d|hold\s+\d",
    re.I,
)
HOOK = re.compile(r"挂钩|吊钩|\bhooks?\b", re.I)
NEGATED = re.compile(
    r"(?:不需要|无需|不用|不|非)(?:能|用来)?(?:承重|负重|挂重物|承载|挂载|承受载荷)|non[- ]?load[- ]?bearing",
    re.I,
)


def request_risk(prompt: str) -> tuple[bool, bool]:
    text, negations = NEGATED.subn("", unicodedata.normalize("NFKC", prompt))
    thin = bool(THIN.search(text))
    loaded = bool(LOAD.search(text) or (not negations and HOOK.search(text)))
    for size in measures(text):
        if size.unit == "kg" and size.value > 0:
            loaded = loaded or bool(re.search(r"挂|吊|扛|承|hold|carry|load|support", text, re.I))
        if size.unit == "mm" and 0 < size.value <= WALL_LIMIT:
            limit = re.search(
                r"(?:壁厚|底厚|厚度?|thickness|wall)\s*(小于|低于|不足|不超过|至多|最多|less than|under|below|<=?|≤)?$",
                size.left,
            )
            if size.value < WALL_LIMIT:
                thin |= bool(limit or re.match(r"^(?:厚|薄|thick|wall)", size.right))
            elif limit and limit[1] in {"小于", "低于", "不足", "less than", "under", "below", "<"}:
                thin = True
    return thin, loaded


def declared_load(prompt: str) -> float | None:
    """No provider-suggested mass, part weight, or ambiguous range is a design load."""
    text = NEGATED.sub("", unicodedata.normalize("NFKC", prompt))
    masses = [
        m
        for m in measures(text)
        if m.unit == "kg" and not re.search(r"自重$|(?:part|own) (?:mass|weight)$", m.left, re.I)
    ]
    if len(masses) != 1 or not 0 < masses[0].value <= 5000:
        return None
    mass = masses[0]
    # Neither a per-item mass nor a multiplier defines an unambiguous total load.
    if re.match(r"^(?:[×x*]\s*\d|每(?:个|件)|each\b|per\b)", mass.right, re.I) or re.search(
        r"[\d.]\s*(?:[×x*]|个|件|只)$", mass.left, re.I
    ):
        return None
    if re.search(
        r"(?:吊|挂|承重|承受|承载|负重|负载|载荷|挂载|load|hold|carry|support)(?:起|住|着|上|可达|能力|重量|重物|重|of)?\s*$",
        mass.left,
        re.I,
    ) or re.match(r"^(?:重物|载荷|负载|承重|负重|load\b)", mass.right, re.I):
        return mass.value
    return None


HOOK_LABELS = {
    "width_mm": "宽度",
    "height_mm": "背板总高",
    "opening_mm": "开口净距",
    "wall_thickness_mm": "壁厚",
    "lip_rise_mm": "挡边上翘高度",
}
HOOK_KEYS = tuple(HOOK_LABELS)


def plain_hook(prompt: str) -> bool:
    """Only infer a hook if a bare hanging request leaves the object unspecified.

    Keep other part names and custom features on the general design path.
    """
    if not all(request_risk(prompt)):
        return False
    text = unicodedata.normalize("NFKC", prompt).lower()
    if not re.search(r"挂重物|挂载重物|挂钩|吊钩|吊重物|\bhook\b|hang heavy", text):
        return False
    rest = re.sub(
        r"请|帮我|制作|设计|做|建模|生成|一个|一种|个|的|要|能|可|同时|却|还|又|但|并且|且|用于|可以|"
        r"挂载重物|挂重物|挂钩|吊钩|吊重物|承重|负重|重载|"
        r"\b(?:make|a|an|me|design|hook|to|that|can|but|hang|heavy|loads?|objects?|load-bearing)\b|"
        r"[\s.,!?，。！？、]+",
        "",
        THIN.sub("", text),
    )
    return not rest


def check_hook_controls(params: dict) -> None:
    if set(params) != set(HOOK_KEYS) or any(type(v) is bool or v <= 0 for v in params.values()):
        raise ValueError(f"Use only these five positive dimensions in mm: {', '.join(HOOK_KEYS)}.")
    if params["height_mm"] <= params["wall_thickness_mm"] + params["lip_rise_mm"]:
        raise ValueError("height_mm must exceed wall_thickness_mm plus lip_rise_mm.")


def preserve_fit(spec: dict, previous: dict | None, *, thicken: bool) -> None:
    """Keep functional dimensions from the parent. Record any intervention."""
    params = spec["params"]

    def revise(key, value, source):
        before = params.get(key)
        if before == value and (type(before) is bool) == (type(value) is bool):
            return
        spec.setdefault("corrections", []).append(
            {"parameter": key, "from": before, "to": value, "source": source}
        )
        params[key] = value

    if previous:
        parent = previous["spec"]
        for key, value in parent["params"].items():
            retain_hook = set(parent["params"]) == set(HOOK_KEYS) and key != "wall_thickness_mm"
            if (
                retain_hook
                or type(value) is bool
                or re.search(
                    r"(?:desk|table|board).*thick|(?:^|_)(?:gap|opening|clearance|count|spacing|pitch|diameter|bore)(?:_mm)?$",
                    key,
                )
            ):
                revise(key, value, "保留原版装配尺寸与功能")
                if key in parent["labels"]:
                    spec["labels"][key] = parent["labels"][key]
    if thicken:
        before = previous["issues"].get("min_wall_mm") if previous else None
        # A 0.4 mm design allowance above the screening limit or prior minimum.
        # The actual minimum is always measured again on the exported geometry.
        target = round(ceil(max(WALL_LIMIT, before or 0.0) * 10) / 10 + 0.4, 1)
        for key, value in params.items():
            if (
                re.fullmatch(r"(?:(?:wall|base|bottom|arm|hook)_)?thickness_mm|wall_mm", key)
                and type(value) is not bool
                and value < target
            ):
                revise(key, target, "加强时给最薄截面预留 0.4 mm 余量")
    if len(params) > 32:
        raise ValueError("Preserve fit dimensions and remove new controls beyond the limit of 32.")


def assess(prompt: str, spec: dict, wall: dict, reinforced: bool) -> dict:
    thin, loaded = request_risk(prompt)
    loaded |= bool(spec.get("load_kg"))
    conflict = thin and loaded
    unmeasured = not wall["sample_count"] or wall["min_mm"] is None
    if loaded and (wall["thin"] or (conflict and not reinforced)):
        level = "high"
    elif loaded or wall["thin"] or unmeasured:
        level = "review"
    else:
        level = "none"
    return {
        "level": level,
        "thin_load_conflict": conflict,
        "load_requested": loaded,
        "reinforcement_requested": reinforced,
        "load_kg": spec.get("load_kg"),
        "measured_min_mm": wall["min_mm"],
        "sample_count": wall["sample_count"],
        "screen_mm": wall["threshold_mm"],
    }


def reinforcement_issue(wall: dict, previous: dict | None) -> str | None:
    """A thickening request cannot succeed with missing or still-thin wall samples."""
    if not wall["sample_count"] or wall["min_mm"] is None:
        return "Wall thickness could not be sampled. Use parallel faces for the load-bearing section."
    if wall["thin"]:
        return (
            f"Measured minimum wall is still {wall['min_mm']} mm, below {wall['threshold_mm']} mm. "
            "Thicken all load-bearing walls and narrow sections, keeping fit clearances unchanged."
        )
    if previous and previous["issues"].get("min_wall_mm") is not None:
        before = previous["issues"]["min_wall_mm"]
        # A load-driven revision may reduce stress by adding ribs while the
        # measured minimum stays on an unrelated feature of the part.
        must_thicken = not previous["issues"].get("load_check") or previous["issues"].get("thin_walls")
        if must_thicken and wall["min_mm"] <= before:
            return f"Measured minimum wall must increase beyond {before} mm. Thicken the weakest section."
    return None


def overhang_issue(dfm: dict, previous: dict) -> str | None:
    """A larger surface area alone cannot count as a reduction in support demand."""
    old = previous["issues"]
    if not old.get("severe_overhang"):
        return None
    new = dfm["overhang"]
    if new["area_pct"] >= old["overhang_area_pct"] or new["area_mm2"] >= old["overhang_area_mm2"]:
        return (
            f"Unsupported area must fall below {old['overhang_area_mm2']} mm² and "
            f"{old['overhang_area_pct']}%. Measured {new['area_mm2']} mm² ({new['area_pct']}%). "
            "Replace unsupported downward faces with self-supporting slopes or gussets."
        )
    if dfm["wall"]["thin"] or not dfm["wall"]["sample_count"]:
        return "New design introduces thin or unmeasurable walls. Preserve printable wall thickness."
    return None
