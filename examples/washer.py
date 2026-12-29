import cadquery as cq

PARAMS = {"outer_diameter_mm": 32, "inner_diameter_mm": 14, "thickness_mm": 4}
result = (
    cq.Workplane("XY")
    .circle(PARAMS["outer_diameter_mm"] / 2)
    .circle(PARAMS["inner_diameter_mm"] / 2)
    .extrude(PARAMS["thickness_mm"])
)
