"use client";

import { useEffect, useRef, useState } from "react";
import {
  BufferGeometry,
  Color,
  DirectionalLight,
  EdgesGeometry,
  Float32BufferAttribute,
  HemisphereLight,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshStandardMaterial,
  OrthographicCamera,
  Scene,
  Vector3,
  WebGLRenderer,
} from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { Move3d } from "lucide-react";
import type { SketchMesh } from "@/lib/types";

const directions = {
  轴测: [1.3, -1.85, 1.42],
  正视: [0, -1, 0],
  右视: [1, 0, 0],
  俯视: [0, 0, 1],
} as const;
type View = keyof typeof directions;
const views = Object.keys(directions) as View[];
const mm = (x: number) => +x.toFixed(3);

// For systems without WebGL, project the same mesh. Open holes stay visible.
function silhouette(
  ctx: CanvasRenderingContext2D,
  mesh: SketchMesh,
  camera: OrthographicCamera,
  width: number,
  height: number,
) {
  const points: [number, number][] = [];
  for (let i = 0; i < mesh.vertices.length; i += 3) {
    const p = new Vector3().fromArray(mesh.vertices, i).project(camera);
    points.push([((p.x + 1) * width) / 2, ((1 - p.y) * height) / 2]);
  }
  ctx.fillStyle = "#80d5ee";
  ctx.beginPath();
  for (let i = 0; i < mesh.indices.length; i += 3) {
    const [a, b, c] = mesh.indices.slice(i, i + 3).map((n) => points[n]);
    if ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]) >= 0) continue;
    ctx.moveTo(...a);
    ctx.lineTo(...b);
    ctx.lineTo(...c);
    ctx.closePath();
  }
  ctx.fill();
}

function dimensions(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  width: number,
  height: number,
  zoom: number,
) {
  const x = (width * zoom) / 2;
  const y = (height * zoom) / 2;
  ctx.save();
  ctx.translate(w / 2, h / 2);
  ctx.strokeStyle = "#5ebed1";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#a5eafa";
  ctx.font = "11px monospace";
  ctx.textAlign = "center";
  function bracket(size: number, offset: number, value: number) {
    ctx.beginPath();
    for (const edge of [-size, size]) {
      ctx.moveTo(edge, offset + 5);
      ctx.lineTo(edge, offset + 22);
    }
    ctx.moveTo(-size, offset + 17);
    ctx.lineTo(size, offset + 17);
    ctx.stroke();
    ctx.fillText(mm(value) + " mm", 0, offset + 32);
  }
  bracket(x, y, width);
  ctx.rotate(-Math.PI / 2);
  bracket(y, x, height);
  ctx.restore();
}

