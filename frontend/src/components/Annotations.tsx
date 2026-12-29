"use client";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef, type RefObject } from "react";
import { Vector3, Quaternion } from "three";
import { spaceAxisTargets } from "@/lib/axisTargets";
import type { Vec3 } from "@/lib/types";

export type AxisName = "X" | "Y" | "Z" | "x" | "y" | "z";
export type CameraAction = AxisName | "fit" | "home" | "underside" | "in" | "out";
export const axes: Record<AxisName, Vec3> = {
  X: [1, 0, 0],
  Y: [0, 0, -1],
  Z: [0, 1, 0],
  x: [-1, 0, 0],
  y: [0, 0, 1],
  z: [0, -1, 0],
};
const axisList = Object.keys(axes) as AxisName[];
export type OverlayRefs = {
  dimensions: RefObject<SVGSVGElement | null>;
  gizmo: RefObject<HTMLDivElement | null>;
};

export function Overlay({
  refs: { dimensions, gizmo },
  action,
  show,
}: {
  refs: OverlayRefs;
  action: (a: CameraAction) => void;
  show: boolean;
}) {
  return (
    <>
      <svg
        ref={dimensions}
        aria-hidden="true"
        className={"measurements" + (show ? "" : " invisible")}
        width="100%"
        height="100%"
      >
        {[0, 1, 2].map((i) => (
          <g key={i} opacity="0">
            <path className="extension" />
            <path className="ruler-line" />
            <g>
              <rect x="-35" y="-11" width="70" height="22" rx="5" />
              <text textAnchor="middle" y="4" />
            </g>
          </g>
        ))}
      </svg>
      <div className="axis-gizmo" ref={gizmo} role="group" aria-label="坐标轴视角">
        {axisList.map((a, i) => (
          <div className={"axis axis-" + a.toLowerCase() + (i >= 3 ? " neg" : "")} key={a}>
            <span aria-hidden="true" />
            <span className="axis-leader" aria-hidden="true" />
            <button
              type="button"
              onClick={() => action(a)}
              aria-label={"切换到" + (i >= 3 ? "负" : "正") + a.toUpperCase() + "轴视角"}
              title={(i >= 3 ? "−" : "+") + a.toUpperCase()}
            >
              {i < 3 ? a : ""}
            </button>
          </div>
        ))}
        <i />
      </div>
    </>
  );
}

type Screen = [number, number];
function drawRuler(
  group: Element,
  a: Screen,
  b: Screen,
  center: Screen,
  measure: number,
  w: number,
  h: number,
  index: number,
) {
  const dx = b[0] - a[0],
    dy = b[1] - a[1],
    length = Math.hypot(dx, dy);
  if (length < 52 || !Number.isFinite(length)) {
    group.setAttribute("opacity", "0");
    return;
  }
  const ux = dx / length,
    uy = dy / length;
  const normal = (a[0] - center[0]) * -uy + (a[1] - center[1]) * ux;
  const sign = normal < 0 ? -1 : 1,
    nx = -uy * sign,
    ny = ux * sign;
  const margin = index === 2 ? 24 : 25;
  const x = a[0] + nx * margin,
    y = a[1] + ny * margin;
  const X = b[0] + nx * margin,
    Y = b[1] + ny * margin;
  const mx = (x + X) / 2,
    my = (y + Y) / 2;
  if (mx < 39 || mx > w - 39 || my < 50 || my > h - 61) {
    group.setAttribute("opacity", "0");
    return;
  }
  const besideTools = Math.abs(my - h / 2) < 148 && mx > w - 103;
  const labelX = besideTools ? w - 103 : mx;
  const ext = group.children[0],
    main = group.children[1],
    label = group.children[2];
  ext.setAttribute(
    "d",
    `M${a[0]} ${a[1]}L${x + nx * 6} ${y + ny * 6}M${b[0]} ${b[1]}L${X + nx * 6} ${Y + ny * 6}` +
      (besideTools ? `M${mx} ${my}L${labelX} ${my}` : ""),
  );
  const arrow = (ax: number, ay: number, d: number) =>
    `M${ax + ux * d * 6 + nx * 2.4} ${ay + uy * d * 6 + ny * 2.4}L${ax} ${ay}L${ax + ux * d * 6 - nx * 2.4} ${ay + uy * d * 6 - ny * 2.4}`;
  main.setAttribute("d", `M${x} ${y}L${X} ${Y}` + arrow(x, y, 1) + arrow(X, Y, -1));
  label.setAttribute("transform", `translate(${labelX} ${my})`);
  const t = measure.toFixed(1) + " mm";
  if (label.children[1].textContent !== t) label.children[1].textContent = t;
  group.setAttribute("opacity", "1");
}

