"""Dimensional acceptance checks for explicit, measurable requirements.

These probes only read the final STL. They cannot construct or repair a solid.
For ambiguous requests the unconditional manifold and DFM checks still apply.
"""

from __future__ import annotations

import re

import numpy as np
from trimesh import Trimesh

from .sandbox import GeometryFailure
from .strength import check_hook_controls, plain_hook
from .units import measures, plain_annulus


def criteria(intent: dict, params: dict) -> dict:
    """Select checks only where both the request and control names specify a feature."""
    text = intent.get("prompt", "").lower()
    if not text:
        return {}

    labels = intent.get("labels", {})

    def one(pattern: str, caption: str = ""):
        candidates = [
            v
            for k, v in params.items()
            if type(v) is not bool
            and v > 0
            and (
                re.fullmatch(pattern, k, re.I)
                or (caption and k.endswith("_mm") and re.fullmatch(caption, labels.get(k, "")))
            )
        ]
        return candidates[0] if len(candidates) == 1 else None

    plan = {}
    annulus = None if intent.get("visual") else plain_annulus(text)
    if annulus and set(annulus) == set(params):
        outside = params["outer_diameter_mm"]
        bore = params["inner_diameter_mm"]
        height = params["thickness_mm"]
        if not (outside > bore > 0 and height > 0):
            raise GeometryFailure("Expected positive thickness and outer diameter > inner diameter > 0.")
        plan.update(
            center_bore_mm=bore,
            outside_mm=outside,
            height_mm=height,
            annular_volume_mm3=float(np.pi * (outside**2 - bore**2) * height / 4),
        )
    if not intent.get("visual") and plain_hook(text):
        try:
            check_hook_controls(params)
        except ValueError as exc:
            raise GeometryFailure(str(exc)) from exc
        plan["hook"] = params
    base = one(r"(?:base|bottom|floor)(?:_thickness|_height|_thick)?_mm")
    if (
        base
        and re.search(r"笔筒|水杯|花瓶|敞口容器|pencil (?:cup|holder)|pen holder|vase", text)
        and not re.search(
            r"通孔|底孔|排水|漏水|镂空|无底|倾斜|隔板|分隔|分格|带柄|drain|hole|slant|partition|handle",
            text,
        )
    ):
        plan["floor_mm"] = base
        if height := one(r"(?:total_|overall_)?height_mm"):
            plan["height_mm"] = height
        outside = one(r"(?:(?:outer_)?diameter|od)_mm")
        groove = one(r"(?:groove|ridge|flute|rib|tooth|valley|notch)_depth_mm")
        wall = one(r"(?:.*_)?wall(?:_thickness|_thick)?_mm")
        if (
            outside
            and wall
            and re.search(r"(?:光滑|圆柱)(?:的)?(?:内腔|内壁)|内壁光滑|cylindrical (?:cavity|bore)", text)
            and not re.search(r"方形|矩形|锥|倾斜|把手|rectang|taper|square", text)
            and (groove or not re.search(r"棱纹|凹槽|沟槽|螺旋|groove|ridge|flute", text))
        ):
            plan["bore_mm"] = outside - 2 * (wall + (groove or 0))
    nominal = one(
        r"(?:desk|table|tabletop|desktop|board)(?:_edge)?_(?:thick|thickness)_mm",
        r"(?:桌板|桌沿|桌面)厚(?:度)?",
    )
    if (
        nominal
        and re.search(r"夹在|夹持|夹住|夹口|桌夹|夹紧|clamp|clip[- ]on", text)
        and re.search(r"桌|板|desk|table|board", text)
    ):
        plan["clear_gap_mm"] = nominal + intent.get("tolerance_mm", 0)
        # A U slot and a Z section can have the same measured gap. Enforce a
        # direction only if specified explicitly or in the model's design brief.
        mouth = re.search(r"(?:夹口|开口|夹爪|jaws?)\s*(?:面?朝|向|towards?)\s*([+-][xyz])", text)
        if mouth:
            plan["opens"] = mouth[1].upper()
        elif intent.get("orthogonal_grip"):
            plan["opens"] = "-Y"
        if intent.get("orthogonal_grip") and plan.get("opens") == "-Y":
            if bite := one(
                r"(?:jaw_|clamp_)?(?:bite|engagement|grip|hold)_depth_mm", r"(?:夹持|咬合|夹入)深度"
            ):
                plan["bite_depth_mm"] = bite
        # Only an explicit notch on the free edge of the upper jaw implies
        # this orientation. A side channel or a recessed groove can be valid.
        if (
            intent.get("orthogonal_grip")
            and plan.get("opens") == "-Y"
            and params.get("cable_slot") is True
            and re.search(r"上(?:夹)?爪.{0,6}(?:自由边|外缘|自由端)|upper jaw.{0,16}free edge", text)
            and re.search(r"走线槽|理线槽|cable (?:notch|slot)", text)
            and not re.search(
                r"(?:多|若干|[两二三四五六七八九]|[2-9])[个条]?(?:走线|理线)?槽|multiple cable", text
            )
        ):
            slot = {
                "centered": bool(
                    re.search(
                        r"(?:自由边|自由端|外缘)(?:的)?(?:中间|中点|正中)|cent(?:ered|red) notch", text
                    )
                )
            }
            widths = [
                m.value
                for m in measures(text)
                if m.unit == "mm" and m.left.endswith(("槽宽", "slot width"))
            ]
            width = one(r"(?:cable_)?(?:slot|notch)_width_mm")
            if width or len(widths) == 1:
                slot["width_mm"] = width or widths[0]
            depth = one(r"(?:cable_)?(?:slot|notch)_depth_mm")
            if not depth and re.search(
                r"槽深(?:等于|为|与)(?:一个)?壁厚|depth (?:of |equals )?one wall thickness", text
            ):
                depth = one(r"wall_thickness_mm")
            if depth:
                slot["depth_mm"] = depth
            if re.search(r"贯穿(?:整个)?(?:壁厚|上爪|上夹爪)|through the upper jaw", text):
                slot["through_mm"] = one(r"(?:upper_jaw|jaw)_thickness_mm") or one(r"wall_thickness_mm")
            plan["edge_slot"] = slot
        count = one(r"hooks?_count|num_hooks|hanger_count")
        width = one(r"(?:hook|arm|hanger)_width_mm")
        length = one(r"(?:hook|arm|hanger)_(?:length|depth)_mm")
        if (
            count
            and width
            and length
            and plan.get("opens") == "-Y"
            and (
                intent.get("orthogonal_grip") or re.search(r"(?:挂钩|支臂|hooks?|arms?).{0,6}\+\s*y", text)
            )
        ):
            plan.update(arm_count=int(count), arm_width_mm=width, arm_length_mm=length)
            plan["upturned"] = bool(
                intent.get("orthogonal_grip") or re.search(r"上翘|翘起|挡唇|upturned|retaining lip", text)
            )
            if count > 1 and (clear := one(r"(?:hook|arm|hanger)_(?:gap|clearance|net_spacing)_mm")):
                plan["arm_gap_mm"] = clear
            # "Lip height" can mean the total from the bed. Only interpret it
            # as a rise when the requirement gives a supporting surface datum.
            rise = one(r"(?:(?:hook|shelf|arm)_)?lip_rise_mm")
            if not rise and re.search(
                r"(?:上表面|顶面|臂面|承托面).{0,6}(?:加高|增高|高出)|高出.{0,4}(?:臂面|挂臂|承托面)|above the (?:arm|shelf)",
                text,
            ):
                rise = one(r"(?:(?:hook|shelf|arm)_)?lip_height_mm", r"(?:挡唇|挡边)高(?:度)?")
            if rise and plan["upturned"]:
                plan["lip_rise_mm"] = rise
    pitch = one(
        r"(?:(?:bolt_|hole_)?pitch_circle(?:_diameter)?|pitch_diameter|(?:division|bolt)_circle(?:_diameter)?|pcd)_mm"
    )
    count = one(r"(?:bolt_|mounting_|screw_)?holes?_count|bolt_count|num_(?:bolt_)?holes")
    stepped = re.search(
        r"沉孔|沉头|沉台|台阶孔|螺纹|长圆孔|锥孔|thread|counterbore|countersink|slotted|taper", text
    )
    if (
        re.search(r"圆形|圆环|圆盘|平垫圈|circular|washer|round (?:plate|disc|disk)", text)
        and not re.search(r"方形|矩形|偏心|侧翼|耳板|椭圆|缺口|开口|异形|eccentric|oval|notch|lobed", text)
        and not stepped
    ):
        central = one(r"(?:(?:center|central|centre)(?:_hole|_bore)?|inner|bore)_diameter_mm|id_mm")
        if central and re.search(
            r"中心(?:圆)?通孔|内径|中心贯穿|washer|cent(?:er|ral|re) (?:through )?(?:bore|hole)", text
        ):
            plan["center_bore_mm"] = central
            if outer := one(r"(?:outer_diameter|od)_mm"):
                plan["outside_mm"] = outer
            if thickness := one(r"(?:plate_|flange_|total_)?thickness_mm"):
                if not re.search(r"台阶|凸台|凸起|boss|hub|step", text):
                    plan["height_mm"] = thickness
    if (
        pitch
        and count
        and re.search(r"分度圆|螺栓圆|bolt circle|pitch circle|\bpcd\b", text)
        and re.search(r"通孔|through", text)
    ):
        plan["pitch_mm"] = pitch
        plan["through_holes"] = int(count)
        if re.search(r"均布|等分|等间距|均匀|equi(?:distant|spaced)|evenly|equally spaced", text):
            plan["uniform"] = True
        if not stepped:
            if diameter := one(r"(?:(?:mounting|bolt|screw)_)?hole_diameter_mm"):
                plan["fastener_mm"] = diameter
    return plan


