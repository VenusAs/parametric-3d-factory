"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { accepted, bootstrap, entries as historyEntries, validPart } from "./contracts";
import { useConnection } from "./useConnection";
import { useFailures } from "./useFailures";
import { usePlans } from "./usePlans";
import { useReferenceImages } from "./useReferenceImages";
import { ParameterDraft } from "./parameterDraft";
import { cue } from "./Feedback";
import { api, APIError, submit, jsonPost, verifiedBinary } from "./api";
import {
  stageNames,
  type Boot,
  type Connection,
  type Build,
  type BuildKind,
  type Entry,
  type Failure,
  type LoadCheck,
  type Params,
  type Part,
  type Repair,
  type Retry,
  type Spec,
  type Stage,
  type Stress,
} from "./types";

const pending = (): Stage[] =>
  stageNames.map((_, index) => ({
    index: index + 1,
    status: "pending",
    detail: "等待运行",
    elapsed_ms: 0,
  }));
export const defaultPrompt = "我要一个能夹在 2.5 cm 桌沿上的双耳机挂钩，带走线槽，目标承重至少 1 kg。";

export function useFactory() {
  const [boot, setBoot] = useState<Boot | null>(null);
  const [locked, setLocked] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [part, setPart] = useState<Part | null>(null);
  const [prompt, updatePrompt] = useState("");
  const photos = useReferenceImages();
  const review = usePlans();
  const { receive, restore, drop, recover } = review;
  const clearPhotos = photos.clear;
  const edited = useRef(false);
  const setPrompt = useCallback((value: string) => {
    edited.current = true;
    updatePrompt(value);
  }, []);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [controlGroup, setControlGroup] = useState(0);
  const [repairTunes, setRepairTunes] = useState(false);
  const [draft] = useState(() => new ParameterDraft());
  const [source, setSource] = useState("");
  const [stages, setStages] = useState<Stage[]>(pending);
  const [history, setHistory] = useState<Entry[]>([]);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [repairs, setRepairs] = useState<Repair[]>([]);
  const [retries, setRetries] = useState<Retry[]>([]);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [busy, setBusy] = useState<BuildKind | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [simulation, setSimulation] = useState<Stress | null>(null);
  const [simulationDirty, setSimulationDirty] = useState(false);
  const loadCheck: LoadCheck | undefined =
    simulation?.allowable_mpa !== undefined && simulation.peak_mpa > simulation.allowable_mpa
      ? {
          load_kg: simulation.load_kg,
          fixed: simulation.fixed,
          direction: simulation.direction,
          allowable_mpa: simulation.allowable_mpa,
          material: simulation.material,
          reference_divisor: simulation.reference_divisor,
        }
      : undefined;
  const [tokens, setTokens] = useState<{ index: number; chars: number } | null>(null);
  const [notice, setNotice] = useState("");
  const [noticeError, setNoticeError] = useState(false);
  const [exporting, setExporting] = useState<"stl" | "step" | null>(null);
  const exportingRef = useRef<AbortController | null>(null);
  const selection = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);
  const deletion = useRef<AbortController | null>(null);
  const revision = useRef(0);
  const busyRef = useRef<BuildKind | null>(null);
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const running = useRef<AbortController | null>(null);
  const lastRef = useRef<Part | null>(null);
  const acceptSimulation = useCallback((id: string, value: Stress) => {
    if (id !== lastRef.current?.id) return;
    setSimulation(value);
    setSimulationDirty(false);
  }, []);

  const toast = useCallback((msg: string, error = false) => {
    setNoticeError(error);
    setNotice(msg);
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => setNotice(""), 3200);
  }, []);
  const applyConnection = useCallback(({ model, routing }: Connection) => {
    // Refresh model credentials without re-opening the latest design or losing unsaved parameters.
    setBoot((prev) => prev && prev.model !== model ? { ...prev, model, routing } : prev);
  }, []);
  const connection = useConnection(boot?.routing?.mode === "aihubmix", applyConnection, toast);
  const failures = useFailures(!!boot && !locked);
  const refreshFailures = failures.refresh;
  useEffect(() => {
    if (!busy || (busy === "tune" && !repairTunes)) return;
    const warn = (event: BeforeUnloadEvent) => {
      if (!busyRef.current) return;
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy, repairTunes]);
  const apply = useCallback(
    (value: Part | null, replacePrompt = false) => {
      revision.current++;
      if (replacePrompt || (value?.id !== lastRef.current?.id && value?.kind !== "tune")) {
        setControlGroup((group) => group + 1);
        setRepairTunes(false);
      }
      if (value?.id !== lastRef.current?.id) {
        exportingRef.current?.abort();
        setSimulation(null);
        setSimulationDirty(false);
      }
      setPart(value);
      lastRef.current = value;
      setSource(value?.code ?? "");
      setSpec(value?.spec ?? null);
      setStages(value?.stages ?? pending());
      setRepairs(value?.repairs ?? []);
      setRetries(value?.retries ?? []);
      draft.replace(value?.spec.params ?? {});
      if (replacePrompt) {
        updatePrompt(value ? value.prompt : "");
        edited.current = false;
      }
      setFailure(null);
      setTokens(null);
    },
    [draft],
  );
  const bootup = useCallback(
    async (signal?: AbortSignal) => {
      const ticket = ++revision.current;
      try {
        const data = await api("bootstrap", bootstrap, { signal });
        if (signal?.aborted || ticket !== revision.current) return;
        setBoot(data);
        setLocked(false);
        setLoadError("");
        setHistory(data.history);
        apply(data.part, !edited.current);
        const appliedRevision = revision.current;
        const saved = await restore(signal);
        if (signal?.aborted || appliedRevision !== revision.current || busyRef.current) return;
        if (saved && !edited.current) {
          if (saved.request.mode === "generate") updatePrompt(saved.request.prompt);
          receive(saved);
        }
        if (data.skipped_revisions)
          toast("已跳过 " + data.skipped_revisions + " 个损坏或丢失的版本，请核对历史记录", true);
      } catch (e) {
        if (signal?.aborted || ticket !== revision.current) return;
        if (e instanceof APIError && e.status === 401) setLocked(true);
        else setLoadError((e as Error).message || "工作台连接失败");
      }
    },
    [apply, toast, receive, restore],
  );
  useEffect(() => {
    const ctrl = new AbortController();
    queueMicrotask(() => {
      if (!ctrl.signal.aborted) void bootup(ctrl.signal);
    });
    return () => {
      ctrl.abort();
      selection.current?.abort();
      historyRequest.current?.abort();
      deletion.current?.abort();
      exportingRef.current?.abort();
      running.current?.abort();
      draft.cancel();
      if (noticeTimer.current) clearTimeout(noticeTimer.current);
    };
  }, [bootup, draft]);
  async function login(password: string) {
    await api("login", accepted, jsonPost({ password }));
    await bootup();
  }
  const cancel = useCallback(() => {
    running.current?.abort();
    running.current = null;
    busyRef.current = null;
    cue("cancel");
    draft.cancel();
    setBusy(null);
    setWaiting(false);
    apply(lastRef.current);
    toast("已取消本次构建");
  }, [apply, toast, draft]);
  const refresh = useCallback(async () => {
    if (deletion.current) return null;
    historyRequest.current?.abort();
    const ctrl = new AbortController();
    historyRequest.current = ctrl;
    try {
      const entries = await api("parts", historyEntries, { signal: ctrl.signal });
      if (ctrl.signal.aborted) return null;
      setHistory(entries);
      return entries;
    } catch {
      if (!ctrl.signal.aborted) toast("历史记录暂时无法刷新", true);
      return null;
    }
  }, [toast]);
  const run = useCallback(
    async (input: Build): Promise<Part | null> => {
      if (deletion.current) return null;
      if ((busyRef.current || draft.pending) && input.mode !== "tune") return null;
      if (busyRef.current && busyRef.current !== "tune") return null;
      draft.cancel();
      revision.current++;
      selection.current?.abort();
      running.current?.abort();
      busyRef.current = input.mode;
      if (input.mode !== "tune")
        cue(
          input.mode === "reinforce" || (input.mode === "generate" && input.strengthen)
            ? "repair"
            : "start",
        );
      const ctrl = new AbortController();
      running.current = ctrl;
      setWaiting(false);
      setBusy(input.mode);
      setStages(pending());
      setRepairs([]);
      setRetries([]);
      setTokens(null);
      setFailure(null);
      if (input.mode === "generate" || input.mode === "reinforce") {
        setSpec(null);
      }
      if (input.mode === "code") setSource(input.code ?? "");
      let result: Part | null = null;
      const confirming = (input.mode === "generate" || input.mode === "reinforce") && !!input.approval;
      try {
        await submit(input, ctrl.signal, (msg) => {
          if (ctrl.signal.aborted) return;
          switch (msg.event) {
            case "step": {
              const item = msg.data;
              if (confirming && item.index === 1 && item.status === "done") drop(false);
              if (item.index === 2 && item.status === "running") setSource("");
              setStages((rows) => rows.map((r) => (r.index === item.index ? item : r)));
              setTokens(null);
              break;
            }
            case "progress":
              setStages((rows) =>
                rows.map((row) =>
                  row.index === msg.data.index && row.status === "running"
                    ? { ...row, detail: msg.data.detail }
                    : row,
                ),
              );
              break;
            case "tokens":
              setTokens(msg.data);
              break;
            case "retry":
              setRetries((items) => [...items, msg.data]);
              break;
            case "repair":
              cue("repair");
              console.warn("CAD 自动修复", msg.data.round, msg.data.stage, msg.data.reason, msg.data.line);
              setRepairs((items) => [...items, msg.data]);
              break;
            case "spec":
              setSpec(msg.data.spec);
              break;
            case "plan":
              receive(msg.data.plan);
              cue("done");
              break;
            case "code_delta":
              setSource((text) => text + msg.data.text);
              break;
            case "source":
              setSource(msg.data.code);
              break;
            case "complete":
              result = msg.data.part;
              if (input.mode === "generate") clearPhotos();
              apply(result);
              if (input.mode !== "tune") {
                const reinforced = result.dfm.strength?.reinforcement_requested;
                cue("done");
                toast(reinforced ? "已重新测量加强版，请复核承重条件" : "实体校验完成，已保存新版本");
              }
              void refresh();
              break;
            case "failure": {
              const data = msg.data;
              if (data.reason === "expired_plan") drop(false);
              cue("error");
              setFailure(data);
              if (data.saved) void refreshFailures();
              setStages((items) =>
                items.map((r) =>
                  r.index === data.index ? { ...r, status: "error", detail: data.message } : r,
                ),
              );
              break;
            }
          }
        });
      } catch (e) {
        if (!ctrl.signal.aborted) {
          cue("error");
          const message = e instanceof Error ? e.message : "编译连接中断";
          if (confirming && e instanceof APIError && e.status === 409) {
            if (await recover(ctrl.signal) || ctrl.signal.aborted) return null;
            drop(false);
          }
          setFailure({ message });
          setStages((rows) =>
            rows.map((item) =>
              item.status === "running" ? { ...item, status: "error", detail: message } : item,
            ),
          );
        }
      } finally {
        if (!ctrl.signal.aborted) {
          running.current = null;
          busyRef.current = null;
          setBusy(null);
          setTokens(null);
          if (!result) {
            const current = lastRef.current;
            setSpec(current?.spec ?? null);
            if (input.mode === "tune") {
              draft.replace(current?.spec.params ?? {});
            }
          }
        }
      }
      return ctrl.signal.aborted ? null : result;
    },
    [apply, toast, refresh, refreshFailures, draft, receive, drop, clearPhotos, recover],
  );
  const dismissFailure = () => apply(lastRef.current);
  const discardPlan = () => {
    drop();
    apply(lastRef.current);
  };
  const removeFailure = async (id: string) => {
    const ticket = revision.current;
    await failures.remove(id);
    // A delayed DELETE must never rewind a later build or selection.
    if (failure?.job_id === id && ticket === revision.current && !busyRef.current) dismissFailure();
  };
  const patch = useCallback(
    (values: Params) => {
      if (deletion.current) return;
      if (!part || part.id !== lastRef.current?.id || (busyRef.current && busyRef.current !== "tune"))
        return;
      selection.current?.abort();
      revision.current++;
      busyRef.current = null;
      if (running.current) {
        running.current.abort();
        running.current = null;
        setBusy(null);
      }
      const next = draft.merge(values);
      // Crossing the original dimension in the middle of a drag must not
      // reset the entire workspace or briefly re-enable an outdated export.
      const unchanged = Object.keys(next).every((k) => next[k] === part.spec.params[k]);
      if (!draft.pending) {
        if (unchanged) {
          apply(part);
          setWaiting(false);
          return;
        }
        setWaiting(true);
        setFailure(null);
      }
      draft.defer(() => {
        if (part.id !== lastRef.current?.id) return;
        if (unchanged) {
          apply(part);
          setWaiting(false);
          return;
        }
        void run({
          mode: "tune",
          parent_id: part.id,
          params: next,
          ...(repairTunes && { auto_repair: true }),
        });
      });
    },
    [apply, part, run, draft, repairTunes],
  );
  async function select(id: string) {
    if (deletion.current || running.current || draft.pending) return false;
    selection.current?.abort();
    const ctrl = new AbortController();
    selection.current = ctrl;
    const ticket = ++revision.current;
    try {
      const value = await api("parts/" + id, validPart, { signal: ctrl.signal });
      if (ctrl.signal.aborted || ticket !== revision.current || value.id !== id) return false;
      clearPhotos();
      drop();
      apply(value, true);
      return true;
    } catch (e) {
      if (!ctrl.signal.aborted && ticket === revision.current) toast((e as Error).message, true);
      return false;
    }
  }
  async function remove(id: string) {
    // React may not have committed the disabled state on a second activation.
    if (deletion.current || running.current || draft.pending) return;
    const ctrl = new AbortController();
    deletion.current = ctrl;
    setDeleting(id);
    selection.current?.abort();
    historyRequest.current?.abort();
    const ticket = ++revision.current;
    const { signal } = ctrl;
    const timer = window.setTimeout(() => ctrl.abort(new DOMException("请求超时", "TimeoutError")), 20_000);
    let removed = false;
    try {
      let missing = false;
      try {
        await api("parts/" + id, accepted, { method: "DELETE", signal });
      } catch (error) {
        if (!(error instanceof APIError && error.status === 404)) throw error;
        // Another tab may already have removed it.
        missing = true;
      }
      if (ctrl.signal.aborted) return;
      removed = true;
      setHistory((entries) => entries.filter((item) => item.id !== id));
      if (lastRef.current?.id === id && ticket === revision.current) {
        // Clear stale export links before reading the next intact revision.
        apply(null, false);
        const next = revision.current;
        const data = await api("bootstrap", bootstrap, { signal });
        if (ctrl.signal.aborted || next !== revision.current) return;
        setHistory(data.history);
        apply(data.part, !edited.current);
        if (data.skipped_revisions) {
          toast("版本已移除，已跳过损坏或丢失的历史版本。", true);
          return;
        }
      }
      toast(missing ? "版本已不存在，已更新历史记录" : "版本已删除");
    } catch (e) {
      if (!signal.aborted || signal.reason?.name === "TimeoutError") {
        const detail = e instanceof APIError ? e.message : "请检查连接并刷新设计历史。";
        toast((removed ? "版本已删除，无法载入其他版本。" : "未确认删除结果。") + detail, true);
      }
    } finally {
      window.clearTimeout(timer);
      deletion.current = null;
      setDeleting(null);
    }
  }
  async function download(kind: "stl" | "step") {
    if (
      exportingRef.current ||
      !part ||
      draft.pending ||
      running.current ||
      part.id !== lastRef.current?.id
    )
      return;
    const ctrl = new AbortController();
    exportingRef.current = ctrl;
    setExporting(kind);
    cue("export");
    try {
      const data = await verifiedBinary(part, kind, ctrl.signal);
      if (ctrl.signal.aborted || part.id !== lastRef.current?.id) return;
      const url = URL.createObjectURL(new Blob([data], { type: "model/" + kind }));
      const link = document.createElement("a");
      link.download = "part-" + part.id.slice(0, 8) + "." + kind;
      link.href = url;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
      toast(kind.toUpperCase() + " 已校验，已请求浏览器下载");
    } catch (error) {
      if (!ctrl.signal.aborted) {
        cue("error");
        toast(error instanceof Error ? error.message : "文件读取失败", true);
      }
    } finally {
      exportingRef.current = null;
      setExporting(null);
    }
  }
  return {
    connection,
    simulation,
    simulationDirty,
    setSimulationDirty,
    acceptSimulation,
    loadCheck,
    exporting,
    download,
    noticeError,
    boot,
    loadError,
    locked,
    login,
    bootup,
    part,
    prompt,
    photos,
    review,
    discardPlan,
    setPrompt,
    source,
    spec,
    stages,
    tokens,
    draft,
    controlGroup,
    repairTunes,
    setRepairTunes,
    history,
    deleting,
    failure,
    failures,
    removeFailure,
    dismissFailure,
    repairs,
    retries,
    busy,
    waiting,
    run,
    patch,
    select,
    remove,
    refresh,
    cancel,
    notice,
    toast,
  };
}
export type Factory = ReturnType<typeof useFactory>;
