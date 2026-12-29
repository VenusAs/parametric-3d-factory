import { expect, test, type Page } from "@playwright/test";
import type { Boot, Spec } from "../src/lib/types";
import { designPlan } from "../src/lib/contracts";
import { specText } from "../src/lib/specText";
import { reviewDesign } from "./review";

async function visit(page: Page) {
  if (process.env.FACTORY_PASSWORD) {
    const login = await page.request.post("/api/login", {
      data: { password: process.env.FACTORY_PASSWORD },
    });
    expect(login.ok()).toBe(true);
  }
  const state = await page.request.get("/api/bootstrap");
  expect(state.ok()).toBeTruthy();
  const boot = (await state.json()) as Boot;
  await page.goto("/");
  await expect(page.getByRole("button", { name: "引擎在线" })).toBeVisible();
  return boot;
}

const text = (page: Page) => page.getByLabel("设计需求", { exact: true });
const picker = (page: Page) => page.locator('input[type=file][aria-label="选择参考图文件"]');
const preview = (page: Page) => page.getByRole("button", { name: /^预览形状与尺寸/ });
const ring = "做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm。";

test("review prose resolves current dimensions, angles and counts without rewriting its template", () => {
  const spec: Spec = {
    title: "手机座",
    params: { width_mm: 12, base_width_mm: 84, slot_angle_deg: 72, grille_count: 5, cable_slot: false },
    labels: {},
    tolerance_mm: 0,
    load_kg: null,
    constraints: [],
  };
  const render = (text: string, current = spec) =>
    specText(text, current).map((part) => typeof part === "string" ? part : part.text).join("");
  const text = "沿-Y伸出，后座宽base_width_mm、槽厚width_mm，夹角slot_angle_deg。设grille_count条栅格。";
  expect(render(text)).toBe("沿-Y伸出，后座宽84 mm、槽厚12 mm，夹角72°。设5条栅格。");
  const revision = { ...spec, params: { ...spec.params, base_width_mm: 88.5 } };
  expect(render(text, revision)).toContain("后座宽88.5 mm");
  expect(render(text)).toContain("后座宽84 mm");
  expect(render("间隙{tolerance_mm}毫米，`slot_angle_deg`度，走线槽cable_slot。")).toBe(
    "间隙0 mm，72°，走线槽关闭。",
  );
  expect(render("PARAMS['width_mm'] mm × {{base_width_mm}} mm")).toBe("12 mm × 84 mm");
  expect(render("未知missing_width_mm，未填load_kg，-Z 和 45 度不变。")).toBe(
    "未知待核对，未填待核对，-Z 和 45 度不变。",
  );
  expect(render("base_width_mm_extra、constructor、toString")).toBe("base_width_mm_extra、constructor、toString");
});

