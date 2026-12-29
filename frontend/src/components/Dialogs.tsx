"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ChevronRight,
  Download,
  FileCode2,
  FileJson2,
  LoaderCircle,
  LockKeyhole,
  Play,
  Trash2,
  X,
} from "lucide-react";
import { duration, file, kindName, routingLabels, stageNames, type Boot, type FailedBuild, type ModelRouting, type Part } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import FaceTable from "./FaceTable";
import SpecText from "./SpecText";
import HubConnection from "./HubConnection";
import FailureHistory, { FailureDetails } from "./FailureHistory";

const Editor = dynamic(() => import("./Editor"), {
  ssr: false,
  loading: () => (
    <div className="editor-loading">
      <LoaderCircle className="spin" />
      <span>正在加载 Python 编辑器</span>
    </div>
  ),
});
export type Sheet = "history" | "system" | "editor" | "report" | "spec" | "log" | "failures";
const titles: Record<Sheet, string> = {
  history: "设计历史",
  system: "工作台与引擎",
  editor: "CadQuery 编辑器",
  report: "DFM 完整报告",
  spec: "工程规格",
  log: "编译日志",
  failures: "失败记录",
};

export function Modal({
  active = true,
  title,
  close,
  children,
  kind,
}: {
  active?: boolean;
  title: string;
  close?: () => void;
  children: ReactNode;
  kind: string;
}) {
  const node = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!active) return;
    const el = node.current;
    el?.showModal();
    return () => el?.close();
  }, [active]);
  return (
    <dialog
      className={"modal " + kind}
      ref={node}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close?.();
      }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close?.();
      }}
    >
      <div className="modal-inner">
        <div className="modal-heading">
          <h2>{title}</h2>
          {close && (
            <button className="icon-button" aria-label="关闭" onClick={close}>
              <X />
            </button>
          )}
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Login({ factory: f }: { factory: Factory }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  return (
    <Modal title="访问工作台" kind="login">
      <form
        className="modal-body"
        onSubmit={async (e) => {
          e.preventDefault();
          setLoading(true);
          setError("");
          try {
            await f.login(password);
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setLoading(false);
          }
        }}
      >
        <p>此工作台已启用访问保护。</p>
        <input
          autoFocus
          type="password"
          aria-label="访问密码"
          placeholder="输入访问密码"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error && <p className="bad-text">{error}</p>}
        <button type="submit" className="button primary" disabled={!password || loading}>
          <LockKeyhole size={15} />
          进入工作台
        </button>
      </form>
    </Modal>
  );
}
function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="detail-row">
      <span>{name}</span>
      <b>{children}</b>
    </div>
  );
}
function Report({ part }: { part: Part }) {
  const d = part.dfm;
  const m = d.inspection;
  return (
    <div className="modal-body">
      <h3>实体与文件</h3>
      <Row name="STL 包围盒 · X / Y / Z">{d.dimensions_mm.join(" × ")} mm</Row>
      <Row name="STEP 回读尺寸">{d.step_dimensions_mm.map((n) => +n.toFixed(4)).join(" × ")} mm</Row>
      {part.spec.concept && (
        <Row name="初始确认草图外廓">{part.spec.concept.dimensions_mm.join(" × ")} mm</Row>
      )}
      <Row name="三角面 / 顶点">
        {d.triangles.toLocaleString()} / {d.vertices.toLocaleString()}
      </Row>
      <Row name="水密 / 流形 / 一致绕序">
        {[d.watertight, d.manifold, d.consistent_winding].map((v) => (v ? "通过" : "失败")).join(" / ")}
      </Row>
      <Row name="STEP 有效实体">{d.solid_count} 个</Row>
      {d.step_self_interference === false && <Row name="STEP 自干涉检测 · OCCT">未发现自干涉</Row>}
      {d.vertex_links !== undefined && <Row name="流形顶点邻域">{d.vertex_links.toLocaleString()} 个</Row>}
      {d.self_intersections !== undefined && (
        <Row name="三角面自交检测 · CGAL">{d.self_intersections ? "发现自交" : "通过"}</Row>
      )}
      {d.stl_refined && <Row name="STL 网格细化">初次自交，细化后重新校验通过</Row>}
      <Row name="STL / STEP 体积">
        {d.volume_cm3} / {d.step_volume_cm3} cm³
      </Row>
      {d.step_max_bound_error_mm != null && (
        <>
          <Row name="STL / STEP 最大边界偏差">
            {d.stl_max_bound_error_mm} / {d.step_max_bound_error_mm} mm
          </Row>
          <Row name="STL / STEP 绝对体积偏差">
            {d.stl_volume_error_mm3} / {d.step_volume_error_mm3} mm³
          </Row>
        </>
      )}
      <Row name="256 × 256 mm 热床">{d.fits_bed ? "平面尺寸适配" : "超出范围"}</Row>
      <Row name="热床接触面积">{d.bed_contact_mm2} mm²</Row>
      <FaceTable part={part} />
      {m && Object.keys(m).length > 0 && (
        <>
          <h3>功能尺寸复核 · STL 实测</h3>
          {m.height_mm != null && <Row name="总高度">{m.height_mm} mm</Row>}
          {m.floor_mm != null && <Row name={m.floor_samples + " 点中心底厚"}>{m.floor_mm} mm</Row>}
          {m.bore_mm != null && <Row name="内腔中部直径">{m.bore_mm} mm</Row>}
          {m.outside_mm != null && <Row name="外径 · X/Y 平均">{m.outside_mm} mm</Row>}
          {m.center_bore_mm != null && <Row name="中心通孔直径">{m.center_bore_mm} mm</Row>}
          {m.gap_mm != null && (
            <Row name={m.gap_axis + " 向开放间隙 · " + m.gap_samples + " 点"}>{m.gap_mm} mm</Row>
          )}
          {m.opens && <Row name="夹口可进入方向">{m.opens}</Row>}
          {m.bite_depth_mm != null && (
            <Row name={"夹爪重叠深度 · " + m.bite_samples + " 点中位数"}>{m.bite_depth_mm} mm</Row>
          )}
          {m.arm_count != null && (
            <Row name={"挂臂 · " + m.arm_sections + " 个横截面"}>
              {m.arm_count} 个 · 宽 {m.arm_width_mm} mm
            </Row>
          )}
          {m.lip_rise_mm != null && <Row name="末端最小上翘高度">{m.lip_rise_mm} mm</Row>}
          {m.hook_opening_mm != null && (
            <Row name={"挂钩最小开口 · " + m.hook_sections + " 个截面"}>{m.hook_opening_mm} mm</Row>
          )}
          {m.shelf_thickness_mm != null && <Row name="承托面厚度">{m.shelf_thickness_mm} mm</Row>}
          {m.arm_gap_mm != null && <Row name="挂臂之间最小净距 · 截面">{m.arm_gap_mm} mm</Row>}
          {m.slot_removed_mm3 != null && <Row name="走线槽开关 · 材料减量">{m.slot_removed_mm3} mm³</Row>}
          {m.slot_width_mm != null && (
            <>
              <Row name="走线槽 · 宽 × 深 × 切入高度">
                {m.slot_width_mm} × {m.slot_depth_mm} × {m.slot_cut_height_mm} mm
              </Row>
              <Row name="相对夹爪中心偏移 · X">{m.slot_offset_mm} mm</Row>
            </>
          )}
          {m.through_holes != null && (
            <Row name={"Ø" + m.pitch_mm + " mm 分度圆贯通区域"}>{m.through_holes} 处</Row>
          )}
          {m.fastener_mm != null && <Row name="安装孔直径 · 中位数">{m.fastener_mm} mm</Row>}
          {m.spacing_error_deg != null && (
            <Row name="孔距等分角最大偏差 · 采样">{m.spacing_error_deg}°</Row>
          )}
          <p>
            通过网格射线抽查可识别的特征。{m.slot_removed_mm3 != null && "走线槽另对照开关前后的实体。"}
            装配、配合与实际承重还需用实物验证。
          </p>
        </>
      )}
      <h3>壁厚与支撑</h3>
      <Row name="法向有效样本">{d.wall.sample_count.toLocaleString()}</Row>
      <Row name="最小值 / 第 5 百分位">
        {d.wall.min_mm == null ? "无法采样" : d.wall.min_mm + " / " + d.wall.p05_mm + " mm"}
      </Row>
      <Row name={"低于 " + d.wall.threshold_mm + " mm 的采样面"}>{d.wall.thin_faces.length} 面</Row>
      <Row name="最大向下悬垂角">{d.overhang.max_deg}°</Row>
      <Row name="超过 45° 的面">
        {d.overhang.faces.length.toLocaleString()} 面 · {d.overhang.area_mm2} mm²
      </Row>
      <p>
        壁厚取向内射线与相对表面的交点距离，采样可能漏掉局部薄壁。悬垂角从竖直壁面起算，朝下水平面为
        90°，不计接触热床的面。请结合实际摆放和桥接能力决定支撑。
      </p>
      {d.strength?.load_requested && (
        <>
          <h3>结构预警与载荷</h3>
          <Row name="薄壁与承重冲突">
            {d.strength.thin_load_conflict ? "原始需求存在冲突" : "未检测到冲突"}
          </Row>
          <Row name="加强方案">{d.strength.reinforcement_requested ? "已复测壁厚" : "未应用壁厚加强"}</Row>
          <p>
            工艺阈值仅供打印筛查。请结合固定端、受力方向、材料、填充和层间结合情况做试验。当前没有承重认证。
          </p>
        </>
      )}
      {d.load_check && (
        <>
          <h3>同工况有限元复算</h3>
          <Row name="固定端与载荷">
            {d.load_check.fixed} 端 · {d.load_check.direction} 向 · {d.load_check.load_kg} kg
          </Row>
          <Row name="分析材料">{d.load_check.material ?? "默认 PLA 参数"}</Row>
          <Row name={d.load_check.reference_divisor ? "初筛参考值" : "手填许用应力"}>
            {d.load_check.allowable_mpa} MPa
          </Row>
          {d.load_check.reference_divisor && (
            <p>参考值取试样 XY、Z 向拉伸强度较低值除以 {d.load_check.reference_divisor}，仅用于设计比较。</p>
          )}
          <Row name="原版与加强版峰值">
            {d.load_check.before.peak_mpa.toPrecision(4)} → {d.load_check.after.peak_mpa.toPrecision(4)} MPa
          </Row>
          <Row name="峰值降低">{d.load_check.reduction_pct}%</Row>
          <Row name="原版与加强版最大位移">
            {d.load_check.before.displacement_mm.toPrecision(3)} →{" "}
            {d.load_check.after.displacement_mm.toPrecision(3)} mm
          </Row>
          <p>两版均采用相同支点、载荷与均质实心材料参数。峰值受网格和边界条件影响，需用实物复核。</p>
        </>
      )}
      <h3>打印估算 · 独立于分析材料</h3>
      <Row name="PLA · 1.24 g/cm³">{d.mass_g} g</Row>
      <Row name="层高 0.2 mm · 填充 20%">{d.print.layers} 层</Row>
      <p>
        按两道 0.42 mm 外墙、0.8 mm 上下表层、平均流量 5.5 mm³/s
        估算，不含支撑与裙边。材质球仅改变预览。最终用量和时长请用切片软件确认。
      </p>
      {part.spec.load_kg != null && (
        <p className="warn-text">目标承重为 {part.spec.load_kg} kg。几何通过不代表已验证实际承重。</p>
      )}
      <a className="button secondary" download href={file(part.id, "json")}>
        <FileJson2 />
        下载报告与面索引
      </a>
    </div>
  );
}
function Source({ factory: f, close, draft }: { factory: Factory; close: () => void; draft?: FailedBuild }) {
  const [initial] = useState(draft?.code || f.source || f.part?.code || "");
  const [code, setCode] = useState(initial);
  const [error, setError] = useState("");
  const [autoRepair, setAutoRepair] = useState(false);
  const [compileStarted, setStarted] = useState(false);
  const [revision, setRevision] = useState(0);
  async function run() {
    if (!code.trim() || f.busy || f.waiting) return;
    setError("");
    setStarted(true);
    const result = await f.run({
      mode: "code", code, parent_id: draft ? undefined : f.part?.id, auto_repair: autoRepair,
    });
    if (result) close();
    else setError("本次编译未通过，已保留原版本。");
  }
  return (
    <>
      <div className="editor-meta">
        <span>
          <FileCode2 size={15} />
          part.py
        </span>
        <span>Python · 毫米 · 独立沙盒</span>
        {f.part && !draft && (
          <a download href={file(f.part.id, "py")}>
            <Download size={14} />
            已验证的源码
          </a>
        )}
      </div>
      {draft && (
        <div className="draft-note">
          <strong>未通过 · #{draft.job_id}{draft.line ? " · 第 " + draft.line + " 行" : ""}</strong>
          <span>手动编译将按脚本中的参数生成独立版本。请核对原始需求和尺寸。</span>
        </div>
      )}
      <Editor disabled={!!f.busy} key={revision} initial={initial} line={draft?.line} change={setCode} run={run} />
      {compileStarted && !f.busy && error && (
        <div className="editor-error" role="alert">
          <strong>{error}</strong>
          <pre>{f.failure?.trace || f.failure?.message}</pre>
        </div>
      )}
      {(repairModel(f.boot) || f.busy) && (
        <div className="repair-choice">
          {repairModel(f.boot) && (
            <button
              type="button"
              role="switch"
              aria-checked={autoRepair}
              disabled={!!f.busy}
              onClick={() => setAutoRepair((v) => !v)}
            >
              <i />
              编译失败时将源码和报错发给模型自动修复
            </button>
          )}
          {f.busy && (
            <button className="text-button" onClick={f.cancel}>
              取消编译
            </button>
          )}
        </div>
      )}
      {f.busy && (
        <div role="status" className="editor-stage">
          {f.stages.find((s) => s.status === "running")?.detail ?? "正在提交脚本"}
        </div>
      )}
      <div className="editor-footer">
        <p>
          使用字面量 <code>PARAMS</code> 定义控件，输出单个 <code>result</code> 实体。
        </p>
        <button
          className="button secondary"
          disabled={!!f.busy || initial === code}
          onClick={() => {
            setCode(initial);
            setRevision((k) => k + 1);
            setError("");
          }}
        >
          还原
        </button>
        <button
          className="button primary"
          disabled={!!f.busy || !code.trim() || !f.boot?.kernel.ready}
          onClick={run}
        >
          {f.busy ? <LoaderCircle className="spin" /> : <Play />}编译并应用
        </button>
      </div>
    </>
  );
}
function History({ factory: f, close }: { factory: Factory; close: () => void }) {
  const [remove, setRemove] = useState("");
  const blocked = !!f.busy || f.waiting || !!f.deleting;
  return (
    <div className="modal-body">
      <p>
        此浏览器会话保留最近 {f.boot?.max_revisions} 个版本，保存 {f.boot?.retention_days}{" "}
        天。请及时下载需要长期保留的文件。
      </p>
      {f.deleting ? (
        <p role="status">正在删除版本并同步设计历史…</p>
      ) : f.notice ? (
        <p role={f.noticeError ? "alert" : "status"} className={f.noticeError ? "bad-text" : undefined}>
          {f.notice}
        </p>
      ) : null}
      {!f.deleting && !f.history.length && <p>还没有已验证的版本。</p>}
      {f.history.map((item) => (
        <div className={"entry" + (f.part?.id === item.id ? " current" : "")} key={item.id}>
          <button
            disabled={blocked}
            onClick={async () => {
              if (await f.select(item.id)) close();
            }}
          >
            <strong>
              {item.title} {item.published === 1 && <small>已发布</small>}
            </strong>
            <span>
              {kindName[item.kind]} · {new Date(item.created).toLocaleString("zh-CN", { hour12: false })}
            </span>
          </button>
          {!item.published &&
            (remove === item.id ? (
              <div className="flex gap-2">
                <button disabled={blocked} onClick={() => setRemove("")}>取消</button>
                <button
                  className="bad-text"
                  disabled={blocked}
                  onClick={async () => {
                    await f.remove(item.id);
                    setRemove("");
                  }}
                >
                  {f.deleting === item.id ? "正在删除" : "确认删除"}
                </button>
              </div>
            ) : (
              <button
                title="删除版本"
                aria-label="删除版本"
                className="small-icon"
                disabled={blocked}
                onClick={() => setRemove(item.id)}
              >
                <Trash2 />
              </button>
            ))}
          <ChevronRight size={15} />
        </div>
      ))}
    </div>
  );
}
function repairModel(boot: Boot | null) {
  const worker = boot?.routing?.targets.find((t) => t.role === "worker");
  return worker ? (worker.configured ? worker.model : null) : boot?.model;
}

