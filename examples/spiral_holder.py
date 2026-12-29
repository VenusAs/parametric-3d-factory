import math

import cadquery as cq

PARAMS = {
    "outer_diameter_mm": 90,
    "height_mm": 96,
    "ridge_count": 18,
    "ridge_depth_mm": 5,
    "twist_angle_deg": 65,
    "base_thickness_mm": 4,
    "wall_thickness_mm": 3,
}

# 沿圆周交替取棱峰和棱谷，再将截面扭转拉伸。
radius = PARAMS["outer_diameter_mm"] / 2
valley = radius - PARAMS["ridge_depth_mm"]
count = PARAMS["ridge_count"]
points = []
for i in range(2 * count):
    angle = math.pi * i / count
    r = radius if i % 2 == 0 else valley
    points.append((r * math.cos(angle), r * math.sin(angle)))

body = (
    cq.Workplane("XY")
    .polyline(points)
    .close()
    .twistExtrude(PARAMS["height_mm"], PARAMS["twist_angle_deg"])
)

# 从底板上表面向上挖出光滑内腔，壁厚以棱谷为基准。
cavity = (
    cq.Workplane("XY", origin=(0, 0, PARAMS["base_thickness_mm"]))
    .circle(valley - PARAMS["wall_thickness_mm"])
    .extrude(PARAMS["height_mm"])
)
result = body.cut(cavity)
