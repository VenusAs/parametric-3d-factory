"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle, CheckCircle2, CircleStop, Download, Eye, EyeOff, FlaskConical,
  KeyRound, LoaderCircle, LockKeyhole, Play, RefreshCw, Save, Trash2,
} from "lucide-react";
import type { CheckStage, ConnectionCheck } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";
import { cue } from "@/lib/Feedback";

const stageLabels: Record<CheckStage, string> = {
  reload: "加载配置",
  planner: "尺寸规划",
  worker: "代码生成",
  geometry: "几何校验",
  repair: "圆角自愈",
  save: "热重载",
  done: "完成",
};
const statuses = {
  running: "进行中", failed: "未通过", passed: "通过", cancelled: "已取消",
};

function Report({ check }: { check: ConnectionCheck }) {
  const local = check.kind === "local";
  const running = check.status === "running";
  const identity = check.identity;
  const stage = local && check.stage === "repair" ? "错误拦截" : stageLabels[check.stage];
  const Icon = running ? LoaderCircle : check.status === "passed" ? CheckCircle2
    : check.status === "failed" ? AlertTriangle : CircleStop;
  return (
    <div className={"connection-result " + check.status}>
      <div role={check.status === "failed" ? "alert" : "status"} aria-atomic="true">
        <div className="connection-head">
          <Icon size={16} className={running ? "spin" : undefined} />
          <strong>{local ? "本地检查" : "双模型联测"} · {check.status === "passed" ? "通过" : stage}</strong>
          {check.status !== "passed" && <span>{statuses[check.status]}</span>}
        </div>
        <p>{check.detail}{check.status === "failed" && !local && " 原配置未更改。"}</p>
        {identity && (
          <dl className="model-evidence" aria-label="模型身份核对">
            <dt>请求型号</dt><dd>{identity.requested}</dd>
            <dt>网关型号</dt>
            <dd>{identity.gateway ?? (identity.issue === "invalid_gateway" ? "格式无效" : "未提供")}</dd>
            <dt>响应正文型号</dt>
            <dd>{identity.body ?? (identity.issue === "invalid_body" ? "格式无效" :
              ["gateway_mismatch", "fallback", "invalid_gateway"].includes(identity.issue) ? "已停止读取" : "未提供")}</dd>
            {identity.changed && <><dt>后续分片型号</dt><dd>{identity.changed}</dd></>}
          </dl>
        )}
      </div>
      {running && <p className="connection-aside">关闭面板后将继续运行，可随时回来查看。</p>}
      {check.outputs.map((item) => (
        <div className="connection-sample" key={item.id}>
          <div>
            <strong>{item.name === "washer" ? "平垫圈" : "修复后的圆角块"}{item.reused && " · 已复核"}</strong>
            <span>{item.dimensions.join(" × ")} mm</span>
          </div>
          <div className="sample-links">
            {(["stl", "step"] as const).map((ext) => (
              <a
                key={ext}
                onClick={() => cue("export")}
                download
                href={`/api/connection/${item.id}/file/${ext}`}
                aria-label={`下载${item.name === "washer" ? "垫圈" : "圆角块"} ${ext.toUpperCase()}`}
              >
                <Download size={13} />{ext.toUpperCase()}
              </a>
            ))}
          </div>
          {item.models.length > 0 && <code>{item.models.join(" → ")}</code>}
          {item.gateway_only?.length ? (
            <small>仅网关核验 · {item.gateway_only.join("、")}</small>
          ) : null}
        </div>
      ))}
      {!local && <div className="connection-stats">
        本次模型请求 {check.calls} 次 · 修复 {check.repairs} 轮
        {!!check.reused_calls && <div>复用了先前 {check.reused_calls} 次请求的样件，未重复调用。</div>}
      </div>}
    </div>
  );
}

