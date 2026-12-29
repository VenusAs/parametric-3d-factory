import math

import cadquery as cq

PARAMS = {
    "outer_diameter_mm": 96,
    "height_mm": 26,
    "inner_diameter_mm": 12,
    "hub_diameter_mm": 28,
    "base_thickness_mm": 4,
    "blade_count": 10,
    "blade_thickness_mm": 2.4,
}

radius = PARAMS["outer_diameter_mm"] / 2
hub = PARAMS["hub_diameter_mm"] / 2
base = PARAMS["base_thickness_mm"]
height = PARAMS["height_mm"]
count = PARAMS["blade_count"]
half = PARAMS["blade_thickness_mm"] / 2

disk = cq.Workplane("XY").circle(radius).extrude(base).edges(">Z").chamfer(0.8)
boss = cq.Workplane("XY").circle(hub).extrude(height)
result = disk.union(boss).faces(">Z").workplane().hole(PARAMS["inner_diameter_mm"])
result = result.faces(">Z").edges().chamfer(0.8)

# 两条同心圆弧限定叶片厚度，根部伸入轮毂 1 mm。
start = hub - 1
angle = math.radians(70)
bend = (radius - start - half - 1) / (2 * math.sin(angle / 2))


def point(r, t):
    return (start + r * math.sin(t), bend - r * math.cos(t))


blade = (
    cq.Workplane("XY", origin=(0, 0, base))
    .moveTo(start, -half)
    .threePointArc(point(bend + half, angle / 2), point(bend + half, angle))
    .lineTo(*point(bend - half, angle))
    .threePointArc(point(bend - half, angle / 2), (start, half))
    .close()
    .extrude(height - base - 2)
)
for i in range(count):
    result = result.union(blade.rotate((0, 0, 0), (0, 0, 1), i * 360 / count))
