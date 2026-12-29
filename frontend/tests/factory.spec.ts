import { reviewDesign } from "./review";
import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";
import type { Part, Boot } from "../src/lib/types";
import { captureBundle } from "./evidence";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
async function current(page: Page) {
  const r = await page.request.get("/api/bootstrap");
  expect(r.status()).toBe(200);
  return ((await r.json()) as Boot).part as Part;
}
async function open(page: Page) {
  if (process.env.FACTORY_PASSWORD) {
    const login = await page.request.post("/api/login", {
      data: { password: process.env.FACTORY_PASSWORD },
    });
    expect(login.ok()).toBeTruthy();
  }
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  await expect(page.locator(".viewport canvas")).toHaveCount(1);
}
async function inputCode(page: Page, code: string) {
  await button(page, "打开代码编辑器").click();
  const editor = page.locator(".cm-content");
  await editor.click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(code);
  await button(page, "编译并应用").click();
}
async function exportAndCheck(page: Page, kind: "stl" | "step", part: Part) {
  const downloading = page.waitForEvent("download");
  await page.getByRole("link", { name: "导出 " + kind.toUpperCase() }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(new RegExp("[.]" + kind + "$"));
  const file = await readFile(await download.path());
  expect(createHash("sha256").update(file).digest("hex")).toBe(part.sha256[kind]);
  if (kind === "step") expect(file.subarray(0, 13).toString()).toBe("ISO-10303-21;");
  else expect(file.length).toBe(84 + 50 * file.readUint32LE(80));
}
test("a clean workbench shows prompt guidance and presets only fill the request", async ({ page }) => {
  const submissions: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && ["/api/plan", "/api/build"].includes(path)) submissions.push(path);
  });
  const bootstrap = page.waitForResponse((response) => response.url().endsWith("/api/bootstrap"));
  await open(page);
  const boot = (await (await bootstrap).json()) as Boot;
  expect(boot.history).toEqual([]);
  expect(boot.part).toBeNull();
  await expect(page.getByText("热床 256 × 256 mm")).toBeVisible();
  await expect(page.locator(".empty-controls")).toBeVisible();
  await expect(page.locator(".measurements")).toHaveText("");
  for (const kind of ["STEP", "STL"]) {
    const link = page.getByLabel("导出 " + kind);
    await expect(link).toHaveAttribute("aria-disabled", "true");
    await expect(link).not.toHaveAttribute("href");
  }

  const input = page.locator("#part-request");
  const preview = page.getByRole("button", { name: /^预览形状与尺寸/ });
  await expect(input).toHaveValue("");
  await expect(input).toHaveAttribute(
    "placeholder",
    /用途.*关键尺寸.*mm\/cm.*开口方向.*装配间隙.*承重目标.*\n示例：.*圆形垫圈.*\n.*「预设场景」/,
  );
  await expect(preview).toBeDisabled();
  for (const width of [1440, 1024, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(input).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    expect(await input.evaluate((el) => el.scrollHeight <= el.clientHeight + 1), String(width)).toBe(true);
  }

  for (const [name, fragment] of [
    ["耳机挂钩", "双耳机挂钩"],
    ["螺旋笔筒", "螺旋棱纹笔筒"],
    ["手机支架", "桌面手机支架"],
    ["理线夹", "圆角桌面理线夹"],
  ]) {
    await button(page, name).click();
    await expect(input).toBeFocused();
    await expect(input).toHaveValue(new RegExp(fragment));
    await expect(preview).toBeEnabled();
  }
  await button(page, "清空设计需求").click();
  await expect(input).toHaveValue("");
  await expect(preview).toBeDisabled();
  await expect(page.locator(".empty-controls")).toBeVisible();
  expect(submissions).toEqual([]);
});

