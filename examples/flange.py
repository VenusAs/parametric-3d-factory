import cadquery as cq

PARAMS = {
    "outer_diameter_mm": 88,
    "inner_diameter_mm": 38,
    "thickness_mm": 10,
    "pitch_circle_diameter_mm": 68,
    "bolt_hole_diameter_mm": 6,
    "bolt_hole_count": 6,
}

# 两条同心圆限定法兰盘的外缘和中心通孔。
ring = (
    cq.Workplane("XY")
    .circle(PARAMS["outer_diameter_mm"] / 2)
    .circle(PARAMS["inner_diameter_mm"] / 2)
    .extrude(PARAMS["thickness_mm"])
)

# 安装孔均布在分度圆上。改变孔数时保持分度圆直径不变。
result = (
    ring.faces(">Z")
    .workplane()
    .polarArray(
        PARAMS["pitch_circle_diameter_mm"] / 2, 0, 360, PARAMS["bolt_hole_count"]
    )
    .hole(PARAMS["bolt_hole_diameter_mm"])
)
