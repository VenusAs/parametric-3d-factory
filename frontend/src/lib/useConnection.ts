"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, APIError, jsonPost } from "./api";
import { connection } from "./contracts";
import { cue } from "./Feedback";
import type { Connection, ConnectionAction, ProviderInput } from "./types";

type ChangeOptions = { apiKey?: string; receipt?: string; config?: ProviderInput };

export function useConnection(
  enabled: boolean,
  apply: (value: Connection) => void,
  notify: (message: string, error?: boolean) => void,
) {
  const [state, setState] = useState<Connection | null>(null);
  const [pending, setPending] = useState<ConnectionAction | null>(null);
  const [error, setError] = useState("");
  const current = useRef<Connection | null>(null);
  const reading = useRef<AbortController | null>(null);
  const posting = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const uncertainSubmission = useRef<{
    previous: string | undefined;
    testing: boolean;
    receipt?: string | undefined;
    revision?: string;
    rejection?: string | undefined;
  } | null>(null);

  const update = useCallback((next: Connection) => {
    const before = current.current?.check;
    current.current = next;
    setState(next);
    apply(next);
    const check = next.check;
    if (check && before?.id === check.id && before.status === "running" && check.status !== "running") {
      const failed = check.status === "failed";
      cue(failed ? "error" : check.status === "passed" ? "done" : "cancel");
      notify(check.detail, failed);
    }
  }, [apply, notify]);

  // Only status reads are retried. A lost confirmation must never start a second paid job.
  const refresh = useCallback(async function readConnection(): Promise<Connection | undefined> {
    if (!enabled || posting.current) return;
    if (timer.current) clearTimeout(timer.current);
    reading.current?.abort();
    const ctrl = new AbortController();
    reading.current = ctrl;
    let delay = 900;
    try {
      const data = await api("connection", connection, {
        signal: AbortSignal.any([ctrl.signal, AbortSignal.timeout(12_000)]),
      });
      if (ctrl.signal.aborted) return;
      update(data);
      const lost = uncertainSubmission.current;
      uncertainSubmission.current = null;
      if (lost?.rejection) setError(lost.rejection);
      else if (lost?.revision && data.config.revision !== lost.revision) {
        setError("未确认这次保存，请核对当前配置。没有自动重发模型请求。");
      }
      else if (lost?.receipt && data.candidate?.id !== lost.receipt &&
          !(data.check?.status === "passed" && data.check.id !== lost.previous && data.check.kind === "live")) {
        setError("未能确认这次密钥写入。请先核对暂存状态，系统没有自动重发。");
      } else if (lost?.testing && (!data.check || lost.previous === data.check.id)) {
        setError("未查到新的联测任务。为避免重复计费，系统没有自动重发，请核对后再确认。");
      } else setError("");
      return data;
    } catch (e) {
      if (ctrl.signal.aborted) return;
      setError(e instanceof APIError ? e.message : "无法读取联测状态，请检查网络并重新查询。");
      delay = 3500;
      return undefined;
    } finally {
      if (!ctrl.signal.aborted && current.current?.check?.status === "running") {
        timer.current = setTimeout(() => void readConnection(), delay);
      }
    }
  }, [enabled, update]);

  useEffect(() => {
    if (!enabled) return;
    const ctrl = new AbortController();
    const again = () => { if (!ctrl.signal.aborted) void refresh(); };
    queueMicrotask(again);
    window.addEventListener("focus", again);
    window.addEventListener("online", again);
    return () => {
      ctrl.abort();
      window.removeEventListener("focus", again);
      window.removeEventListener("online", again);
      reading.current?.abort();
      posting.current?.abort();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [enabled, refresh]);

  const change = useCallback(async (action: ConnectionAction, options: ChangeOptions = {}) => {
    if (!enabled || posting.current || !current.current) return false;
    const { apiKey, receipt, config } = options;
    const previous = current.current.check;
    const candidate = current.current.candidate;
    if (previous?.status === "running" && action !== "cancel") return false;
    if (timer.current) clearTimeout(timer.current);
    reading.current?.abort();
    const ctrl = new AbortController();
    posting.current = ctrl;
    uncertainSubmission.current = null;
    setPending(action);
    setError("");
    const testing = ["resume", "restart", "configure", "retest", "local"].includes(action);
    if (testing) cue("start");
    let readBack = false;
    let accepted = false;
    let conflict = false;
    try {
      const data = await api("connection", connection, {
        ...jsonPost(
          {
            action, previous: previous?.id ?? null, api_key: apiKey,
            candidate_id: candidate?.id, next_candidate_id: config ? undefined : receipt,
            config, revision: current.current.config.revision, next_revision: config ? receipt : undefined,
            retain: action === "configure" ? true : undefined,
          },
          AbortSignal.any([ctrl.signal, AbortSignal.timeout(action === "probe" ? 27_000 : 20_000)]),
        ),
        headers: { "Content-Type": "application/json", "X-Factory-Action": "connection" },
        redirect: "error",
        mode: "same-origin",
      });
      if (ctrl.signal.aborted) return false;
      update(data);
      accepted = true;
      readBack = data.check?.status === "running";
      if (action === "forget") notify(data.model ? "已清除个人配置，已恢复服务器默认模型" : "已清除个人配置");
      if (action === "discard") notify("已清除暂存密钥，原配置保持不变");
      if (action === "stage") {
        cue("done");
        notify("已加密暂存，未发起模型请求");
      }
    } catch (e) {
      if (ctrl.signal.aborted) return false;
      cue("error");
      conflict = e instanceof APIError && e.status === 409;
      const uncertain = !(e instanceof APIError) || conflict || e.status === 429 || e.status >= 500;
      if (uncertain) {
        uncertainSubmission.current = {
          previous: previous?.id, testing, receipt: config ? undefined : receipt,
          revision: config ? receipt : undefined,
          rejection: e instanceof APIError && (conflict || e.status === 429) ? e.message : undefined,
        };
      }
      setError(e instanceof APIError ? e.message : "提交结果未确认，正在重新查询。");
      readBack = uncertain || previous?.status === "running";
    } finally {
      if (!ctrl.signal.aborted) {
        posting.current = null;
        if (readBack && accepted) void refresh();
        else if (readBack) {
          const latest = await refresh();
          // A different tab may have staged another key during this outage.
          // Acknowledge only this tab's exact receipt. Never re-send a POST.
          accepted = !conflict && !!receipt &&
            (config ? latest?.config.revision === receipt : latest?.candidate?.id === receipt);
        }
        setPending(null);
      }
    }
    if (accepted && config) {
      cue("done");
      notify(action === "probe" ? "双模型连接测试通过，个人配置已保存" : "个人配置已加密保存，未测试连接");
    }
    return accepted;
  }, [enabled, notify, refresh, update]);

  return { state, pending, error, refresh, change, clearError: () => setError(""), running: state?.check?.status === "running" };
}