test("the README impeller compiles and changes from ten blades to twelve offline", async ({ page }) => {
  const code = await readFile(join(__dirname, "../../examples/impeller.py"), "utf8");
  await open(page);
  await inputCode(page, code);
  const blades = page.getByLabel("叶片数量数值", { exact: true });
  await expect(blades).toHaveValue("10");
  await expect(page.getByLabel("轮毂直径数值")).toHaveValue("28.0");
  await expect(page.getByLabel("叶片厚度数值")).toHaveValue("2.4");
  const first = await current(page);
  expect(first.llm_calls).toBe(0);
  expect(first.dfm.step_dimensions_mm).toEqual([96, 96, 26]);
  await blades.fill("12");
  await blades.press("Enter");
  await expect.poll(async () => (await current(page)).id).not.toBe(first.id);
  const tuned = await current(page);
  expect(tuned.llm_calls).toBe(0);
  expect(tuned.spec.params.blade_count).toBe(12);
  expect(tuned.dfm.step_dimensions_mm).toEqual(first.dfm.step_dimensions_mm);
  expect(tuned.dfm.volume_cm3).toBeGreaterThan(first.dfm.volume_cm3);
  expect(tuned.dfm.mass_g).toBeGreaterThan(first.dfm.mass_g);
  await exportAndCheck(page, "stl", tuned);
  await exportAndCheck(page, "step", tuned);
});

test("live CAD editor, debounce, exports, stress, rollback, history and mobile", async ({ page }) => {
  // This one scenario performs several real kernel builds, a FEM solve,
  // exports, rollback and mobile navigation. Keep the individual timeouts
  // and debounce assertions intact while budgeting for the whole sequence.
  test.setTimeout(360_000);
  const pageErrors: string[] = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));
  page.on("console", (msg) => {
    if (msg.type() === "error" && /Shader Error|VALIDATE_STATUS|WebGLProgram/.test(msg.text()))
      pageErrors.push(msg.text());
  });
  await open(page);
  await button(page, "手机支架").click();
  await expect(page.getByLabel("设计需求", { exact: true })).toHaveValue(/手机支架/);
  await inputCode(
    page,
    `import cadquery as cq
PARAMS = {"length_mm":42.0, "width_mm":12, "height_mm":20, "bore":False}
result = cq.Workplane("XY").box(PARAMS["length_mm"], PARAMS["width_mm"], PARAMS["height_mm"])
if PARAMS["bore"]:
    result = result.faces(">Z").workplane().hole(4)`,
  );
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".measurements")).toContainText("42.0 mm");
  await expect(page.locator(".stage.skipped")).toHaveCount(2);
  const first = await current(page);
  expect(first.kind).toBe("code");
  expect(first.dfm.dimensions_mm).toEqual([42, 12, 20]);
  expect(first.dfm.watertight).toBe(true);
  await exportAndCheck(page, "stl", first);
  await exportAndCheck(page, "step", first);

  const updates: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/api/build")) updates.push(r.postData() || "");
  });
  const length = page.locator('[data-param="length_mm"]');
  await length.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".measurements")).toContainText("43.5 mm");
  expect(updates).toHaveLength(1);
  const second = await current(page);
  expect(second.llm_calls).toEqual(0);
  expect(second.dfm.dimensions_mm).toEqual([43.5, 12, 20]);
  expect(second.parent_id).toEqual(first.id);
  await page.getByRole("switch").click();
  await expect.poll(async () => (await current(page)).spec.params.bore).toBe(true);
  const third = await current(page);
  expect(third.dfm.volume_cm3).toBeLessThan(second.dfm.volume_cm3);
  await expect(page.locator(".rebuilding")).toHaveCount(0);

  const canvas = page.locator(".viewport canvas");
  const projected = page.locator(".measurements .ruler-line").first();
  const ruler = await projected.getAttribute("d");
  expect(ruler).toBeTruthy();
  const bounds = (await canvas.boundingBox())!;
  const x = bounds.x + bounds.width / 2;
  const y = bounds.y + bounds.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 93, y - 32, { steps: 15 });
  await page.mouse.up();
  await expect.poll(() => projected.getAttribute("d")).not.toBe(ruler);
  await expect
    .poll(() => canvas.evaluate((el: HTMLCanvasElement) => [el.width, el.height]), { timeout: 10_000 })
    .toEqual([bounds.width, bounds.height].map(Math.floor));
  await button(page, "重置视角").click();

  for (const material of ["丝绸银", "哑光炭黑", "半透明树脂", "工程橙"]) {
    await button(page, material).click();
    await expect(button(page, material)).toHaveAttribute("aria-pressed", "true");
  }
  await button(page, "线框").click();
  await expect(button(page, "线框")).toHaveAttribute("aria-pressed", "true");
  await button(page, "热力图").click();
  await expect(page.locator(".legend")).toContainText("悬垂");
  await button(page, "受力分析").click();
  await button(page, "运行有限元分析").click();
  await expect(page.locator(".stress-summary")).toContainText("MPa", { timeout: 100000 });
  await expect(page.locator(".legend")).toContainText("von Mises");
  await button(page, "展开静力分析结果").click();
  await expect(page.locator(".stress-summary")).toContainText("最大位移");
  await expect(page.locator(".stress-summary")).toContainText("四面体");
  await expect(page.locator(".stress-summary")).toContainText("个节点");
  await button(page, "静力分析 · PLA").click();
  await expect(button(page, "展开静力分析结果")).toBeVisible();
  await button(page, "悬垂分析").click();
  await expect(page.locator(".legend")).toContainText("悬垂");
  await button(page, "受力分析").click();
  await expect(page.locator(".legend")).toContainText("von Mises");
  await button(page, "实体").click();
  await button(page, "尺寸标注").click();
  await expect(page.locator(".measurements")).not.toBeVisible();
  await page.keyboard.press("d");
  await expect(page.locator(".measurements")).toBeVisible();
  await button(page, "切换到正Z轴视角").click();
  await button(page, "重置视角").click();
  await button(page, "沉浸模式").click();
  await expect(page.locator(".viewport.expanded")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".viewport.expanded")).toHaveCount(0);
  await button(page, "DFM 体检报告").click();
  await expect(page.getByRole("dialog")).toContainText("STEP 回读尺寸");
  await button(page, "关闭").click();

  await inputCode(page, "PARAMS = {'x': 2}\nresult =");
  await expect(page.locator(".editor-error")).toContainText("SyntaxError");
  await button(page, "关闭").click();
  await expect(page.locator(".error-banner")).toBeVisible();
  await button(page, "关闭错误").click();
  expect((await current(page)).id).toBe(third.id);
  await button(page, "设计历史").click();
  await page.locator(".entry").filter({ hasText: "代码编译" }).first().locator("button").first().click();
  await expect(page.locator(".measurements")).toContainText("42.0 mm");
  await page.reload();
  await expect(page.locator(".measurements")).toContainText("43.5 mm");
  await expect(page.locator("#part-request")).toHaveValue(third.prompt);
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, "设计").click();
  await expect(page.getByLabel("设计需求", { exact: true })).toBeVisible();
  await button(page, "编译与体检").click();
  await expect(button(page, "DFM 体检报告")).toBeVisible();
  await button(page, "3D 视口").click();
  await expect(page.locator(".viewport canvas")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  expect(pageErrors).toEqual([]);
  for (const part of [first, second, third]) {
    const deleted = await page.request.delete("/api/parts/" + part.id);
    expect(deleted.ok()).toBeTruthy();
  }
});

