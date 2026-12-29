import { expect, test, type Locator, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { bootstrap, connection } from "../src/lib/contracts";
import { providerLabels, providerNames, type ProviderName } from "../src/lib/types";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const dialog = (page: Page) => page.getByRole("dialog", { name: "工作台与引擎" });
const request = (page: Page) => page.locator("#part-request");
const tab = (page: Page, name: ProviderName) =>
  dialog(page).getByRole("tab", { name: providerLabels[name], exact: true });

async function enter(page: Page) {
  if (process.env.FACTORY_PASSWORD) {
    expect((await page.request.post("/api/login", { data: { password: process.env.FACTORY_PASSWORD } })).ok()).toBe(true);
  }
  const response = page.waitForResponse((res) => res.url().endsWith("/api/bootstrap"));
  await page.goto("/");
  const boot: unknown = await (await response).json();
  if (!bootstrap(boot)) throw Error("Bootstrap response was not valid");
  return boot;
}

async function panelState(page: Page) {
  const data: unknown = await (await page.request.get("/api/connection")).json();
  if (!connection(data)) throw Error("Invalid session provider response");
  return data;
}

async function checkWidth(area: Locator) {
  await expect(area).toBeVisible();
  const overflow = await area.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
}

async function openPanel(page: Page) {
  await button(page, (page.viewportSize()?.width ?? 0) > 900 ? "工作台与引擎" : "引擎").click();
  await expect(dialog(page).getByRole("tab")).toHaveCount(4);
}

async function clear(page: Page) {
  await button(page, "清除个人配置").click();
  await expect(button(page, "清除个人配置")).toHaveCount(0);
  await dialog(page).getByRole("button", { name: "关闭", exact: true }).click();
}

// Each test gets its own isolated browser context. Remove even a failed test's
// temporary credentials, without relying on the possibly broken dialog.
test.afterEach(async ({ page }, info) => {
  if (info.status === info.expectedStatus || page.isClosed()) return;
  const current = await panelState(page);
  if (current.source !== "session" || !current.config.revision) return;
  const response = await page.request.post("/api/connection", {
    headers: {
      Origin: new URL(page.url()).origin, "Sec-Fetch-Site": "same-origin", "X-Factory-Action": "connection",
    },
    data: { action: "forget", previous: current.check?.id ?? null, revision: current.config.revision },
  });
  expect(response.ok()).toBe(true);
});

test("first-run hierarchy, keyboard navigation, all four presets and the local editor", async ({ page }) => {
  const boot = await enter(page);
  if (!boot.model) {
    await expect(page.getByText("第一步：连接 AI 模型", { exact: true })).toBeVisible();
    const steps = page.locator(".onboarding-steps");
    await expect(steps.locator('[aria-current="step"]')).toHaveText("① 配置 AI 模型");
    await expect(steps).toContainText("② 左上角输入需求生成");
    const primary = button(page, "立即配置模型");
    await expect(primary).toHaveClass(/primary/);
    await expect(page.locator(".guide-actions .primary")).toHaveCount(1);
    const colors = await primary.evaluate((el) => getComputedStyle(el).backgroundImage);
    expect(colors).toContain("rgb(255, 143, 73)");
    const script = button(page, "或跳过 AI，直接编写 CadQuery 脚本");
    await expect(script).toHaveClass(/text-button/);
    await script.click();
    await expect(page.getByRole("dialog", { name: "CadQuery 编辑器" })).toBeVisible();
    await expect(page.locator(".cm-content")).toBeVisible();
    await page.keyboard.press("Escape");
    await primary.click();
  } else await openPanel(page);

  const panel = dialog(page);
  await expect(panel.getByRole("tab")).toHaveCount(4);
  const advanced = panel.locator(".advanced-models");
  await expect(advanced).not.toHaveAttribute("open");
  await advanced.locator("summary").click();
  const planner = panel.getByLabel("规划模型 ID (Planner)", { exact: true });
  const worker = panel.getByLabel("编码与修复模型 ID (Worker)", { exact: true });
  for (const name of providerNames) {
    await tab(page, name).click();
    await expect(tab(page, name)).toHaveAttribute("aria-selected", "true");
    await expect(panel.locator('input[type="password"]')).toHaveCount(name === "direct" ? 2 : 1);
    if (name === "direct") {
      await expect(panel.getByLabel("OpenAI API Key", { exact: true })).toBeVisible();
      await expect(panel.getByLabel("Anthropic API Key", { exact: true })).toBeVisible();
      await expect(panel).toContainText("https://api.openai.com/v1");
      await expect(panel).toContainText("https://api.anthropic.com/v1");
    }
    if (name === "custom") await expect(panel.locator("#gateway-url")).toHaveValue("");
    if (name === "openrouter") await expect(panel).toContainText("https://openrouter.ai/api/v1");
    if (name === "aihubmix") await expect(panel).toContainText("https://aihubmix.com/v1");
    await expect(planner).toBeEditable();
    await expect(worker).toBeEditable();
    const defaults = (await panelState(page)).presets[name];
    if (name !== boot.routing?.provider || !boot.model) {
      await expect(planner).toHaveValue(defaults.planner_model);
      await expect(worker).toHaveValue(defaults.worker_model);
    }
    await expect(panel.locator("#hub-key")).toHaveValue("");
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
      await checkWidth(panel.locator(".modal-body"));
      await checkWidth(panel.locator(".provider-tabs"));
      await checkWidth(panel.locator("#provider-panel"));
      await checkWidth(panel.locator(".connection-actions"));
    }
    await panel.locator("#hub-key").fill(randomBytes(20).toString("hex"));
  }
  await tab(page, "custom").press("ArrowRight");
  await expect(tab(page, "aihubmix")).toBeFocused();
  await expect(panel.locator("#hub-key")).toHaveValue("");
});

