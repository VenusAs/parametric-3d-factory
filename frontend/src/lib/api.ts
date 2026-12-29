import { file, type Build, type SSE, type Part } from "./types";
import { record, validPart, matchesBuild, spec, stage, repair, failure, stageNumber, natural, designPlan } from "./contracts";
export class APIError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
async function verify(r: Response) {
  if (r.ok) return r;
  const obj: unknown = await r.json().catch(() => null);
  const detail: unknown = record(obj) ? obj.detail : null;
  const message =
    typeof detail === "string"
      ? detail
      : Array.isArray(detail) && record(detail[0]) && typeof detail[0].msg === "string"
        ? detail[0].msg
        : "请求失败 · HTTP " + r.status;
  const wait = r.headers.get("Retry-After");
  const delay = wait && /^\d{1,6}$/.test(wait) ? " · " + wait + " 秒后可重试" : "";
  throw new APIError(message + delay, r.status);
}
export async function api<T>(
  url: string,
  validate: (value: unknown) => value is T,
  options?: RequestInit,
): Promise<T> {
  const r = await verify(await fetch("/api/" + url, { ...options, cache: "no-store" }));
  const result: unknown = await r.json();
  if (!validate(result)) throw new Error("工作台返回的记录无效，已停止读取。请检查版本文件与服务。");
  return result;
}
export function jsonPost(body: unknown, signal?: AbortSignal): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  };
}
export function readEvent(event: string, text: string): SSE {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (cause) {
    throw new Error("编译事件内容不完整，已停止接收。请先查看设计历史，确认版本后再重试。", { cause });
  }
  if (record(data)) {
    const index = data.index;
    switch (event) {
      case "plan":
        if (designPlan(data.plan)) return { event, data: { plan: data.plan } };
        break;
      case "progress":
        if (stageNumber(index) && typeof data.detail === "string")
          return { event, data: { index, detail: data.detail } };
        break;
      case "step":
        if (stage(data)) return { event, data };
        break;
      case "spec":
        if (spec(data.spec)) return { event, data: { spec: data.spec } };
        break;
      case "tokens":
        if (stageNumber(index) && natural(data.call) && natural(data.chars))
          return { event, data: { index, call: data.call, chars: data.chars } };
        break;
      case "source":
        if (typeof data.code === "string") return { event, data: { code: data.code } };
        break;
      case "code_delta":
        if (typeof data.text === "string") return { event, data: { text: data.text } };
        break;
      case "repair":
        if (repair(data)) return { event, data };
        break;
      case "retry":
        if (
          stageNumber(data.stage) &&
          natural(data.attempt) &&
          data.attempt > 0 &&
          typeof data.message === "string"
        )
          return { event, data: { stage: data.stage, attempt: data.attempt, message: data.message } };
        break;
      case "complete":
        if (validPart(data.part)) return { event, data: { part: data.part } };
        break;
      case "failure":
        if (failure(data)) return { event, data };
        break;
    }
  }
  throw new Error("编译事件无效，已保留原版本并停止接收");
}

export async function verifiedBinary(part: Part, kind: "stl" | "step", signal: AbortSignal) {
  const response = await verify(await fetch(file(part.id, kind), { signal, cache: "no-store" }));
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength !== part.dfm[kind === "stl" ? "stl_bytes" : "step_bytes"])
    throw new Error("文件长度与校验报告不一致");
  if (
    kind === "stl" &&
    (bytes.byteLength < 84 || new DataView(bytes).getUint32(80, true) !== part.dfm.triangles)
  )
    throw new Error("STL 面数与版本记录不一致");
  if (kind === "step" && !new TextDecoder().decode(bytes.slice(0, 16)).startsWith("ISO-10303-21;"))
    throw new Error("STEP 文件头无效");
  if (globalThis.crypto?.subtle) {
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    if (Array.from(digest, (n) => n.toString(16).padStart(2, "0")).join("") !== part.sha256[kind])
      throw new Error("文件校验和不一致");
  }
  signal.throwIfAborted();
  return bytes;
}

export async function submit(input: Build, signal: AbortSignal, receive: (e: SSE) => void) {
  // A transport failure does not tell us whether the server saved a new part.
  // Never repeat this POST without a user action or an idempotency key.
  function interrupted(cause: unknown): never {
    signal.throwIfAborted();
    throw new Error("编译连接中断，结果未确认。请检查网络并查看设计历史，确认版本后再重试。", {
      cause,
    });
  }
  const planning = (input.mode === "generate" || input.mode === "reinforce") && !input.approval;
  const r = await verify(await fetch(planning ? "/api/plan" : "/api/build", jsonPost(input, signal)).catch(interrupted));
  if (!r.headers.get("content-type")?.toLowerCase().includes("text/event-stream"))
    throw new Error("编译服务未返回事件流，已保留上一版本。");
  if (!r.body) throw new Error("流式连接未建立");
  const reader = r.body.pipeThrough(new TextDecoderStream("utf-8", { fatal: true })).getReader();
  let pending = "",
    finished = false;
  try {
    for (;;) {
      const { value, done } = await reader.read().catch(interrupted);
      if (done) break;
      pending += value;
      if (pending.length > 12_000_000) throw new Error("单条编译事件超出限制");
      const parts = pending.split(/\r?\n\r?\n/);
      pending = parts.pop() ?? "";
      for (const text of parts) {
        const lines = text.split(/\r?\n/);
        const event = lines
          .find((x) => x.startsWith("event:"))
          ?.slice(6)
          .trim();
        const data = lines
          .filter((x) => x.startsWith("data:"))
          .map((x) => x.slice(5))
          .join("\n");
        if (!event || !data) continue;
        if (signal.aborted) return;
        const message = readEvent(event, data);
        if (message.event === "plan") {
          const { request: req, spec } = message.data.plan;
          if (!planning || req.mode !== input.mode ||
            (input.mode === "generate" && req.mode === "generate" && (req.prompt !== input.prompt.trim() ||
              !!input.strengthen !== req.strengthen || JSON.stringify(spec.concept.views) !== JSON.stringify((input.images ?? []).map(p => p.view)))) ||
            (input.mode === "reinforce" && req.mode === "reinforce" &&
              (req.parent_id !== input.parent_id ||
               req.load_check?.fixed !== input.load_check?.fixed ||
               req.load_check?.direction !== input.load_check?.direction ||
               req.load_check?.load_kg !== input.load_check?.load_kg ||
               req.load_check?.material !== input.load_check?.material ||
               req.load_check?.reference_divisor !== input.load_check?.reference_divisor ||
               req.load_check?.allowable_mpa !== input.load_check?.allowable_mpa)))
            throw new Error("草图与当前需求不一致，已停止提交。");
        }
        if (planning && (event === "complete" || event === "source" || event === "code_delta"))
          throw new Error("草图尚未确认，已拒绝接收正式模型。");
        if (message.event === "complete" && !matchesBuild(input, message.data.part))
          throw new Error("返回版本与本次参数、父版本或载荷工况不一致，已停止切换。");
        if (event === "failure" || event === "complete" || event === "plan") finished = true;
        receive(message);
        if (finished) return;
      }
    }
    if (!finished && !signal.aborted) interrupted(new Error("未收到最终校验结果"));
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