test("real LLM from the prompt field through exported files", async ({ page }) => {
  test.skip(
    !process.env.FACTORY_LIVE_PROMPT,
    "Set FACTORY_LIVE_PROMPT to enable real inference and provider charges.",
  );
  test.setTimeout(5_400_000);
  await open(page);
  await page.getByLabel("设计需求", { exact: true }).fill(process.env.FACTORY_LIVE_PROMPT!);
  await reviewDesign(page, page.getByRole("button", { name: /^预览形状与尺寸/ }));
  const request = page.waitForResponse(
    (res) => res.url().endsWith("/api/build") && res.request().method() === "POST",
    { timeout: 45_000 },
  );
  await button(page, "确认并生成").click({ timeout: 25_000 });
  const stream = await request;
  expect(stream.status()).toBe(200);
  expect(stream.headers()["content-type"]).toContain("text/event-stream");
  console.log("Live build request accepted, receiving SSE");
  await expect(page.locator(".stage.running")).toHaveCount(1);
  await expect(button(page, "停止当前任务")).toHaveCount(0, { timeout: 5_300_000 });
  const error = page.locator(".error-banner");
  if (await error.count()) throw new Error("Live build failed: " + (await error.innerText()));
  await expect(page.locator(".stage.done")).toHaveCount(4);
  const part = await current(page);
  expect(part.kind).toBe("generate");
  expect(part.prompt).toBe(process.env.FACTORY_LIVE_PROMPT);
  expect(part.llm_calls).toBeGreaterThanOrEqual(2);
  expect(part.repairs.length).toBeLessThanOrEqual(3);
  expect(part.dfm.manifold && part.dfm.watertight && part.dfm.step_valid).toBe(true);
  await exportAndCheck(page, "stl", part);
  await exportAndCheck(page, "step", part);
  await captureBundle(page, part);
  console.log("Verified real generation", part.id, part.dfm.dimensions_mm);
});

