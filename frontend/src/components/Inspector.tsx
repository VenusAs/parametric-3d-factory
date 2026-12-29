"use client";
import { memo, useEffect, useRef } from "react";
import {
  Activity,
  ArrowUpRight,
  Check,
  CheckCheck,
  ChevronRight,
  Clock3,
  Code2,
  Copy,
  Cuboid,
  Expand,
  FileBox,
  Layers3,
  LoaderCircle,
  Minus,
  OctagonAlert,
  PenLine,
  Play,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  Weight,
  X,
} from "lucide-react";
import { duration, printTime, stageNames, weight, type Stage } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import ReinforcementNote from "./ReinforcementNote";

type Props = {
  factory: Factory;
  openEditor: () => void;
  showReport: () => void;
  showLog: () => void;
  showFailures: () => void;
  showHeat: (layer: "overhang" | "wall" | "stress") => void;
  reinforce: () => void;
};
function Step({ row, index, chars }: { row: Stage; index: number; chars?: number }) {
  const running = row.status === "running",
    done = row.status === "done",
    failed = row.status === "error",
    skipped = row.status === "skipped";
  return (
    <li className={"stage " + row.status} title={row.model ? row.model + " · " + row.detail : row.detail}>
      <span className="stage-symbol">
        {running ? (
          <LoaderCircle className="spin" />
        ) : failed ? (
          <X />
        ) : done ? (
          <Check />
        ) : skipped ? (
          <Minus />
        ) : (
          index + 1
        )}
      </span>
      <span className="stage-label">{stageNames[index]}</span>
      <span className="stage-time">
        {running
          ? chars
            ? chars.toLocaleString() + " 字"
            : "运行中"
          : failed
            ? "失败"
            : done
              ? duration(row.elapsed_ms)
              : skipped
                ? "跳过"
                : "等待"}
      </span>
    </li>
  );
}

function tokens(line: string) {
  return line
    .split(
      /(#[^\n]*|"[^"]*"|'[^']*'|\b(?:import|as|from|for|if|else|in|def|return|True|False|and|or)\b|\b(?:PARAMS|result|cq|math)\b|\b\d+(?:\.\d+)?\b)/g,
    )
    .map((s, i) => {
      if (!(i % 2)) return s;
      const type = s.startsWith("#")
        ? "comment"
        : /^["']/.test(s)
          ? "string"
          : /^\d/.test(s)
            ? "number"
            : /^(PARAMS|result|cq|math)$/.test(s)
              ? "var"
              : "keyword";
      return (
        <span className={"syntax-" + type} key={i}>
          {s}
        </span>
      );
    });
}
const SourceLines = memo(function SourceLines({ code }: { code: string }) {
  return (
    <code>
      {code
        .trimEnd()
        .split("\n")
        .map((line, i) => (
          <span className="code-line" key={i}>
            <i>{i + 1}</i>
            <span>{tokens(line)}</span>
          </span>
        ))}
    </code>
  );
});
function Preview({ factory: f, openEditor }: { factory: Factory; openEditor: () => void }) {
  const code = f.source || (!f.busy ? f.part?.code : "");
  const lines = useRef<HTMLDivElement>(null);
  const streaming = f.stages[1].status === "running";
  useEffect(() => {
    const node = lines.current;
    if (node) node.scrollTop = streaming ? node.scrollHeight : 0;
  }, [code, streaming]);
  return (
    <section className="code-section">
      <div className="section-heading">
        <button className="title-button" onClick={openEditor} disabled={!!f.busy || f.waiting}>
          <Code2 />
          CadQuery 代码
        </button>
        <div className="flex items-center gap-1">
          <button
            aria-label="复制代码"
            title="复制代码"
            className="small-icon"
            disabled={!code}
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(code ?? "");
                f.toast("代码已复制");
              } catch {
                f.toast("浏览器拒绝复制，请在编辑器中手动选择代码");
              }
            }}
          >
            <Copy />
          </button>
          <button
            aria-label="打开代码编辑器"
            title="打开代码编辑器"
            className="small-icon"
            disabled={!!f.busy || f.waiting}
            onClick={openEditor}
          >
            <Expand />
          </button>
        </div>
      </div>
      {code ? (
        <div className="code-preview">
          <div
            ref={lines}
            role="region"
            tabIndex={0}
            aria-label="CadQuery 源码预览"
            aria-busy={streaming}
            className="code-lines"
          >
            <SourceLines code={code} />
          </div>
          {!f.busy && (
            <button className="edit-code-float" onClick={openEditor} disabled={f.waiting}>
              <PenLine size={12} />
              编辑
            </button>
          )}
        </div>
      ) : (
        <button className="empty-code" onClick={openEditor} disabled={!!f.busy || f.waiting}>
          <Play size={16} />
          {f.busy ? "等待模型返回源码" : "打开编辑器编译 Python"}
        </button>
      )}
    </section>
  );
}

