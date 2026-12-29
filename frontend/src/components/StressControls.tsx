"use client";

import { useEffect, useRef, useState } from "react";
import {
  Axis3D,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  LoaderCircle,
  Move3D,
  RotateCcw,
} from "lucide-react";
import { cue } from "@/lib/Feedback";
import { stress as validStress } from "@/lib/contracts";
import { stressNumber } from "@/lib/stressInput";
import { api, jsonPost } from "@/lib/api";
import { axes, type Part, type StressInput, type LoadCheck, type StressMaterial } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import ReinforcementNote from "./ReinforcementNote";

function MaterialBasis({ material }: { material?: StressMaterial }) {
  return (
    <details className="stress-basis">
      <summary>{material ? "查看取值依据与计算假设" : "如何选择许用应力？"}</summary>
      {material ? (
        <p>
          100% 填充试样的拉伸强度典型值为 XY 向 {material.tensile_xy_mpa} MPa、Z 向 {material.tensile_z_mpa}{" "}
          MPa。取较小值除以 {material.reference_divisor}，得到 {material.reference_mpa}{" "}
          MPa。除数由工作台设定，仅用于初筛。已有经验证的许用应力时，可直接改写数值。
          <a href={material.source} target="_blank" rel="noopener noreferrer">
            拓竹材料数据表 <ExternalLink size={11} />
          </a>
        </p>
      ) : (
        <p>
          许用应力用于和计算峰值比较。选与线轴标签一致的耗材即可自动填写。其他材料可填经实际打印工艺验证的许用值，或留空。
        </p>
      )}
      <p>
        固定选定端面，在对端节点均分载荷。按均质实心模型计算，
        {material ? "采用 Z 向弹性模量" : "沿用默认 PLA 参数"} E = {material?.young_mpa ?? 3000} MPa，
        假设泊松比为 0.35。实际强度受打印方向、填充、层间结合和温度影响，承重件须实测。
      </p>
    </details>
  );
}