// Keep measurement overlays in CSS pixels. No React updates on orbit or pan.
export function Projector({
  refs: { dimensions: svgRef, gizmo: gizmoRef },
  dimensions,
  show,
}: {
  refs: OverlayRefs;
  dimensions: Vec3;
  show: boolean;
}) {
  const { camera, size } = useThree();
  const buffer = useRef({
    p: new Vector3(),
    q: new Quaternion(),
    observed: false,
    orientation: new Quaternion(),
    settle: 0,
    projected: Array.from({ length: 3 }, () => new Vector3()),
    ends: Array.from({ length: 3 }, () => ({ x: 0, y: 0 })),
  });
  useEffect(() => {
    const current = buffer.current;
    return () => window.clearTimeout(current.settle);
  }, []);
  useFrame(() => {
    const { p, q } = buffer.current;
    camera.updateMatrixWorld();
    q.copy(camera.quaternion).invert();
    if (gizmoRef.current) {
      const g = gizmoRef.current;
      const state = buffer.current;
      const { projected, ends } = state;
      // While orbiting, moving the projected markers with the camera avoids
      // swapping adjacent labels at each crossing. Spread once after damping.
      if (state.observed && Math.abs(state.orientation.dot(q)) < 1 - 1e-9) {
        g.classList.add("orbiting");
        window.clearTimeout(state.settle);
        state.settle = window.setTimeout(() => g.classList.remove("orbiting"), 110);
      }
      state.orientation.copy(q);
      state.observed = true;
      for (let i = 0; i < 3; i++) {
        const v = projected[i].set(...axes[axisList[i]]).applyQuaternion(q);
        ends[i].x = v.x * 36;
        ends[i].y = -v.y * 36;
      }
      spaceAxisTargets(ends);
      for (let i = 0; i < axisList.length; i++) {
        const node = g.children[i] as HTMLElement;
        const v = projected[i % 3],
          tip = ends[i % 3],
          sign = i < 3 ? 1 : -1;
        const x = sign * tip.x,
          y = sign * tip.y,
          depth = sign * v.z;
        // Preserve the projected coordinate system. Only the short leader to
        // a touch target may bend when axes nearly line up with the camera.
        const sx = sign * v.x * 24,
          sy = -sign * v.y * 24;
        node.style.zIndex = String(Math.round((depth + 1) * 10));
        node.style.opacity = String(i > 2 ? 0.8 + depth * 0.18 : 0.95 + depth * 0.05);
        const line = node.children[0] as HTMLElement;
        line.style.width = Math.hypot(sx, sy) + "px";
        line.style.transform = "rotate(" + Math.atan2(sy, sx) + "rad)";
        const leader = node.children[1] as HTMLElement;
        leader.style.width = Math.hypot(x - sx, y - sy) + "px";
        leader.style.transform = `translate(${sx}px,${sy}px) rotate(${Math.atan2(y - sy, x - sx)}rad)`;
        const button = node.children[2] as HTMLElement;
        button.style.setProperty("--tip", `translate(${x}px,${y}px)`);
        button.style.setProperty("--projected", `translate(${sign * v.x * 36}px,${-sign * v.y * 36}px)`);
      }
    }
    if (!show || !svgRef.current) return;
    const w = size.width,
      h = size.height;
    const project = (x: number, y: number, z: number): Screen => {
      p.set(x, y, z).project(camera);
      return [((p.x + 1) * w) / 2, ((1 - p.y) * h) / 2];
    };
    const [wide, deep, tall] = dimensions;
    const view = camera.matrixWorld.elements;
    const x = ((view[8] >= 0 ? 1 : -1) * wide) / 2,
      z = ((view[10] >= 0 ? 1 : -1) * deep) / 2;
    const floor = view[9] >= 0 ? 0 : tall;
    const center = project(0, tall / 2, 0);
    const front = project(x, floor, z);
    // Select a free edge after projection. Rotating a long part can bring
    // the height label behind the toolbar even on a wide canvas.
    const rightX = view[0] >= 0 ? wide / 2 : -wide / 2;
    const rightZ = view[2] >= 0 ? deep / 2 : -deep / 2;
    const right = project(rightX, tall / 2, rightZ)[0] + 24;
    const left = project(-rightX, tall / 2, -rightZ)[0] - 24;
    const sign = (w < 620 || right > w - 103) && left >= 39 && left < w - 39 ? -1 : 1;
    const sideX = sign * rightX;
    const sideZ = sign * rightZ;
    const group = svgRef.current.children;
    drawRuler(group[0], project(-x, floor, z), front, center, wide, w, h, 0);
    drawRuler(group[1], front, project(x, floor, -z), center, deep, w, h, 1);
    drawRuler(group[2], project(sideX, 0, sideZ), project(sideX, tall, sideZ), center, tall, w, h, 2);
  });
  return null;
}
