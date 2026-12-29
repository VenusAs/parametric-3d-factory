"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, APIError } from "./api";
import { accepted, failedEntries } from "./contracts";
import type { FailedEntry } from "./types";

// This list is independent of the selected part. None of these reads may
// replace an editor buffer, switch the viewport, or resubmit a paid request.
export function useFailures(enabled: boolean) {
  const [entries, setEntries] = useState<FailedEntry[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const reading = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    if (!enabled) return;
    reading.current?.abort();
    const request = new AbortController();
    reading.current = request;
    setLoading(true);
    setError("");
    try {
      const list = await api("failures", failedEntries, {
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]),
      });
      if (!request.signal.aborted) setEntries(list);
    } catch (e) {
      if (!request.signal.aborted) {
        setError("无法读取失败记录，请检查连接。");
        if (e instanceof APIError && e.status === 401) setEntries([]);
      }
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }, [enabled]);

  useEffect(() => {
    const ctrl = new AbortController();
    queueMicrotask(() => {
      if (!ctrl.signal.aborted) void refresh();
    });
    return () => {
      ctrl.abort();
      reading.current?.abort();
    };
  }, [refresh]);

  const remove = useCallback(async (id: string) => {
    try {
      await api("failures/" + id, accepted, { method: "DELETE", signal: AbortSignal.timeout(12_000) });
    } catch (e) {
      if (!(e instanceof APIError && e.status === 404)) throw e;
    }
    setEntries((items) => items.filter((item) => item.job_id !== id));
    await refresh();
  }, [refresh]);

  return { entries, error, loading, refresh, remove };
}
