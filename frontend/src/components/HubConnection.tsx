"use client";

import { useEffect, useRef, useState, type RefObject } from "react";
import {
  AlertTriangle, CheckCircle2, CircleStop, Download, Eye, EyeOff, FlaskConical,
  KeyRound, LoaderCircle, LockKeyhole, Play, RefreshCw, Save, Trash2, Plug, ChevronDown, Ruler, CodeXml,
} from "lucide-react";
import { providerLabels, providerNames, type CheckStage, type ConnectionCheck, type Connection, type ModelOptions, type ProviderName, type ProviderInput } from "@/lib/types";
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

type PanelProps = { factory: Factory; onUse: () => void };

function KeyField({
  label, id, input, saved, disabled, changed, invalid, action,
}: {
  label: string;
  id: string;
  input: RefObject<HTMLInputElement | null>;
  saved: boolean;
  disabled: boolean;
  changed: (entered: boolean) => void;
  invalid: boolean;
  action?: React.ReactNode;
}) {
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    const el = input.current;
    const mask = () => { if (document.hidden) setRevealed(false); };
    const clear = () => {
      if (el) el.value = "";
      setRevealed(false);
    };
    document.addEventListener("visibilitychange", mask);
    window.addEventListener("pagehide", clear);
    return () => {
      if (el) el.value = "";
      document.removeEventListener("visibilitychange", mask);
      window.removeEventListener("pagehide", clear);
    };
  }, [input]);
  return (
    <div className="provider-key">
      <div className="key-label">
        <label htmlFor={id}><KeyRound size={14} />{label}</label>
        {action}
      </div>
      <div className="key-field">
        <input ref={input} id={id} type={revealed ? "text" : "password"}
          autoComplete="off" spellCheck={false} autoCapitalize="none" autoCorrect="off"
          disabled={disabled} aria-invalid={invalid} aria-describedby={invalid ? "key-error" : "key-info"}
          placeholder={saved ? "••••••••  已保存，留空沿用" : "粘贴 " + label}
          onChange={(event) => {
            changed(!!event.target.value);
            if (!event.target.value) setRevealed(false);
          }}
        />
        <button className="icon-button" type="button" disabled={disabled} aria-pressed={revealed}
          aria-label={(revealed ? "隐藏密钥" : "显示密钥") + (id === "hub-key" ? "" : " · " + label)}
          onClick={() => setRevealed(!revealed)}>
          {revealed ? <EyeOff /> : <Eye />}
        </button>
      </div>
    </div>
  );
}

function options(state: Connection, name: ProviderName): ModelOptions {
  const preset = state.presets[name];
  const chosen = state.config.provider === name && state.config.base_url ? state.config : preset;
  return {
    base_url: chosen.base_url, planner_model: chosen.planner_model, worker_model: chosen.worker_model,
    json_mode: chosen.json_mode, max_tokens: Math.min(chosen.max_tokens || preset.max_tokens, 65536),
  };
}

const keyNames: Record<ProviderName, string> = {
  aihubmix: "AiHubMix API Key", openrouter: "OpenRouter API Key",
  direct: "OpenAI API Key", custom: "API Key",
};