test("a failed probe identifies the role and leaves the saved pair and design draft intact", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await enter(page);
  await request(page).fill("尚未提交的设计");
  await openPanel(page);
  await tab(page, "custom").click();
  const panel = dialog(page);
  await panel.locator("#gateway-url").fill("https://gateway.example.invalid/v1");
  await panel.locator("#hub-key").fill(randomBytes(20).toString("hex"));
  await button(page, "直接保存").click();
  await expect(request(page)).toBeFocused();
  const saved = await panelState(page);
  await openPanel(page);
  await panel.getByText("高级模型设置", { exact: true }).click();
  await panel.getByLabel("编码与修复模型 ID (Worker)", { exact: true }).fill("unknown-worker");
  let probes = 0;
  await page.route("**/api/connection", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const body: unknown = route.request().postDataJSON();
    expect(body).toMatchObject({ action: "probe", config: { provider: "custom", worker_model: "unknown-worker" } });
    expect(body).not.toHaveProperty("config.api_key");
    probes++;
    await route.fulfill({ status: 422, json: { detail: "编码模型 · HTTP 404 · 接口地址或模型 ID 无效。原配置未更改。" } });
  });
  await button(page, "测试连接并保存").click();
  await expect(panel.getByRole("alert")).toContainText("编码模型 · HTTP 404");
  await expect(panel.getByRole("alert")).toBeInViewport();
  expect((await panelState(page)).config).toEqual(saved.config);
  expect(probes).toBe(1);
  await page.unroute("**/api/connection");
  await clear(page);
  await expect(request(page)).toHaveValue("尚未提交的设计");
});

