"use client";
import { memo, useSyncExternalStore, useRef, useState, type CSSProperties, type ReactNode } from "react";
import {
  Cable,
  ChevronRight,
  Eraser,
  KeyRound,
  Headphones,
  LayoutGrid,
  LoaderCircle,
  PenTool,
  RotateCcw,
  SlidersHorizontal,
  Smartphone,
  Sparkles,
  Square,
  TextCursorInput,
  TriangleAlert,
  WandSparkles,
} from "lucide-react";
import { motion } from "framer-motion";
import { thinLoadConflict } from "@/lib/strength";
import { FrameRange } from "@/lib/FrameRange";
import { defaultPrompt, type Factory } from "@/lib/useFactory";
import type { Params } from "@/lib/types";
import ReinforcementNote from "./ReinforcementNote";
import { ReferencePhotos } from "./ReferencePhotos";

const promptGuide = [
  "请写明用途、关键尺寸（mm/cm）、结构与开口方向、装配间隙或承重目标。",
  "示例：外径 50mm、内径 22mm、厚 4mm 的圆形垫圈。",
  "点击「预设场景」填入示例。",
].join("\n");

const examples = [
  { name: "耳机挂钩", icon: Headphones, description: defaultPrompt },
  {
    name: "螺旋笔筒",
    icon: PenTool,
    description:
      "设计一个螺旋棱纹笔筒，高 96 mm、外径 84 mm、壁厚 3 mm、底厚 4 mm。18 道棱纹，棱深 5 mm，向上扭转 65°。顶部敞开，内壁光滑，底面平整。",
  },
  {
    name: "手机支架",
    icon: Smartphone,
    description:
      "做一个桌面手机支架，宽 70 mm，底座深 78 mm，靠背高 80 mm，靠背向后倾斜 15 度。底部留 14 mm 宽的托槽和 9 mm 高的防滑挡边，壁厚 5 mm。",
  },
  {
    name: "理线夹",
    icon: Cable,
    description:
      "设计一个长 70 mm、宽 22 mm、高 15 mm 的圆角桌面理线夹。顶部均匀开 5 个横向贯通的 U 形槽，槽宽 6 mm、深 10 mm，保留完整底板。",
  },
];
function parameterRange(key: string, initial: number, value: number) {
  const num = /(?:^num_|_count$|_num$|^count$|^n$|^teeth$|^sides$)/i.test(key);
  const angle = /_deg$/.test(key),
    clearance = /(tolerance|clearance)/.test(key);
  const thickness = /(thickness|depth|fillet|chamfer)/.test(key);
  const length = /_mm$/.test(key);
  const unit = angle ? "°" : num ? "" : length ? "mm" : "";
  const max = num
    ? Math.max(6, Math.ceil(initial * 2))
    : angle
      ? Math.max(90, Math.round(initial * 1.8))
      : clearance
        ? 1.5
        : thickness
          ? Math.max(8, Math.ceil(initial * 2.4))
          : Math.max(5, Math.ceil((initial * 1.9) / 5) * 5);
  const min =
    initial < 0
      ? Math.min(-2, initial * 2)
      : initial === 0
        ? 0
        : num
          ? 1
          : clearance || angle
            ? 0
            : thickness
              ? 0.2
              : Math.min(initial * 0.5, Math.floor(initial * 0.3));
  return {
    min: Math.min(min, value),
    max: Math.max(max, value),
    unit,
    step: num ? 1 : angle ? 1 : clearance ? 0.01 : thickness || initial < 12 ? 0.1 : 0.5,
    num,
  };
}
const Numeric = memo(function Numeric({
  id,
  label,
  initial,
  value,
  disabled,
  update,
  gesture,
}: {
  id: string;
  label: string;
  initial: number;
  value: number;
  disabled: boolean;
  update: (values: Params) => void;
  gesture: Factory["draft"]["gesture"];
}) {
  const config = parameterRange(id, initial, value);
  const change = (next: number) => update({ [id]: next });
  const { min, max, step, unit } = config;
  const [typing, setTyping] = useState<string | null>(null);
  const percent = ((value - min) / Math.max(0.001, max - min)) * 100;
  function commit() {
    if (typing === null) return;
    const n = Number(typing);
    if (
      typing.trim() &&
      Number.isFinite(n) &&
      Math.abs(n) <= 10000 &&
      (!config.num || (Number.isInteger(n) && n >= 0))
    )
      change(n);
    setTyping(null);
  }
  return (
    <div className="parameter">
      <div className="flex items-center justify-between gap-2">
        <label title={id} htmlFor={"range-" + id}>
          {label}
        </label>
        <div className="field-value">
          <input
            type="number"
            aria-label={label + "数值"}
            step={step}
            disabled={disabled}
            value={
              typing ??
              (unit === "mm"
                ? value.toFixed(Math.max(1, Math.min(4, (String(value).split(".")[1] ?? "").length)))
                : value)
            }
            onChange={(e) => setTyping(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.currentTarget.blur();
              } else if (e.key === "Escape") {
                setTyping(null);
                e.currentTarget.value = String(value);
              }
            }}
          />
          {unit && <span>{unit}</span>}
        </div>
      </div>
      <FrameRange
        aria-label={label}
        id={"range-" + id}
        data-param={id}
        disabled={disabled}
        value={value}
        min={min}
        max={max}
        step={step}
        onValue={change}
        onGesture={(active) => gesture(id, active)}
        style={{ "--fill": percent + "%" } as CSSProperties}
      />
    </div>
  );
});