export default function ConceptDrawing({
  mesh,
  profile,
  onReady,
}: {
  mesh: SketchMesh;
  profile: string;
  onReady: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const guides = useRef<HTMLCanvasElement>(null);
  const switchTo = useRef<(view: View) => void>(() => {});
  const [view, setView] = useState<View | null>("轴测");
  const [flat, setFlat] = useState(false);
  useEffect(() => {
    const container = root.current;
    const overlay = guides.current;
    const ctx = overlay?.getContext("2d");
    if (!container || !overlay || !ctx) return;
    const scene = new Scene();
    const diagonal = Math.hypot(...mesh.dimensions_mm);
    const camera = new OrthographicCamera(-1, 1, 1, -1, diagonal / 10000, diagonal * 10);
    camera.up.set(0, 0, 1);
    const canvas = document.createElement("canvas");
    let renderer: WebGLRenderer | null = null;
    try {
      const context = canvas.getContext("webgl2", { alpha: true, antialias: true });
      if (context) renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true });
    } catch {
      /* The 2D projection is usable on machines with disabled graphics acceleration. */
    }
    if (renderer) container.prepend(canvas);
    const controls = renderer ? new OrbitControls(camera, canvas) : null;
    const buffer = new BufferGeometry();
    buffer.setAttribute("position", new Float32BufferAttribute(mesh.vertices, 3));
    buffer.setIndex(mesh.indices);
    const geometry = buffer.toNonIndexed();
    geometry.computeVertexNormals();
    const body = new Mesh(
      geometry,
      new MeshStandardMaterial({
        color: new Color("#8bd8ef"),
        roughness: 0.52,
        metalness: 0.14,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
      }),
    );
    const edges = new LineSegments(
      new EdgesGeometry(geometry, 22),
      new LineBasicMaterial({ color: "#193746", transparent: true, opacity: 0.8 }),
    );
    const key = new DirectionalLight(0xf1fbff, 2.05);
    key.position.set(-2, -4, 6);
    const rim = new DirectionalLight(0x8cdcff, 1.1);
    rim.position.set(1, 3, 2);
    scene.add(body, edges, key, rim, new HemisphereLight(0xdeefff, 0x7697ba, 1.65));
    let active: View | null = "轴测";
    let w = 0,
      h = 0,
      frame = 0;
    let resetting = false;
    let ready = false;
    const draw = () => {
      frame = 0;
      if (!w || !h) return;
      camera.updateMatrixWorld();
      ctx.clearRect(0, 0, w, h);
      if (renderer) renderer.render(scene, camera);
      else silhouette(ctx, mesh, camera, w, h);
      if (!ready) {
        ready = true;
        onReady();
      }
      if (active && active !== "轴测") {
        const [x, y, z] = mesh.dimensions_mm;
        dimensions(ctx, w, h, active === "右视" ? y : x, active === "俯视" ? y : z, camera.zoom);
      }
    };
    const request = () => {
      if (!frame) frame = requestAnimationFrame(draw);
    };
    const reset = (v: View) => {
      resetting = true;
      active = v;
      setView(v);
      camera.up.set(0, v === "俯视" ? 1 : 0, v === "俯视" ? 0 : 1);
      // Look into a clamp's arms from +Y so the spine doesn't hide the second hook.
      const intoArms = v === "轴测" && (profile === "hanger" || profile === "hook");
      camera.position.fromArray(intoArms ? [1.65, 1.35, 1.32] : directions[v]).setLength(3 * diagonal);
      camera.lookAt(0, 0, 0);
      const [x, y, z] = mesh.dimensions_mm;
      const iso = v === "轴测";
      let sx = v === "右视" ? y : x;
      let sy = v === "俯视" ? y : z;
      if (iso) {
        camera.updateMatrixWorld();
        const point = new Vector3();
        sx = sy = 0;
        for (let i = 0; i < mesh.vertices.length; i += 3) {
          point.fromArray(mesh.vertices, i).applyMatrix4(camera.matrixWorldInverse);
          sx = Math.max(sx, 2 * Math.abs(point.x));
          sy = Math.max(sy, 2 * Math.abs(point.y));
        }
      }
      camera.zoom = iso
        ? Math.min((0.78 * w) / sx, (0.81 * h) / sy, (1.36 * Math.min(w, h)) / diagonal)
        : Math.min(Math.max(1, w - 94) / sx, Math.max(1, h - 94) / sy);
      camera.updateProjectionMatrix();
      if (controls) {
        controls.minZoom = camera.zoom / 2;
        controls.maxZoom = camera.zoom * 6;
        controls.update();
      }
      resetting = false;
      request();
    };
    switchTo.current = reset;
    if (controls) {
      controls.enablePan = false;
      controls.rotateSpeed = 0.65;
      controls.addEventListener("change", () => {
        if (!resetting && active) {
          active = null;
          setView(null);
        }
        request();
      });
    }
    const resize = new ResizeObserver(() => {
      w = container.clientWidth;
      h = container.clientHeight;
      if (!w || !h) return;
      setFlat(!renderer);
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      renderer?.setPixelRatio(ratio);
      renderer?.setSize(w, h, false);
      overlay.width = w * ratio;
      overlay.height = h * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      camera.left = -w / 2;
      camera.right = w / 2;
      camera.top = h / 2;
      camera.bottom = -h / 2;
      reset(active ?? "轴测");
    });
    resize.observe(container);
    return () => {
      resize.disconnect();
      cancelAnimationFrame(frame);
      controls?.dispose();
      buffer.dispose();
      geometry.dispose();
      body.material.dispose();
      edges.geometry.dispose();
      edges.material.dispose();
      renderer?.dispose();
      canvas.remove();
    };
  }, [mesh, profile, onReady]);
  return (
    <>
      <div className="drawing-view" ref={root} role="img" aria-label="零件外形草图">
        <canvas ref={guides} className="dimension-guides" />
      </div>
      <div className="drawing-control">
        <span>
          <Move3d size={14} /> {flat ? "轮廓投影" : "拖动旋转"}
        </span>
        <div className="drawing-views" role="group" aria-label="草图视角">
          {views.map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => switchTo.current(v)}>
              {v}
            </button>
          ))}
        </div>
      </div>
    </>
  );
}
