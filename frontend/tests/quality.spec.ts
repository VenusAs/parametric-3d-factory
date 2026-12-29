import { reviewDesign } from "./review";
import { expect, test, type Page } from "@playwright/test";
import { createHash, randomBytes } from "node:crypto";
import { readFile } from "node:fs/promises";
import { captureBundle } from "./evidence";
import { readEvent } from "../src/lib/api";
import { bootstrap, matchesBuild, stress } from "../src/lib/contracts";
import { thinLoadConflict } from "../src/lib/strength";
import { stressNumber } from "../src/lib/stressInput";
import type { Boot, Build, Part } from "../src/lib/types";

declare global {
  interface Window {
    axe: typeof import("axe-core");
  }
}

const extreme = "做一个薄如蝉翼但能挂重物";
const ring = `import cadquery as cq
PARAMS = {"diameter_mm":50, "wall_thickness_mm":0.8, "height_mm":10}
r = PARAMS["diameter_mm"]/2
result = cq.Workplane("XY").circle(r).circle(r-PARAMS["wall_thickness_mm"]).extrude(PARAMS["height_mm"])`;
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function init(page: Page) {
  if (process.env.FACTORY_PASSWORD) {
    const response = await page.request.post("/api/login", {
      data: { password: process.env.FACTORY_PASSWORD },
    });
    expect(response.ok()).toBe(true);
  }
  const result = await page.request.get("/api/bootstrap");
  expect(result.ok()).toBe(true);
}
async function compile(page: Page, code: string, prompt = "") {
  const r = await page.request.post("/api/build", {
    data: { mode: "code", code, prompt },
    timeout: 110000,
  });
  expect(r.ok()).toBe(true);
  const blocks = (await r.text()).trim().split("\n\n");
  const tail = blocks.at(-1)!;
  expect(tail.startsWith("event: complete")).toBe(true);
  const message = readEvent("complete", tail.split("\ndata: ")[1]);
  if (message.event !== "complete") throw Error("未收到实体");
  return message.data.part;
}
async function readBoot(page: Page): Promise<Boot> {
  const data: unknown = await (await page.request.get("/api/bootstrap")).json();
  if (!bootstrap(data)) throw new Error("Invalid bootstrap data");
  return data;
}
async function cleanup(page: Page, ids: string[]) {
  for (const id of ids) expect((await page.request.delete("/api/parts/" + id)).ok()).toBe(true);
}

test("typed stream fails closed and intent rules distinguish dimensions from a thin wall", () => {
  for (const text of [
    extreme,
    "挂 5 千克，壁厚 0.4 mm",
    "paper-thin hook to hold a heavy load",
    "0.05 cm 厚的吊钩",
    "挂重物，厚度为０.７毫米",
    "厚度小于 0.8 mm 的承重板",
    "壁厚 < 1.2 mm，承受 20 牛顿",
    "thin-wall hook, wall thickness under 1.2 mm",
    "薄得像蝉翼，承受 10 N",
  ])
    expect(thinLoadConflict(text)).toBe(true);
  for (const text of [
    "薄壁装饰品，不承重",
    "普通相框",
    "纸片般的书签",
    "挂钩，孔径 0.6 mm",
    "不承重的超薄挂钩",
    "paper-thin non-load-bearing hook",
    "壁厚 1.2 mm，挂 500 g",
  ])
    expect(thinLoadConflict(text)).toBe(false);
  expect(() => readEvent("step", '{"index":9}')).toThrow();
  expect(() => readEvent("complete", '{"part":{}}')).toThrow();
  expect(() => readEvent("failure", "null")).toThrow();
  expect(() => readEvent("complete", '{"part":')).toThrow("编译事件内容不完整");
});

test("warn before submission, preserve the last valid part, responsive controls and persisted sound", async ({
  page,
}) => {
  const failed: string[] = [];
  page.on("pageerror", (error) => failed.push(error.message));
  await init(page);
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  const submits: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) submits.push(r.url());
  });
  const input = page.getByLabel("设计需求", { exact: true });
  await input.fill(extreme);
  await expect(page.getByRole("alert").filter({ hasText: "结构强度不足风险" })).toBeVisible();
  await expect(page.locator(".prompt-input")).toHaveClass(/conflict/);
  const strengthen = page.locator(".prompt-section").getByRole("button", { name: "AI 一键物理加强" });
  const note = page.locator("#design-strength-note");
  await expect(strengthen).toBeEnabled();
  await expect(strengthen).toHaveAccessibleDescription(/加厚受力部位.*弯曲或断裂/);
  await note.click();
  const sound = button(page, "操作音效");
  await sound.click();
  await expect(sound).toHaveAttribute("aria-pressed", "false");
  for (const width of [1440, 1024, 900, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    if (width <= 900) await button(page, "设计").click();
    await expect(input).toHaveValue(extreme);
    await expect(note).toBeVisible();
    expect(await note.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    expect(await page.locator(".topbar").evaluate((n) => n.scrollWidth <= n.clientWidth + 1)).toBe(true);
  }
  await input.fill("普通厚度的装饰件，不承重");
  await expect(page.locator("#load-warning")).toHaveCount(0);
  await expect(note).toHaveCount(0);
  expect(submits).toHaveLength(0);
  await page.reload();
  await expect(sound).toHaveAttribute("aria-pressed", "false");
  await sound.click();
  await expect(sound).toHaveAttribute("aria-pressed", "true");
  expect(failed).toEqual([]);
});

test("real thin ring, virtual STL window, multi-slider burst and matching binary export", async ({
  page,
}) => {
  test.setTimeout(240000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await init(page);
  const part = await compile(page, ring);
  expect(part.dfm.wall.thin).toBe(true);
  expect(part.dfm.wall.min_mm).toBeCloseTo(0.8, 2);
  expect(part.dfm.triangles).toBeGreaterThan(100);
  await page.goto("/");
  await expect(button(page, "定位薄壁面")).toBeVisible();
  await expect(button(page, "AI 一键物理加强")).toHaveAccessibleDescription(/加厚受力部位/);
  await expect(page.locator("#report-strength-note")).toBeVisible();
  await button(page, "定位薄壁面").click();
  await expect(button(page, "壁厚分析")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".legend")).toContainText(part.dfm.wall.thin_faces.length + " 面");
  await button(page, "DFM 体检报告").click();
  await button(page, "三角面明细").click();
  const table = page.getByRole("table", { name: "STL 三角面明细" });
  await expect(table).toHaveAttribute("aria-rowcount", String(part.dfm.triangles + 1));
  await expect(table.locator('[role="row"]').nth(1)).toHaveAttribute("aria-rowindex", "2");
  expect(await table.getByRole("row").count()).toBeLessThan(20);
  const scroll = table.getByRole("rowgroup");
  await scroll.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await expect(table.getByRole("row").last()).toHaveAttribute(
    "aria-rowindex",
    String(part.dfm.triangles + 1),
  );
  await page.getByRole("button", { name: /^薄壁\s*\d/ }).click();
  await expect(table).toHaveAttribute("aria-rowcount", String(part.dfm.wall.thin_faces.length + 1));
  await expect(table.getByRole("row").nth(1)).toHaveAttribute("aria-rowindex", "2");
  await button(page, "关闭").click();
  await button(page, "实体").click();
  const requests: Build[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) requests.push(r.postDataJSON());
  });
  await page.evaluate(() => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    for (const [key, end] of [
      ["diameter_mm", 55],
      ["height_mm", 13],
      ["wall_thickness_mm", 2.5],
    ] as const) {
      const input = document.querySelector<HTMLInputElement>('[data-param="' + key + '"]')!;
      for (let i = 0; i < 120; i++) {
        set.call(input, i === 119 ? String(end) : String(1 + (i % 11)));
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
  });
  await expect.poll(() => requests.length).toBe(1);
  const req = requests[0];
  if (req.mode !== "tune") throw Error("错误请求类型");
  expect(req.parent_id).toBe(part.id);
  expect(req.params).toMatchObject({ diameter_mm: 55, height_mm: 13, wall_thickness_mm: 2.5 });
  await expect.poll(async () => (await readBoot(page)).part?.parent_id).toBe(part.id);
  const newest = (await readBoot(page)).part!;
  expect(newest.dfm.wall.thin).toBe(false);
  expect(matchesBuild({ mode: "tune", parent_id: part.id, params: { diameter_mm: 55 } }, newest)).toBe(
    true,
  );
  expect(matchesBuild({ mode: "tune", parent_id: newest.id, params: { diameter_mm: 55 } }, newest)).toBe(
    false,
  );
  expect(matchesBuild({ mode: "tune", parent_id: part.id, params: { diameter_mm: 50 } }, newest)).toBe(
    false,
  );
  expect(newest.llm_calls).toBe(0);
  await expect(page.getByRole("link", { name: "导出 STEP" })).toBeEnabled();
  const wait = page.waitForEvent("download");
  await page.getByRole("link", { name: "导出 STEP" }).click();
  expect((await wait).suggestedFilename()).toBe("part-" + newest.id.slice(0, 8) + ".step");
  expect(requests).toHaveLength(1);
  expect(errors).toEqual([]);
  await cleanup(page, [part.id, newest.id]);
});