def vertical_hits(mesh: Trimesh, xy: np.ndarray):
    origins = np.column_stack((xy, np.full(len(xy), mesh.bounds[1, 2] + 1.0)))
    directions = np.zeros_like(origins)
    directions[:, 2] = -1
    points, rays, _ = mesh.ray.intersects_location(origins, directions, multiple_hits=True)
    return points, rays


def jaw_overlap(mesh: Trimesh, bottom, top, gap_axis: int, expected: float) -> dict:
    """Measure the depth shared by opposing jaws opening along negative Y.

    Cast from the open gap inward until the stop. From immediately inside
    each jaw cast outward until its edge. Use the shorter of the two contact
    lengths per sample, so a longer lower jaw cannot hide a shortened upper.
    """

    def y_at(origins, sign):
        p, indices, _ = mesh.ray.intersects_location(
            origins, np.tile([0, sign, 0], (len(origins), 1)), multiple_hits=False
        )
        distance = np.full(len(origins), np.nan)
        if len(p):
            distance[indices] = p[:, 1]
        return distance

    inward = np.eye(3)[gap_axis] * 0.01
    back = y_at((bottom + top) / 2, 1)
    front = np.maximum(y_at(bottom - inward, -1), y_at(top + inward, -1))
    depth = back - front
    valid = depth[np.isfinite(depth) & (depth > 0)]
    if len(valid) < 3:
        raise GeometryFailure("Missing stop behind the jaw gap. Connect both jaws with a vertical spine.")
    measured = float(np.median(valid))
    if abs(measured - expected) > 0.1:
        raise GeometryFailure(
            f"Shared jaw depth is {measured:g} mm, expected {expected:g} mm. Both jaws must reach "
            "the same free edge. A notch should remove only a narrow section of that edge."
        )
    return {"bite_depth_mm": round(measured, 4), "bite_samples": len(valid)}


