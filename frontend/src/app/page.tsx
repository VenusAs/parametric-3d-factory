"use client";

import dynamic from "next/dynamic";
import { useEffect, useState, useSyncExternalStore } from "react";
import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import {
  Activity,
  Box,
  CheckCircle2,
  ChevronDown,
  CircleHelp,
  Clock3,
  Cpu,
  Download,
  FileDown,
  Grid2X2,
  History,
  Layers,
  LoaderCircle,
  Settings2,
  SlidersHorizontal,
  Triangle,
  TriangleAlert,
  X,
} from "lucide-react";
import { SoundToggle } from "@/lib/Feedback";
import { useFactory } from "@/lib/useFactory";
import { duration, file, providerLabels, routingLabels, type ViewMode, type HeatMode, type LoadCheck } from "@/lib/types";
import Parameters from "@/components/Parameters";
import { Onboarding } from "@/components/ConstructionGuide";
import PlanReview from "@/components/PlanReview";
import type { Build, Plan } from "@/lib/types";
import Inspector from "@/components/Inspector";
import Dialogs, { Login, type Sheet } from "@/components/Dialogs";
const Viewport = dynamic(() => import("@/components/Viewport"), {
  ssr: false,
  loading: () => (
    <div className="viewport flex items-center justify-center">
      <LoaderCircle size={24} className="spin" />
      <span role="status">正在初始化 WebGL 视口</span>
    </div>
  ),
});

const narrowScreen = () => window.matchMedia("(max-width: 900px)");
function watchWidth(onChange: () => void) {
  const media = narrowScreen();
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}
const modelHash = () => ["#model", "#aihubmix"].includes(window.location.hash);