test("virtual facet table stays populated through 120 frames and both endpoints", async ({ page }, info) => {
  test.skip(process.env.FACTORY_PROFILE_SLIDER !== "1", "Enable the browser performance profile");
  test.setTimeout(240000);
  await init(page);
  const program = process.env.FACTORY_PROFILE_PROGRAM;
  const code = program ? await readFile(program, "utf8") : ring;
  const part = await compile(page, code);
  try {
    expect(part.llm_calls).toBe(0);
    await page.goto("/");
    await button(page, "DFM 体检报告").click();
    await button(page, "三角面明细").click();
    const table = page.getByRole("table", { name: "STL 三角面明细" });
    await expect(table).toHaveAttribute("aria-rowcount", String(part.dfm.triangles + 1));
    const windowed = table.getByRole("rowgroup");
    await expect(windowed.getByRole("row").first()).toBeVisible();
    const result = await windowed.evaluate(async (view: HTMLElement, count) => {
      const frame = () => new Promise<number>((resolve) => requestAnimationFrame(resolve));
      const rows = () => Array.from(view.querySelectorAll<HTMLElement>('[role="row"]'));
      const index = (row: HTMLElement) => Number(row.getAttribute("aria-rowindex")) - 1;
      async function jump(last: boolean) {
        for (let attempt = 1; attempt <= 20; attempt++) {
          view.scrollTop = last ? view.scrollHeight : 0;
          await frame();
          const targets = rows();
          const edge = last ? targets.at(-1) : targets[0];
          if (!edge || index(edge) !== (last ? count : 1)) continue;
          const bounds = view.getBoundingClientRect();
          const text = edge.getBoundingClientRect();
          if (text.top < bounds.bottom && text.bottom > bounds.top) return attempt;
        }
        throw new Error("三角面首行或尾行不可见");
      }
      await jump(false);
      const warmup = await frame();
      let stamp = warmup;
      while (stamp - warmup < 1000) stamp = await frame();
      const height = rows()[0].getBoundingClientRect().height;
      const capacity = Math.ceil(view.clientHeight / height);
      if (height <= 0 || count <= capacity + 10 || view.scrollHeight <= view.clientHeight)
        throw new Error("请选择三角面数足够多的真实零件");
      let emptyFrames = 0;
      let gapFrames = 0;
      let discontinuousFrames = 0;
      let peakMounted = 0;
      let maxUncoveredPx = 0;
      const times: number[] = [await frame()];
      let direction = 1;
      for (let i = 0; i < 120; i++) {
        if (view.scrollTop + view.clientHeight >= view.scrollHeight - 1) direction = -1;
        else if (view.scrollTop <= 1) direction = 1;
        view.scrollTop += direction * height * (1 + 0.3 * Math.sin(i / 6));
        times.push(await frame());
        const current = rows();
        peakMounted = Math.max(peakMounted, current.length);
        if (current.some((row, j) =>
          index(row) < 1 || index(row) > count || (j > 0 && index(row) !== index(current[j - 1]) + 1)
        )) discontinuousFrames++;
        const top = view.getBoundingClientRect().top + view.clientTop;
        const bottom = top + view.clientHeight;
        const visible = current.map((row) => row.getBoundingClientRect())
          .filter((box) => box.bottom > top && box.top < bottom);
        if (!visible.length) emptyFrames++;
        let cursor = top;
        let missing = 0;
        for (const box of visible) {
          missing += Math.max(0, box.top - cursor);
          cursor = Math.max(cursor, box.bottom);
        }
        missing += Math.max(0, bottom - cursor);
        maxUncoveredPx = Math.max(maxUncoveredPx, missing);
        if (missing > 2) gapFrames++;
      }
      const toLast = await jump(true);
      const toFirst = await jump(false);
      const intervals = times.slice(1).map((t, i) => t - times[i]).sort((a, b) => a - b);
      return {
        total: count, capacity, peakMounted, times,
        frames: intervals.length, emptyFrames, gapFrames, discontinuousFrames,
        maxUncoveredPx: +maxUncoveredPx.toFixed(2), toFirst, toLast,
        meanFps: +(1000 * intervals.length / (times[times.length - 1] - times[0])).toFixed(2),
        p95: +intervals[Math.ceil(0.95 * intervals.length) - 1].toFixed(2),
      };
    }, part.dfm.triangles);
    const metrics = { ...result, stl_sha256: part.sha256.stl, llm_calls: part.llm_calls };
    await info.attach("face-scroll.json", {
      contentType: "application/json",
      body: Buffer.from(JSON.stringify(metrics)),
    });
    expect(result.frames).toBe(120);
    expect(result.emptyFrames + result.gapFrames + result.discontinuousFrames).toBe(0);
    expect(result.peakMounted).toBeLessThan(part.dfm.triangles);
    expect(result.peakMounted).toBeLessThanOrEqual(result.capacity + 15);
    if (process.env.FACTORY_REQUIRE_60HZ === "1") {
      expect(result.meanFps).toBeGreaterThanOrEqual(59);
      expect(result.p95).toBeLessThanOrEqual(18);
    }
  } finally {
    await cleanup(page, [part.id]);
  }
});

test("the real part stays usable when the studio HDR file cannot load", async ({ page }) => {
  await init(page);
  const part = await compile(page, ring);
  const session = await page.context().newCDPSession(page);
  const errors: string[] = [];
  let lostLight = false;
  let warned = false;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("requestfailed", (req) => {
    if (req.url().endsWith("/studio_small_08_1k.hdr")) lostLight = true;
  });
  page.on("console", (msg) => {
    if (msg.type() === "warning" && msg.text().includes("环境贴图加载失败")) warned = true;
  });
  try {
    // The browser blocks only this optional resource. No response is substituted.
    await session.send("Network.enable");
    await session.send("Network.setBlockedURLs", { urls: ["*/studio_small_08_1k.hdr"] });
    await page.goto("/");
    await expect.poll(() => lostLight && warned).toBe(true);
    await expect(page.locator(".measurements")).toContainText("50.0 mm");
    await button(page, "线框").click();
    await expect(button(page, "线框")).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".viewport canvas")).toBeVisible();
    // The canvas itself contains non-rendered fallback text for browsers without WebGL.
    await expect(page.locator(".scene-error:visible")).toHaveCount(0);
    const contextLost = await page
      .locator(".viewport canvas")
      .evaluate((canvas: HTMLCanvasElement) => canvas.getContext("webgl2")?.isContextLost());
    expect(contextLost).toBe(false);
    const waiting = page.waitForEvent("download");
    await page.getByRole("link", { name: "导出 STL" }).click();
    const file = await waiting;
    expect(await file.failure()).toBeNull();
    const data = await readFile(await file.path());
    expect(createHash("sha256").update(data).digest("hex")).toBe(part.sha256.stl);
    await file.delete();
    expect(errors).toEqual([]);
  } finally {
    await session.detach();
    await cleanup(page, [part.id]);
  }
});