function ModelRoutes({ routing, factory }: { routing: ModelRouting; factory: Factory }) {
  const missing = routing.targets.filter((t) => !t.configured);
  const keys = routing.mode === "direct"
      ? missing.map((t) => (t.role === "planner" ? "OPENAI_API_KEY" : "ANTHROPIC_API_KEY"))
      : ["LLM_BASE_URL", "LLM_API_KEY"];
  return (
    <section aria-label="模型分工" className="model-routing">
      <h3>模型分工 · {routingLabels[routing.mode]}</h3>
      <ol className="model-routes">
        {routing.targets.map((target, i) => (
          <li key={target.role}>
            <span className="route-index">0{i + 1}</span>
            <div>
              <strong>{i === 0 ? "空间尺寸与公差规划" : "CadQuery 编写与 Traceback 自愈"}</strong>
              <code>{target.model}</code>
            </div>
            <span className={target.configured ? "route-ready" : "route-missing"}>
              {target.configured ? "已配置" : factory.connection.state?.candidate ? "待验证" : "待配置"}
            </span>
          </li>
        ))}
      </ol>
      {routing.mode === "aihubmix" ? <HubConnection factory={factory} /> : missing.length ? (
        <p>
          请在项目根目录的 <code>.env</code> 中填写 <code>{keys.join("、")}</code>。
          重建 API 容器后刷新页面。本地编译和导出仍可用。
        </p>
      ) : (
        <p>配置已载入。实际调用的模型与修复轮次可在完成后的「日志」中核对。</p>
      )}
    </section>
  );
}

