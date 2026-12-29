import { ArrowRight, Check, CodeXml, KeyRound, PenLine, TriangleAlert, X } from "lucide-react";
import type { Factory } from "@/lib/useFactory";
import { stageNames } from "@/lib/types";

type Props = {
  factory: Factory;
  editPrompt: () => void;
  openEditor: () => void;
  openSettings: () => void;
};

// Decorative drafting marks only. The scene itself stays empty until a
// verified STL is available. The moving plane is tied to an active request.
function DraftMark() {
  return (
    <svg aria-hidden="true" className="draft-mark" viewBox="0 0 272 184" fill="none">
      <defs>
        <linearGradient id="guide-face" x1="0" y1="0" x2="0" y2="1">
          <stop stopColor="#ff9c52" stopOpacity=".24" />
          <stop offset="1" stopColor="#ff7a23" stopOpacity=".04" />
        </linearGradient>
        <linearGradient id="guide-edge">
          <stop stopColor="#ff873c" />
          <stop offset=".52" stopColor="#ffd0a0" />
          <stop offset="1" stopColor="#ff8e42" />
        </linearGradient>
      </defs>
      <g stroke="#83a6c6" strokeWidth="1" opacity=".64">
        <path d="M21 60h12m-6-6v12m209 67h12m-6-6v12M47 152h10m-5-5v10m163-123h10m-5-5v10" />
        <path d="M37 132 222 40M50 40l185 92M136 4v170" strokeDasharray="3 5" />
        <path d="M41 118l95 48 95-48M41 109v18m190-18v18M136 157v18" />
        <path d="M57 109V55m158 54V55M57 109l79 40 79-40-79-40z" strokeDasharray="4 4" />
      </g>
      <g stroke="url(#guide-edge)" strokeWidth="1.5" strokeLinejoin="round">
        <path d="M76 58 136 28 196 58 136 88Z" fill="#e88845" fillOpacity=".13" />
        <path d="M76 58v48l60 30 60-30V58l-60 30z" fill="url(#guide-face)" />
        <path d="M76 74 136 104 196 74M76 90 136 120 196 90" opacity=".7" />
        <path d="M136 88v48" stroke="#ffd0a0" />
      </g>
      <path
        className="guide-slice"
        d="M76 58 136 28 196 58 136 88Z"
        stroke="#91e9fb"
        strokeWidth="1.25"
        fill="#57c8dd"
        fillOpacity=".16"
      />
      <g fill="#18222d" stroke="#ffc18d" strokeWidth="1.5">
        {[
          [76, 58],
          [136, 28],
          [196, 58],
          [136, 88],
          [136, 136],
          [76, 106],
          [196, 106],
        ].map(([cx, cy]) => (
          <rect key={cx + "-" + cy} x={cx - 2.1} y={cy - 2.1} width="4.2" height="4.2" rx=".65" />
        ))}
      </g>
    </svg>
  );
}

export function Onboarding({
  configured, editPrompt, openEditor, openSettings,
}: Omit<Props, "factory"> & { configured: boolean }) {
  return (
    <div className="guide-caption onboarding">
      <ol className="onboarding-steps" aria-label="生成零件的两个步骤">
        <li className={configured ? "done" : "active"} aria-current={configured ? undefined : "step"}>
          {configured && <Check size={13} aria-hidden="true" />}
          {configured ? "① 模型已连接" : "① 配置 AI 模型"}
        </li>
        <li className={configured ? "active" : ""} aria-current={configured ? "step" : undefined}>
          <ArrowRight className="step-arrow" size={14} aria-hidden="true" />
          ② 左上角输入需求生成
        </li>
      </ol>
      <strong>{configured ? "模型与热床已就绪" : "第一步：连接 AI 模型"}</strong>
      <p>
        {configured
          ? "写明用途、尺寸与结构，预览草图后再确认生成。"
          : <>连接后即可在左上角用一句话生成<span>可打印 3D 零件</span>（规划 + 编码双模型协同）。</>}
      </p>
      <div className="guide-actions">
        <button type="button" className="button primary" onClick={configured ? editPrompt : openSettings}>
          {configured ? <PenLine /> : <KeyRound />}
          {configured ? "去左上角输入设计需求" : "立即配置模型"}
        </button>
        <button type="button" className="text-button script-link" onClick={openEditor}>
          <CodeXml />
          {configured ? "或直接编写 CadQuery 脚本" : "或跳过 AI，直接编写 CadQuery 脚本"}
        </button>
      </div>
    </div>
  );
}

export default function ConstructionGuide({ factory: f, ...actions }: Props) {
  const active = f.stages.find((row) => row.status === "running");
  const online = f.boot?.kernel.ready;
  return (
    <div className={"build-guide" + (f.busy ? " processing" : "")}>
      <DraftMark />
      {online && !f.busy ? (
        <Onboarding configured={Boolean(f.boot?.model)} {...actions} />
      ) : (
        <div className="guide-caption">
          <strong>
            {f.busy ? (active ? stageNames[active.index - 1] : "等待构建响应") :
              <><TriangleAlert size={16} />几何内核离线</>}
          </strong>
          <p role="status">{f.busy ? active?.detail || "等待几何服务响应" : "请检查几何服务连接后再编译。"}</p>
          <div className="guide-actions">
            {f.busy ? (
              <button className="button secondary" onClick={f.cancel}><X />取消构建</button>
            ) : (
              <>
                <button className="button primary" onClick={actions.openSettings}>检查引擎</button>
                <button className="text-button script-link" onClick={actions.openEditor}><CodeXml />编写脚本</button>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