export default function Inspector({
  factory: f,
  openEditor,
  showReport,
  showLog,
  showFailures,
  showHeat,
  reinforce,
}: Props) {
  const dfm = f.part?.dfm;
  const running = f.stages.find((r) => r.status === "running");
  const wall = dfm?.wall;
  const warn = !!dfm?.needs_attention || !!f.loadCheck;
  const risk = dfm?.strength;
  const canStrengthen =
    dfm && (dfm.wall.thin || dfm.overhang.severe || risk?.level === "high" || f.loadCheck);
  return (
    <aside className="inspector panel scroll-panel" aria-label="编译与体检">
      <section className="pipeline-section">
        <div className="section-heading">
          <h2>
            <Activity />
            编译流水线
          </h2>
          <button className="text-button" onClick={showLog}>
            日志
            <ChevronRight />
          </button>
        </div>
        <ol aria-live="polite" className="stages">
          {f.stages.map((row, i) => (
            <Step
              key={row.index}
              row={row}
              index={i}
              chars={row.index === f.tokens?.index ? f.tokens.chars : undefined}
            />
          ))}
        </ol>
        {f.review.plan && !f.busy && (
          <button className="repair-note" onClick={() => f.review.setOpen(true)}>
            <Sparkles size={13} /> 草图待确认 · 核对形状与尺寸 <ChevronRight size={13} />
          </button>
        )}
        {!!f.repairs.length && (
          <button onClick={showLog} className="repair-note">
            <Sparkles size={13} />
            自动修复 {f.repairs.length} / 3 <ChevronRight size={13} />
          </button>
        )}
        {!!running && (
          <div role="status" className="live-note">
            {running.model && <code className="running-model">{running.model}</code>}
            {running.detail}
          </div>
        )}
        {f.busy && f.repairs.length > 0 && (
          <div role="alert" className="repair-cause">
            {f.repairs.at(-1)?.trace.trim().split("\n").at(-1)?.slice(0, 180)}
          </div>
        )}
        {!f.busy && f.failures.entries.length > 0 && (
          <button className="failed-link" onClick={showFailures}>
            <OctagonAlert size={14} />
            失败记录
            <span>{f.failures.entries.length}</span>
            <ChevronRight size={14} />
          </button>
        )}
      </section>
      <section className="report-section">
        <div className="section-heading">
          <button className="title-button" onClick={showReport} disabled={!dfm}>
            <ShieldCheck />
            DFM 体检报告
          </button>
          {dfm && (
            <button className={"badge " + (warn ? "caution" : "valid")} onClick={showReport}>
              {warn ? <TriangleAlert /> : <CheckCheck />}
              {warn ? "需关注" : "校验通过"}
            </button>
          )}
        </div>
        {dfm ? (
          <div className="report-main">
            <div className="metrics">
              <div>
                <span>
                  <Cuboid />
                  体积
                </span>
                <strong>
                  {Number(dfm.volume_cm3.toFixed(dfm.volume_cm3 < 1 ? 3 : 1))}
                  <em>cm³</em>
                </strong>
              </div>
              <div>
                <span>
                  <Weight />
                  估算耗材
                </span>
                <strong>
                  {weight(dfm.mass_g)}
                  <em>g</em>
                </strong>
              </div>
              <div>
                <span>
                  <Clock3 />
                  预计耗时
                </span>
                <strong>{printTime(dfm.seconds)}</strong>
              </div>
            </div>
            <div className="checks">
              <button onClick={showReport}>
                <span>STEP 尺寸</span>
                <b>
                  {dfm.step_dimensions_mm.map((v) => Number(v.toFixed(2))).join(" × ")} <small>mm</small>
                </b>
              </button>
              {f.part?.spec.concept && (f.part.kind === "generate" || f.part.kind === "reinforce") && (
                <button onClick={showReport} title="与上方 STEP 实测尺寸对照，草图只表示大致外形">
                  <span>已确认草图</span>
                  <b>{f.part.spec.concept.dimensions_mm.map(v => +v.toFixed(2)).join(" × ")} <small>mm</small></b>
                </button>
              )}
              <button onClick={showReport}>
                <span>水密性</span>
                <b className="ok-text">
                  <Check size={14} />
                  水密流形
                </b>
              </button>
              <button onClick={() => showHeat("wall")} title="查看薄壁热力图">
                <span>
                  最小壁厚<span className="sampling">采样</span>
                </span>
                <b className={wall?.thin ? "warn-text" : ""}>
                  {wall?.min_mm != null ? (
                    <>
                      {Number(wall.min_mm.toFixed(2))} <small>mm</small>
                    </>
                  ) : (
                    "无有效采样"
                  )}
                </b>
              </button>
              <button onClick={() => showHeat("overhang")}>
                <span>
                  悬垂面积 <small>&gt; 45°</small>
                </span>
                <b className={dfm.overhang.severe ? "warn-text" : "accent-text"}>
                  {Number(dfm.overhang.area_pct.toFixed(2))}% <ArrowUpRight size={12} />
                </b>
              </button>
            </div>
            {(risk?.load_requested || wall?.thin || f.loadCheck) && (
              <div
                className={
                  "load-warning" + (risk?.level === "high" || wall?.thin || f.loadCheck ? "" : " review")
                }
                role={risk?.level === "high" || wall?.thin || f.loadCheck ? "alert" : "status"}
              >
                <strong>
                  <TriangleAlert size={15} />
                  {f.loadCheck
                    ? f.simulationDirty
                      ? "受力条件已变更"
                      : f.loadCheck.reference_divisor ? "峰值超出初筛参考值" : "峰值应力超限"
                    : risk?.level === "high"
                      ? "结构强度不足风险"
                      : wall?.thin
                        ? "局部壁厚不足"
                        : "承重待验证"}
                </strong>
                <p>
                  {f.part?.spec.constraints.includes("按单个开口挂钩理解，未指定安装方式。") &&
                    "按单个开口挂钩建模，安装方式未指定。"}
                  {wall?.thin
                    ? `采样最薄 ${wall.min_mm} mm，低于 ${wall.threshold_mm} mm 工艺阈值。`
                    : risk?.reinforcement_requested
                      ? "加强版已复测壁厚。"
                      : ""}
                  {f.simulationDirty
                    ? "请重新求解。"
                    : f.simulation
                      ? `${f.simulation.material ?? "默认 PLA"} 试算 ${f.simulation.load_kg} kg，峰值 ${f.simulation.peak_mpa.toPrecision(3)} MPa。`
                      : risk?.load_requested &&
                        (risk.load_kg ? `目标 ${risk.load_kg} kg，` : "载荷未量化，")}
                  {risk?.load_requested && "请核对支点并做实物验证。"}
                </p>
                {dfm.load_check && (
                  <p>
                    同工况复算峰值从 {dfm.load_check.before.peak_mpa.toPrecision(3)} 降至{" "}
                    {dfm.load_check.after.peak_mpa.toPrecision(3)} MPa。
                  </p>
                )}
                <button
                  className="text-button"
                  onClick={() => showHeat(wall?.thin && !f.loadCheck ? "wall" : "stress")}
                >
                  {f.loadCheck ? "检查受力条件" : wall?.thin ? "定位薄壁面" : "设置受力条件"}
                  <ArrowUpRight size={13} />
                </button>
              </div>
            )}
            {!dfm.fits_bed && (
              <div className="warning">
                <OctagonAlert />
                当前朝向超出 256 mm 热床
              </div>
            )}
            {!dfm.bed_contact_mm2 && (
              <div className="warning">
                <TriangleAlert />
                与热床接触不足，请调整朝向
              </div>
            )}
            {canStrengthen ? (
              <>
                <button
                  className="strengthen"
                  aria-describedby="report-strength-note"
                  disabled={!!f.busy || f.waiting || f.simulationDirty}
                  onClick={reinforce}
                >
                  <Sparkles />
                  {f.loadCheck ? "按当前工况加强" : "AI 一键物理加强"}
                </button>
                <ReinforcementNote
                  id="report-strength-note"
                  kind={f.loadCheck ? "load" : dfm.overhang.severe && !wall?.thin ? "overhang" : "thickness"}
                />
              </>
            ) : (
              <button className="report-more" onClick={showReport}>
                <Layers3 />
                PLA · 20% 填充
                <span>
                  完整报告
                  <ChevronRight />
                </span>
              </button>
            )}
          </div>
        ) : (
          <div className="empty-report">
            <FileBox size={24} strokeWidth={1.5} />
            <p>等待几何校验</p>
            <small>完成后显示实际尺寸与打印估算</small>
          </div>
        )}
      </section>
      <Preview factory={f} openEditor={openEditor} />
    </aside>
  );
}
