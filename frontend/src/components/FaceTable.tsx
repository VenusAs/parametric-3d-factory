"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, Layers3, TriangleAlert } from "lucide-react";
import { verifiedBinary } from "@/lib/api";
import type { Part } from "@/lib/types";

type Scope = "all" | "thin" | "overhang";
const rowHeight = 36;
const visible = 6;
const overscan = 4;

// Use the original 50-byte facet records, never display coordinates from the
// recentered/rotated WebGL scene. Read only the current window of vertices.
function readFace(file: DataView, index: number) {
  const start = 84 + 50 * index + 12;
  const vertex = (n: number) => [0, 1, 2].map((d) => file.getFloat32(start + n * 12 + 4 * d, true));
  const a = vertex(0),
    b = vertex(1),
    c = vertex(2);
  const u = b.map((v, i) => v - a[i]),
    v = c.map((x, i) => x - a[i]);
  const cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
  const area = Math.hypot(...cross) / 2;
  const center = a.map((x, i) => ((x + b[i] + c[i]) / 3).toFixed(2));
  return { center, area: Number(area.toPrecision(4)) };
}

function Rows({ part, data, scope }: { part: Part; data: DataView; scope: Scope }) {
  const ids =
    scope === "thin" ? part.dfm.wall.thin_faces : scope === "overhang" ? part.dfm.overhang.faces : null;
  const count = ids?.length ?? part.dfm.triangles;
  const [first, setFirst] = useState(0);
  const frame = useRef<number | null>(null);
  const table = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = table.current;
    if (!node) return;
    const panel = node.closest(".modal-body");
    const reveal = () => {
      const section = node.closest(".face-data");
      const target = section && panel && section.clientHeight <= panel.clientHeight ? section : node;
      target.scrollIntoView({ block: "nearest" });
    };
    reveal();
    if (!panel) return;
    // Keep the open data visible after a phone rotation or viewport resize.
    // No listener runs during ordinary scrolling within either scroll pane.
    const resize = new ResizeObserver(reveal);
    resize.observe(panel);
    return () => resize.disconnect();
  }, []);
  useEffect(
    () => () => {
      if (frame.current !== null) cancelAnimationFrame(frame.current);
    },
    [],
  );
  if (!count)
    return (
      <p role="status">
        {scope === "thin" && !part.dfm.wall.sample_count
          ? "未取得有效壁厚样本。"
          : "本次检查没有匹配的三角面。"}
      </p>
    );
  const start = Math.max(0, first - overscan);
  const end = Math.min(count, first + visible + overscan + 1);
  return (
    <div ref={table} className="face-table" role="table" aria-label="STL 三角面明细" aria-rowcount={count + 1}>
      <div className="face-row face-head" role="row" aria-rowindex={1}>
        {["索引", "中心 X", "Y", "Z", "面积"].map((x) => (
          <span key={x} role="columnheader">
            {x}
          </span>
        ))}
      </div>
      <div
        className="face-window"
        role="rowgroup"
        tabIndex={0}
        aria-label="滚动查看三角面"
        style={{ height: Math.min(visible, count) * rowHeight }}
        onScroll={(event) => {
          const node = event.currentTarget;
          if (frame.current === null)
            frame.current = requestAnimationFrame(() => {
              frame.current = null;
              setFirst(Math.max(0, Math.floor(node.scrollTop / rowHeight)));
            });
        }}
      >
        <div role="presentation" style={{ height: count * rowHeight, position: "relative" }}>
          {Array.from({ length: end - start }, (_, offset) => {
            const position = start + offset;
            const id = ids?.[position] ?? position;
            const { center, area } = readFace(data, id);
            return (
              <div
                role="row"
                aria-rowindex={position + 2}
                className="face-row"
                key={id}
                style={{ height: rowHeight, transform: `translateY(${position * rowHeight}px)` }}
              >
                <span role="cell">{id}</span>
                {center.map((n, i) => (
                  <span role="cell" key={i}>
                    {n}
                  </span>
                ))}
                <span role="cell">{area}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function Measurements({ part }: { part: Part }) {
  const [scope, setScope] = useState<Scope>("all");
  const [data, setData] = useState<DataView | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const ctrl = new AbortController();
    verifiedBinary(part, "stl", ctrl.signal)
      .then((bytes) => {
        const view = new DataView(bytes);
        const size = view.getUint32(80, true);
        if (size !== part.dfm.triangles || bytes.byteLength !== 84 + size * 50)
          throw new Error("三角面数量与版本报告不一致");
        for (const ids of [part.dfm.wall.thin_faces, part.dfm.overhang.faces]) {
          if (ids.some((id) => !Number.isInteger(id) || id < 0 || id >= size))
            throw new Error("三角面索引超出范围");
        }
        if (!ctrl.signal.aborted) setData(view);
      })
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : "无法读取 STL");
      });
    return () => ctrl.abort();
  }, [part]);
  if (error)
    return (
      <p role="alert" className="bad-text">
        <TriangleAlert size={14} />
        {error}
      </p>
    );
  if (!data) return <p role="status">正在校验 STL 并读取三角面索引…</p>;
  const tabs = [
    ["all", "全部", part.dfm.triangles],
    ["thin", "薄壁", part.dfm.wall.thin_faces.length],
    ["overhang", "悬垂", part.dfm.overhang.faces.length],
  ] as const;
  return (
    <>
      <div className="face-switch" role="group" aria-label="三角面筛选">
        {tabs.map(([key, name, n]) => (
          <button type="button" key={key} onClick={() => setScope(key)} aria-pressed={scope === key}>
            {name} <b>{n.toLocaleString()}</b>
          </button>
        ))}
      </div>
      <Rows key={scope} part={part} data={data} scope={scope} />
      <p>索引从 0 开始，与下载文件顺序一致。中心坐标单位为 mm，面积单位为 mm²。</p>
    </>
  );
}

export default function FaceTable({ part }: { part: Part }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="face-data">
      <button type="button" className="face-toggle" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <Layers3 size={16} />
        三角面明细
        <ChevronDown size={16} />
      </button>
      {open && <Measurements part={part} key={part.id} />}
    </section>
  );
}