// Draw a fully dimensioned engineering input, independent of the app or model.
async function drawing(page: Page, mimeType: "image/png" | "image/jpeg" | "image/webp" = "image/png") {
  const data = await page.evaluate((mime) => {
    const canvas = document.createElement("canvas");
    canvas.width = 2100;
    canvas.height = 1800;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, 2100, 1800);
    ctx.strokeStyle = "#000";
    ctx.lineWidth = 6;
    for (const d of [32, 14]) {
      ctx.beginPath();
      ctx.arc(960, 920, d * 23, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.fillStyle = "#000";
    ctx.font = "54px sans-serif";
    ctx.fillText("D 32 mm", 840, 130);
    ctx.fillText("D 14 mm", 840, 925);
    ctx.fillText("4 mm", 1750, 1580);
    return canvas.toDataURL(mime).split(",")[1];
  }, mimeType);
  return { name: "engineering." + mimeType.slice(6), mimeType, buffer: Buffer.from(data, "base64") };
}

test("text-only review is the default; reference selection, view tags, drag and paste stay local", async ({
  page,
}, info) => {
  const posts: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST") posts.push(new URL(req.url()).pathname);
  });
  const boot = await visit(page);
  await text(page).fill(ring);
  await expect(preview(page)).toBeEnabled();
  await expect(page.getByRole("button", { name: "确认并生成" })).toHaveCount(0);
  await picker(page).setInputFiles(await drawing(page));
  const image = page.getByRole("img", { name: "参考图 1", exact: true });
  await expect(image).toBeVisible();
  const prepared = await image.evaluate((el: HTMLImageElement) => ({
    width: el.naturalWidth,
    height: el.naturalHeight,
    jpeg: el.src.startsWith("data:image/jpeg;base64,"),
    length: el.src.length,
  }));
  expect(prepared.width).toBe(1600);
  expect(prepared.jpeg).toBeTruthy();
  expect(prepared.length).toBeLessThan(1_048_600);
  const select = page.getByLabel("参考图 1 的视角");
  await select.selectOption("俯视");
  await expect(select).toHaveValue("俯视");
  await picker(page).setInputFiles(await drawing(page));
  await expect(page.locator(".prompt-section").getByRole("alert")).toContainText("已添加");
  for (const [i, mime] of (["image/jpeg", "image/webp"] as const).entries()) {
    const file = await drawing(page, mime);
    await text(page).evaluate(
      (el, { url, mime, name, i }) => {
        const data = new DataTransfer();
        const bytes = Uint8Array.from(atob(url), (c) => c.charCodeAt(0));
        data.items.add(new File([bytes], name, { type: mime }));
        el.dispatchEvent(
          i === 0
            ? new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true })
            : new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }),
        );
      },
      { url: file.buffer.toString("base64"), mime, name: file.name, i },
    );
    await expect(page.locator(".photo-item")).toHaveCount(i + 2);
  }
  await expect(page.getByRole("button", { name: /添加参考图/ })).toBeDisabled();
  await expect(text(page)).toHaveValue(ring);
  await expect(page.locator(".photo-row")).toBeVisible();
  await info.attach("reference-views", {
    body: await page.locator(".prompt-section").screenshot(),
    contentType: "image/png",
  });
  await page.setViewportSize({ width: 320, height: 640 });
  await page
    .getByRole("navigation", { name: "工作区" })
    .getByRole("button", { name: "设计", exact: true })
    .click();
  expect(await page.locator(".photo-row").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy();
  await page.getByRole("button", { name: "移除参考图 2" }).click();
  await expect(page.locator(".photo-item")).toHaveCount(2);
  await expect(select).toHaveValue("俯视");
  expect(
    await page.evaluate(() =>
      [JSON.stringify(localStorage), JSON.stringify(sessionStorage)].some(
        (s) => s.includes("data:image") || s.includes("/9j/") || s.includes("engineering.png"),
      ),
    ),
  ).toBe(false);
  if (!boot.model) {
    await preview(page).click();
    await expect(page.getByRole("dialog", { name: "工作台与引擎" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator(".photo-item")).toHaveCount(2);
  }
  await page.getByRole("button", { name: "清空设计需求" }).click();
  await expect(page.locator(".photo-item")).toHaveCount(0);
  await expect(preview(page)).toBeDisabled();
  expect(posts.filter((path) => ["/api/plan", "/api/build"].includes(path))).toEqual([]);
});

test("reject invalid or oversized images and recover on the next selection", async ({ page }) => {
  await visit(page);
  await text(page).fill(ring);
  for (const [size, error] of [
    [18, "不完整"],
    [2048, "无法识别"],
    [12 * 1024 * 1024 + 1, "12 MB"],
  ] as const) {
    await picker(page).setInputFiles({
      name: "invalid.png",
      mimeType: "image/png",
      buffer: Buffer.alloc(size),
    });
    await expect(page.locator(".prompt-section").getByRole("alert")).toContainText(error);
  }
  const img = await drawing(page);
  await picker(page).setInputFiles([img, img, img, img]);
  await expect(page.locator(".prompt-section").getByRole("alert")).toContainText("最多 3 张");
  await picker(page).setInputFiles(img);
  await expect(page.locator(".photo-item")).toHaveCount(1);
  await expect(page.locator(".photo-status[role=alert]")).toHaveCount(0);
  await expect(text(page)).toHaveValue(ring);
  await page.reload();
  await expect(page.getByRole("button", { name: "引擎在线" })).toBeVisible();
  await expect(page.locator(".photo-item")).toHaveCount(0);
});

test("live reference review, local dimension revision, restore and explicit generation", async ({
  page,
}) => {
  test.skip(
    process.env.FACTORY_REFERENCE_LIVE !== "1",
    "Explicit opt-in only. Uses the real image planner and worker.",
  );
  test.setTimeout(5400000);
  await visit(page);
  await text(page).fill(ring);
  await picker(page).setInputFiles(await drawing(page));
  await page.getByLabel("参考图 1 的视角").selectOption("俯视");
  const plan = await reviewDesign(page, preview(page));
  const dialog = page.getByRole("dialog", { name: "核对形状与尺寸" });
  expect(plan.spec.concept.observations).toHaveLength(1);
  expect(plan.spec.concept.views).toEqual(["俯视"]);
  expect(JSON.stringify(plan)).not.toContain("base64");
  await dialog.getByRole("button", { name: "图 1", exact: true }).click();
  await expect(dialog.getByRole("img", { name: "参考图 1" })).toBeVisible();
  await dialog.getByRole("button", { name: "返回 3D 草图" }).click();
  const end = dialog.getByRole("button", { name: "确认并生成" });
  const thickness = Object.keys(plan.spec.params).find(
    (k) => k.endsWith("_mm") && plan.spec.params[k] === 4,
  );
  if (!thickness) throw Error("规划未按图文需求返回 4 mm 厚度");
  await dialog
    .getByRole("textbox", { name: plan.spec.labels[thickness] || thickness, exact: true })
    .fill("5");
  await expect(end).toBeDisabled();
  const updated = page.waitForResponse((r) => r.url().endsWith("/preview"));
  await dialog.getByRole("button", { name: "更新草图" }).click();
  const data: unknown = await (await updated).json();
  if (!designPlan(data)) throw Error("更新后的草图无效");
  expect(data.spec.params[thickness]).toBe(5);
  expect(data.version).not.toBe(plan.version);
  expect(data.llm_calls).toBe(plan.llm_calls);
  await page.reload();
  await expect(dialog).toContainText("已恢复识别结果");
  const started = page.waitForRequest((r) => r.url().endsWith("/api/build"));
  await end.click();
  const payload = (await started).postDataJSON();
  expect(payload).not.toHaveProperty("images");
  expect(payload.approval).toEqual({ confirmed: true, plan_id: data.id, version: data.version });
  await expect(page.locator(".stage.done")).toHaveCount(4, { timeout: 3_500_000 });
  const { part } = (await (await page.request.get("/api/bootstrap")).json()) as Boot;
  expect(part?.spec.params[thickness]).toBe(5);
  expect(part?.spec.concept?.version).toBe(data.version);
  expect(part?.dfm.step_valid).toBe(true);
  expect(part?.dfm.watertight).toBe(true);
});
