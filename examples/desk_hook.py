import cadquery as cq

PARAMS = {
    "desk_thickness_mm": 25,
    "tolerance_mm": 0.3,
    "wall_thickness_mm": 5,
    "hold_depth_mm": 30,
    "hook_length_mm": 38,
    "hook_width_mm": 18,
    "gap_between_hooks_mm": 10,
    "hook_count": 2,
    "lip_rise_mm": 8,
    "cable_slot": True,
    "cable_slot_width_mm": 6,
}


def block(x, y, z, width, depth, height):
    return cq.Workplane("XY", origin=(x, y, z)).box(
        width, depth, height, centered=False
    )


t = PARAMS["wall_thickness_mm"]
depth = PARAMS["hold_depth_mm"]
width = PARAMS["hook_width_mm"]
length = PARAMS["hook_length_mm"]
pitch = width + PARAMS["gap_between_hooks_mm"]
span = width + (PARAMS["hook_count"] - 1) * pitch
gap = PARAMS["desk_thickness_mm"] + PARAMS["tolerance_mm"]

# 桌板从 -Y 侧插入。夹爪净距只取决于桌板厚度和预留间隙。
spine = block(0, -t, 0, span, t, gap + 2 * t)
lower = block(0, -depth - t, 0, span, depth, t)
upper = block(0, -depth - t, gap + t, span, depth, t)
if PARAMS["cable_slot"]:
    slot = PARAMS["cable_slot_width_mm"]
    upper = upper.cut(block((span - slot) / 2, -depth - t, gap + t, slot, t, t))

result = spine.union(lower).union(upper)
for i in range(PARAMS["hook_count"]):
    x = i * pitch
    arm = block(x, 0, 0, width, length, t)
    lip = block(x, length - t, t, width, t, PARAMS["lip_rise_mm"])
    result = result.union(arm).union(lip)
