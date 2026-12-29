"""Corroborate explicit dimensions without inventing geometry or resolving ambiguous ranges."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

UNITS = {
    "mm": ("mm", 1),
    "毫米": ("mm", 1),
    "cm": ("mm", 10),
    "厘米": ("mm", 10),
    "m": ("mm", 1000),
    "米": ("mm", 1000),
    "inch": ("mm", 25.4),
    "英寸": ("mm", 25.4),
    "deg": ("deg", 1),
    "°": ("deg", 1),
    "度": ("deg", 1),
    "kg": ("kg", 1),
    "公斤": ("kg", 1),
    "千克": ("kg", 1),
    "g": ("kg", 0.001),
    "克": ("kg", 0.001),
}
NUMBER = re.compile(
    r"(?<![\d.])([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*("
    + "|".join(sorted(UNITS, key=len, reverse=True))
    + r")(?![A-Za-z])",
    re.I,
)
# Longest matches win. Only use cues immediately adjacent to the stated number.
TERMS = {
    "height_mm": ["高度", "总高", "高", "height"],
    "length_mm": ["长度", "总长", "长", "length"],
    "width_mm": ["宽度", "总宽", "宽", "width"],
    "thickness_mm": ["厚度", "厚", "thickness"],
    "diameter_mm": ["直径", "直径为", "diameter", "φ", "ø"],
    "outer_diameter_mm": ["外径", "外直径", "outer diameter", "outside diameter"],
    "inner_diameter_mm": ["内径", "内直径", "inner diameter", "inside diameter"],
    "wall_thickness_mm": ["壁厚", "wall thickness"],
    "desk_thickness_mm": ["桌板厚度", "桌面厚度", "桌沿厚度", "desk thickness", "desktop thickness"],
    "base_thickness_mm": ["底厚", "底板厚", "底部厚度", "base thickness"],
    "bottom_thickness_mm": ["底厚", "底板厚", "底部厚度", "bottom thickness"],
    "tolerance_mm": ["装配间隙", "间隙", "公差", "tolerance", "clearance"],
    "twist_angle_deg": ["扭转", "扭转角", "扭转角度", "twist"],
    "load_kg": ["承重", "载荷", "负载", "重量", "load"],
}
DESK_WORDS = ("桌沿", "桌板", "桌面", "桌边", "desk", "desktop", "tabletop")

# A conservative count grammar. Do not treat a length, article, range, or
# unqualified number as a design feature. Canonical names are used only when
# the LLM failed to supply an equivalent control.
COUNT_WORDS = {"双": 2, "两": 2, "dual": 2, "double": 2}
COUNT_WORDS.update({s: i for i, s in enumerate("零一二三四五六七八九十")})
COUNT_WORDS.update(
    {s: i for i, s in enumerate("zero one two three four five six seven eight nine ten".split())}
)
FEATURES = {
    "hook": (
        "挂钩数量",
        r"(?:耳机|衣帽)?(?:挂钩|吊钩|钩子)|(?:headphone[- ]+)?hooks?\b",
        ("hook", "hanger"),
    ),
    "hole": (
        "孔数量",
        r"(?:螺栓|安装|螺丝|定位)?(?:通孔|圆孔|盲孔|孔)|(?:(?:bolt|mounting|through)[- ]+)?holes?\b",
        ("hole", "bolt", "bore"),
    ),
    "ridge": (
        "棱纹数量",
        r"棱纹|凸棱|肋条|齿峰|(?:ridges|flutes|ribs)\b",
        ("rib", "ridge", "groove", "flute", "tooth", "teeth", "peak", "point", "lobe"),
    ),
    "slot": (
        "槽数量",
        r"(?:走线|理线|[Uu]\s*形|条形)?槽|(?:cable[- ]+)?slots?\b",
        ("slot", "groove", "channel"),
    ),
    "leg": ("支脚数量", r"支脚|桌腿|支腿|legs?\b", ("leg", "foot", "feet")),
}
COUNTS = re.compile(
    r"(?<![\d.a-zA-Z一二三四五六七八九十百])"
    r"(?P<number>\d{1,3}|[二三四五六七八九]?十[一二三四五六七八九]?|" + "|".join(COUNT_WORDS) + r")"
    r"\s*(?:(?:-|个|只|根|道|条|枚|处)\s*)?"
    r"(?:(?:峰谷交替|星形|螺旋|均匀分布|横向贯通|直径\s*\d+(?:\.\d+)?\s*(?:mm|毫米))\s*(?:的\s*)?)?"
    + "(?:"
    + "|".join(f"(?P<{key}>{v[1]})" for key, v in FEATURES.items())
    + ")",
    re.I,
)


def feature_counts(prompt: str) -> dict[str, tuple[int, str]]:
    claimed = {}
    for hit in COUNTS.finditer(prompt):
        left = prompt[: hit.start()].rstrip().lower()
        right = prompt[hit.end() :].lstrip().lower()
        if re.search(r"(?:[~～−—至到或×\-]|至少|最多|不超过|\bor|\bto)$", left) or re.match(
            r"(?:或|到|至|[~～−—\-]|\bor\b|\bto\b)\s*[\d一二三四五六七八九十]", right
        ):
            continue
        num = hit["number"].lower()
        if num.isdecimal():
            value = int(num)
        elif "十" in num:
            tens, ones = num.split("十")
            value = 10 * COUNT_WORDS.get(tens, 1) + COUNT_WORDS.get(ones, 0)
        else:
            value = COUNT_WORDS[num]
        # Skip "一个" (which may simply qualify the entire part).
        if 2 <= value <= 500:
            claimed.setdefault(hit.lastgroup, []).append((value, hit.group()))
    result = {}
    for k, v in claimed.items():
        if len(v) == 1:
            result[k] = v[0]
        elif (
            len(v) == 2
            and v[0][0] == v[1][0] == 2
            and any(re.match(r"双|dual\b|double\b", item[1], re.I) for item in v)
            and not re.search(r"另|加上|再加|还有|额外|another|additional|extra|plus", prompt, re.I)
        ):
            # A name (e.g. "dual hook") followed by a description of both
            # features usually describes the same pair twice.
            result[k] = v[0]
    return result


def reconcile_counts(params, labels, notes, prompt):
    counts = feature_counts(prompt)
    for feature, (value, source) in counts.items():
        label, _, terms = FEATURES[feature]
        existing = []
        for key, old in params.items():
            words = {w.rstrip("s") for w in key.lower().split("_")}
            is_count = (
                key.endswith(("_count", "_num")) or key.startswith("num_") or key in {"teeth", "n", "count"}
            )
            if (
                is_count
                and type(old) is not bool
                and (words.intersection(terms) or (len(counts) == 1 and key in {"count", "n"}))
            ):
                existing.append(key)
        if len(existing) > 1:
            continue
        name = existing[0] if existing else f"{feature}_count"
        if name not in params and len(params) >= 32:
            continue
        if params.get(name) != value:
            notes.append({"parameter": name, "from": params.get(name), "to": value, "source": source})
            params[name] = value
        labels.setdefault(name, label)


@dataclass(frozen=True)
class Measure:
    value: float
    unit: str
    text: str
    left: str
    right: str


def measures(prompt: str) -> list[Measure]:
    values = []
    for m in NUMBER.finditer(prompt):
        unit, scale = UNITS[m.group(2).lower()]
        value = round(float(m.group(1)) * scale, 7)
        if abs(value) > 10000:
            continue
        before = prompt[: m.start()].lower().rstrip()
        after = prompt[m.end() :].lower().lstrip()
        if (
            re.search(r"[~～−—到至×x\-]$", before)
            or (before[-1:].isdigit() and m[1].startswith("-"))
            or re.match(r"^[~～−—到至×\-]\s*\d", after)
        ):
            continue
        left = re.sub(r"(?:约为|至少|为|约|是|=|:|：)\s*$", "", before).rstrip()
        right = after.removeprefix("的").strip()
        values.append(Measure(value, unit, m.group(), left, right))
    return values


def plain_annulus(prompt: str) -> dict[str, float] | None:
    """Recognize only an explicitly dimensioned, otherwise unqualified annulus.

    Leave split rings, secondary holes, edge treatments and requests with
    ambiguous units to the general workflow. Never supply a missing size.
    """
    text = unicodedata.normalize("NFKC", prompt).lower()
    if not re.search(r"垫圈|圆环|环形垫片|\b(?:washer|annulus)\b", text):
        return None
    rest = re.sub(
        r"请|帮我|制作|设计|做|建模|生成|一个|的|为|厚度?|外直?径|内直?径|同心|平垫圈|垫圈|圆环|环形垫片|"
        r"\b(?:make|a|an|me|create|design|washer|annulus|flat|concentric|with|and|of|"
        r"outside|inside|outer|inner|diameter|thickness|thick)\b|[\s.,!?，。！？、:=]+",
        "",
        NUMBER.sub(" ", text),
    )
    if rest:
        return None
    dims = {}
    for m in measures(text):
        left = m.left.removesuffix(" of").rstrip()
        roles = {
            k
            for k in ("outer_diameter_mm", "inner_diameter_mm", "thickness_mm")
            if any(left.endswith(t) or m.right.startswith(t) for t in TERMS[k])
            or (k == "thickness_mm" and m.right.startswith("thick"))
        }
        if len(roles) != 1 or m.unit != "mm" or m.value <= 0:
            return None
        key = roles.pop()
        if key in dims:
            return None
        dims[key] = m.value
    return dims if len(dims) == 3 else None


def explicit_fit(prompt: str) -> dict[str, tuple[float | bool, str]]:
    """Read explicit, unambiguous assembly controls, never infer a workpiece size."""
    if not re.search(r"桌夹|夹在|夹住|夹持|夹装|夹口|卡在|clamp|clip[- ]on", prompt, re.I):
        return {}
    if not re.search(r"桌|desk|tabletop", prompt, re.I):
        return {}
    found = {}
    thickness = []
    for m in measures(prompt):
        if m.unit != "mm" or m.value <= 0:
            continue
        if re.search(r"(?:至少|最多|不超过|[或至到]|\b(?:or|to|minimum|maximum))$", m.left) or re.match(
            r"^(?:或|以上|以下|or\b|to\b)", m.right
        ):
            continue
        named = re.search(
            r"(?:桌板|桌沿|桌面)(?:的)?厚(?:度)?$|\b(?:desk|desktop|tabletop) thickness$", m.left
        )
        adjoining = re.search(
            r"夹在$|夹住$|夹持$|夹装$|卡在$|适配$|适合$|给$|\b(?:for|on|onto|a|an)$", m.left
        ) and re.match(
            r"^(?:厚的?)?(?:桌板|桌沿|桌面|桌边)|^(?:thick[- ])?(?:desk|desktop|tabletop)\b", m.right
        )
        if named or adjoining:
            thickness.append(m)
    if len(thickness) == 1:
        m = thickness[0]
        found["desk_thickness_mm"] = (m.value, m.text)
    switch = re.search(
        r"(?:可关闭|可开关|可切换)(?:的)?(?:走线槽|理线槽)|(?:enabled|switchable) cable slot", prompt, re.I
    )
    if switch and not re.search(r"不需要|不要|默认关闭|默认禁用|without|disabled", prompt, re.I):
        found["cable_slot"] = (True, switch[0])
    return found


def reconcile(spec: dict, prompt: str, reinforce: bool = False) -> dict:
    """Correct only uniquely associated quantities. Keep an audit trail for the UI."""
    out = spec.copy()
    params = {}
    labels = {}
    notes = []
    # Fill missing unit suffixes only for dimensions already specified in
    # the provider contract (mm/deg). Never assume the units of arbitrary scalars.
    for original, value in spec["params"].items():
        k = original
        if type(value) is not bool:
            if re.search(
                r"(?:^|_)(?:width|length|thickness|distance|radius|depth|diameter|height|clearance|tolerance|spacing|offset)$",
                k,
            ):
                k += "_mm"
            elif re.search(r"(?:^|_)(?:angle|twist|rotation|tilt)$", k):
                k += "_deg"
        if k in spec["params"] or len(k) > 48:
            k = original
        if k != original:
            notes.append({"parameter": k, "from": original, "to": k, "source": "单位后缀"})
        params[k] = value
        if original in spec["labels"]:
            labels[k] = spec["labels"][original]
    for k in tuple(params):
        if len(params) < 2 or type(params[k]) is bool:
            continue
        if k in ("load_kg", "max_load_kg", "target_load_kg", "load_capacity_kg") and 0 <= params[k] <= 5000:
            if out.get("load_kg") is None:
                out["load_kg"] = params[k]
            del params[k]
        elif k == "tolerance_mm" and 0 <= params[k] <= 10:
            out["tolerance_mm"] = params.pop(k)
    out["params"] = params
    # Some local models use the translated captions twice. Never pair unrelated
    # dictionary entries based on insertion order.
    labels = {k: v for k, v in labels.items() if k in params and isinstance(v, str)}
    out["labels"] = labels
    reconcile_counts(params, labels, notes, prompt)
    for key, (value, source) in explicit_fit(prompt).items():
        if key in params or len(params) >= 32:
            continue
        if key == "desk_thickness_mm":
            if any(
                re.search(r"(?:desk|table|board).*thick", k, re.I)
                or re.fullmatch(r"(?:桌板|桌面|桌沿)厚(?:度)?", labels.get(k, ""))
                for k in params
            ):
                continue
            caption = "桌板厚度"
        else:
            if any(type(v) is bool and re.search(r"slot|cable|notch", k, re.I) for k, v in params.items()):
                continue
            caption = "走线槽"
        params[key] = value
        labels[key] = caption
        notes.append({"parameter": key, "from": None, "to": value, "source": source})
    candidates = measures(prompt)
    controls = [k for k, v in params.items() if type(v) is not bool]
    keys = controls + ["load_kg", "tolerance_mm"]
    claimed = {}
    for m in candidates:
        options = [k for k in keys if k.endswith("_" + m.unit)]
        scores = {}
        for k in options:
            terms = [*TERMS.get(k, []), labels.get(k, "").strip().lower()]
            if any(t in k for t in ("desk", "table")) and "thick" in k:
                terms += list(DESK_WORDS)
            score = max(
                (len(t) for t in terms if t and (m.left.endswith(t) or m.right.startswith(t))), default=0
            )
            if score:
                scores[k] = score
        if not scores and m.unit == "deg" and len(options) == 1:
            scores[options[0]] = 1
        if not scores:
            continue
        winners = [k for k, v in scores.items() if v == max(scores.values())]
        if len(winners) == 1:
            claimed.setdefault(winners[0], []).append(m)
    for key, quantities in claimed.items():
        if len(quantities) != 1:
            continue
        if (
            reinforce
            and re.search(r"wall|base|thickness|reinforce|fillet|chamfer", key)
            and not re.search(r"table|desk", key)
        ):
            continue
        m = quantities[0]
        if (
            key == "load_kg"
            and not 0 <= m.value <= 5000
            or key == "tolerance_mm"
            and not 0 <= m.value <= 10
        ):
            continue
        dest = out if key in {"load_kg", "tolerance_mm"} else params
        if dest.get(key) != m.value:
            notes.append({"parameter": key, "from": dest.get(key), "to": m.value, "source": m.text})
            dest[key] = m.value
    if notes:
        out["corrections"] = notes
    return out
