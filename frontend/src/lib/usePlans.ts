"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { accepted, designPlan } from "./contracts";
import { api, APIError, jsonPost } from "./api";
import type { Params, Plan } from "./types";

const name = "factory.pendingPlan";
function remember(id: string | null) {
  try {
    if (id) sessionStorage.setItem(name, id);
    else sessionStorage.removeItem(name);
  } catch {
    /* Private browsing can disable storage. The in-memory plan remains usable. */
  }
}

export function usePlans() {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [open, setOpen] = useState(false);
  const current = useRef<Plan | null>(null);
  const pending = useRef<AbortController | null>(null);
  const [updating, setUpdating] = useState(false);
  const [conflict, setConflict] = useState(false);

  const receive = useCallback((next: Plan, changedElsewhere = false) => {
    current.current = next;
    setConflict(changedElsewhere);
    setPlan(next);
    setOpen(true);
    remember(next.id);
  }, []);
  const drop = useCallback((forget = true) => {
    const old = current.current;
    pending.current?.abort();
    pending.current = null;
    current.current = null;
    setConflict(false);
    setPlan(null);
    setOpen(false);
    setUpdating(false);
    remember(null);
    if (old && forget) {
      void api("plans/" + old.id, accepted, { method: "DELETE", signal: AbortSignal.timeout(8_000) }).catch(
        () => {},
      );
    }
  }, []);
  const restore = useCallback(async (signal?: AbortSignal) => {
    let id;
    try {
      id = sessionStorage.getItem(name);
    } catch {
      return null;
    }
    if (!id || !/^[a-f0-9]{32}$/.test(id)) return null;
    try {
      const response = await api("plans/" + id, designPlan, {
        signal: signal
          ? AbortSignal.any([signal, AbortSignal.timeout(12_000)])
          : AbortSignal.timeout(12_000),
      });
      return response.id === id ? response : null;
    } catch (e) {
      if (e instanceof APIError && (e.status === 409 || e.status === 404)) remember(null);
      return null;
    }
  }, []);
  const recover = useCallback(
    async (signal: AbortSignal) => {
      const old = current.current;
      if (!old) return false;
      const latest = await restore(signal);
      if (
        signal.aborted ||
        old !== current.current ||
        !latest ||
        latest.id !== old.id ||
        latest.version === old.version
      )
        return false;
      receive(latest, true);
      return true;
    },
    [receive, restore],
  );
  async function update(params: Params, tolerance: number) {
    const original = current.current;
    if (!original || pending.current) return;
    const ctrl = new AbortController();
    pending.current = ctrl;
    setUpdating(true);
    try {
      const url = "plans/" + original.id + "/preview";
      const result = await api(
        url,
        designPlan,
        jsonPost(
          { version: original.version, params, tolerance_mm: tolerance },
          AbortSignal.any([ctrl.signal, AbortSignal.timeout(45_000)]),
        ),
      );
      if (ctrl.signal.aborted || current.current !== original) return;
      if (
        result.id !== original.id ||
        result.version === original.version ||
        result.spec.tolerance_mm !== tolerance ||
        !Object.entries(params).every(([key, value]) => result.spec.params[key] === value)
      )
        throw new Error("返回的草图与本次输入不符，请重新核对方案。");
      receive(result);
    } catch (e) {
      if (e instanceof APIError && e.status === 409 && (await recover(ctrl.signal))) return;
      throw e;
    } finally {
      if (pending.current === ctrl) {
        pending.current = null;
        setUpdating(false);
      }
    }
  }
  useEffect(() => () => pending.current?.abort(), []);
  return { plan, open, setOpen, receive, drop, restore, updating, update, conflict, recover };
}