test("a lost build request preserves the last part and requires an explicit retry", async ({ page }) => {
  await init(page);
  const part = await compile(page, ring);
  const session = await page.context().newCDPSession(page);
  const errors: string[] = [];
  let attempts = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (request) => {
    if (request.url().endsWith("/api/build")) attempts++;
  });
  const ids = [part.id];
  try {
    await page.goto("/");
    const diameter = page.locator('[data-param="diameter_mm"]');
    await expect(page.locator(".measurements")).toContainText("50.0 mm");
    await session.send("Network.enable");
    await session.send("Network.setBlockedURLs", { urls: ["*/api/build"] });
    await diameter.press("ArrowRight");
    const alert = page.locator(".error-banner");
    await expect(alert).toContainText("编译连接中断，结果未确认");
    await expect(alert).toContainText("查看设计历史");
    await expect(diameter).toHaveValue("50");
    expect((await readBoot(page)).part?.id).toBe(part.id);
    await session.send("Network.setBlockedURLs", { urls: [] });
    await button(page, "关闭错误").click();
    await expect(alert).toHaveCount(0);
    expect(attempts).toBe(1);
    await diameter.press("ArrowRight");
    await expect(page.locator(".measurements")).toContainText("50.5 mm", { timeout: 90000 });
    const revised = (await readBoot(page)).part!;
    expect(revised.parent_id).toBe(part.id);
    ids.push(revised.id);
    expect(revised.llm_calls).toBe(0);
    expect(attempts).toBe(2);
    expect(errors).toEqual([]);
  } finally {
    await session.detach();
    await cleanup(page, ids);
  }
});

test("only the final history selection can replace a newer selection", async ({ page }) => {
  await init(page);
  const a = await compile(page, ring);
  const b = await compile(page, ring.replace("0.8", "2.4"));
  await page.goto("/");
  await expect(button(page, "设计历史")).toBeEnabled();
  await button(page, "设计历史").click();
  await expect(page.locator(".entry").first()).toBeVisible();
  // Run both user actions in the same task. Network responses remain unmodified.
  await page.evaluate(() => {
    const items = document.querySelectorAll<HTMLButtonElement>(".entry > button:first-child");
    items[1].click();
    items[0].click();
  });
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator('[data-param="wall_thickness_mm"]')).toHaveValue("2.4");
  const link = page.getByRole("link", { name: "导出 STL" });
  await expect(link).toHaveAttribute("href", "/api/parts/" + b.id + "/file/stl");
  await cleanup(page, [a.id, b.id]);
});

test("double confirmation removes a version once and restores the remaining export", async ({ page }) => {
  await init(page);
  const a = await compile(page, ring);
  const b = await compile(page, ring.replace("0.8", "2.4"));
  const deletions: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "DELETE") deletions.push(new URL(r.url()).pathname);
  });
  try {
    await page.goto("/");
    const link = page.getByRole("link", { name: "导出 STL" });
    await expect(link).toHaveAttribute("href", "/api/parts/" + b.id + "/file/stl");
    const prompt = page.getByLabel("设计需求", { exact: true });
    const unsent = "下一版将直径改到 52 mm，保留开孔。";
    await prompt.fill(unsent);
    await button(page, "设计历史").click();
    await page.locator(".entry.current").getByRole("button", { name: "删除版本" }).click();
    await button(page, "确认删除").evaluate((node: HTMLButtonElement) => {
      node.click();
      node.click();
    });
    await expect(page.getByRole("dialog")).toContainText("版本已删除");
    expect(deletions).toEqual(["/api/parts/" + b.id]);
    await expect(page.locator(".entry.current")).toHaveCount(1);
    await button(page, "关闭").click();
    await expect(link).toHaveAttribute("href", "/api/parts/" + a.id + "/file/stl");
    await expect(page.locator('[data-param="wall_thickness_mm"]')).toHaveValue("0.8");
    await expect(prompt).toHaveValue(unsent);
    expect((await readBoot(page)).part?.id).toBe(a.id);
  } finally {
    const ours = (await readBoot(page)).history.filter((item) => item.id === a.id || item.id === b.id);
    await cleanup(page, ours.map((item) => item.id));
  }
});

test("a second tab removing the active version cannot leave a stale download", async ({ page }) => {
  await init(page);
  const prompt = "圆环，外径 50 mm、壁厚 0.8 mm、高 10 mm。";
  const part = await compile(page, ring, prompt);
  try {
    await page.goto("/");
    await expect(page.locator("#part-request")).toHaveValue(prompt);
    await page.reload();
    await expect(page.locator("#part-request")).toHaveValue(prompt);
    await button(page, "设计历史").click();
    await page.locator(".entry.current").getByRole("button", { name: "删除版本" }).click();
    // The context request shares this browser's real cookie. The modal is
    // still open with an older view of history when the browser sends DELETE.
    await cleanup(page, [part.id]);
    const response = page.waitForResponse(
      (r) => r.request().method() === "DELETE" && r.url().endsWith("/api/parts/" + part.id),
    );
    await button(page, "确认删除").click();
    expect((await response).status()).toBe(404);
    await expect(page.getByRole("dialog")).toContainText("版本已不存在");
    await button(page, "关闭").click();
    await expect(page.locator('a[href*="' + part.id + '/file/"]')).toHaveCount(0);
    await expect(page.locator(".file-name")).not.toContainText(part.spec.title);
    await expect(page.locator("#part-request")).toHaveValue((await readBoot(page)).part?.prompt ?? "");
  } finally {
    if ((await readBoot(page)).history.some((item) => item.id === part.id)) await cleanup(page, [part.id]);
  }
});

test("live one-click reinforcement never assigns a made-up load", async ({ page }) => {
  test.skip(process.env.FACTORY_QUALITY_LIVE !== "1", "Uses the configured real LLM");
  test.setTimeout(5400000);
  await init(page);
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  await page.getByLabel("设计需求", { exact: true }).fill(extreme);
  await reviewDesign(page, page.locator(".prompt-section").getByRole("button", { name: "AI 一键物理加强" }));
  const request = page.waitForRequest((r) => r.url().endsWith("/api/build"));
  await button(page, "确认并生成").click();
  expect((await request).postDataJSON()).toMatchObject({
    mode: "generate",
    strengthen: true,
    prompt: extreme,
  });
  await expect(button(page, "停止当前任务")).toBeVisible();
  await expect(button(page, "停止当前任务")).toHaveCount(0, { timeout: 5300000 });
  await expect(page.locator(".error-banner")).toHaveCount(0);
  const part: Part = (await readBoot(page)).part!;
  expect(part.dfm.strength?.load_kg).toBeNull();
  expect(part.dfm.strength?.reinforcement_requested).toBe(true);
  expect(part.dfm.wall.thin).toBe(false);
  expect(part.dfm.strength?.level).toBe("review");
  await expect(page.locator(".report-section")).toContainText("承重待验证");
  await expect(page.locator(".stage.done")).toHaveCount(4);
  expect(part.dfm.inspection?.hook_sections).toBe(3);
  expect(part.dfm.inspection?.hook_opening_mm).toBeGreaterThan(0);
  await expect(page.locator(".measurements")).toContainText(part.dfm.dimensions_mm[0].toFixed(1) + " mm");
  await captureBundle(page, part);
  await expect(page.locator(".toast")).toHaveCount(0);
  await test.info().attach("reinforced.png", {
    body: await page.screenshot({ animations: "disabled" }),
    contentType: "image/png",
  });
  await test
    .info()
    .attach("reinforced.json", { body: JSON.stringify(part), contentType: "application/json" });
  console.log("Reinforcement", part.id, part.dfm.wall.min_mm, part.llm_calls);
});