export default function StressControls({
  part,
  visible,
  factory,
  checkLoad,
}: {
  part: Part;
  visible: boolean;
  factory: Factory;
  checkLoad: (load: LoadCheck) => void;
}) {
  const { simulation: value, setSimulationDirty: onDirty, loadCheck } = factory;
  const disabled = !!factory.busy || factory.waiting;
  const catalog = factory.boot?.stress_materials ?? [];
  const prior = value ?? part.dfm.load_check;
  const [boundary, setBoundary] = useState<Pick<StressInput, "fixed" | "direction">>({
    fixed: prior?.fixed ?? (part.dfm.inspection?.hook_opening_mm ? "-Y" : "-Z"),
    direction: prior?.direction ?? "-Z",
  });
  const [load, setLoad] = useState(
    String(prior?.load_kg ?? part.spec.load_kg ?? (part.dfm.strength?.thin_load_conflict ? "" : 1)),
  );
  const [name, setName] = useState(prior?.material ?? "");
  const material = catalog.find((m) => m.name === name);
  // null follows the data sheet. An empty string is an intentional opt-out.
  const [manual, setManual] = useState<string | null>(
    prior?.reference_divisor ? null : String(prior?.allowable_mpa ?? ""),
  );
  const limit = manual ?? String(material?.reference_mpa ?? "");
  const reference = manual === null ? material?.reference_divisor : undefined;
  const kg = stressNumber(load, "kg");
  const allowable = limit.trim() ? stressNumber(limit, "MPa") : undefined;
  const missing = !!name && !material;
  const invalid = kg === null || allowable === null || missing;
  const exceeded = !!loadCheck;
  const changed =
    value &&
    (value.load_kg !== kg ||
      value.fixed !== boundary.fixed ||
      value.direction !== boundary.direction ||
      value.material !== material?.name ||
      value.reference_divisor !== reference ||
      value.allowable_mpa !== allowable);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(!value);
  useEffect(
    () => () => {
      controller.current?.abort();
      onDirty(false);
    },
    [onDirty],
  );
  useEffect(() => {
    onDirty(!!changed || pending || (!!value && !!error));
  }, [changed, pending, value, error, onDirty]);
  async function analyze() {
    if (pending || disabled || invalid) return;
    const settings: StressInput = { ...boundary, load_kg: kg, material: material?.name };
    controller.current?.abort();
    cue("start");
    const ctrl = new AbortController();
    controller.current = ctrl;
    setError("");
    setPending(true);
    try {
      const data = await api("parts/" + part.id + "/stress", validStress, jsonPost(settings, ctrl.signal));
      if (
        data.face_mpa.length !== part.dfm.triangles ||
        data.load_kg !== settings.load_kg ||
        data.material !== settings.material ||
        data.young_mpa !== (material?.young_mpa ?? 3000) ||
        data.poisson !== 0.35 ||
        data.fixed !== settings.fixed ||
        data.direction !== settings.direction
      )
        throw new Error("应力结果与当前材料、网格或边界条件不一致，未加载热力图。");
      if (!ctrl.signal.aborted) {
        const failed = allowable !== undefined && data.peak_mpa > allowable;
        cue(failed ? "error" : "done");
        factory.acceptSimulation(part.id, {
          ...data,
          allowable_mpa: allowable,
          reference_divisor: reference,
        });
        panel.current?.scrollTo(0, 0);
        const wide = (panel.current?.closest(".viewport")?.clientWidth ?? 0) >= 650;
        setOpen(failed && wide);
      }
    } catch (e) {
      if (!ctrl.signal.aborted) {
        cue("error");
        setError((e as Error).message);
      }
    } finally {
      if (!ctrl.signal.aborted) setPending(false);
    }
  }
  if (!visible) return null;
  if (!open && value) {
    return (
      <button
        className={"stress-result floating" + (exceeded ? " exceeded" : "")}
        aria-expanded={false}
        aria-label="展开静力分析结果"
        title="均质实心近似，点击检查边界条件和位移"
        onClick={() => setOpen(true)}
      >
        <span className="stress-summary">
          {changed ? "上次结果 · " : exceeded ? (value.reference_divisor ? "超参考值 · " : "超限 · ") : ""}
          {value.load_kg} kg · 峰值 <b>{value.peak_mpa.toPrecision(3)} MPa</b>
        </span>
        <ChevronDown size={14} />
      </button>
    );
  }
  return (
    <div className="stress-panel floating" ref={panel}>
      <button
        className="flex w-full justify-between items-center gap-2"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span className="flex items-center gap-2">
          <Axis3D size={15} />
          静力分析 · {material ? `E = ${material.young_mpa / 1000} GPa` : missing ? "请选择材料" : "PLA"}
        </span>
        {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
      </button>
      {value && (
        <div className="stress-summary">
          {changed && <span className="warn-text">输入已变更，图中仍为上次结果。</span>}
          {changed && <span>上次材料 · {value.material ?? "默认 PLA"}</span>}
          <b>峰值 {value.peak_mpa.toPrecision(3)} MPa</b>
          <span>最大位移 {value.displacement_mm.toPrecision(3)} mm</span>
          <span>
            {value.elements.toLocaleString()} 个四面体 · {value.load_kg} kg
          </span>
          {value.surface && (
            <span>
              表面 {value.surface.node_mpa.length.toLocaleString()} 个节点 ·{" "}
              {value.reference_divisor
                ? "色带至参考值"
                : value.allowable_mpa
                  ? "色带至许用值"
                  : "色带至 99 分位"}
            </span>
          )}
          <span>
            固定 {value.fixed} 端，向 {value.direction} 加载
          </span>
          {value.allowable_mpa !== undefined && (
            <span className={exceeded ? "bad-text" : ""} role={exceeded ? "alert" : "status"}>
              {exceeded ? "峰值超出" : "峰值未超出"}
              {value.reference_divisor ? "初筛参考值" : "所填许用应力"} {value.allowable_mpa} MPa
            </span>
          )}
          {loadCheck && !changed && (
            <>
              <button
                type="button"
                className="strengthen"
                aria-describedby="stress-strength-note"
                disabled={pending || disabled || !!error}
                onClick={() => checkLoad(loadCheck)}
              >
                AI 一键物理加强
              </button>
              <ReinforcementNote id="stress-strength-note" kind="load" />
            </>
          )}
        </div>
      )}
      {open && (
        <>
          <div className="stress-form">
            <label className="stress-material">
              打印材料
              <select
                aria-label="打印材料"
                value={name}
                disabled={pending}
                onChange={(e) => {
                  const next = e.target.value;
                  setName(next);
                  setManual(next ? null : "");
                  setError("");
                }}
              >
                <option value="">未指定 · 沿用默认 PLA 参数</option>
                {missing && (
                  <option disabled value={name}>
                    原材料数据不可用
                  </option>
                )}
                {catalog.map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              载荷 (kg)
              <input
                aria-label="载荷 kg"
                type="text"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                disabled={pending}
                aria-invalid={kg === null}
                aria-describedby={kg === null ? "stress-load-error" : undefined}
                value={load}
                onChange={(e) => setLoad(e.target.value)}
                onBlur={() => {
                  if (kg !== null) setLoad(String(kg));
                }}
              />
            </label>
            {(["fixed", "direction"] as const).map((k) => (
              <label key={k}>
                {k === "fixed" ? "固定端" : "力方向"}
                <select
                  value={boundary[k]}
                  disabled={pending}
                  onChange={(e) => {
                    const axis = axes.find((a) => a === e.target.value);
                    if (axis) setBoundary({ ...boundary, [k]: axis });
                  }}
                >
                  {axes.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            ))}
            <div className="stress-limit">
              <div className="stress-limit-heading">
                <label htmlFor="stress-limit">许用应力 (MPa)</label>
                {material ? (
                  reference ? (
                    <span className="auto-limit">自动 · 初筛参考</span>
                  ) : (
                    <button type="button" disabled={pending} onClick={() => setManual(null)}>
                      <RotateCcw size={11} /> 恢复参考值
                    </button>
                  )
                ) : (
                  <span>选填</span>
                )}
              </div>
              <input
                id="stress-limit"
                type="text"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                value={limit}
                aria-label="许用应力 MPa"
                aria-invalid={allowable === null}
                aria-describedby="stress-limit-help"
                placeholder={material ? "已留空，仅计算应力和位移" : "选择打印材料可自动填写"}
                disabled={pending}
                // Replacing the reference with identical text is still a manual edit.
                onInput={(e) => setManual(e.currentTarget.value)}
                onBlur={() => {
                  if (manual !== null && allowable !== null) setManual(String(allowable ?? ""));
                }}
              />
            </div>
          </div>
          {missing && (
            <p className="bad-text" role="alert">
              请重新选择打印材料或切换至未指定。
            </p>
          )}
          {kg === null && (
            <p id="stress-load-error" className="bad-text" role="alert">
              载荷需大于 0 且不超过 5000 kg。小数请用小数点。
            </p>
          )}
          {allowable === null ? (
            <p id="stress-limit-help" className="bad-text" role="alert">
              请填大于 0 且不超过 1,000,000 的 MPa 数值，或留空。请用小数点，不要加千位分隔符。
            </p>
          ) : (
            <p id="stress-limit-help" aria-live="polite">
              {reference && material ? (
                <>
                  较低拉伸强度 {Math.min(material.tensile_xy_mpa, material.tensile_z_mpa)} ÷ {reference} ={" "}
                  <b>{material.reference_mpa} MPa</b>
                </>
              ) : allowable !== undefined ? (
                <>按手填值判断是否超限。切换材料将更新数值。</>
              ) : (
                <>留空只计算应力和位移，不判断是否超限。</>
              )}
            </p>
          )}
          <MaterialBasis material={material} />
          {error && (
            <p className="bad-text" role="alert">
              {error}
            </p>
          )}
          <button className="button primary" disabled={pending || disabled || invalid} onClick={analyze}>
            {pending ? <LoaderCircle className="spin" size={14} /> : <Move3D size={14} />}
            {pending ? "正在剖分网格并求解静力" : "运行有限元分析"}
          </button>
        </>
      )}
      <small>仅供静载初筛，实际承重需实物验证。</small>
    </div>
  );
}