function Logo() {
  return (
    <svg width="34" height="36" viewBox="0 0 40 40" fill="none" aria-hidden="true">
      <path fill="#ff822f" d="M20 1 37 10.7 20 20.4 3 10.7z" />
      <path fill="#f86618" d="M3 14.2 18.5 23v16L3 30.2z" />
      <path fill="#ff9a43" d="M37 14.2 21.5 23v6.3L37 20.4zm0 9.7-15.5 8.8V39L37 30.2z" />
      <path fill="#12151c" d="m20 7 6.4 3.7L20 14.3l-6.4-3.6z" />
    </svg>
  );
}
export default function Page() {
  const f = useFactory();
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [mode, setMode] = useState<ViewMode>("solid");
  const [heat, setHeat] = useState<HeatMode>("overhang");
  const [wide, setWide] = useState(false);
  const [focusRequest, setFocusRequest] = useState(0);
  const [tab, setMobile] = useState<"design" | "viewport" | "report" | null>(null);
  const mobile = tab ?? (f.boot && !f.part ? "design" : "viewport");
  const exportsReady = !!f.part && !f.waiting && !f.busy && !f.exporting;
  const model = f.boot?.model;
  const routing = f.boot?.routing;
  const narrow = useSyncExternalStore(watchWidth, () => narrowScreen().matches, () => false);
  const guideInDesign = Boolean(narrow && !wide && mobile === "design" && !f.part && !f.busy && f.boot?.kernel.ready);
  useEffect(() => {
    if (!routing) return;
    let frame = 0;
    const open = () => {
      cancelAnimationFrame(frame);
      if (!modelHash()) return;
      frame = requestAnimationFrame(() => setSheet((previous) => previous ?? "system"));
    };
    open();
    window.addEventListener("hashchange", open);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("hashchange", open);
    };
  }, [routing]);
  const closeSheet = () => {
    if (sheet === "system" && modelHash()) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    setSheet(null);
  };
  const routeStatus =
    !routing || routing.mode === "single"
      ? model || "未配置模型"
      : `${routing.provider && routing.provider !== "single" ? providerLabels[routing.provider] : routingLabels[routing.mode]} · ${model ? "已配置" : f.connection.state?.candidate ? "待验证" : "待配置"}`;
  const editRequest = () => {
    setWide(false);
    setMobile("design");
    setFocusRequest((count) => count + 1);
  };
  // A request can come from an asynchronous save. Wait for the render that
  // unmounts the native dialog and restores the design panel before focusing.
  useEffect(() => {
    if (!focusRequest) return;
    const frame = requestAnimationFrame(() => {
      const input = document.getElementById("part-request");
      if (!input || document.querySelector("dialog[open]")) return;
      input.focus({ preventScroll: true });
      input.scrollIntoView({ block: "nearest" });
      if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        input.closest(".prompt-input")?.animate(
          [{ boxShadow: "0 0 0 6px #ff873c66" }, { boxShadow: "0 0 0 3px #f5792114" }],
          { duration: 1150, easing: "ease-out" },
        );
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [focusRequest]);
  const generate = (reinforce = false, strengthen = false, loadCheck?: LoadCheck, approved?: Plan) => {
    if (f.busy || f.waiting || f.photos.locked()) return;
    if (f.review.plan && !approved) {
      f.review.setOpen(true);
      return;
    }
    if (approved && (approved !== f.review.plan || f.review.updating)) return;
    if (!f.boot?.kernel.ready || !model) {
      setSheet("system");
      return;
    }
    if (approved?.request.mode === "reinforce") {
      if (approved.request.parent_id !== f.part?.id) {
        f.toast("原零件已改变，请重新预览加强方案。", true);
        f.discardPlan();
        editRequest();
        return;
      }
      reinforce = true;
      loadCheck = approved.request.load_check;
    }
    if (reinforce && f.simulationDirty) {
      f.toast("请先按变更后的条件重新求解，再进行加强。", true);
      setHeat("stress");
      setMode("heat");
      setMobile("viewport");
      return;
    }
    if (reinforce && !approved) loadCheck ??= f.loadCheck;
    const input: Build = approved
      ? {
          ...approved.request,
          approval: { plan_id: approved.id, version: approved.version, confirmed: true },
        }
      : reinforce && f.part
        ? { mode: "reinforce", parent_id: f.part.id, load_check: loadCheck }
        : {
            mode: "generate",
            prompt: f.prompt,
            strengthen,
            images: f.photos.items.map(({ view, data }) => ({ view, data })),
          };
    if (approved) f.review.setOpen(false);
    if (!loadCheck) setMode("solid");
    setMobile("report");
    void f.run(input).then((item) => {
      if (!item && !approved) setMobile("design");
      if (item) {
        if (loadCheck) setMode("solid");
        if (item.dfm.wall.thin) {
          setHeat("wall");
          setMode("heat");
        }
        setMobile(item.dfm.strength?.level === "high" ? "report" : "viewport");
      }
    });
  };
  const history = () => {
    void f.refresh();
    setSheet("history");
  };
  return (
    <MotionConfig reducedMotion="user">
      <div className={"shell mobile-" + mobile + (wide ? " focus-mode" : "")}>
        <header className="topbar">
          <div className="brand">
            <Logo />
            <div>
              <h1>
                Parametric <span>3D Factory</span>
              </h1>
              <p>一句话 3D 打印件工厂</p>
            </div>
          </div>
          <div className="header-divider file-divider" />
          <button onClick={history} className="file-name" title="切换设计版本">
            <Box />
            <span>{f.part?.spec.title || "未命名零件"}</span>
            <ChevronDown />
          </button>
          <div className="header-actions">
            <button onClick={history} className="icon-button" aria-label="设计历史" title="设计历史">
              <History />
            </button>
            <button
              onClick={() => setSheet("system")}
              className="icon-button"
              aria-label="工作台与引擎"
              title="工作台与引擎"
            >
              <CircleHelp />
            </button>
            <SoundToggle className="icon-button" />
            <div className="header-divider" />
            <a
              className="button secondary export"
              aria-label="导出 STEP"
              onClick={(e) => {
                e.preventDefault();
                if (exportsReady) void f.download("step");
              }}
              aria-busy={f.exporting === "step"}
              aria-disabled={!exportsReady}
              title="下载 STEP 实体，继续 CAD 编辑"
              href={exportsReady && f.part ? file(f.part.id, "step") : undefined}
              download
            >
              {f.exporting === "step" ? <LoaderCircle className="spin" /> : <FileDown />}
              <span>{f.exporting === "step" ? "正在校验" : "导出"}</span> STEP
            </a>
            <a
              className="button primary export"
              aria-label="导出 STL"
              onClick={(e) => {
                e.preventDefault();
                if (exportsReady) void f.download("stl");
              }}
              aria-busy={f.exporting === "stl"}
              aria-disabled={!exportsReady}
              title="下载二进制 STL 用于切片"
              href={exportsReady && f.part ? file(f.part.id, "stl") : undefined}
              download
            >
              {f.exporting === "stl" ? <LoaderCircle className="spin" /> : <Download />}
              <span>{f.exporting === "stl" ? "正在校验" : "导出"}</span> STL
            </a>
          </div>
        </header>
        <main className="workspace">
          <Parameters
            factory={f}
            onboarding={guideInDesign ? (
              <Onboarding
                configured={!!model}
                editPrompt={editRequest}
                openEditor={() => setSheet("editor")}
                openSettings={() => setSheet("system")}
              />
            ) : null}
            generate={() => generate()}
            strengthen={() =>
              f.part &&
              !f.photos.items.length &&
              f.part.prompt === f.prompt.trim() &&
              (f.part.dfm.strength?.level === "high" || f.loadCheck)
                ? generate(true)
                : generate(false, true)
            }
            openSettings={() => setSheet("system")}
            showSpec={() => setSheet("spec")}
          />
          <Viewport
            factory={f}
            guideInDesign={guideInDesign}
            checkLoad={(load) => generate(true, false, load)}
            openEditor={() => setSheet("editor")}
            openSettings={() => setSheet("system")}
            editPrompt={editRequest}
            mode={mode}
            setMode={setMode}
            heat={heat}
            setHeat={setHeat}
            wide={wide}
            setWide={setWide}
          />
          <Inspector
            factory={f}
            openEditor={() => setSheet("editor")}
            showReport={() => setSheet("report")}
            showLog={() => setSheet("log")}
            showFailures={() => setSheet("failures")}
            showHeat={(layer) => {
              setHeat(layer);
              setMode("heat");
              setMobile("viewport");
            }}
            reinforce={() => generate(true)}
          />
        </main>
        <footer className="statusbar">
          <button onClick={() => setSheet("system")}>
            <i className={f.boot?.kernel.ready ? "online" : "offline"} />
            {f.boot?.kernel.ready ? "引擎在线" : f.boot ? "引擎离线" : "连接中"}
          </button>
          {f.boot?.kernel.cadquery && <span>CadQuery {f.boot.kernel.cadquery}</span>}
          <span className="status-rule" />
          <button
            onClick={() => setSheet("system")}
            title={routing?.targets.map((t) => t.model).join(" → ")}
          >
            <Cpu />
            {f.connection.running ? "联测中" : routeStatus}
          </button>
          <div className="status-push" />
          <span>
            <Grid2X2 />
            热床 256 × 256 mm
          </span>
          {f.part && (
            <>
              <span className="status-rule" />
              <span>
                <Triangle />
                三角面 {f.part.dfm.triangles.toLocaleString("en-US")}
              </span>
              <span className="status-rule" />
              <span>
                <Layers />
                层高 {f.part.dfm.print.layer_mm} mm
              </span>
            </>
          )}
          <span className="status-rule" />
          <button onClick={() => setSheet("log")}>
            <Clock3 />
            {f.busy ? "运行中" : f.part ? duration(f.part.elapsed_ms) : "待命"}
          </button>
        </footer>
        <nav className="mobile-nav" aria-label="工作区">
          <button aria-pressed={mobile === "design"} onClick={() => setMobile("design")}>
            <SlidersHorizontal />
            设计
          </button>
          <button aria-pressed={mobile === "viewport"} onClick={() => setMobile("viewport")}>
            <Box />
            3D 视口
          </button>
          <button aria-pressed={mobile === "report"} onClick={() => setMobile("report")}>
            <Activity />
            编译与体检
          </button>
          <button onClick={() => setSheet("system")}>
            <Settings2 />
            引擎
          </button>
        </nav>
        <AnimatePresence>
          {f.notice && (
            <motion.div
              role={f.noticeError ? "alert" : "status"}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 8 }}
              className={f.noticeError ? "toast alert" : "toast"}
            >
              {f.noticeError ? <TriangleAlert /> : <CheckCircle2 />}
              {f.notice}
            </motion.div>
          )}
        </AnimatePresence>
        {(f.failure || f.loadError) && !sheet && (
          <div className="error-banner" role="alert">
            <TriangleAlert />
            <div>
              <strong>{f.loadError || f.failure?.message}</strong>
              {f.failure?.saved === false && <p>未能保存诊断，请先查看详情。</p>}
              {f.part && <p>视口保留上一个通过校验的版本。</p>}
            </div>
            <button
              className="text-button"
              onClick={() => {
                if (f.loadError) void f.bootup();
                else setSheet("log");
              }}
            >
              {f.loadError ? "重试" : "查看详情"}
            </button>
            {!f.loadError && (
              <button className="small-icon" aria-label="关闭错误" onClick={f.dismissFailure}>
                <X />
              </button>
            )}
          </div>
        )}
        {f.locked && <Login factory={f} />}
        {f.review.plan && !f.locked && !sheet && !f.busy && (
          <PlanReview
            key={f.review.plan.id}
            factory={f}
            plan={f.review.plan}
            confirm={(plan) => generate(false, false, undefined, plan)}
            edit={() => {
              f.discardPlan();
              editRequest();
            }}
          />
        )}
        {sheet && <Dialogs key={sheet} factory={f} sheet={sheet} open={setSheet} close={closeSheet}
          onUseModel={() => { closeSheet(); editRequest(); }} />}
      </div>
    </MotionConfig>
  );
}