function ProviderForm({ factory: f, state, onUse }: PanelProps & { state: Connection }) {
  const { running, pending, change, clearError } = f.connection;
  const active = state.config;
  const initial = window.location.hash === "#aihubmix" || active.provider === "single"
    ? "aihubmix" : active.provider;
  const [name, setName] = useState<ProviderName>(initial);
  const [fields, setFields] = useState(() => options(state, initial));
  const [advanced, setAdvanced] = useState(false);
  const [invalid, setInvalid] = useState("");
  const [entered, setEntered] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [reset, setReset] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const second = useRef<HTMLInputElement>(null);
  const writing = useRef(false);
  const submitted = useRef<string | null>(null);
  const personal = state.source === "session";
  const sameAddress = active.base_url === fields.base_url.replace(/\/$/, "");
  const reuse = personal && active.provider === name && sameAddress;
  const locked = !!pending || running;
  const direct = name === "direct";
  const custom = name === "custom";
  const legacy = name === "aihubmix" && state.routing.mode === "aihubmix";
  const candidate = state.candidate;
  const resuming = !!candidate && !entered;
  const secure = window.isSecureContext;
  const readyForCheck = secure && !!f.boot?.kernel.ready && !f.busy && !f.waiting && !locked;

  function resetSecrets() {
    if (input.current) input.current.value = "";
    if (second.current) second.current.value = "";
    submitted.current = null;
    setEntered(false);
    setReset((n) => n + 1);
  }
  function clearMessage() {
    setInvalid("");
    clearError();
  }
  function select(next: ProviderName) {
    if (locked || name === next) return;
    resetSecrets();
    clearMessage();
    setName(next);
    setFields(options(state, next));
    setDiscarding(false);
  }
  useEffect(() => {
    if (!["#aihubmix", "#model"].includes(window.location.hash)) return;
    const frame = requestAnimationFrame(() => {
      if (window.matchMedia("(pointer: fine)").matches) input.current?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  // A lost staging reply may be acknowledged by a later read. Never discard a newer edit.
  useEffect(() => {
    const id = candidate?.id;
    if (!id || submitted.current !== id) return;
    queueMicrotask(() => {
      if (submitted.current === id && input.current) resetSecrets();
    });
  }, [candidate?.id]);

  async function submit(action: "save" | "probe" | "stage" | "configure") {
    if (writing.current || locked || discarding) return;
    if (!secure) {
      setInvalid("请通过 HTTPS 或本机回环地址提交密钥。");
      return;
    }
    const primary = input.current?.value ?? "";
    const secondary = second.current?.value ?? "";
    const oldCheck = action === "stage" || action === "configure";
    if (oldCheck && action === "configure" && !primary && (candidate || state.model)) {
      await change(candidate ? "resume" : "retest");
      return;
    }
    const validKey = (value: string) => (!oldCheck && reuse && !value) || /^[!-~]{12,512}$/.test(value);
    const badFirst = !validKey(primary);
    if (badFirst || (direct && !validKey(secondary))) {
      setInvalid("请输入完整的 " + (badFirst ? keyNames[name] : "Anthropic API Key") + "，密钥中不能有空格或换行。");
      (badFirst ? input : second).current?.focus();
      return;
    }
    if (!oldCheck) {
      if (custom && (!/^https?:\/\/[^\s?#@]+$/i.test(fields.base_url) || fields.base_url.includes("\\"))) {
        setInvalid("请填写网关 Base URL，不要包含凭据、空格、查询参数或片段。");
        document.getElementById("gateway-url")?.focus();
        return;
      }
      const models = [fields.planner_model, fields.worker_model];
      if (models[0] === models[1] || !models.every((id) => /^[\w\d][\w./:@+-]{0,159}$/.test(id) && !id.toLowerCase().includes("sk-") && !id.includes(".."))) {
        setAdvanced(true);
        setInvalid("请分别填写有效的规划和编码模型 ID，不能使用同一型号。");
        return;
      }
      if (!Number.isInteger(fields.max_tokens) || fields.max_tokens < 1 || fields.max_tokens > 65536) {
        setAdvanced(true);
        setInvalid("最大输出上限应为 1 到 65536 的整数。");
        return;
      }
    }
    clearMessage();
    writing.current = true;
    try {
      const receipt = crypto.randomUUID().replaceAll("-", "");
      if (oldCheck) {
        submitted.current = receipt;
        const accepted = await change(action, { apiKey: primary, receipt });
        if (accepted && submitted.current === receipt) resetSecrets();
      } else {
        // Only this POST holds the plaintext. No password is placed in React state.
        const config: ProviderInput = { provider: name, ...fields };
        if (primary) {
          if (direct) config.openai_api_key = primary;
          else config.api_key = primary;
        }
        if (direct && secondary) config.anthropic_api_key = secondary;
        if (await change(action, { config, receipt })) onUse();
      }
    } finally {
      writing.current = false;
    }
  }

  const selection = state.source === "none" ? "待配置" : state.source === "unavailable" ? "配置不可读" :
    personal ? (active.checked ? "个人配置 · 测试通过" : "个人配置 · 未测试") : "服务器默认";
  const activeName = active.provider === "single" ? "单模型" : providerLabels[active.provider];
  return (
    <>
      <div className="provider-title">
        <h3>模型配置</h3>
        <span className={state.model ? "route-ready" : "route-missing"}>
          {state.model ? activeName + " · " : ""}{selection}
        </span>
      </div>
      <ol className="model-routes">
        <li>
          <strong><Ruler size={14} />尺寸规划 · OpenAI GPT</strong>
          <code>{fields.planner_model || "填写规划模型 ID"}</code>
        </li>
        <li>
          <strong><CodeXml size={15} />编码与修复 · Anthropic Claude</strong>
          <code>{fields.worker_model || "填写编码模型 ID"}</code>
        </li>
      </ol>
      <div className="provider-tabs" role="tablist" aria-label="模型接入方式" aria-disabled={locked}>
        {providerNames.map((provider, index) => (
          <button type="button" key={provider} role="tab" id={"tab-" + provider}
            aria-selected={name === provider} aria-controls="provider-panel" tabIndex={name === provider ? 0 : -1}
            disabled={locked} onClick={() => select(provider)} onKeyDown={(event) => {
              const targets: Record<string, number> = { Home: 0, End: 3, ArrowLeft: index + 3, ArrowRight: index + 1 };
              if (!(event.key in targets)) return;
              event.preventDefault();
              const next = providerNames[targets[event.key] % providerNames.length];
              select(next);
              document.getElementById("tab-" + next)?.focus();
            }}>
            {providerLabels[provider]}
            <small aria-hidden="true">{provider === "direct" ? "双 Key" : "单 Key"}</small>
          </button>
        ))}
      </div>
      <form id="provider-panel" key={name} role="tabpanel" aria-labelledby={"tab-" + name}
        onSubmit={(event) => { event.preventDefault(); void submit("probe"); }} autoComplete="off" noValidate>
        {custom ? (
          <label className="model-field">
            网关 Base URL
            <input id="gateway-url" type="url" maxLength={512} spellCheck={false}
              value={fields.base_url} placeholder="https://api.example/v1" disabled={locked}
              onChange={(event) => {
                resetSecrets();
                clearMessage();
                setFields({ ...fields, base_url: event.target.value });
              }} />
            <small>适用于 OneAPI、NewAPI、LiteLLM 等。填写接口前缀，不含 /chat/completions。</small>
          </label>
        ) : (
          <div className="provider-address">
            <span>{fields.base_url}</span>
            {direct && <span>{state.presets.direct.worker_url}</span>}
          </div>
        )}
        {!secure && <p className="bad-text secure-note">
          此 HTTP 页面仅供查看配置。请在服务器本机打开 127.0.0.1 或使用 HTTPS 提交密钥。
        </p>}
        <KeyField key={"first" + reset} label={keyNames[name]} id="hub-key"
          input={input} saved={reuse} invalid={!!invalid} disabled={locked || !secure}
          changed={(value) => {
            submitted.current = null;
            setEntered(value);
            clearMessage();
          }}
          action={legacy && entered && (
            <button type="button" className="text-button save-candidate" disabled={locked}
              onClick={() => void submit("stage")} title="仅加密暂存，不调用模型">
              <Save size={13} />{pending === "stage" ? "正在暂存" : "仅暂存密钥"}
            </button>
          )} />
        {direct && <KeyField key={"second" + reset} label="Anthropic API Key" id="anthropic-key"
          input={second} saved={reuse} invalid={!!invalid} disabled={locked || !secure} changed={clearMessage} />}
        {invalid && <p className="bad-text" role="alert" id="key-error">{invalid}</p>}
        <p className="key-info" id="key-info">
          <LockKeyhole size={13} />
          {reuse ? "密钥已加密保存。留空沿用，重新输入可替换。" :
            personal ? "接入方式或地址已变更，请重新输入密钥。原配置将在保存成功后替换。" :
              direct ? "OpenAI 用于尺寸与公差规划，Anthropic 用于 CadQuery 编码与修复。密钥仅当前会话可用。" :
                "一把密钥需能访问两个模型。服务端加密保存，仅当前浏览器会话可用。"}
        </p>
        {state.source === "unavailable" && <p className="bad-text">个人配置无法读取，请重新填写或清除。</p>}
        <details className="advanced-models" open={advanced} onToggle={(e) => setAdvanced(e.currentTarget.open)}>
          <summary>高级模型设置<ChevronDown size={15} /></summary>
          <div className="advanced-fields">
            {(["planner_model", "worker_model"] as const).map((field) => (
              <label key={field} className="model-field">
                {field === "planner_model" ? "规划模型 ID (Planner)" : "编码与修复模型 ID (Worker)"}
                <input type="text" maxLength={160} value={fields[field]} spellCheck={false}
                  disabled={locked} onChange={(event) => {
                    clearMessage();
                    setFields({ ...fields, [field]: event.target.value });
                  }} />
              </label>
            ))}
            <label className="json-switch">
              <input type="checkbox" role="switch" checked={fields.json_mode} disabled={locked}
                onChange={(event) => setFields({ ...fields, json_mode: event.target.checked })} />
              JSON Mode
            </label>
            <label className="model-field">
              {name === "aihubmix" || direct ? "Claude 最大输出上限" : "最大输出上限"} (Tokens)
              <input type="number" inputMode="numeric" min="1" max="65536"
                value={fields.max_tokens || ""} disabled={locked}
                onChange={(event) => setFields({ ...fields, max_tokens: Number(event.target.value) })} />
            </label>
          </div>
          {name === "openrouter" && <p>请按 OpenRouter 已授权的型号填写完整 ID，包括 openai/ 和 anthropic/ 前缀。</p>}
        </details>
        <p className="connection-terms">测试会向两个模型各发一次短请求，每次最多输出 16 个令牌，可能计费。直接保存不调用模型。</p>
        <div className="connection-actions">
          <button className="button primary" disabled={locked || !secure} type="submit">
            {pending === "probe" ? <LoaderCircle className="spin" /> : <Plug />}
            {pending === "probe" ? "正在测试双模型" : "测试连接并保存"}
          </button>
          <button className="button secondary" type="button" disabled={locked || !secure} onClick={() => void submit("save")}>
            {pending === "save" ? <LoaderCircle className="spin" /> : <Save />}
            {pending === "save" ? "正在保存" : "直接保存"}
          </button>
        </div>
        {legacy && !running && candidate && (
          <div className="pending-key">
            <div className="pending-key-head">
              <strong><LockKeyhole size={14} />密钥已加密暂存</strong>
              <button type="button" className="text-button remove-key" disabled={locked || !secure} onClick={() => setDiscarding(true)}>
                清除暂存
              </button>
            </div>
            <p>保留至 {new Date(candidate.expires * 1000).toLocaleString("zh-CN", {
              month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
            })}。继续联测将复用已完成的样件，保存新配置会清除暂存。</p>
            {discarding ? (
              <div className="remove-confirm">
                <p>清除暂存密钥和联测进度？当前配置不会变更。</p>
                <div>
                  <button type="button" className="button secondary" onClick={() => setDiscarding(false)}>取消</button>
                  <button type="button" className="button secondary remove-key" disabled={locked} onClick={() => {
                    setDiscarding(false);
                    void change("discard");
                  }}>确认清除</button>
                </div>
              </div>
            ) : resuming && (
              <button type="button" className="text-button restart-check" disabled={!readyForCheck}
                onClick={() => void submit("configure")}>
                <Play size={13} />{candidate.verified === 2 ? "复核并启用" : "继续联测"}
              </button>
            )}
            {resuming && !!candidate.verified && state.check?.status === "failed" && (
              <button type="button" disabled={!readyForCheck} className="text-button restart-check"
                onClick={() => void change("restart")}>放弃进度并从头联测（计费）</button>
            )}
          </div>
        )}
        {legacy && !running && !resuming && (
          <details className="sample-check">
            <summary>可选 · AiHubMix 标准样件联测</summary>
            <p>使用已生效的 Astra 与 Opus 型号，或将新密钥加密暂存 7 天。生成垫圈并验证圆角自愈，按模型用量计费。通过后启用密钥。</p>
            <button type="button" className="text-button" disabled={!readyForCheck || (!entered && !state.model)}
              onClick={() => void submit("configure")}>
              <Play size={13} />{!entered && state.model ? "重新联测" : "确认并联测"}
            </button>
          </details>
        )}
      </form>
      <div className="connection-tools">
        <button className="text-button" type="button" disabled={!readyForCheck} onClick={() => {
          clearMessage();
          void change("local");
        }}><FlaskConical size={15} />仅测本地</button>
        {(personal || state.source === "unavailable") && (
          <button type="button" className="text-button remove-key" disabled={locked || !secure}
            title="清除个人密钥并恢复服务器默认模型" onClick={() => void change("forget")}>
            <Trash2 size={14} />清除个人配置
          </button>
        )}
      </div>
    </>
  );
}

export default function HubConnection({ factory: f, onUse }: PanelProps) {
  const { state, error, running, pending, refresh, change } = f.connection;
  const diagnostic = useRef<HTMLDivElement>(null);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (error) diagnostic.current?.scrollIntoView({ block: "nearest" });
  }, [error]);
  return (
    <section aria-label="模型分工" className="model-routing hub-connection">
      {state ? (
        <ProviderForm key={state.config.revision ?? state.source} factory={f} state={state} onUse={onUse} />
      ) : !error && <p role="status">正在加载模型配置…</p>}
      {error && (
        <div ref={diagnostic} className="connection-error" role="alert">
          {error}
          <button type="button" className="text-button" onClick={() => void refresh()}>
            <RefreshCw size={14} />重新查询
          </button>
        </div>
      )}
      {state?.check && <Report check={state.check} />}
      {running && (
        <button type="button" className="button secondary stop-connection" onClick={() => void change("cancel")}
          disabled={!window.isSecureContext || !!pending || state?.check?.stage === "save"}>
          <CircleStop />{pending === "cancel" ? "正在取消" : "停止本次联测"}
        </button>
      )}
    </section>
  );
}