test("live same-load reinforcement retains fit and lowers measured peak stress", async ({ page }, info) => {
  const file = process.env.FACTORY_LOAD_PROGRAM;
  test.skip(
    process.env.FACTORY_QUALITY_LIVE !== "1" || !file,
    "Requires a real generated hook and live inference",
  );
  test.setTimeout(5_400_000);
  await init(page);
  const script = await readFile(file!, "utf8");
  const original = await compile(page, script, extreme);
  expect(original.spec.params).toHaveProperty("wall_thickness_mm");
  await page.goto("/");
  const field = page.locator('.parameter:has([data-param="wall_thickness_mm"]) input[type=number]');
  await field.fill("0.8");
  await field.press("Enter");
  await expect
    .poll(async () => (await readBoot(page)).part?.parent_id, { timeout: 120000 })
    .toBe(original.id);
  const thin = (await readBoot(page)).part!;
  expect(thin.dfm.wall.thin).toBe(true);
  expect(thin.dfm.strength?.level).toBe("high");
  await captureBundle(page, thin);
  await button(page, "热力图").click();
  await button(page, "受力分析").click();
  const inputs = { fixed: "-Y", direction: "-Z", load_kg: 1 };
  const reference = await page.request.post("/api/parts/" + thin.id + "/stress", {
    data: inputs,
    timeout: 120000,
  });
  expect(reference.ok()).toBe(true);
  const estimate: unknown = await reference.json();
  if (!stress(estimate)) throw Error("Invalid baseline");
  // A case-relative test threshold, never a material property or a product default.
  const threshold = Math.floor(estimate.peak_mpa * 750) / 1000;
  expect(threshold).toBeGreaterThan(0);
  await page.getByLabel("载荷 kg").fill("1");
  await page.getByLabel("固定端").selectOption(inputs.fixed);
  await page.getByLabel("力方向").selectOption(inputs.direction);
  await page.getByLabel("许用应力 MPa").fill(String(threshold));
  await button(page, "运行有限元分析").click();
  await expect(page.locator(".stress-summary [role=alert]")).toContainText("峰值超出", { timeout: 120000 });
  await expect(button(page, "按当前工况加强")).toBeEnabled();
  await expect(button(page, "AI 一键物理加强")).toHaveCount(1);
  await expect(page.locator(".legend")).toBeVisible();
  await expect(page.locator(".toast")).toHaveCount(0);
  await info.attach("overload.png", {
    body: await page.screenshot({ animations: "disabled" }),
    contentType: "image/png",
  });
  await reviewDesign(page, page.locator(".stress-panel").getByRole("button", { name: "AI 一键物理加强" }));
  const pending = page.waitForRequest((r) => r.url().endsWith("/api/build"));
  await button(page, "确认并生成").click();
  expect((await pending).postDataJSON()).toMatchObject({
    approval: {confirmed:true},
    mode: "reinforce",
    parent_id: thin.id,
    load_check: { ...inputs, allowable_mpa: threshold },
  });
  await expect(button(page, "停止当前任务")).toBeVisible();
  await expect(button(page, "停止当前任务")).toHaveCount(0, { timeout: 5_000_000 });
  await expect(page.locator(".error-banner")).toHaveCount(0);
  const improved = (await readBoot(page)).part!;
  expect(improved.parent_id).toBe(thin.id);
  expect(improved.kind).toBe("reinforce");
  const measured = improved.dfm.load_check;
  if (!measured) throw Error("No paired stress analysis");
  expect(measured).toMatchObject({ ...inputs, allowable_mpa: threshold });
  expect(measured.before.peak_mpa).toBeGreaterThan(threshold);
  expect(measured.after.peak_mpa).toBeLessThanOrEqual(threshold);
  expect(measured.reduction_pct).toBeGreaterThan(0);
  expect(improved.dfm.wall.thin).toBe(false);
  for (const key of ["width_mm", "height_mm", "opening_mm", "lip_rise_mm"])
    expect(improved.spec.params[key]).toBe(thin.spec.params[key]);
  expect(improved.dfm.inspection?.hook_opening_mm).toBeCloseTo(Number(thin.spec.params.opening_mm), 1);
  await captureBundle(page, improved);
  await expect(page.locator(".report-section")).toContainText("同工况复算");
  await expect(page.locator(".measurements")).toContainText(
    improved.dfm.dimensions_mm[0].toFixed(1) + " mm",
  );
  await expect(page.locator(".toast")).toHaveCount(0);
  await info.attach("stronger.png", {
    body: await page.screenshot({ animations: "disabled" }),
    contentType: "image/png",
  });
  console.log("Paired simulation", JSON.stringify(measured));
  await cleanup(page, [improved.id, thin.id, original.id]);
});

test("repair consent is local to one series of parameter edits", async ({ page }, info) => {
  test.setTimeout(5_400_000);
  await init(page);
  const original = await compile(
    page,
    `import cadquery as cq
PARAMS = {"length_mm":32, "width_mm":12, "height_mm":6}
result = cq.Workplane("XY").box(PARAMS["length_mm"],PARAMS["width_mm"],PARAMS["height_mm"]).edges().fillet(2)`,
  );
  await page.goto("/");
  const spec = page.locator(".spec-link");
  const toggle = page.getByRole("switch", { name: "调参失败时自动修复" });
  const dialog = page.getByRole("dialog", { name: "工程规格" });
  await spec.click();
  await expect(dialog).toBeVisible();
  if (!(await readBoot(page)).routing?.targets.find((t) => t.role === "worker")?.configured) {
    await expect(toggle).toHaveCount(0);
    await cleanup(page, [original.id]);
    return;
  }
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(toggle).toBeChecked();
  await dialog.getByRole("button", { name: "关闭" }).click();
  await expect(spec).toContainText("调参自动修复已开启");
  const ids = [original.id];
  if (process.env.FACTORY_QUALITY_LIVE === "1") {
    const edit = async (value: number, parent: string) => {
      const field = page.locator('.parameter:has([data-param="height_mm"]) input[type=number]');
      const sent = page.waitForRequest((r) => r.url().endsWith("/api/build") && r.method() === "POST");
      await field.fill(String(value));
      await field.press("Enter");
      expect((await sent).postDataJSON()).toMatchObject({
        mode: "tune",
        parent_id: parent,
        params: { height_mm: value },
        auto_repair: true,
      });
      await expect(spec).toContainText("调参自动修复已开启", { timeout: 5_000_000 });
      await expect(page.locator(".error-banner")).toHaveCount(0);
      const part = (await readBoot(page)).part!;
      expect(part.parent_id).toBe(parent);
      expect(part.spec.params.height_mm).toBe(value);
      expect(part.dfm.step_dimensions_mm[2]).toBeCloseTo(value, 3);
      ids.unshift(part.id);
      return part;
    };
    // The same radius fits a 5 mm block. It cannot fit a 3 mm block.
    const valid = await edit(5, original.id);
    expect(valid.llm_calls).toBe(0);
    const repaired = await edit(3, valid.id);
    expect(repaired.llm_calls).toBeGreaterThan(0);
    expect(repaired.repairs[0].trace).toContain("fillet");
    expect(repaired.code).toMatch(/\.fillet\(\s*0?\.\d+\s*\)/);
    expect(repaired.dfm.step_volume_cm3).toBeLessThan(1.152);
    await captureBundle(page, repaired);
    await info.attach("tune-repair.json", {
      body: JSON.stringify({ parent: valid.id, part: repaired.id, calls: repaired.llm_calls }),
      contentType: "application/json",
    });
  }
  await page.reload();
  await spec.click();
  await expect(toggle).not.toBeChecked();
  await cleanup(page, ids);
});

test("Web Audio activation, muted export and keyboard focus after a real rebuild", async ({ page }) => {
  test.setTimeout(240000);
  await init(page);
  const original = await compile(page, ring);
  const session = await page.context().newCDPSession(page);
  await session.send("WebAudio.enable");
  const soundNodes: string[] = [];
  session.on("WebAudio.audioNodeCreated", ({ node }) => soundNodes.push(node.nodeType));
  await page.goto("/");
  await expect(page.locator(".measurements")).toContainText("50.0 mm");
  const range = page.locator('[data-param="diameter_mm"]');
  await range.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".measurements")).toContainText("50.5 mm", { timeout: 90000 });
  await expect(range).toBeFocused();
  const revision = (await readBoot(page)).part!;
  expect(revision.parent_id).toBe(original.id);
  const downloads = async () => {
    const waiting = page.waitForEvent("download");
    await page.getByRole("link", { name: "导出 STL" }).click();
    const result = await waiting;
    expect(await result.failure()).toBeNull();
    await result.delete();
  };
  const count = () => soundNodes.filter((n) => n === "Oscillator").length;
  await downloads();
  await expect.poll(count).toBeGreaterThan(0);
  expect(soundNodes).toContain("Gain");
  await button(page, "操作音效").click();
  const muted = count();
  await downloads();
  expect(count()).toBe(muted);
  await button(page, "操作音效").click();
  await expect.poll(count).toBeGreaterThan(muted);
  await session.detach();
  await cleanup(page, [revision.id, original.id]);
});