const terms: Record<string, string> = {
  height_mm: "高度",
  width_mm: "宽度",
  lip_rise_mm: "挡边上翘高度",
  opening_mm: "开口净距",
  length_mm: "长度",
  diameter_mm: "直径",
  outer_diameter_mm: "外径",
  inner_diameter_mm: "内径",
  hub_diameter_mm: "轮毂直径",
  blade_count: "叶片数量",
  blade_thickness_mm: "叶片厚度",
  radius_mm: "半径",
  wall_thickness_mm: "壁厚",
  base_thickness_mm: "底厚",
  bottom_thickness_mm: "底厚",
  groove_count: "棱纹数量",
  ridge_count: "棱纹数量",
  flute_count: "棱纹数量",
  rib_count: "棱纹数量",
  num_points: "峰点数量",
  star_sides_count: "峰点数量",
  ridge_depth_mm: "棱纹深度",
  valley_wall_thickness_mm: "谷底壁厚",
  tooth_depth_mm: "棱纹深度",
  inner_wall_thickness_mm: "内壁厚度",
  desk_thickness_mm: "桌板厚度",
  hook_count: "挂钩数量",
  cable_slot: "走线槽",
  groove_depth_mm: "棱纹深度",
  twist_angle_deg: "扭转角度",
  twist_deg: "扭转角度",
  fillet_mm: "圆角半径",
  hole_diameter_mm: "孔径",
  tolerance_mm: "装配间隙",
};
function Controls({
  current,
  draft,
  defaults,
  labels,
  update,
  disabled,
}: {
  current: Params;
  draft: Factory["draft"];
  defaults: Params;
  labels: Record<string, string>;
  update: (p: Params) => void;
  disabled: boolean;
}) {
  const live = useSyncExternalStore(draft.subscribe, draft.snapshot, draft.snapshot);
  const values = disabled ? current : live;
  return (
    <div className={"controls-list" + (Object.keys(values).length > 6 ? " dense" : "")}>
      {Object.entries(values).map(([key, value]) => {
        const label = labels[key] || terms[key] || key.replace(/_(mm|deg)$/, "").replaceAll("_", " ");
        if (typeof value === "boolean")
          return (
            <div className="param-toggle" key={key}>
              <span title={key}>{label}</span>
              <button
                type="button"
                role="switch"
                aria-checked={value}
                disabled={disabled}
                aria-label={label}
                onClick={() => update({ [key]: !value })}
              >
                <motion.span animate={{ x: value ? 15 : 0 }} transition={{ duration: 0.14 }} />
              </button>
            </div>
          );
        return (
          <Numeric
            key={key}
            id={key}
            value={value}
            label={label}
            initial={Number(defaults[key] ?? value)}
            disabled={disabled}
            update={update}
            gesture={draft.gesture}
          />
        );
      })}
    </div>
  );
}
export default function Parameters({
  factory: f,
  onboarding,
  generate,
  strengthen,
  openSettings,
  showSpec,
}: {
  factory: Factory;
  onboarding?: ReactNode;
  generate: () => void;
  strengthen: () => void;
  openSettings: () => void;
  showSpec: () => void;
}) {
  const text = useRef<HTMLTextAreaElement>(null);
  const [drag, setDrag] = useState(false);
  const pending = !!f.review.plan;
  const locked = !!f.busy && f.busy !== "tune";
  const generating = f.busy === "generate" || f.busy === "reinforce";
  const ready = f.boot?.kernel.ready;
  const currentRisk = f.part?.prompt === f.prompt.trim() && f.part?.dfm.strength?.level === "high";
  const conflict =
    thinLoadConflict(f.prompt) &&
    !(f.part?.prompt === f.prompt.trim() && f.part.dfm.strength?.reinforcement_requested);
  const params = (locked && f.spec ? f.spec.params : f.part?.spec.params) ?? {};
  return (
    <aside className="parameters panel scroll-panel" aria-label="设计与参数">
      {onboarding}
      <section className="prompt-section">
        <div className="section-heading">
          <h2>
            <Sparkles />
            设计需求
          </h2>
          <button
            className="text-button"
            aria-label="清空设计需求"
            onClick={() => {
              f.photos.clear();
              f.setPrompt("");
              text.current?.focus();
            }}
            disabled={!!f.busy || pending || (!f.prompt && !f.photos.items.length)}
          >
            <Eraser />
            清空
          </button>
        </div>
        <div className={"prompt-input" + (conflict ? " conflict" : "") + (drag ? " dragging" : "")}
          onDragOver={(e) => {
            if (!e.dataTransfer.types.includes("Files")) return;
            e.preventDefault();
            if (!pending && !f.busy) setDrag(true);
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDrag(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            if (!pending && !f.busy) void f.photos.add(Array.from(e.dataTransfer.files));
          }}>
          <textarea
            id="part-request"
            ref={text}
            aria-label="设计需求"
            aria-describedby={conflict ? "load-warning" : undefined}
            rows={6}
            value={f.prompt}
            disabled={generating || pending}
            maxLength={2000}
            spellCheck={false}
            onChange={(e) => f.setPrompt(e.target.value)}
            onPaste={(e) => {
              if (!e.clipboardData.files.length) return;
              e.preventDefault();
              void f.photos.add(Array.from(e.clipboardData.files));
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                (e.ctrlKey || e.metaKey) &&
                f.prompt.trim() &&
                !f.busy &&
                !f.waiting
              ) {
                e.preventDefault();
                generate();
              }
            }}
            placeholder={promptGuide}
          />
          <ReferencePhotos photos={f.photos} disabled={!!f.busy || pending} length={f.prompt.length} />
        </div>
        {!!f.photos.items.length && <p className="photo-hint">
          标注视角，写出已知尺寸。点击预览后，压缩图会随文字发给规划模型。
        </p>}
        {conflict && (
          <div className="load-warning" role="alert" id="load-warning">
            <strong>
              <TriangleAlert size={16} />
              结构强度不足风险
            </strong>
            <p>
              超薄截面与承重需求冲突。请核对载荷、固定方式和材料，避免直接悬挂重物。
            </p>
            {!generating && !pending && (
              <>
                <button
                  className={currentRisk ? "strengthen current-risk" : "strengthen"}
                  aria-describedby="design-strength-note"
                  onClick={strengthen}
                  disabled={!!f.busy || f.waiting || !ready || (currentRisk && f.simulationDirty)}
                >
                  <Sparkles />
                  {currentRisk && f.loadCheck ? "按当前工况加强" : "AI 一键物理加强"}
                </button>
                <ReinforcementNote id="design-strength-note" kind={currentRisk && f.loadCheck ? "load" : "thickness"} />
              </>
            )}
          </div>
        )}
        {generating ? (
          <button className="button secondary generate" onClick={f.cancel}>
            <Square size={14} fill="currentColor" />
            停止当前任务
          </button>
        ) : (
          <button
            className="button primary generate"
            aria-keyshortcuts="Control+Enter Meta+Enter"
            disabled={(!pending && !f.prompt.trim()) || !!f.busy || f.waiting || !!f.photos.progress || !ready}
            onClick={generate}
          >
            <WandSparkles size={17} />
            {pending ? "继续核对草图" : "预览形状与尺寸"} {!pending && <kbd>Ctrl ↵</kbd>}
          </button>
        )}
        {!generating && <p className="review-hint">
          {pending ? "方案待确认，尚未创建新版本" : "AI 预览按用量计费，确认草图后再生成打印件"}
        </p>}
        {f.boot && (!ready || (!f.boot.model && !onboarding) || f.connection.running) && (
          <button className="setup-hint" onClick={openSettings}>
            {!ready ? <TriangleAlert size={14} /> : <KeyRound size={14} />}
            {!ready ? "CAD 服务暂不可用" : f.connection.running ? "查看联测进度" : "配置 AI 模型"}
            <ChevronRight size={14} />
          </button>
        )}
      </section>
      <section className="param-section">
        <div className="section-heading">
          <h2>
            <SlidersHorizontal />
            工程参数
          </h2>
          <span className="pending-params" role="status">
            {f.waiting ? "待编译" : ""}
          </span>
          <button
            className="text-button"
            disabled={!f.part || locked || pending}
            onClick={() => {
              if (f.part) f.patch(f.part.defaults);
            }}
          >
            <RotateCcw />
            重置
          </button>
        </div>
        {Object.keys(params).length ? (
          <Controls
            key={f.controlGroup}
            current={params}
            draft={f.draft}
            defaults={f.part?.defaults ?? params}
            labels={f.spec?.labels ?? {}}
            update={f.patch}
            disabled={locked || pending}
          />
        ) : (
          <div className="empty-controls">
            <TextCursorInput size={23} />
            <span>生成零件后可在这里调整尺寸</span>
          </div>
        )}
        {f.part && (
          <button className="spec-link" onClick={showSpec} disabled={locked}>
            <span>
              {f.waiting || f.busy === "tune" ? (
                <>
                  <LoaderCircle className="spin" />
                  {f.waiting ? "等待参数稳定" : "正在重建实体"}
                </>
              ) : f.repairTunes ? (
                <b>调参自动修复已开启</b>
              ) : (
                <>
                  装配公差 <b>{f.part.spec.tolerance_mm} mm</b>
                </>
              )}
            </span>
            <span>
              工程规格
              <ChevronRight />
            </span>
          </button>
        )}
      </section>
      <section className="presets-section">
        <div className="section-heading">
          <h2>
            <LayoutGrid />
            预设场景
          </h2>
        </div>
        <div className="preset-grid">
          {examples.map(({ name, description, icon: Icon }) => (
            <button
              key={name}
              type="button"
              disabled={locked || pending}
              title={description}
              onClick={() => {
                f.setPrompt(description);
                text.current?.focus();
                text.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
              }}
            >
              <Icon />
              {name}
            </button>
          ))}
        </div>
      </section>
    </aside>
  );
}
