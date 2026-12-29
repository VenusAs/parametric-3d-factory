"use client";

import { memo, useMemo, useCallback, useEffect, useRef, useState, Component, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Box,
  Boxes,
  Check,
  Flame,
  Focus,
  Grid3X3,
  House,
  LoaderCircle,
  Maximize,
  Minimize,
  Minus,
  Plus,
  Ruler,
  TriangleAlert,
  RotateCcw,
  Mouse,
  Move,
  ZoomIn,
} from "lucide-react";
import type { BufferGeometry } from "three";
import {
  materials,
  type HeatMode,
  type MaterialName,
  type Part,
  type LoadCheck,
  type ViewMode,
} from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import ConstructionGuide from "./ConstructionGuide";
import StressControls from "./StressControls";
import SceneCanvas, { readGeometry } from "./Scene";
import { Overlay, type CameraAction } from "./Annotations";

const Scene = memo(SceneCanvas);
const Guides = memo(Overlay);

type Props = {
  factory: Factory;
  checkLoad: (load: LoadCheck) => void;
  editPrompt: () => void;
  openEditor: () => void;
  openSettings: () => void;
  guideInDesign: boolean;
  mode: ViewMode;
  setMode: (v: ViewMode) => void;
  heat: HeatMode;
  setHeat: (v: HeatMode) => void;
  wide: boolean;
  setWide: (v: boolean) => void;
};
const modes = [
  { id: "solid", name: "实体", icon: Box },
  { id: "wire", name: "线框", icon: Boxes },
  { id: "heat", name: "热力图", icon: Flame },
] as const;

class GLBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <div className="scene-error">
        <TriangleAlert size={19} />
        三维视口无法启动，请检查 WebGL 2 硬件加速。
        <button onClick={() => this.setState({ failed: false })}>重试</button>
      </div>
    ) : (
      this.props.children
    );
  }
}