test("a held slider and long browser frames never publish intermediate revisions", async ({ page }) => {
  test.setTimeout(240_000);
  await init(page);
  const initial = await compile(page, ring);
  await page.goto("/");
  const slider = page.locator('[data-param="diameter_mm"]');
  await expect(slider).toBeVisible();
  await expect(page.locator(".measurements")).toContainText("50.0 mm");
  const requests: Build[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) requests.push(r.postDataJSON());
  });
  const box = (await slider.boundingBox())!;
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.3, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.7, y, { steps: 4 });
  const value = Number(await slider.inputValue());
  expect(value).not.toBe(50);
  // Intentionally hold still longer than the 300 ms debounce while pressed.
  await page.waitForTimeout(550);
  expect(requests).toHaveLength(0);
  await page.mouse.up();
  await expect.poll(async () => (await readBoot(page)).part?.parent_id).toBe(initial.id);
  const dragged = (await readBoot(page)).part!;
  expect(dragged.spec.params.diameter_mm).toBe(value);
  expect(requests).toHaveLength(1);
  await expect(page.getByRole("link", { name: "导出 STEP" })).toBeEnabled();

  // No virtual clock. A blocked event loop lets the old idle timer expire
  // before Chromium can present the next input frame.
  const stalls = await slider.evaluate(async (element: HTMLInputElement) => {
    const write = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    const durations: number[] = [];
    const next = () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    for (const diameter of [45, 55, 57, 60]) {
      await next();
      write.call(element, String(diameter));
      element.dispatchEvent(new Event("input", { bubbles: true }));
      if (diameter === 60) break;
      await next();
      const start = performance.now();
      while (performance.now() - start < 375) {
        // Deliberate main-thread saturation for this separate regression test.
      }
      durations.push(performance.now() - start);
    }
    return durations;
  });
  await expect.poll(async () => (await readBoot(page)).part?.parent_id).toBe(dragged.id);
  const resumed = (await readBoot(page)).part!;
  expect(requests).toHaveLength(2);
  expect(resumed.dfm.step_dimensions_mm[0]).toBe(60);
  expect(resumed.llm_calls).toBe(0);
  await expect(page.getByRole("link", { name: "导出 STEP" })).toBeEnabled();
  // Crossing the original dimension while pressing an arrow key must not
  // re-enable the old export. A final unchanged value needs no compilation.
  await slider.focus();
  await page.keyboard.down("ArrowRight");
  await expect(page.locator(".pending-params")).toHaveText("待编译");
  await slider.evaluate((element: HTMLInputElement) => {
    const write = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    write.call(element, "60");
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await page.waitForTimeout(400);
  await expect(page.locator(".pending-params")).toHaveText("待编译");
  await expect(page.locator('[aria-label="导出 STEP"]')).toHaveAttribute("aria-disabled", "true");
  await page.keyboard.up("ArrowRight");
  await expect(page.locator(".pending-params")).toHaveText("");
  await expect(page.getByRole("link", { name: "导出 STEP" })).toBeEnabled();
  expect(requests).toHaveLength(2);
  expect((await readBoot(page)).part?.id).toBe(resumed.id);
  await test.info().attach("stalls.json", {
    contentType: "application/json",
    body: JSON.stringify({
      stalls,
      submissions: requests.length,
      pointerDiameter: value,
      finalDiameter: resumed.dfm.step_dimensions_mm[0],
    }),
  });
  await cleanup(page, [resumed.id, dragged.id, initial.id]);
});

test("frame pacing and final values during continuous slider input", async ({ page }, info) => {
  test.skip(
    process.env.FACTORY_PROFILE_SLIDER !== "1",
    "Opt in to measure this browser's presentation timing.",
  );
  test.setTimeout(300000);
  await init(page);
  const part = await compile(page, ring);
  await page.goto("/");
  await expect(page.locator(".measurements")).toContainText("50.0 mm");
  await page.evaluate(() => document.fonts.ready);
  let submits = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) submits++;
  });
  const samples = await page.evaluate(async () => {
    const input = document.querySelector<HTMLInputElement>('[data-param="diameter_mm"]')!;
    const write = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    const idle: number[] = [];
    const longTasks: { start: number; duration: number }[] = [];
    const monitor = new PerformanceObserver((data) => {
      for (const e of data.getEntries()) longTasks.push({ start: e.startTime, duration: e.duration });
    });
    if (PerformanceObserver.supportedEntryTypes.includes("longtask")) monitor.observe({ type: "longtask" });
    const times: number[] = [],
      inputs: number[] = [],
      paints: number[] = [];
    const observer = new MutationObserver(() => paints.push(performance.now()));
    observer.observe(input, { attributes: true, attributeFilter: ["style"] });
    const nextFrame = () => new Promise<number>((resolve) => requestAnimationFrame(resolve));
    // Measure the browser's idle presentation cadence during the original warm-up.
    const warmup = performance.now();
    while (performance.now() - warmup < 1200) idle.push(await nextFrame());
    input.focus();
    for (let i = 0; i < 150; i++) {
      times.push(await nextFrame());
      const start = performance.now();
      for (let j = 0; j < 4; j++) {
        const value = i === 149 && j === 3 ? 60 : 35 + (i % 41) * 0.5 + j * 0.5;
        write.call(input, String(value));
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      inputs.push(performance.now() - start);
    }
    await nextFrame();
    await nextFrame();
    await nextFrame();
    observer.disconnect();
    monitor.disconnect();
    return { times, paints, inputs, idle, longTasks, final: input.valueAsNumber };
  });
  expect(samples.final).toBe(60);
  await expect(page.locator(".measurements")).toContainText("60.0 mm", { timeout: 90000 });
  const revised = (await readBoot(page)).part!;
  const intervals = samples.times.slice(1).map((n, i) => n - samples.times[i]);
  const pct = (values: number[], p: number) =>
    +[...values].sort((a, b) => a - b)[Math.floor(values.length * p)].toFixed(2);
  const result = {
    revision: revised.id,
    triangles: part.dfm.triangles,
    changes: samples.times.length * 4,
    applicationUpdates: samples.paints.length,
    frames: intervals.length,
    idleFps:
      samples.idle.length > 1
        ? +(((samples.idle.length - 1) * 1000) / (samples.idle.at(-1)! - samples.idle[0])).toFixed(2)
        : null,
    longTasks: samples.longTasks.filter(
      (t) => t.start + t.duration >= samples.times[0] && t.start <= samples.times.at(-1)!,
    ).length,
    worstMs: +Math.max(...intervals).toFixed(1),
    rafFps: +((intervals.length * 1000) / (samples.times.at(-1)! - samples.times[0])).toFixed(2),
    ms50: pct(intervals, 0.5),
    ms95: pct(intervals, 0.95),
    dispatchMs95: pct(samples.inputs, 0.95),
    intervalsAbove25Ms: intervals.filter((n) => n > 25).length,
    submits,
    measuredDiameter: revised.dfm.dimensions_mm[0],
  };
  console.log("Slider", JSON.stringify(result));
  await info.attach("slider.json", {
    contentType: "application/json",
    body: JSON.stringify({ result, samples }),
  });
  expect(result.applicationUpdates).toBeGreaterThan(0);
  expect(result.applicationUpdates).toBeLessThanOrEqual(samples.times.length + 1);
  expect(revised.parent_id).toBe(part.id);
  expect(revised.llm_calls).toBe(0);
  expect(result.measuredDiameter).toBeCloseTo(60, 2);
  expect(submits).toBe(1);
  await cleanup(page, [part.id, revised.id]);
  // Strict gates are opt-in so headless software rendering is not mislabeled
  // as a hardware release result.
  if (process.env.FACTORY_REQUIRE_60HZ === "1") {
    expect(result.rafFps).toBeGreaterThanOrEqual(59);
    expect(result.ms95).toBeLessThanOrEqual(18);
    expect(result.applicationUpdates).toBeGreaterThanOrEqual(samples.times.length * 0.95);
  }
});