test("live default desk hanger fits the table and retains both arms when the slot changes", async ({
  page,
}, info) => {
  test.skip(process.env.FACTORY_QUALITY_LIVE !== "1", "Uses the configured real LLM");
  test.setTimeout(5_400_000);
  await open(page);
  // Use the short preset unchanged, even when the session starts with no part.
  await button(page, "耳机挂钩").click();
  const text = page.getByLabel("设计需求", { exact: true });
  const prompt = "我要一个能夹在 2.5 cm 桌沿上的双耳机挂钩，带走线槽，目标承重至少 1 kg。";
  await expect(text).toHaveValue(prompt);
  await reviewDesign(page, page.getByRole("button", { name: /^预览形状与尺寸/ }));
  const started = page.waitForRequest((r) => r.url().endsWith("/api/build"));
  await button(page, "确认并生成").click();
  expect((await started).postDataJSON()).toMatchObject({ mode: "generate", prompt });
  await expect(button(page, "停止当前任务")).toBeVisible();
  await expect(button(page, "停止当前任务")).toHaveCount(0, { timeout: 5_000_000 });
  await expect(page.locator(".error-banner")).toHaveCount(0);
  const first = await current(page);
  expect(first.prompt).toBe(prompt);
  expect(first.llm_calls).toBeGreaterThanOrEqual(2);
  expect(first.stages.map((s) => s.status)).toEqual(["done", "done", "done", "done"]);
  expect(first.spec.params).toMatchObject({ desk_thickness_mm: 25, hook_count: 2, cable_slot: true });
  expect(first.dfm.strength?.load_kg).toBe(1);
  expect(first.dfm.strength?.level).not.toBe("none");
  const measured = first.dfm.inspection;
  expect(measured).toMatchObject({ gap_axis: "Z", opens: "-Y", arm_count: 2 });
  expect(measured?.gap_mm).toBeCloseTo(25.3, 2);
  if (!measured?.slot_removed_mm3) throw new Error("缺少走线槽实测体积");
  expect(measured.slot_removed_mm3).toBeGreaterThan(0);
  expect(measured.slot_width_mm).toBe(first.spec.params.slot_width_mm);
  expect(measured.lip_rise_mm).toBe(first.spec.params.lip_rise_mm);
  await expect(page.locator(".measurements")).toBeVisible();
  await exportAndCheck(page, "step", first);
  await exportAndCheck(page, "stl", first);
  await captureBundle(page, first);
  await expect(page.locator(".toast")).toHaveCount(0);
  await info.attach("desk-hanger.png", {
    body: await page.screenshot({ animations: "disabled" }),
    contentType: "image/png",
  });
  const control = page.getByRole("switch", { name: "走线槽" });
  await expect(control).toHaveAttribute("aria-checked", "true");
  await control.click();
  await expect.poll(async () => (await current(page)).parent_id, { timeout: 120_000 }).toBe(first.id);
  const withoutSlot = await current(page);
  expect(withoutSlot.kind).toBe("tune");
  expect(withoutSlot.llm_calls).toBe(0);
  expect(withoutSlot.spec.params.cable_slot).toBe(false);
  expect(withoutSlot.dfm.inspection).toMatchObject({ gap_mm: 25.3, arm_count: 2 });
  expect(withoutSlot.dfm.step_dimensions_mm).toEqual(first.dfm.step_dimensions_mm);
  const change = (withoutSlot.dfm.step_volume_cm3 - first.dfm.step_volume_cm3) * 1000;
  expect(change).toBeCloseTo(measured.slot_removed_mm3, 2);
  expect(withoutSlot.sha256.stl).not.toBe(first.sha256.stl);
  await captureBundle(page, withoutSlot);
  await expect(control).toHaveAttribute("aria-checked", "false");
  await control.click();
  await expect.poll(async () => (await current(page)).parent_id, { timeout: 120_000 }).toBe(withoutSlot.id);
  const restored = await current(page);
  expect(restored.llm_calls).toBe(0);
  expect(restored.sha256.stl).toBe(first.sha256.stl);
  await captureBundle(page, restored);
  console.log("Verified hanger preset", first.id, first.elapsed_ms, "ms", first.repairs.length, "repairs");
});
