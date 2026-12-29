"use client";

import dynamic from "next/dynamic";
import Image from "next/image";
import { useCallback, useEffect, useState } from "react";
import { thinLoadConflict } from "@/lib/strength";
import { parameterUnit } from "@/lib/specText";
import {
  ArrowLeft,
  Box,
  Check,
  CircleAlert,
  FileImage,
  LoaderCircle,
  LockKeyhole,
  PencilRuler,
  RefreshCw,
  TriangleAlert,
} from "lucide-react";
import type { Basis, Params, Plan } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import { Modal } from "./Dialogs";
import SpecText from "./SpecText";

const ConceptDrawing = dynamic(() => import("./ConceptDrawing"), {
  ssr: false,
  loading: () => (
    <div className="drawing-view" role="status">
      正在载入草图视口
    </div>
  ),
});

const origins: Record<Basis, string> = {
  text: "文字指定",
  drawing: "图纸读数",
  estimate: "估算",
  edited: "已修改",
};
const tolerance = "tolerance_mm";
type Fields = Record<string, string | boolean>;
type Props = {
  factory: Factory;
  plan: Plan;
  confirm: (plan: Plan) => void;
  edit: () => void;
};

function fieldValues(values: Params): Fields {
  return Object.fromEntries(
    Object.entries(values).map(([k, v]) => [k, typeof v === "boolean" ? v : String(v)]),
  );
}

function readFields(fields: Fields): Params | null {
  const result: Params = {};
  for (const [key, value] of Object.entries(fields)) {
    if (typeof value === "boolean") {
      result[key] = value;
      continue;
    }
    const text = value.trim();
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) || Math.abs(Number(text)) > 10000) return null;
    result[key] = Number(text);
  }
  return result;
}

function Preview({ plan, factory: f, onReady }: Pick<Props, "plan" | "factory"> & { onReady: () => void }) {
  const [photo, setPhoto] = useState<number | null>(null);
  const { concept } = plan.spec;
  const images = concept.views.length === f.photos.items.length ? f.photos.items : [];
  const image = photo === null ? null : images[photo];
  return (
    <section className="review-drawing" aria-label="外形预览">
      <div className="review-tabs">
        <button aria-pressed={!image} onClick={() => setPhoto(null)}>
          <Box size={15} /> 3D 草图
        </button>
        {images.map((item, index) => (
          <button key={item.id} aria-pressed={photo === index} onClick={() => setPhoto(index)}>
            <FileImage size={14} /> 图 {index + 1}
          </button>
        ))}
      </div>
      <div className="drawing-stage">
        {image ? (
          <>
            <div className="drawing-view">
              <Image
                unoptimized
                src={"data:image/jpeg;base64," + image.data}
                width={image.width}
                height={image.height}
                alt={"参考图 " + ((photo ?? 0) + 1)}
              />
            </div>
            <div className="drawing-control">
              <span>{image.view === "未指定" ? "未指定视角" : image.view}</span>
              <button className="text-button" onClick={() => setPhoto(null)}>
                返回 3D 草图
              </button>
            </div>
          </>
        ) : (
          <ConceptDrawing mesh={plan.mesh} profile={concept.profile} onReady={onReady} />
        )}
      </div>
      <div className="drawing-extents">
        <header>
          草图外廓 <span>mm</span>
        </header>
        {plan.mesh.dimensions_mm.map((size, i) => (
          <span key={i}>
            <b>{"XYZ"[i]}</b>
            {+size.toFixed(3)}
          </span>
        ))}
      </div>
      <p className="drawing-note">
        草图用于核对轮廓和比例。圆角、螺纹等细节可能省略，最终尺寸以生成后的实体测量为准。
      </p>
    </section>
  );
}