test("reinforcement explains an unsupported shelf without starting another build", async ({ page }) => {
  await init(page);
  const shelf = await compile(page, `import cadquery as cq
PARAMS = {"base_mm": 5}
foot = cq.Workplane("XY").box(PARAMS["base_mm"], 10, 10, centered=False)
result = foot.union(cq.Workplane("XY", origin=(0,0,8)).box(25, 10, 4, centered=False))`);
  expect(shelf.dfm.overhang.severe).toBe(true);
  expect(shelf.dfm.wall.thin).toBe(false);
  const builds: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/build")) builds.push(request.url());
  });
  await page.goto("/");
  await expect(button(page, "AI 一键物理加强")).toHaveAccessibleDescription(/悬空部位.*下垂/);
  await page.setViewportSize({ width: 320, height: 690 });
  await button(page, "编译与体检").click();
  await page.locator("#report-strength-note").click();
  expect(builds).toHaveLength(0);
  await cleanup(page, [shelf.id]);
});

const beam = `import cadquery as cq
PARAMS = {"width_mm":20,"length_mm":40,"thickness_mm":2}
result=cq.Workplane("XY").box(PARAMS["width_mm"],PARAMS["length_mm"],PARAMS["thickness_mm"])`;

test("stress inputs preserve decimal separators and reject partial or mismatched units", () => {
  expect(stressNumber(" １２．５０　ＭＰａ ", "MPa")).toBe(12.5);
  expect(stressNumber("0。25 兆帕", "MPa")).toBe(0.25);
  expect(stressNumber("1,75", "MPa")).toBe(1.75);
  expect(stressNumber("0，125", "MPa")).toBe(0.125);
  expect(stressNumber("1000000", "MPa")).toBe(1000000);
  expect(stressNumber(".5 kg", "kg")).toBe(0.5);
  expect(stressNumber("５０００ 千克", "kg")).toBe(5000);
  for (const draft of ["", "PLA", "1,234", "5 kPa", "5 mPa", "10 kg", "-3", "0", "1.2.3", "1e9", "NaN"]) {
    expect(stressNumber(draft, "MPa")).toBeNull();
  }
  expect(stressNumber("5001", "kg")).toBeNull();
  expect(stressNumber("1 MPa", "kg")).toBeNull();
});

test("print material fills a traceable limit, preserves edits and invalidates a different FEM case", async ({
  page,
}) => {
  test.setTimeout(240000);
  await init(page);
  const part = await compile(page, beam);
  const boot = await readBoot(page);
  const catalog = boot.stress_materials!;
  expect(catalog.length).toBeGreaterThanOrEqual(6);
  expect(bootstrap({ ...boot, stress_materials: [{ ...catalog[0], reference_mpa: 999 }] })).toBe(false);
  expect(bootstrap({ ...boot, stress_materials: [{ ...catalog[0], source: "data:text/html," }] })).toBe(false);
  await page.goto("/");
  await expect(page.locator(".measurements")).toContainText("40.0 mm");
  await button(page, "丝绸银").click();
  await button(page, "热力图").click();
  await button(page, "受力分析").click();
  const material = page.getByLabel("打印材料", { exact: true });
  const limit = page.getByLabel("许用应力 MPa");
  const run = button(page, "运行有限元分析");
  await expect(material).toHaveValue("");
  await expect(limit).toHaveValue("");
  for (const item of catalog) {
    await material.selectOption(item.name);
    await expect(limit).toHaveValue(String(item.reference_mpa));
    await expect(page.locator(".stress-basis a")).toHaveAttribute("href", item.source);
  }
  await material.selectOption("拓竹 PLA Basic V3.0");
  await expect(limit).toHaveValue("7.75");
  await expect(page.locator("#stress-limit-help")).toContainText("31 ÷ 4");
  await page.locator(".stress-basis summary").click();
  await expect(page.locator(".stress-basis")).toContainText("2060 MPa");
  await page.locator(".stress-basis summary").click();
  await limit.fill("５。２５ MPa");
  await limit.blur();
  await expect(limit).toHaveValue("5.25");
  await button(page, "壁厚分析").click();
  await button(page, "受力分析").click();
  await expect(limit).toHaveValue("5.25");
  await limit.clear();
  await expect(run).toBeEnabled();
  await expect(page.locator("#stress-limit-help")).toContainText("不判断是否超限");
  await button(page, "恢复参考值").click();
  await expect(limit).toHaveValue("7.75");
  await page.getByLabel("固定端").selectOption("-Y");
  async function solve(name: string) {
    const response = page.waitForResponse((r) => r.url().endsWith("/stress"), { timeout: 110000 });
    await run.click();
    const result = await response;
    expect(result.status()).toBe(200);
    expect(result.request().postDataJSON()).toEqual({ load_kg: 1, fixed: "-Y", direction: "-Z", material: name });
    const data: unknown = await result.json();
    if (!stress(data)) throw Error("Invalid stress result");
    expect(data.material).toBe(name);
    return data;
  }
  const pla = await solve("拓竹 PLA Basic V3.0");
  expect(pla.young_mpa).toBe(2060);
  await expect(page.locator(".stress-summary [role=alert]")).toContainText("超出初筛参考值 7.75 MPa");
  await expect(button(page, "按当前工况加强")).toBeEnabled();
  // Same reference value, different modulus. The old result must remain visibly stale.
  await material.selectOption("拓竹 ASA V3.0");
  await expect(limit).toHaveValue("7.75");
  await expect(button(page, "按当前工况加强")).toBeDisabled();
  await button(page, "实体").click();
  await expect(button(page, "按当前工况加强")).toBeDisabled();
  await button(page, "热力图").click();
  await button(page, "受力分析").click();
  await expect(page.locator(".legend")).toContainText("上次结果");
  const asa = await solve("拓竹 ASA V3.0");
  expect(asa.young_mpa).toBe(2120);
  expect(asa.displacement_mm / pla.displacement_mm).toBeCloseTo(2060 / 2120, 3);
  await expect(button(page, "按当前工况加强")).toBeEnabled();
  await limit.fill("7.75");
  await expect(button(page, "按当前工况加强")).toBeDisabled();
  await button(page, "恢复参考值").click();
  await expect(button(page, "按当前工况加强")).toBeEnabled();
  await material.selectOption("");
  await expect(limit).toHaveValue("");
  await cleanup(page, [part.id]);
});

test("real FEM overload, changed constraints and no stale stress overlay on a new revision", async ({
  page,
}) => {
  test.setTimeout(240000);
  await init(page);
  const first = await compile(page, beam);
  await page.goto("/");
  await expect(page.locator(".measurements")).toContainText("40.0 mm");
  await button(page, "热力图").click();
  await button(page, "受力分析").click();
  const limit = page.getByLabel("许用应力 MPa");
  const load = page.getByLabel("载荷 kg");
  const run = button(page, "运行有限元分析");
  await expect(limit).toHaveValue("");
  await limit.click();
  await page.keyboard.type("12.35");
  await expect(limit).toHaveValue("12.35");
  await expect(limit).toBeFocused();
  await limit.selectText();
  await page.keyboard.insertText("PLA");
  await expect(limit).toHaveValue("PLA");
  await expect(limit).toHaveAttribute("aria-invalid", "true");
  await expect(run).toBeDisabled();
  await limit.fill("1,75");
  await limit.blur();
  await expect(limit).toHaveValue("1.75");
  await limit.fill("");
  await expect(run).toBeEnabled();
  await load.clear();
  await load.pressSequentially("0.25");
  await expect(load).toHaveValue("0.25");
  await expect(run).toBeEnabled();
  await limit.fill("-1");
  await expect(run).toBeDisabled();
  // Deliberately low verification threshold. This is not a PLA load rating.
  await limit.fill("０。１ MPa");
  await load.fill("1 kg");
  await page.getByLabel("固定端").selectOption("-Y");
  const response = page.waitForResponse((r) => r.url().endsWith("/stress"), { timeout: 110000 });
  await run.click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(result.request().postDataJSON()).toEqual({ load_kg: 1, fixed: "-Y", direction: "-Z" });
  await expect(limit).toHaveValue("0.1");
  await expect(page.locator(".stress-summary [role=alert]")).toContainText("峰值超出");
  await expect(page.locator(".stress-summary [role=alert]")).toContainText("0.1 MPa");
  await expect(button(page, "按当前工况加强")).toBeEnabled();
  await expect(page.locator(".report-section")).toContainText("峰值应力超限");
  const modelBox = await page.locator(".scene-layer").boundingBox();
  const controlBox = await page.locator(".stress-panel").boundingBox();
  expect(controlBox!.x + controlBox!.width).toBeLessThanOrEqual(modelBox!.x + 1);
  await expect(page.locator(".legend")).toContainText("0.100 MPa");
  const reinforce = page.locator(".stress-panel").getByRole("button", { name: "AI 一键物理加强" });
  await expect(reinforce).toBeEnabled();
  await expect(reinforce).toHaveAccessibleDescription(/相同的载荷.*应力/);
  await expect(button(page, "按当前工况加强")).toHaveAccessibleDescription(/相同的载荷.*应力/);
  await expect(page.locator("#stress-strength-note")).toBeVisible();
  await limit.fill("0.2");
  await expect(reinforce).toHaveCount(0);
  await expect(page.locator("#stress-strength-note")).toHaveCount(0);
  await expect(button(page, "按当前工况加强")).toBeDisabled();
  await expect(page.locator(".stress-summary")).toContainText("输入已变更");
  await page.locator('[data-param="thickness_mm"]').focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => (await readBoot(page)).part?.parent_id, { timeout: 90000 }).toBe(first.id);
  await expect(page.locator(".stress-summary")).toHaveCount(0);
  await expect(page.locator(".legend")).toHaveCount(0);
  const last = (await readBoot(page)).part!;
  await cleanup(page, [first.id, last.id]);
});