export default function HubConnection({ factory: f }: { factory: Factory }) {
  const { state, error, running, pending, change, refresh } = f.connection;
  const input = useRef<HTMLInputElement>(null);
  const submitted = useRef<string | null>(null);
  const writing = useRef(false);
  const [revealed, setRevealed] = useState(false);
  const [entered, setEntered] = useState(false);
  const [invalid, setInvalid] = useState("");
  const [removing, setRemoving] = useState<"discard" | "forget" | null>(null);
  const personal = state?.source === "session" || state?.source === "unavailable";
  const configured = !!state?.model;
  const candidate = state?.candidate;
  const resuming = !!candidate && !entered;
  const saving = pending === "configure" || pending === "stage";
  const starting = pending === "configure" || pending === "retest" || pending === "resume" || pending === "restart";
  const blocked = !state || !!pending || running;
  const canStart = !blocked && !!f.boot?.kernel.ready && !f.busy && !f.waiting;
  useEffect(() => {
    void refresh();
    const el = input.current;
    const frame = requestAnimationFrame(() => {
      if (window.location.hash === "#aihubmix" && window.matchMedia("(pointer: fine)").matches) {
        el?.focus({ preventScroll: true });
      }
    });
    const mask = () => { if (document.hidden) setRevealed(false); };
    const clear = () => {
      if (el) el.value = "";
      submitted.current = null;
      setEntered(false);
      setRevealed(false);
    };
    window.addEventListener("pagehide", clear);
    document.addEventListener("visibilitychange", mask);
    return () => {
      cancelAnimationFrame(frame);
      if (el) el.value = "";
      window.removeEventListener("pagehide", clear);
      document.removeEventListener("visibilitychange", mask);
    };
  }, [refresh]);
  // A status read on reconnect can acknowledge a write whose HTTP reply
  // never arrived. An edit or a different tab's receipt must not clear input.
  useEffect(() => {
    const receipt = candidate?.id;
    if (!receipt || receipt !== submitted.current) return;
    queueMicrotask(() => {
      if (submitted.current !== receipt || !input.current) return;
      submitted.current = null;
      input.current.value = "";
      setEntered(false);
      setRevealed(false);
    });
  }, [candidate?.id]);
  async function submit(saveOnly = false) {
    if (writing.current || blocked || (!saveOnly && !canStart) || removing) return;
    const el = input.current;
    const key = el?.value.trim() ?? "";
    if (!window.isSecureContext) {
      setInvalid("请用本机地址或 HTTPS 打开工作台后再提交。");
      return;
    }
    if (!saveOnly && !key && !entered && (candidate || configured)) {
      void change(candidate ? "resume" : "retest");
      return;
    }
    if (!/^[!-~]{12,512}$/.test(key)) {
      setInvalid("请输入完整的 AiHubMix 密钥，密钥中不能有空格或换行。");
      el?.focus();
      return;
    }
    setRevealed(false);
    setInvalid("");
    // The password stays only in its field until the server acknowledges the
    // encrypted write. A failed HTTP submission must not clear unsaved input.
    // Guard before allocating a receipt. Two DOM clicks can arrive in the
    // same render, before the pending flag disables the submit button.
    writing.current = true;
    try {
      const receipt = crypto.randomUUID().replaceAll("-", "");
      submitted.current = receipt;
      const accepted = await change(saveOnly ? "stage" : "configure", key, receipt);
      if (accepted && submitted.current === receipt && el && input.current === el) {
        submitted.current = null;
        el.value = "";
        setEntered(false);
      }
    } finally {
      writing.current = false;
    }
  }

  return (
    <div className="hub-connection">
      <form onSubmit={(event) => { event.preventDefault(); void submit(); }} autoComplete="off">
        <div className="key-label">
          <label htmlFor="hub-key"><KeyRound size={15} />AiHubMix API Key</label>
          {entered ? (
            <button type="button" className="text-button save-candidate" onClick={() => void submit(true)}
              disabled={blocked || !!removing} title="仅加密暂存，不发起模型请求">
              <Save size={13} />{pending === "stage" ? "正在暂存" : "仅暂存密钥"}
            </button>
          ) : personal && !running ? (
            <button className="text-button remove-key" type="button" disabled={blocked} onClick={() => setRemoving("forget")}>
              <Trash2 size={13} />移除
            </button>
          ) : (
            <code>AIHUBMIX_API_KEY</code>
          )}
        </div>
        {candidate && !running && !removing && (
          <div className="pending-key">
            <div className="pending-key-head">
              <strong><LockKeyhole size={14} />密钥已加密暂存</strong>
              <button type="button" className="text-button remove-key" disabled={blocked}
                onClick={() => setRemoving("discard")}>清除暂存</button>
            </div>
            <p>仅当前浏览器可用，保留至 {new Date(candidate.expires * 1000).toLocaleString("zh-CN", {
              month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
            })}。{configured ? "当前生效的配置保持不变。" : "通过联测后自动启用。"}</p>
            {!!candidate.verified && <p>
              {candidate.verified === 2 ? "两件样件已通过，继续时仅复核文件与配置。" : "垫圈已通过，复核后只需完成圆角修复。"}
            </p>}
          </div>
        )}
        {removing && (
          <div className="remove-confirm">
            <p>{removing === "discard" ? "清除暂存密钥和联测进度？当前生效的配置不会变更。"
              : "移除当前会话的密钥和暂存记录？后续生成将使用服务器默认配置。"}</p>
            <div>
              <button type="button" className="button secondary" onClick={() => setRemoving(null)}>取消</button>
              <button type="button" className="button secondary remove-key" disabled={blocked} onClick={() => {
                setRemoving(null);
                void change(removing);
              }}>{removing === "discard" ? "确认清除" : "确认移除"}</button>
            </div>
          </div>
        )}
        <div className="key-field">
          <input
            ref={input}
            id="hub-key"
            type={revealed ? "text" : "password"}
            placeholder={candidate ? "无需重填，粘贴新密钥可替换暂存" : configured ?
              "密钥已配置，粘贴新密钥可更换" : "在此粘贴 AiHubMix API Key"}
            autoComplete="off"
            spellCheck={false}
            autoCapitalize="none"
            autoCorrect="off"
            disabled={!!pending || running || !!removing}
            aria-describedby={invalid ? "key-error" : "key-info"}
            aria-invalid={!!invalid}
            onChange={(e) => {
              submitted.current = null;
              setEntered(!!e.target.value);
              setInvalid("");
              if (!e.target.value) setRevealed(false);
            }}
          />
          <button
            type="button"
            className="icon-button"
            aria-label={revealed ? "隐藏密钥" : "显示密钥"}
            aria-pressed={revealed}
            disabled={!entered || blocked || !!removing}
            onClick={() => setRevealed((v) => !v)}
          >
            {revealed ? <EyeOff /> : <Eye />}
          </button>
        </div>
        {invalid && <p className="bad-text" role="alert" id="key-error">{invalid}</p>}
        {state?.source === "unavailable" && <p className="bad-text">已保存的密钥无法读取，请重新填写或移除。</p>}
        <p className="key-info" id="key-info">
          <LockKeyhole size={13} />
          {resuming ? "继续联测使用暂存密钥，刷新不会自动提交。" : configured && !entered
            ? personal ? "当前会话正在使用加密保存的密钥。" : "正在使用服务器默认密钥。"
            : candidate ? "提交新密钥会替换暂存密钥，并从头联测。"
              : "提交后在服务端加密暂存 7 天，失败可继续。仅暂存不计费。"}
        </p>
        {!running && !removing && (
          <>
            <p className="connection-terms">
              {resuming && candidate?.verified === 2 ? "复核已生成样件，通过后自动启用，无需新的模型请求。" :
                <>联测只用标准样件，<strong>按模型用量计费</strong>。通过后自动热重载。</>}
            </p>
            <div className="connection-actions">
              <button className="button primary" disabled={!canStart || (!entered && !configured && !candidate)} type="submit">
                {starting ? <LoaderCircle className="spin" /> : <Play />}
                {starting ? (saving ? "暂存并启动联测" : "正在提交联测") : resuming ?
                  (candidate?.verified === 2 ? "复核并启用" : "继续联测") : configured && !entered ? "重新联测" : "确认并联测"}
              </button>
              <button className="button secondary" type="button" disabled={!canStart} onClick={() => {
                setInvalid("");
                void change("local");
              }}>
                <FlaskConical />仅测本地
              </button>
            </div>
            {resuming && !!candidate?.verified && state?.check?.status === "failed" && (
              <button type="button" disabled={!canStart} className="text-button restart-check"
                onClick={() => void change("restart")}>放弃进度并从头联测（计费）</button>
            )}
            {f.busy || f.waiting ? <p>请在当前构建结束后启动联测。</p> :
              !f.boot?.kernel.ready ? <p className="bad-text">请先恢复 CAD 服务。</p> : null}
          </>
        )}
      </form>
      {error && (
        <div className="connection-error" role="alert">
          {error}
          <button type="button" className="text-button" onClick={() => void refresh()}><RefreshCw />重新查询</button>
        </div>
      )}
      {state?.check && <Report check={state.check} />}
      {running && (
        <button type="button" className="button secondary stop-connection" onClick={() => void change("cancel")}
          disabled={!!pending || state?.check?.stage === "save"}>
          <CircleStop />{pending === "cancel" ? "正在取消" : "停止本次联测"}
        </button>
      )}
    </div>
  );
}