function ReviewForm({ plan, factory: f, confirm, edit }: Props) {
  const { spec, request } = plan;
  const { concept } = spec;
  const initial: Params = { ...spec.params, [tolerance]: spec.tolerance_mm };
  const [fields, setFields] = useState<Fields>(() => fieldValues(initial));
  const [error, setError] = useState("");
  const [drawn, setDrawn] = useState(false);
  const onReady = useCallback(() => setDrawn(true), []);
  const { updating } = f.review;
  const values = readFields(fields);
  const dirty = !values || Object.keys(initial).some((k) => values[k] !== initial[k]);
  const invalid = !values || Number(values[tolerance]) < 0 || Number(values[tolerance]) > 10;
  const unconfirmed = Object.entries(concept.sources).filter(
    ([key, basis]) =>
      basis === "estimate" &&
      !concept.locked.includes(key) &&
      !(request.mode === "reinforce" && key === tolerance),
  ).length;
  const revised = Object.values(concept.sources).some((b) => b === "edited");
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setExpired(true), Math.max(0, plan.expires - Date.now()));
    return () => clearTimeout(timer);
  }, [plan.expires]);
  const label = (k: string) => (k === tolerance ? "装配间隙" : spec.labels[k] || k);
  const reinforcement = request.mode === "reinforce";
  async function update() {
    if (!values || invalid || !dirty || updating) return;
    setError("");
    const { tolerance_mm, ...params } = values;
    try {
      await f.review.update(params, Number(tolerance_mm));
    } catch (e) {
      setError(e instanceof Error ? e.message : "重算未完成，已保留上一版草图。");
    }
  }
  return (
    <>
      <div className="review-main">
        <Preview plan={plan} factory={f} onReady={onReady} />
        <section className="review-fields" aria-label="需求解读与尺寸">
          <div className="review-name">
            <small>
              {reinforcement || request.strengthen
                ? "加强方案"
                : concept.views.length
                  ? "图文方案"
                  : "文字方案"}
            </small>
            <h3>
              <SpecText spec={spec} text={spec.title} />
            </h3>
          </div>
          <p className="review-shape">
            <SpecText spec={spec} text={concept.shape} />
          </p>
          {f.review.conflict && (
            <div className="review-cautions" role="alert">
              <strong>
                <CircleAlert size={15} /> 草图版本已变化
              </strong>
              <p>已载入最近一次保存的尺寸。刚才的操作没有提交，请重新核对后再确认。</p>
            </div>
          )}
          {request.mode === "generate" && thinLoadConflict(request.prompt) && (
            <div className="review-cautions">
              <strong>
                <TriangleAlert size={15} /> 超薄与承重要求存在冲突
              </strong>
              <p>
                {request.strengthen ? "已要求加强受力部位。" : "可返回修改需求，选择 AI 一键物理加强。"}
                草图无法验证实际承重，请核对材料、受力方向和最薄截面。
              </p>
            </div>
          )}
          {request.mode === "reinforce" && request.load_check && (
            <p className="review-caption">
              沿用原工况，固定 {request.load_check.fixed} 面，沿 {request.load_check.direction} 方向施加{" "}
              {request.load_check.load_kg} kg 载荷。采用{request.load_check.material ?? "默认 PLA 参数"}，
              {request.load_check.reference_divisor
                ? `初筛参考值（较低拉伸强度 ÷ ${request.load_check.reference_divisor}）`
                : "手填许用应力"} {request.load_check.allowable_mpa} MPa。
            </p>
          )}
          {concept.observations.map((note, i) => (
            <p key={i} className="review-observation">
              <b>
                图 {i + 1}
                {concept.views[i] !== "未指定" && " · " + concept.views[i]}
              </b>
              <SpecText spec={spec} text={note} />
            </p>
          ))}
          {concept.views.length > 0 && !f.photos.items.length && (
            <p className="review-caption">
              图片只在原页面临时保留。这里已恢复识别结果和草图，重新规划时请再次添加图片。
            </p>
          )}
          {(unconfirmed > 0 || !!concept.uncertainties.length || !!concept.views.length) && (
            <div className="review-cautions">
              <strong>
                <CircleAlert size={15} /> 请重点核对{unconfirmed > 0 && " · " + unconfirmed + " 项估算"}
              </strong>
              {concept.views.length > 0 && (
                <p>照片无法直接确定实际比例，请用实测值复核图纸读数和估算尺寸。</p>
              )}
              {concept.uncertainties.map((note, i) => (
                <p key={i}>
                  <SpecText spec={spec} text={note} />
                </p>
              ))}
              {!concept.uncertainties.length && !concept.views.length && (
                <p>未指定的尺寸由模型估算，请检查装配位置和间隙。</p>
              )}
            </div>
          )}
          <div className="review-heading">
            <h4>
              <PencilRuler size={16} /> 尺寸与参数
            </h4>
            <span>可直接修改</span>
          </div>
          {Object.keys(initial).map((key) => {
            const origin = concept.sources[key] ?? "estimate";
            const locked = concept.locked.includes(key) || (reinforcement && key === tolerance);
            const value = fields[key];
            const unit = parameterUnit(key);
            const pending = !values ? value !== fieldValues(initial)[key] : values[key] !== initial[key];
            const change = (next: string | boolean) => {
              setFields((current) => ({ ...current, [key]: next }));
              setError("");
            };
            return (
              <label key={key} className="review-row">
                <span title={key}>{label(key)}</span>
                <em className={locked ? "locked" : pending ? "edited" : origin}>
                  {locked ? (
                    <>
                      <LockKeyhole size={11} /> 保留
                    </>
                  ) : pending ? (
                    "待更新"
                  ) : (
                    origins[origin]
                  )}
                </em>
                {typeof value === "boolean" ? (
                  <button
                    role="switch"
                    aria-label={label(key)}
                    aria-checked={value}
                    className="review-switch"
                    disabled={locked || updating}
                    onClick={() => change(!value)}
                  >
                    {value ? "启用" : "关闭"}
                    <i />
                  </button>
                ) : (
                  <span className="review-field">
                    <input
                      aria-label={label(key)}
                      inputMode="decimal"
                      spellCheck={false}
                      readOnly={locked}
                      disabled={updating}
                      value={value}
                      maxLength={20}
                      onChange={(e) => change(e.target.value)}
                    />
                    {unit && <span>{unit}</span>}
                  </span>
                )}
              </label>
            );
          })}
          {concept.unlinked.length > 0 && (
            <p className="review-caption">
              以下参数会传入正式建模，草图未表现其变化。{concept.unlinked.map(label).join("、")}
            </p>
          )}
          {spec.load_kg !== null && (
            <p className="review-caption">目标载荷 {spec.load_kg} kg，草图阶段尚未校核强度。</p>
          )}
          {revised && (
            <p className="review-caption">说明中的参数已随草图更新，正式建模采用上方核对后的数值。</p>
          )}
          <details className="review-details">
            <summary>原始需求与设计约束</summary>
            {request.mode === "generate" && <p>{request.prompt}</p>}
            {spec.constraints.map((note, i) => (
              <p key={i}>
                <SpecText spec={spec} text={note} />
              </p>
            ))}
          </details>
        </section>
      </div>
      <div className="review-actions">
        <span role={error || expired ? "alert" : "status"} className={error || expired ? "bad-text" : ""}>
          {(error || expired) && <TriangleAlert size={16} />}
          {expired
            ? "草图已过期，请返回修改需求并重新预览。"
            : error ||
              (updating
                ? "正在重算草图轮廓与外廓尺寸…"
                : invalid
                  ? "请输入有效数值，装配间隙范围为 0–10 mm。"
                  : dirty
                    ? "说明和草图仍显示上次结果。请更新草图，重算不调用模型。"
                    : revised
                      ? "草图已更新，请核对后再生成。"
                      : "尚未生成打印件。确认后调用编程模型，按用量计费。")}
        </span>
        <div className="review-buttons">
          <button className="button secondary" disabled={updating} onClick={edit}>
            <ArrowLeft size={15} /> 修改需求
          </button>
          {dirty && (
            <button
              className="button secondary revise"
              disabled={updating || invalid || expired}
              onClick={update}
            >
              {updating ? <LoaderCircle size={15} className="spin" /> : <RefreshCw size={15} />}
              更新草图
            </button>
          )}
          <button
            className="button primary"
            disabled={updating || dirty || expired || !drawn}
            onClick={() => confirm(plan)}
          >
            <Check size={16} /> 确认并生成
          </button>
        </div>
      </div>
    </>
  );
}

export default function PlanReview(props: Props) {
  const { review } = props.factory;
  return (
    <Modal
      kind="plan-review"
      active={review.open}
      title="核对形状与尺寸"
      close={review.updating ? undefined : () => review.setOpen(false)}
    >
      <ReviewForm key={props.plan.version} {...props} />
    </Modal>
  );
}