function SystemPanel({ factory: f }: { factory: Factory }) {
  return (
    <div className="modal-body">
      {f.boot?.routing ? (
        <ModelRoutes routing={f.boot.routing} factory={f} />
      ) : (
        <Row name="生成模型">{f.boot?.model ?? "尚未配置"}</Row>
      )}
      <details className="connection-privacy">
        <summary>哪些数据会发送给模型？</summary>
        <p>联测只提交公开样件。预览时，规划模型会收到文字需求及可选的压缩参考图。工作台不保存图片文件。确认生成后，编程模型会收到需求、识别结果与核对后的规格。加强和自动修复还会提交相关源码与诊断信息。手动编译和调参默认在本地运行。</p>
      </details>
      {f.boot?.routing?.mode === "aihubmix" && (
        <details className="connection-privacy">
          <summary>如何核对实际调用的型号？</summary>
          <p>工作台核对 AiHubMix 返回的最终计费型号。正文未提供可核对的型号时，样件会标注「仅网关核验」。发现回退、不同型号或流中途换版时，联测会停止。</p>
        </details>
      )}
      <h3>连接状态</h3>
      <Row name="几何内核">
        {f.boot?.kernel.ready ? "CadQuery " + f.boot.kernel.cadquery + " / OCCT" : "未连接"}
      </Row>
      <Row name="网格检测">{f.boot?.kernel.trimesh ? "trimesh " + f.boot.kernel.trimesh : "未连接"}</Row>
      <h3>视口快捷键</h3>
      <Row name="旋转 / 平移 / 缩放">左键 / 右键 / 滚轮</Row>
      <Row name="实体 / 线框 / 热力图">1 / 2 / 3</Row>
      <Row name="适应视口 / 网格 / 标注">F / G / D</Row>
      <Row name="生成 / 编译">Ctrl 或 ⌘ + Enter</Row>
      <h3>打印前检查</h3>
      <p>
        STL 单位约定为 mm，按 100% 比例导入。STEP 用于 CAD 二次编辑或支持 STEP
        的切片器。先核查尺寸、开口、装配间隙与支撑，再切片打印。载荷要求需要独立验证。
      </p>
    </div>
  );
}
export default function Dialogs({
  factory: f,
  sheet: requested,
  open,
  close,
}: {
  factory: Factory;
  sheet: Sheet;
  open: (sheet: Sheet) => void;
  close: () => void;
}) {
  const [draft, edit] = useState<FailedBuild>();
  const sheet = draft ? "editor" : requested;
  return (
    <Modal
      key={sheet}
      title={titles[sheet]}
      kind={sheet}
      close={(sheet === "editor" && f.busy) || f.deleting ? undefined : close}
    >
      {sheet === "editor" && <Source factory={f} close={close} draft={draft} />}
      {sheet === "failures" && <FailureHistory factory={f} edit={edit} />}
      {sheet === "system" && <SystemPanel factory={f} />}
      {sheet === "history" && <History factory={f} close={close} />}
      {sheet === "report" && f.part && <Report part={f.part} />}
      {sheet === "spec" && f.part && (
        <div className="modal-body">
          <p>{f.part.prompt || "自定义 CadQuery 脚本"}</p>
          {f.part.spec.concept && (
            <>
              <h3>外形说明与当前参数</h3>
              <p><SpecText spec={f.part.spec} text={f.part.spec.concept.shape} /></p>
              <Row name="草图外廓 XYZ">{f.part.spec.concept.dimensions_mm.join(" × ")} mm</Row>
              <Row name="当前实体 XYZ">{f.part.dfm.dimensions_mm.join(" × ")} mm</Row>
              <p>说明沿用确认时的形状描述，参数取自当前版本。初始草图外廓不随后续调参改变。</p>
            </>
          )}
          {repairModel(f.boot) && (
            <section className="tune-permission">
              <div className="repair-choice">
                <button
                  type="button"
                  role="switch"
                  aria-checked={f.repairTunes}
                  aria-describedby="tune-privacy"
                  disabled={f.waiting || !!f.busy}
                  onClick={() => f.setRepairTunes((enabled) => !enabled)}
                >
                  <i />
                  调参失败时自动修复
                </button>
              </div>
              <p id="tune-privacy">
                仅本次连续调参有效。失败时将源码、参数和诊断发给 {repairModel(f.boot)}，最多修复 3
                轮，可能产生费用。切换零件或刷新页面后关闭。
              </p>
            </section>
          )}
          <pre className="spec-json">{JSON.stringify(f.part.spec, null, 2)}</pre>
          <a className="button secondary" href={file(f.part.id, "json")} download>
            <Download />
            下载完整工程记录
          </a>
        </div>
      )}
      {sheet === "log" && (
        <div className="modal-body">
          {f.failure && <FailureDetails failure={f.failure} />}
          <button className="text-button failure-log-link" onClick={() => open("failures")}>
            {f.failure?.saved ? "已保存 · 查看失败记录" : "查看失败记录"}
            <ChevronRight size={14} />
          </button>
          {f.stages.map((row) => (
            <Row key={row.index} name={stageNames[row.index - 1]}>
              {row.detail}
              {row.elapsed_ms > 0 ? " · " + duration(row.elapsed_ms) : ""}
            </Row>
          ))}
          {f.part && !f.busy && !f.failure && (
            <>
              <Row name="模型调用">
                {f.part.llm_calls} 次
                {f.part.llm_routing && " · " + routingLabels[f.part.llm_routing]}
                {!f.part.model_calls && f.part.model ? " · " + f.part.model : ""}
              </Row>
              {f.part.model_calls?.map((call, i) => (
                <Row
                  key={i}
                  name={call.role === "planner" ? "尺寸规划" : call.repair_round ? `第 ${call.repair_round} 轮修复` : "编写代码"}
                >
                  {call.gateway_model ?? call.reported_model ?? call.model}
                  {call.gateway_model && (call.reported_model ? " · 网关" : " · 仅网关核验")}
                  {call.opaque_body && " · 正文标识未保存"}
                  {call.gateway_model && call.reported_model && call.gateway_model !== call.reported_model
                    ? ` · 正文 ${call.reported_model}` : ""}
                  {call.status === "error" ? " · 未完成" : !call.reported_model && !call.gateway_model ? " · 请求值" : ""}
                </Row>
              ))}
              <Row name="总耗时">{duration(f.part.elapsed_ms)}</Row>
            </>
          )}
          {f.retries.map((retry, i) => (
            <Row key={"retry" + i} name={stageNames[retry.stage - 1]}>
              {retry.message}
            </Row>
          ))}
          {f.repairs.map((r) => (
            <details key={r.round}>
              <summary>
                第 {r.round} 次修复前 · {stageNames[r.stage - 1]}{r.line ? " · 第 " + r.line + " 行" : ""}
              </summary>
              <pre>{r.trace}</pre>
            </details>
          ))}
          {f.spec && !f.failure && (
            <details>
              <summary>工程参数 JSON</summary>
              <pre>{JSON.stringify(f.spec, null, 2)}</pre>
            </details>
          )}
        </div>
      )}
    </Modal>
  );
}