def gap_measurement(mesh: Trimesh, expected: float, opens: str | None = None, bite: float | None = None):
    """Find real open gaps between paired jaws, excluding sealed internal voids.

    Sample all three axis pairs. At a gap midpoint at least one perpendicular
    ray must escape to the exterior. This is a clearance probe, not a fit proof.
    """
    for axis in (2, 0, 1):
        if opens and "XYZ"[axis] == opens[1]:
            continue
        transverse = [i for i in range(3) if i != axis]
        u, v = np.meshgrid(np.linspace(0.025, 0.975, 27), np.linspace(0.025, 0.975, 27))
        origins = np.zeros((u.size, 3))
        origins[:, axis] = mesh.bounds[0, axis] - 1
        origins[:, transverse] = (
            mesh.bounds[0, transverse] + np.column_stack((u.ravel(), v.ravel())) * mesh.extents[transverse]
        )
        directions = np.zeros_like(origins)
        directions[:, axis] = 1
        loc, rays, _ = mesh.ray.intersects_location(origins, directions, multiple_hits=True)
        if not len(rays):
            continue
        order = np.lexsort((loc[:, axis], rays))
        loc, rays = loc[order], rays[order]
        begin = np.r_[True, rays[1:] != rays[:-1]]
        position = np.arange(len(rays))
        rank = position - np.maximum.accumulate(position * begin)
        distances = np.diff(loc[:, axis])
        hits = np.flatnonzero((rank[:-1] % 2 == 1) & ~begin[1:] & (np.abs(distances - expected) < 0.075))
        if not len(hits):
            continue
        midpoints = (loc[hits] + loc[hits + 1]) / 2
        escape = np.zeros(len(hits), dtype=bool)
        for side in transverse:
            for sign in ("-", "+"):
                if opens and sign + "XYZ"[side] != opens:
                    continue
                outward = np.eye(3)[side] * (1 if sign == "+" else -1)
                escape |= ~mesh.ray.intersects_any(midpoints, np.tile(outward, (len(hits), 1)))
        n = len(np.unique(rays[hits[escape]]))
        if n >= 3:
            depth = {}
            if bite and opens == "-Y":
                at = hits[escape]
                depth = jaw_overlap(mesh, loc[at], loc[at + 1], axis, bite)
            return {
                "gap_mm": round(float(np.median(distances[hits[escape]])), 4),
                "gap_axis": "XYZ"[axis],
                "gap_samples": n,
                **depth,
                **({"opens": opens} if opens else {}),
            }
    extra = ""
    if opens:
        extra = (
            f" The opening must be accessible from {opens}. Both jaws need the SAME footprint. "
            "Make the upper jaw a translated copy of the lower jaw, shifting only in the thickness direction."
        )
    raise GeometryFailure(
        f"No accessible jaw gap of {expected:g} mm was measured. Make the inside faces parallel. Leave the nominal thickness plus clearance between them, not between their centres."
        + extra
    )