test("WCAG A/AA scan of the desktop and mobile warning, viewport and face report", async ({
  page,
}, info) => {
  test.setTimeout(260000);
  await init(page);
  const part = await compile(page, ring);
  await page.goto("/");
  await expect(page.locator(".measurements")).toContainText("50.0 mm");
  await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  const results: { view: string; issues: unknown[] }[] = [];
  const audit = async (view: string) => {
    const issues = await page.evaluate(async () => {
      await document.fonts.ready;
      const outcome = await window.axe.run(document, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
        resultTypes: ["violations"],
      });
      return outcome.violations.map((v) => ({
        rule: v.id,
        issues: v.nodes.map((n) => ({ node: n.target, reason: n.failureSummary })),
      }));
    });
    results.push({ view, issues });
  };
  await page.getByLabel("设计需求", { exact: true }).fill(extreme);
  await expect(page.locator("#load-warning")).toBeVisible();
  await audit("preflight");
  await page.getByLabel("设计需求", { exact: true }).fill("");
  await button(page, "定位薄壁面").click();
  await expect(page.locator(".legend")).toBeVisible();
  await audit("wall");
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, "3D 视口").click();
  await audit("mobile viewport");
  await button(page, "编译与体检").click();
  await button(page, "DFM 体检报告").click();
  await button(page, "三角面明细").click();
  await expect(page.getByRole("table")).toBeVisible();
  await audit("mobile table");
  await page.setViewportSize({ width: 320, height: 640 });
  const inReport = () =>
    page.getByRole("table").evaluate((node) => {
      const region = node.closest(".modal-body")!.getBoundingClientRect();
      const rect = node.getBoundingClientRect();
      return rect.top >= region.top - 1 && rect.bottom <= region.bottom + 1;
    });
  await expect.poll(inReport).toBe(true);
  await audit("small table after resize");
  await info.attach("accessibility.json", {
    body: JSON.stringify(results, null, 2),
    contentType: "application/json",
  });
  await cleanup(page, [part.id]);
  expect(results.filter((row) => row.issues.length)).toEqual([]);
});

test("axis hit areas stay on the same button throughout a pointer press", async ({ page }) => {
  await init(page);
  const solid = await compile(page, ring);
  try {
    await page.goto("/");
    await page.locator(".measurements text").first().waitFor({ timeout: 60000 });
    for (const [width, height] of [
      [1440, 900],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height });
      const axes = page.getByRole("group", { name: "坐标轴视角" }).getByRole("button");
      await expect(axes).toHaveCount(6);
      for (const target of await axes.all()) {
        await expect(target).toBeVisible();
        await expect(page.locator(".axis-gizmo.orbiting")).toHaveCount(0);
        const bounds = await target.boundingBox();
        if (!bounds) throw Error("坐标轴点击区域不可见");
        expect(Math.min(bounds.width, bounds.height)).toBeGreaterThanOrEqual(24);
        const x = bounds.x + bounds.width / 2,
          y = bounds.y + bounds.height / 2;
        await page.mouse.move(x, y);
        await page.mouse.down();
        let hit: { name: string | null; active: boolean; retained: boolean };
        try {
          hit = await target.evaluate(
            async (node, p) => {
              await new Promise(requestAnimationFrame);
              const at = document.elementFromPoint(p.x, p.y);
              return {
                name: node.getAttribute("aria-label"),
                active: node.matches(":active"),
                retained: at === node,
              };
            },
            { x, y },
          );
        } finally {
          await page.mouse.up();
        }
        expect(hit.active && hit.retained, JSON.stringify(hit)).toBe(true);
        // Wait for the camera commit before inspecting the next projected button.
        await page.evaluate(async () => {
          for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
        });
      }
    }
  } finally {
    await cleanup(page, [solid.id]);
  }
});

test("planner and worker settings reflect the service and a missing credential never submits", async ({
  page,
}, info) => {
  await init(page);
  const boot = await readBoot(page);
  const routing = boot.routing;
  if (!routing) throw Error("缺少模型路由信息");
  expect(routing.targets.map((target) => target.role)).toEqual(["planner", "worker"]);
  const builds: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) builds.push(r.method());
  });
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  if (boot.model === null) {
    await page.getByLabel("设计需求", { exact: true }).fill("做一个内径 14 mm 的平垫圈。");
    await page.getByRole("button", { name: /^预览形状与尺寸/ }).click();
  } else {
    await button(page, "工作台与引擎").click();
  }
  const panel = page.getByRole("dialog", { name: "工作台与引擎" });
  await expect(panel).toBeVisible();
  const routes = panel.getByRole("region", { name: "模型分工" });
  await expect(routes.getByRole("tab")).toHaveCount(4);
  await expect(routes).toContainText("尺寸规划 · OpenAI GPT");
  await expect(routes).toContainText("编码与修复 · Anthropic Claude");
  await expect(routes).not.toContainText(/OPENAI_API_KEY|ANTHROPIC_API_KEY|LLM_API_KEY/);
  if (routing.mode === "aihubmix") {
    await expect(routes.getByRole("tab", { name: "AiHubMix" })).toHaveAttribute("aria-selected", "true");
    expect(routing.targets[0].configured).toBe(routing.targets[1].configured);
  }
  if (routing.mode !== "single" && routing.provider !== "custom") {
    for (const [i, target] of routing.targets.entries()) {
      await expect(routes.locator("li code").nth(i)).toHaveText(target.model);
    }
  }
  if (!boot.model) await expect(routes).toContainText("待配置");
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 800 });
    await expect(panel).toBeVisible();
    expect(await panel.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(await routes.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await info.attach(`routing-${width}.png`, {
      body: await page.screenshot({ animations: "disabled" }),
      contentType: "image/png",
    });
  }
  expect(builds).toHaveLength(0);
});