for (const [width, height, provider] of [
  [1440, 900, "direct"], [390, 844, "openrouter"], [1440, 900, "aihubmix"], [390, 844, "custom"],
] as const) {
  test("direct save, focus, reload, edit without key and clear · " + provider, async ({ page }) => {
    if (provider === "direct" || provider === "custom") {
      await page.emulateMedia({ reducedMotion: "no-preference" });
    }
    await page.setViewportSize({ width, height });
    const boot = await enter(page);
    const sends: string[] = [];
    page.on("request", (req) => {
      if (req.method() !== "POST") return;
      const path = new URL(req.url()).pathname;
      if (path === "/api/connection") {
        const body: unknown = req.postDataJSON();
        if (typeof body === "object" && body && "action" in body) sends.push(String(body.action));
      } else sends.push(path);
    });
    if (boot.model === null) {
      await expect(page.getByText("第一步：连接 AI 模型")).toBeVisible();
      await checkWidth(page.locator(".onboarding"));
      await button(page, "立即配置模型").click();
    } else await openPanel(page);
    const panel = dialog(page);
    await tab(page, provider).click();
    const secret = randomBytes(24).toString("hex");
    if (provider === "custom") await panel.locator("#gateway-url").fill("https://gateway.example.org/v1");
    await panel.locator("#hub-key").fill(secret);
    if (provider === "direct") await panel.locator("#anthropic-key").fill(randomBytes(32).toString("hex"));
    await button(page, "直接保存").evaluate((el: HTMLButtonElement) => { el.click(); el.click(); });
    await expect(panel).toHaveCount(0);
    await expect(page.getByText("模型与热床已就绪", { exact: true })).toBeVisible();
    await expect(page.locator(".onboarding-steps .done")).toContainText("① 模型已连接");
    await expect(page.locator(".onboarding-steps .active")).toHaveText("② 左上角输入需求生成");
    await expect(request(page)).toBeFocused();
    await expect(request(page)).toHaveValue("");
    await checkWidth(page.locator(".onboarding"));
    await button(page, "去左上角输入设计需求").click();
    await expect(request(page)).toBeFocused();
    const saved = await panelState(page);
    expect(saved.source).toBe("session");
    expect(saved.config).toMatchObject({ provider, has_key: true, checked: false });
    expect(saved.model).toBeTruthy();
    expect(JSON.stringify(saved)).not.toContain(secret);
    expect(await page.evaluate((key) => JSON.stringify([
      localStorage, sessionStorage, document.cookie, location.href, document.body.outerHTML,
    ]).includes(key), secret)).toBe(false);
    await page.reload();
    await expect(page.getByText("模型与热床已就绪", { exact: true })).toBeVisible();
    const reloaded = await page.request.get("/api/bootstrap");
    expect(await reloaded.json()).toMatchObject({ model: saved.model, routing: saved.routing, part: null, history: [] });
    await page.goto("/#model");
    await expect(tab(page, provider)).toHaveAttribute("aria-selected", "true");
    await expect(panel.locator("#hub-key")).toHaveValue("");
    await expect(panel.locator("#hub-key")).toHaveAttribute("placeholder", /已保存/);
    if (provider === "custom") {
      await panel.locator("#gateway-url").fill("https://other.example.org/v1");
      await button(page, "直接保存").click();
      await expect(panel.getByRole("alert")).toContainText("API Key");
      expect((await panelState(page)).config.revision).toEqual(saved.config.revision);
      await panel.locator("#gateway-url").fill(saved.config.base_url);
    }
    await panel.getByText("高级模型设置", { exact: true }).click();
    await panel.getByLabel("规划模型 ID (Planner)", { exact: true }).fill("planner-change");
    await panel.getByRole("switch", { name: "JSON Mode" }).uncheck();
    await button(page, "直接保存").click();
    await expect(request(page)).toBeFocused();
    expect(new URL(page.url()).hash).toBe("");
    expect((await panelState(page)).config).toMatchObject({ provider, planner_model: "planner-change", json_mode: false });
    await openPanel(page);
    await clear(page);
    if (!boot.model) await expect(page.getByText("第一步：连接 AI 模型")).toBeVisible();
    const after = await panelState(page);
    expect(after.model).toBe(boot.model);
    expect(after.routing).toEqual(boot.routing);
    expect(sends).toEqual(["save", "save", "forget"]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}