def measure_arms(mesh: Trimesh, plan: dict) -> dict:
    """Measure distinct straight, horizontal arms pointing along +Y.

    Project the upper envelope onto a grid. Count separated runs across X
    in multiple sections, then compare each arm's tip and shelf elevations.
    """
    n = plan["arm_count"]
    width, length = plan["arm_width_mm"], plan["arm_length_mm"]
    columns = max(128, min(1800, int(np.ceil(mesh.extents[0] / 0.08))))
    dx = float(mesh.extents[0] / columns)
    x = mesh.bounds[0, 0] + (np.arange(columns) + 0.5) * dx
    fractions = np.r_[0.015, 0.04, 0.08, 0.13, 0.18, np.linspace(0.26, 0.82, 9)]
    y = mesh.bounds[1, 1] - fractions * length
    xx, yy = np.meshgrid(x, y)
    origins = np.column_stack((xx.ravel(), yy.ravel(), np.full(xx.size, mesh.bounds[1, 2] + 1)))
    hit, idx, _ = mesh.ray.intersects_location(
        origins, np.tile([0, 0, -1], (len(origins), 1)), multiple_hits=False
    )
    top = np.full(xx.size, np.nan)
    top[idx] = hit[:, 2]
    top = top.reshape(xx.shape)
    valid = []
    for row in range(5, len(y)):
        transitions = np.diff(np.r_[0, np.isfinite(top[row]).astype(int), 0])
        begins = np.flatnonzero(transitions == 1)
        ends = np.flatnonzero(transitions == -1)
        widths = (ends - begins) * dx
        if len(widths) == n and np.all(np.abs(widths - width) <= max(0.16, 2 * dx)):
            valid.append((row, widths, (begins + ends - 1) // 2, (begins[1:] - ends[:-1]) * dx))
    if len(valid) < 2:
        raise GeometryFailure(
            f"Could not measure {n} distinct arms of width {width:g} mm on the +Y side. "
            "Place separate parallel arms with empty space between them. Keep both jaws at negative Y."
        )
    row, widths, centers, gaps = valid[len(valid) // 2]
    result = {
        "arm_count": n,
        "arm_width_mm": round(float(np.median(widths)), 3),
        "arm_sections": len(valid),
    }
    if len(gaps):
        result["arm_gap_mm"] = round(float(np.min(gaps)), 3)
        if (expected := plan.get("arm_gap_mm")) and np.any(np.abs(gaps - expected) > max(0.16, 2 * dx)):
            raise GeometryFailure(
                f"The free space between adjacent arms must be {expected:g} mm. "
                f"Measured gaps are {np.round(gaps[:8], 3).tolist()} mm."
            )
    if plan.get("upturned"):
        tip = np.max(np.nan_to_num(top[:5, centers], nan=-np.inf), axis=0)
        rise = tip - top[row, centers]
        if np.any(rise < 0.2):
            raise GeometryFailure(
                "A load-bearing arm has no raised lip at its end. Its top Z coordinate must extend ABOVE "
                "the horizontal arm. Increase Z at each free end, not the arm's Y length."
            )
        result["lip_rise_mm"] = round(float(np.min(rise)), 3)
        if (expected := plan.get("lip_rise_mm")) and np.any(np.abs(rise - expected) > 0.1):
            raise GeometryFailure(
                f"Measured lip rise above the shelf is {np.round(rise[:8], 3).tolist()} mm. "
                f"Raise each tip {expected:g} mm ABOVE the upper surface of the arm. "
                "Keep the lip within the existing shelf length."
            )
    return result


def measure_bores(mesh: Trimesh, xy: np.ndarray, expected: float, label: str) -> float:
    """Verify complete clearance, then measure the bore relative to its intended centre.

    Rays along Z detect blocked openings. At mid-height the first intersections
    of rays in an XY fan must form a circle of the right diameter. Testing each
    radius independently catches an offset that opposite diameters would hide.
    """
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    top = np.column_stack((xy, np.full(len(xy), mesh.bounds[1, 2] + 1)))
    if mesh.ray.intersects_any(top, np.tile([0, 0, -1], (len(top), 1))).any():
        raise GeometryFailure(f"Blocked {label}. Cut the opening completely through the plate along Z.")
    angles = np.arange(24) * (2 * np.pi / 24) + 0.011
    dirs = np.tile(np.column_stack((np.cos(angles), np.sin(angles), np.zeros(24))), (len(xy), 1))
    origins = np.repeat(top, len(angles), axis=0)
    origins[:, 2] = mesh.bounds[:, 2].mean()
    locations, index, _ = mesh.ray.intersects_location(origins, dirs, multiple_hits=False)
    dia = 2 * np.linalg.norm(locations - origins[index], axis=1)
    if len(dia) != len(origins) or np.any(np.abs(dia - expected) > 0.16):
        raise GeometryFailure(
            f"Expected {label} diameter {expected:g} mm. Check the hole centres and cut the full diameter. "
            "Workplane.hole takes a diameter, Workplane.circle takes half that value."
        )
    return round(float(np.median(dia)), 4)


def measure_hook(mesh: Trimesh, dimensions: dict) -> dict:
    """Probe the exported solid on three cross sections, including the empty gap."""
    t = dimensions["wall_thickness_mm"]
    gap = dimensions["opening_mm"]
    lip = dimensions["lip_rise_mm"]
    width, height = dimensions["width_mm"], dimensions["height_mm"]
    goal = np.array([width, gap + 2 * t, height])
    if np.any(np.abs(mesh.extents - goal) > 0.08):
        raise GeometryFailure(
            f"Hook dimensions XYZ {mesh.extents.round(3).tolist()} mm, expected {goal.tolist()}. "
            "Width along X, Y depth equals opening plus two walls, back height along Z."
        )
    columns = width * np.array([0.17, 0.47, 0.83])
    rows = np.array([t / 2, t + gap * 0.1, t + gap * 0.51, t + gap * 0.92, gap + 1.5 * t])
    xx, yy = np.meshgrid(columns, rows)
    xy = np.column_stack((xx.ravel(), yy.ravel())) + mesh.bounds[0, :2]
    points, rays = vertical_hits(mesh, xy)
    if np.any(np.bincount(rays, minlength=len(xy)) != 2):
        raise GeometryFailure("Missing or blocked hook shelf. Use one continuous open J profile.")
    top = np.full(len(xy), -np.inf)
    np.maximum.at(top, rays, points[:, 2] - mesh.bounds[0, 2])
    top = top.reshape(xx.shape)
    expected = np.array([height, t, t, t, t + lip])
    origins = np.column_stack((columns, np.full(3, -1.0), np.full(3, t + lip * 0.63))) + mesh.bounds[0]
    hit, idx, _ = mesh.ray.intersects_location(origins, np.tile([0, 1, 0], (3, 1)), multiple_hits=True)
    openings = []
    for i in range(3):
        edges = np.sort(hit[idx == i, 1]) - mesh.bounds[0, 1]
        wrong_heights = np.any(np.abs(top[:, i] - expected) > 0.08)
        if wrong_heights or len(edges) != 4 or np.any(np.abs(edges - [0, t, t + gap, t * 2 + gap]) > 0.08):
            measured = f"{edges[2] - edges[1]:.4g} mm" if len(edges) == 4 else "not open"
            raise GeometryFailure(
                f"Hook section at X={columns[i]:g} mm from left. Measured opening: {measured}, "
                f"expected {gap:g} mm. Y boundaries from back: {edges[:8].round(4).tolist()} mm, "
                f"expected [0, {t:g}, {t + gap:g}, {2 * t + gap:g}]. "
                f"Hook back, shelf and tip heights are {top[:, i].round(3).tolist()} mm, "
                f"expected {expected.round(4).tolist()}. The last wall starts at Y={t + gap:g} mm."
            )
        openings.append(edges[2] - edges[1])
    shelf = float(np.median(top[1:-1]))
    return {
        "hook_opening_mm": round(float(np.min(openings)), 4),
        "shelf_thickness_mm": round(shelf, 4),
        "lip_rise_mm": round(float(top[-1].min()) - shelf, 4),
        "height_mm": round(float(top[0].min()), 4),
        "hook_sections": len(openings),
    }


def probe(mesh: Trimesh, plan: dict) -> dict:
    """Reject only failures of declared constraints. Measurements use file coordinates."""
    result = {}
    center = mesh.bounds.mean(axis=0)
    if "hook" in plan:
        result.update(measure_hook(mesh, plan["hook"]))
    if "height_mm" in plan:
        height = float(mesh.extents[2])
        if abs(height - plan["height_mm"]) > 0.08:
            raise GeometryFailure(
                f"STL height {height:.3f} mm, expected {plan['height_mm']} mm. Use Z up and keep the floor inside the total height."
            )
        result["height_mm"] = round(height, 4)
    if "floor_mm" in plan:
        # Probe an interior area away from the origin and rim, not just a single vertex.
        target = plan["floor_mm"]
        offsets = np.array([[-0.1, -0.3], [0.6, 0.2], [-0.4, 0.7], [0.1, -0.9], [0.33, 0.63]])
        points, rays = vertical_hits(mesh, center[:2] + offsets * mesh.extents[:2] * 0.018)
        floors = []
        for i in range(len(offsets)):
            z = np.sort(points[rays == i, 2]) - mesh.bounds[0, 2]
            if len(z) == 2 and abs(z[0]) < 0.065:
                floors.append(z[1])
        if len(floors) < 4 or abs(np.median(floors) - target) > 0.075:
            raise GeometryFailure(
                f"Floor check failed. Need {target:g} mm of material from z=0 beneath an OPEN TOP cavity. Do not cut from z=0. Make the cutter at cq.Workplane('XY', origin=(0,0,base_thickness)) and extrude past the top."
            )
        result["floor_mm"] = round(float(np.median(floors)), 4)
        result["floor_samples"] = len(floors)
        if "bore_mm" in plan:
            theta = np.arange(48) * (2 * np.pi / 48) + 0.003
            d = np.column_stack((np.cos(theta), np.sin(theta), np.zeros(len(theta))))
            at = np.tile(center, (len(d), 1))
            at[:, 2] = (mesh.bounds[1, 2] + mesh.bounds[0, 2] + target) / 2
            loc, index, _ = mesh.ray.intersects_location(at, d, multiple_hits=False)
            dia = 2 * np.linalg.norm(loc - at[index], axis=1)
            if len(index) != len(theta) or abs(np.median(dia) - plan["bore_mm"]) > 0.11:
                raise GeometryFailure(
                    f"Cylindrical cavity should have diameter {plan['bore_mm']:g} mm at mid-height. Use minimum outer radius less wall thickness as the cutter radius."
                )
            result["bore_mm"] = round(float(np.median(dia)), 4)
    if "clear_gap_mm" in plan:
        result.update(
            gap_measurement(mesh, plan["clear_gap_mm"], plan.get("opens"), plan.get("bite_depth_mm"))
        )
    if "arm_count" in plan:
        result.update(measure_arms(mesh, plan))
    if "outside_mm" in plan:
        if np.any(np.abs(mesh.extents[:2] - plan["outside_mm"]) > 0.09):
            raise GeometryFailure(
                f"Expected circular outline of outside diameter {plan['outside_mm']:g} mm."
            )
        result["outside_mm"] = round(float(np.mean(mesh.extents[:2])), 4)
    if "center_bore_mm" in plan:
        result["center_bore_mm"] = measure_bores(mesh, center[:2], plan["center_bore_mm"], "centre bore")
    if "through_holes" in plan:
        # A through bore admits a full Z ray. Count connected arcs of such
        # rays on the requested pitch circle independently of starting angle.
        # Keep the arc midpoint uncertainty well below a tenth of a mm.
        samples = min(65536, max(4096, int(np.ceil(np.pi * plan["pitch_mm"] / 0.04))))
        theta = np.arange(samples) * (2 * np.pi / samples) + 0.0001
        xy = center[:2] + plan["pitch_mm"] / 2 * np.column_stack((np.cos(theta), np.sin(theta)))
        origins = np.column_stack((xy, np.full(len(xy), mesh.bounds[1, 2] + 1)))
        blocked = mesh.ray.intersects_any(origins, np.tile([0.0, 0.0, -1.0], (len(theta), 1)))
        starts = np.flatnonzero(~blocked & np.roll(blocked, 1))
        n = len(starts)
        if n != plan["through_holes"]:
            raise GeometryFailure(
                f"Found {n} open arcs at pitch diameter {plan['pitch_mm']:g} mm, expected {plan['through_holes']} through holes. Space them on radius = pitch diameter / 2 and cut all the way through the plate along Z."
            )
        result["through_holes"] = n
        result["pitch_mm"] = plan["pitch_mm"]
        # Pair each free arc with its next blocked ray, including a bore
        # crossing the 0/360 degree seam. For circular bores the arc centre
        # line passes through the bore centre independently of diameter.
        ends = np.flatnonzero(blocked & ~np.roll(blocked, 1))
        ends = np.r_[ends, ends[0] + samples]
        span = ends[np.searchsorted(ends, starts)] - starts
        angles = theta[starts] + (span - 1) * (np.pi / samples)
        if plan.get("uniform"):
            spacing = np.diff(np.r_[angles, angles[0] + 2 * np.pi])
            deviation = float(np.max(np.abs(spacing - 2 * np.pi / n)))
            if deviation > 4 * np.pi / samples:
                raise GeometryFailure(f"Unequally spaced holes. Use angles separated by 360 / {n} degrees.")
            result["spacing_error_deg"] = round(float(np.degrees(deviation)), 5)
        if "fastener_mm" in plan:
            pts = center[:2] + plan["pitch_mm"] / 2 * np.column_stack((np.cos(angles), np.sin(angles)))
            result["fastener_mm"] = measure_bores(mesh, pts, plan["fastener_mm"], "mounting hole")
    return result
