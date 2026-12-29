import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { readEvent } from "../src/lib/api";
import { bootstrap, failedBuild, failedEntries } from "../src/lib/contracts";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const script = [
  "import cadquery as cq",
  'PARAMS = {"length_mm": 25, "width_mm": 16, "height_mm": 5}',
  "p = PARAMS",
  'base = cq.Workplane("XY").box(p["length_mm"], p["width_mm"], p["height_mm"])',
  "result = base.edges().fillet(8)",
].join("\n");

test("failure metadata rejects invalid locations and foreign paths", () => {
  expect(() => readEvent("failure", '{"index":3,"message":"error","line":-1}')).toThrow();
  expect(() => readEvent("failure", '{"index":3,"message":"error","job_id":"../parts"}')).toThrow();
  expect(failedEntries([{}])).toBe(false);
  expect(failedBuild({ job_id: "123456123456" })).toBe(false);
});

test("real CQ failure survives reload, opens at the failing line and recovers without model calls", async ({
  page,
}, info) => {
  test.setTimeout(200_000);
  if (process.env.FACTORY_PASSWORD) {
    expect((await page.request.post("/api/login", {
      data: { password: process.env.FACTORY_PASSWORD },
    })).ok()).toBe(true);
  }
  const errors: string[] = [];
  const submissions: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (request) => {
    if (request.method() === "POST") submissions.push(new URL(request.url()).pathname);
  });
  await page.goto("/");
  await expect(button(page, "引擎在线")).toBeVisible();
  await button(page, "打开代码编辑器").click();
  await page.locator(".cm-content").click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(script);
  await button(page, "编译并应用").click();
  await expect(page.locator(".editor-error")).toContainText("fillet");
  await button(page, "关闭").click();
  await button(page, "查看详情").click();
  await expect(page.locator(".failure-detail")).toContainText("第 5 行");
  await expect(button(page, "已保存 · 查看失败记录")).toBeVisible();
  const id = (await page.locator(".failure-detail code").innerText()).slice(1);
  expect(id).toMatch(/^[a-f0-9]{12}$/);
  await page.reload();
  await page.locator(".failed-link").click();
  const modal = page.getByRole("dialog", { name: "失败记录" });
  await expect(modal.locator(".failure-detail")).toContainText(id);
  await expect(modal.locator(".failure-detail")).toContainText("第 5 行");
  await expect(modal).toContainText("模型调用 0 次");
  await modal.getByText("完整报错", { exact: true }).click();
  await expect(modal.locator(".failure-detail pre")).toContainText('File "part.py", line 5');
  await modal.getByText("完整报错", { exact: true }).click();
  await page.screenshot({ path: info.outputPath("failure-desktop.png") });
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 780 });
    expect(await modal.evaluate((el) => Array.from(el.querySelectorAll(".modal-body, button, .failed-item"))
      .every((element) => element.scrollWidth <= element.clientWidth + 1))).toBe(true);
    await page.screenshot({ path: info.outputPath("failure-" + width + ".png") });
  }
  const downloading = page.waitForEvent("download");
  await button(page, "下载诊断与脚本").click();
  const record: unknown = JSON.parse(await readFile(await (await downloading).path(), "utf8"));
  if (!failedBuild(record)) throw new Error("Missing diagnostic data");
  expect(record.code).toBe(script);
  expect(record.job_id).toBe(id);
  expect(record.llm_calls).toBe(0);
  await button(page, "编辑失败脚本").click();
  await expect(page.locator(".cm-activeLine")).toContainText("fillet(8)");
  await expect(page.locator(".draft-note")).toContainText(id);
  expect(submissions).toEqual(["/api/build"]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.locator(".cm-content").click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(script.replace("fillet(8)", "fillet(1)"));
  await button(page, "编译并应用").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(submissions).toEqual(["/api/build", "/api/build"]);
  const data: unknown = await (await page.request.get("/api/bootstrap")).json();
  if (!bootstrap(data) || !data.part) throw new Error("Local compilation did not publish a valid part");
  expect(data.part.llm_calls).toBe(0);
  expect(data.part.parent_id).toBe(null);
  expect(data.part.dfm.watertight && data.part.dfm.step_valid).toBe(true);
  for (const kind of ["stl", "step"] as const) {
    const downloading = page.waitForEvent("download");
    await page.getByRole("link", { name: "导出 " + kind.toUpperCase() }).click();
    const raw = await readFile(await (await downloading).path());
    expect(createHash("sha256").update(raw).digest("hex")).toBe(data.part.sha256[kind]);
  }
  await page.locator(".failed-link").click();
  await button(page, "删除记录").click();
  await button(page, "确认删除记录").click();
  await expect(modal).toContainText("暂无失败记录");
  expect((await page.request.get("/api/failures/" + id)).status()).toBe(404);
  expect((await page.request.get("/api/parts/" + data.part.id)).status()).toBe(200);
  expect(errors).toEqual([]);
  expect((await page.request.delete("/api/parts/" + data.part.id)).ok()).toBe(true);
});