export default function Viewport({
  factory: f,
  checkLoad,
  mode,
  setMode,
  heat,
  setHeat,
  wide,
  setWide,
  editPrompt,
  openEditor,
  openSettings,
  guideInDesign,
}: Props) {
  const { part } = f;
  const [material, setMaterial] = useState<MaterialName>("orange");
  const [grid, setGrid] = useState(true);
  const [dims, setDims] = useState(true);
  const [model, setModel] = useState<{ part: Part; geometry: BufferGeometry } | null>(null);
  const [error, setError] = useState<{ id: string; reason: string } | null>(null);
  const [retry, setRetry] = useState(0);
  const [command, setCommand] = useState<{ action: CameraAction; id: number }>({ action: "home", id: 0 });
  const doAction = useCallback(
    (action: CameraAction) => setCommand((prev) => ({ action, id: prev.id + 1 })),
    [],
  );
  const dimensions = useRef<SVGSVGElement>(null);
  const gizmo = useRef<HTMLDivElement>(null);
  const refs = useMemo(() => ({ dimensions, gizmo }), []);
  const stress = f.simulation;
  const loading = part && model?.part.id !== part.id;
  const problem = error?.id === part?.id ? error?.reason : undefined;
  useEffect(() => {
    if (!part) return;
    const ctrl = new AbortController();
    readGeometry(part, ctrl.signal)
      .then((geometry) => {
        if (ctrl.signal.aborted) {
          geometry.dispose();
          return;
        }
        setModel({ part, geometry });
        setError(null);
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setError({ id: part.id, reason: e.message });
      });
    return () => ctrl.abort();
  }, [part, retry]);
  useEffect(
    () => () => {
      model?.geometry.dispose();
    },
    [model],
  );
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        /INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement)?.tagName) ||
        (e.target as HTMLElement)?.isContentEditable ||
        document.querySelector("dialog[open]")
      )
        return;
      if (e.key === "Escape") setWide(false);
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key.toLowerCase() === "f") doAction("fit");
      if (e.key.toLowerCase() === "g") setGrid((v) => !v);
      if (e.key.toLowerCase() === "d") setDims((v) => !v);
      if (e.key === "1") setMode("solid");
      if (e.key === "2") setMode("wire");
      if (e.key === "3") setMode("heat");
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [doAction, setWide, setMode]);
  const effectiveHeat = heat === "stress" && !stress ? "overhang" : heat;
  const active = model && part && !loading && !problem ? model : null;
  const actualMode = mode === "heat" && heat === "stress" && !stress ? "solid" : mode;
  return (
    <section aria-label="三维工作区" className={"viewport" + (wide ? " expanded" : "")}>
      <div className="scene-layer" onDoubleClick={() => doAction("fit")}>
        <GLBoundary>
          <Scene
            model={active}
            mode={actualMode}
            heat={effectiveHeat}
            material={material}
            stress={stress}
            grid={grid}
            dimensions={dims}
            refs={refs}
            command={command}
          />
        </GLBoundary>
      </div>
      <Guides refs={refs} show={!!active && dims} action={doAction} />
      <div className="modes floating" aria-label="视口模式">
        {modes.map(({ id, name, icon: Icon }) => (
          <button key={id} aria-pressed={mode === id} onClick={() => setMode(id)}>
            {mode === id && <motion.i layoutId="view-mode" transition={{ duration: 0.19 }} />}
            <Icon size={15} />
            <span>{name}</span>
          </button>
        ))}
      </div>
      <div className="viewport-tools floating">
        <button onClick={() => doAction("home")} title="重置视角" aria-label="重置视角">
          <House />
        </button>
        <button onClick={() => doAction("fit")} title="适应视口 (F)" aria-label="适应视口">
          <Focus />
        </button>
        <hr />
        <button onClick={() => doAction("in")} title="放大" aria-label="放大">
          <Plus />
        </button>
        <button onClick={() => doAction("out")} title="缩小" aria-label="缩小">
          <Minus />
        </button>
        <hr />
        <button
          onClick={() => setDims(!dims)}
          aria-pressed={dims}
          title="尺寸标注 (D)"
          aria-label="尺寸标注"
        >
          <Ruler />
        </button>
        <button
          onClick={() => setGrid(!grid)}
          aria-pressed={grid}
          title="热床网格 (G)"
          aria-label="热床网格"
        >
          <Grid3X3 />
        </button>
        <button
          onClick={() => setWide(!wide)}
          title={wide ? "退出沉浸模式 (Esc)" : "沉浸模式"}
          aria-label={wide ? "退出沉浸模式" : "沉浸模式"}
        >
          {wide ? <Minimize /> : <Maximize />}
        </button>
      </div>
      {part && (
        <div className={mode === "heat" && active ? "heat-ui" : "hidden"}>
          <div className="heat-switch floating">
            <button aria-pressed={heat === "overhang"} onClick={() => setHeat("overhang")}>
              悬垂分析
            </button>
            <button aria-pressed={heat === "wall"} onClick={() => setHeat("wall")}>
              壁厚分析
            </button>
            <button aria-pressed={heat === "stress"} onClick={() => setHeat("stress")}>
              受力分析
            </button>
          </div>
          <StressControls
            key={part.id}
            visible={mode === "heat" && !!active && heat === "stress"}
            part={part}
            factory={f}
            checkLoad={checkLoad}
          />
        </div>
      )}
      {mode === "heat" && part && active && heat === "wall" && (
        <div className="legend floating">
          <i className="safe" />
          其余面
          <i className="risky" />
          壁厚 &lt; {part.dfm.wall.threshold_mm} mm
          <b>
            {part.dfm.wall.sample_count
              ? part.dfm.wall.thin_faces.length.toLocaleString() + " 面"
              : "无有效采样"}
          </b>
        </div>
      )}
      {mode === "heat" && part && active && heat === "overhang" && (
        <div className="legend floating">
          <i className="safe" />
          常规面
          <i className="risky" />
          悬垂 &gt; 45° <b>{part.dfm.overhang.faces.length.toLocaleString()} 面</b>
          {part.dfm.overhang.faces.length > 0 && (
            <button
              className="underside"
              type="button"
              onClick={() => doAction("underside")}
              title="从斜下方检查悬垂面"
            >
              <RotateCcw size={13} /> 仰视
            </button>
          )}
        </div>
      )}
      {mode === "heat" && part && heat === "stress" && stress && (
        <div
          className="legend floating"
          title={
            stress.allowable_mpa
              ? "色带上限为本次求解的应力阈值，单元峰值见静力分析"
              : "色带上限为表面应力的第 99 百分位，单元峰值见静力分析"
          }
        >
          {f.simulationDirty ? <b>上次结果</b> : stress.reference_divisor ? <b>初筛</b> : null}
          0 <i className="scale" /> ≥ {(stress.allowable_mpa ?? stress.scale_mpa).toPrecision(3)} MPa{" "}
          <span>von Mises</span>
        </div>
      )}
      {!active && !guideInDesign &&
        !problem &&
        (loading || !f.boot ? (
          <div className="empty-viewport">
            <LoaderCircle size={30} className="spin" />
            <strong role="status">{loading ? "正在校验 STL 并计算面法线" : "正在连接几何内核"}</strong>
          </div>
        ) : (
          <ConstructionGuide
            factory={f}
            editPrompt={editPrompt}
            openEditor={openEditor}
            openSettings={openSettings}
          />
        ))}
      {problem && (
        <div className="scene-error">
          {problem}
          <button
            onClick={() => {
              setError(null);
              setRetry((i) => i + 1);
            }}
          >
            <RotateCcw size={14} />
            重新加载
          </button>
        </div>
      )}
      <AnimatePresence>
        {(f.busy || loading) && active && (
          <motion.div
            className="rebuilding floating"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
          >
            <LoaderCircle size={14} className="spin" />
            {loading
              ? "读取新网格"
              : f.busy === "tune"
                ? (f.stages.find((s) => s.status === "running")?.detail ?? "正在提交尺寸")
                : (f.stages.find((s) => s.status === "running")?.detail ?? "正在提交构建") + " · 旧版预览"}
          </motion.div>
        )}
      </AnimatePresence>
      {mode !== "heat" && (
        <div className="materials floating" aria-label="预览材质">
          <span>材质</span>
          {materials.map((m) => (
            <button
              key={m.id}
              title={m.label}
              aria-label={m.label}
              onClick={() => {
                setMode("solid");
                setMaterial(m.id);
              }}
              aria-pressed={material === m.id && mode === "solid"}
            >
              <i className={"swatch " + m.id}>
                {material === m.id && mode === "solid" && <Check size={12} strokeWidth={2.8} />}
              </i>
            </button>
          ))}
          <b>{materials.find((m) => m.id === material)?.label}</b>
        </div>
      )}
      <div className="view-hints" aria-hidden="true">
        <span>
          <Mouse />
          左键旋转
        </span>
        <span>
          <Move />
          右键平移
        </span>
        <span>
          <ZoomIn />
          滚轮缩放
        </span>
      </div>
    </section>
  );
}