test("AiHubMix staging survives a reload without submitting inference or revealing the key", async ({ page }) => {
  await init(page);
  const before = await readBoot(page);
  if (before.routing?.mode !== "aihubmix") return;
  const actions: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().endsWith("/api/connection")) {
      const body: unknown = req.postDataJSON();
      if (typeof body === "object" && body && "action" in body) actions.push(String(body.action));
    }
  });
  await page.goto("/#aihubmix");
  const panel = page.getByRole("dialog", { name: "工作台与引擎" });
  const key = panel.getByLabel("AiHubMix API Key", { exact: true });
  await expect(panel).toContainText("暂存 7 天");
  const marker = randomBytes(24).toString("hex");
  await key.fill(marker);
  const stage = button(page, "仅暂存密钥");
  await expect(stage).toBeEnabled();
  await stage.evaluate((el: HTMLButtonElement) => { el.click(); el.click(); });
  await expect(key).toHaveValue("");
  await expect(panel).toContainText("密钥已加密暂存");
  const saved = await page.request.get("/api/connection");
  expect(saved.ok()).toBe(true);
  expect((await saved.text()).includes(marker)).toBe(false);
  expect(await saved.json()).toMatchObject({ check: null, candidate: { verified: 0 }, model: before.model });
  await page.setViewportSize({ width: 320, height: 740 });
  await page.reload();
  await expect(button(page, "继续联测")).toBeEnabled();
  await expect(key).toHaveValue("");
  await expect(key).toHaveAttribute("type", "password");
  expect(await page.evaluate((value) =>
    JSON.stringify([localStorage, sessionStorage, document.cookie, location.href, document.body.outerHTML])
      .includes(value), marker)).toBe(false);
  expect(await panel.locator(".modal-body").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  expect(actions).toEqual(["stage"]);
  await button(page, "清除暂存").click();
  await button(page, "取消").click();
  await expect(button(page, "继续联测")).toBeEnabled();
  await button(page, "清除暂存").click();
  await button(page, "确认清除").click();
  await expect(panel.locator(".pending-key")).toHaveCount(0);
  expect(await (await page.request.get("/api/connection")).json())
    .toMatchObject({ check: null, candidate: null, model: before.model });
  expect(actions).toEqual(["stage", "discard"]);
  const after = await readBoot(page);
  expect(after.model).toEqual(before.model);
  expect(after.history).toEqual(before.history);
});

test("AiHubMix staging reconciles a lost HTTP acknowledgement without re-posting the key", async ({ page }) => {
  await init(page);
  const before = await readBoot(page);
  if (before.routing?.mode !== "aihubmix") return;
  await page.goto("/#aihubmix");
  const key = page.locator("#hub-key");
  await key.fill(randomBytes(24).toString("hex"));
  await expect(button(page, "仅暂存密钥")).toBeEnabled();
  const cdp = await page.context().newCDPSession(page);
  const writes: number[] = [];
  let receipt = "";
  // Drop only the reply, after the real server has processed the write.
  // No response body, model call or service state is manufactured here.
  await cdp.send("Fetch.enable", { patterns: [{ urlPattern: "*/api/connection", requestStage: "Response" }] });
  cdp.on("Fetch.requestPaused", async ({ request, requestId, responseStatusCode }) => {
    if (request.method === "POST") {
      writes.push(responseStatusCode ?? 0);
      const data: unknown = JSON.parse(request.postData ?? "{}");
      if (typeof data === "object" && data && "next_candidate_id" in data) receipt = String(data.next_candidate_id);
      await cdp.send("Fetch.failRequest", { requestId, errorReason: "ConnectionReset" });
    } else await cdp.send("Fetch.continueRequest", { requestId });
  });
  try {
    await button(page, "仅暂存密钥").click();
    await expect(button(page, "继续联测")).toBeEnabled();
    await expect(key).toHaveValue("");
    await expect(page.locator(".connection-error")).toHaveCount(0);
    expect(writes).toEqual([200]);
    expect(receipt).toMatch(/^[0-9a-f]{32}$/);
    expect(await (await page.request.get("/api/connection")).json())
      .toMatchObject({ check: null, candidate: { id: receipt, verified: 0 }, model: before.model });
  } finally {
    await cdp.send("Fetch.disable");
    await cdp.detach();
  }
  await button(page, "清除暂存").click();
  await button(page, "确认清除").click();
  await expect(page.locator(".pending-key")).toHaveCount(0);
});

test("AiHubMix secret entry, local CAD checks and verified samples are private and separate", async ({
  page,
}, info) => {
  await init(page);
  const before = await readBoot(page);
  if (before.routing?.mode !== "aihubmix") return;
  const actions: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/connection") && r.method() === "POST") {
      const body: unknown = r.postDataJSON();
      if (typeof body === "object" && body && "action" in body) actions.push(String(body.action));
    }
  });
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  const prompt = page.getByLabel("设计需求", { exact: true });
  await prompt.fill("保存这段未提交的设计需求");
  if (!before.model) await button(page, "配置 AI 模型").click();
  else await button(page, "工作台与引擎").click();
  const panel = page.getByRole("dialog", { name: "工作台与引擎" });
  const key = panel.getByLabel("AiHubMix API Key", { exact: true });
  await expect(key).toHaveAttribute("type", "password");
  await expect(key).toHaveValue("");
  await expect(key).toHaveAttribute("autocomplete", "off");
  await expect(panel).toContainText("计费");
  const evidence = panel.locator("details").filter({ hasText: "如何核对实际调用的型号" });
  await evidence.locator("summary").click();
  await expect(evidence.locator("p")).toBeVisible();
  await expect(evidence).toContainText("仅网关核验");
  await evidence.locator("summary").click();
  expect(actions).toHaveLength(0);
  await expect(button(page, "仅测本地")).toBeEnabled();
  await expect(button(page, "测试连接并保存")).toBeVisible();
  await expect(button(page, "直接保存")).toBeVisible();
  await key.fill("bad input");
  await button(page, "显示密钥").click();
  await expect(key).toHaveAttribute("type", "text");
  await button(page, "隐藏密钥").click();
  await key.press("Enter");
  await expect(panel.getByRole("alert")).toContainText("完整");
  expect(actions).toHaveLength(0);
  await key.fill("this-never-leaves-the-browser");
  await expect(button(page, "测试连接并保存")).toBeEnabled();
  await button(page, "关闭").click();
  await button(page, "工作台与引擎").click();
  await expect(key).toHaveValue("");
  expect(await page.evaluate(() =>
    JSON.stringify([localStorage, sessionStorage, document.cookie, location.href])
      .includes("this-never-leaves-the-browser"))).toBe(false);
  await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  const audit = async () => {
    const violations = await page.evaluate(async () => {
      await document.fonts.ready;
      const result = await window.axe.run("dialog", {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
        resultTypes: ["violations"],
      });
      return result.violations.map((v) => ({
        rule: v.id, issues: v.nodes.map((n) => ({ node: n.target, reason: n.failureSummary })),
      }));
    });
    expect(violations).toEqual([]);
  };
  await audit();
  await button(page, "仅测本地").click();
  await button(page, "关闭").click();
  await expect(prompt).toHaveValue("保存这段未提交的设计需求");
  await button(page, "工作台与引擎").click();
  await expect(panel.getByRole("status")).toContainText("本地检查 · 通过");
  await expect(panel.getByRole("status")).toContainText("未调用云模型");
  await expect(panel).toContainText("32 × 32 × 4 mm");
  await audit();
  for (const ext of ["STL", "STEP"]) {
    const task = page.waitForEvent("download");
    await page.getByRole("link", { name: "下载垫圈 " + ext }).click();
    const download = await task;
    const buffer = await readFile(await download.path());
    expect(buffer.length).toBeGreaterThan(100);
    if (ext === "STL") expect(buffer.length).toBe(84 + 50 * buffer.readUInt32LE(80));
    else expect(buffer.subarray(0, 13).toString()).toBe("ISO-10303-21;");
  }
  expect(actions).toEqual(["local"]);
  const after = await readBoot(page);
  expect(after.history).toEqual(before.history);
  expect(after.model).toEqual(before.model);
  await info.attach("connection-verified.png", {
    body: await page.screenshot({ animations: "disabled" }), contentType: "image/png",
  });
  await button(page, "关闭").click();
  await page.goto("/#aihubmix");
  await expect(panel).toBeVisible();
  await expect(key).toBeFocused();
  await expect(prompt).toHaveValue("保存这段未提交的设计需求");
  await page.setViewportSize({ width: 320, height: 740 });
  await page.reload();
  await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("status")).toContainText("本地检查 · 通过");
  await expect(key).toHaveValue("");
  await audit();
  expect(await panel.locator(".modal-body").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await button(page, "关闭").click();
  expect(new URL(page.url()).hash).toBe("");
  await button(page, "引擎").click();
  await expect(panel.getByRole("status")).toContainText("本地检查 · 通过");
  expect(actions).toEqual(["local"]);
});
