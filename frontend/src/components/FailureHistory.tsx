"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChevronDown, Download, FileCode2, History, RefreshCw, Trash2, TriangleAlert,
} from "lucide-react";
import { api } from "@/lib/api";
import { failedBuild } from "@/lib/contracts";
import { duration, kindName, stageNames, type FailedBuild, type Failure } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";

const date = (timestamp: number) =>
  new Date(timestamp).toLocaleString("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  });

export function FailureDetails({ failure }: { failure: Failure }) {
  return (
    <section className="failure-detail">
      <div>
        <TriangleAlert size={16} />
        {failure.job_id && <code>#{failure.job_id}</code>}
        {failure.line && <strong>part.py 第 {failure.line} 行</strong>}
      </div>
      <p>{failure.message}</p>
      {failure.saved === false && <p>未能保存失败记录，请先复制本页诊断信息。</p>}
      {failure.trace && (
        <details>
          <summary>完整报错</summary>
          <pre>{failure.trace}</pre>
        </details>
      )}
    </section>
  );
}

function downloadDraft(value: FailedBuild) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "failed-build-" + value.job_id + ".json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

type Props = {
  factory: Factory;
  edit: (draft: FailedBuild) => void;
};

function RecordDetail({ id, factory: f, edit }: Props & { id: string }) {
  const [record, setRecord] = useState<FailedBuild | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const removing = useRef(false);

  useEffect(() => {
    const ctrl = new AbortController();
    void api("failures/" + id, failedBuild, {
      signal: AbortSignal.any([ctrl.signal, AbortSignal.timeout(12_000)]),
    }).then((value) => {
      if (value.job_id !== id) throw new Error("记录与任务号不匹配。");
      if (!ctrl.signal.aborted) setRecord(value);
    }).catch((e: unknown) => {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : "无法读取此记录。");
    });
    return () => ctrl.abort();
  }, [id]);

  const remove = async () => {
    if (removing.current) return;
    removing.current = true;
    setDeleting(true);
    try {
      await f.removeFailure(id);
      f.toast("已删除失败记录，已验证的零件保持不变。");
    } catch {
      setError("未确认删除结果，请刷新记录查看。");
    } finally {
      removing.current = false;
      setDeleting(false);
    }
  };

  if (!record) return error
    ? <p role="alert">{error}</p>
    : <p role="status">正在读取本次编译的诊断和脚本…</p>;
  const locked = !!f.busy || f.waiting || !!f.deleting || deleting;
  return (
    <div className="failure-record">
      <FailureDetails failure={record} />
      <p className="failure-facts">
        模型调用 {record.llm_calls} 次 · 自动修复 {record.repairs.length} 轮 · 保存至 {date(record.expires)}
      </p>
      {!!record.code && (
        <button className="button secondary edit-draft" disabled={locked} onClick={() => edit(record)}>
          <FileCode2 /> 编辑失败脚本
        </button>
      )}
      {record.prompt && <details><summary>原始需求</summary><pre>{record.prompt}</pre></details>}
      {record.code && <details><summary>本次提交的脚本</summary><pre>{record.code}</pre></details>}
      {Object.keys(record.params).length > 0 && (
        <details><summary>编译参数</summary><pre>{JSON.stringify(record.params, null, 2)}</pre></details>
      )}
      {record.stages.length > 0 && (
        <details>
          <summary>各阶段耗时与重试</summary>
          {record.stages.map((row) => (
            <div className="detail-row" key={row.index}>
              <span>{stageNames[row.index - 1]}</span>
              <b>{row.detail} · {duration(row.elapsed_ms)}</b>
            </div>
          ))}
          {record.retries.map((retry, i) => <p key={i}>{retry.message}</p>)}
        </details>
      )}
      {record.repairs.map((r) => (
        <details key={r.round}>
          <summary>第 {r.round} 次修复前 · {stageNames[r.stage - 1]}{r.line ? " · 第 " + r.line + " 行" : ""}</summary>
          <pre>{r.trace}</pre>
        </details>
      ))}
      <div className="failure-actions">
        <button className="text-button" onClick={() => downloadDraft(record)}>
          <Download /> 下载诊断与脚本
        </button>
        {confirm && (
          <button className="text-button" disabled={deleting} onClick={() => setConfirm(false)}>取消</button>
        )}
        <button className="text-button remove-draft" disabled={locked}
          onClick={() => confirm ? void remove() : setConfirm(true)}>
          <Trash2 /> {deleting ? "正在删除" : confirm ? "确认删除记录" : "删除记录"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export default function FailureHistory({ factory: f, edit }: Props) {
  const { entries, loading, error, refresh } = f.failures;
  const [selected, setSelected] = useState<string | null>(null);
  const current = entries.find((item) => item.job_id === f.failure?.job_id);
  const active = selected === "" ? "" : entries.find((e) => e.job_id === selected)?.job_id
    ?? current?.job_id ?? entries[0]?.job_id;
  useEffect(() => {
    void refresh();
  }, [refresh]);
  return (
    <div className="modal-body failed-history">
      <div className="failure-actions">
        <span><History size={15} /> 仅当前会话 · 最近 5 次</span>
        <button className="text-button" onClick={() => void refresh()} disabled={loading}>
          <RefreshCw className={loading ? "spin" : ""} /> 刷新记录
        </button>
      </div>
      <p>记录在服务端加密保存，最长 7 天。查看和编辑不会调用模型。</p>
      {error && <p role="alert">{error}</p>}
      {!error && !entries.length && <p role="status">{loading ? "正在读取失败记录…" : "暂无失败记录"}</p>}
      {entries.map((entry) => (
        <section className="failed-item" key={entry.job_id}>
          <button className="failure-select" aria-expanded={entry.job_id === active}
            onClick={() => setSelected(entry.job_id === active ? "" : entry.job_id)}>
            <span>{kindName[entry.mode]} · {stageNames[entry.index - 1]}</span>
            <time dateTime={new Date(entry.created).toISOString()}>{date(entry.created)}</time>
            <ChevronDown size={16} />
          </button>
          {entry.job_id === active && <RecordDetail id={entry.job_id} factory={f} edit={edit} />}
        </section>
      ))}
    </div>
  );
}
