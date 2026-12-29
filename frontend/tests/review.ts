import { expect, type Page, type Locator } from "@playwright/test";
import { designPlan } from "../src/lib/contracts";
import type { Plan } from "../src/lib/types";

// Only for explicitly opted-in, billable live tests.
export async function reviewDesign(page: Page, launch: Locator): Promise<Plan> {
  const builds: string[] = [];
  const listener = (request: import("@playwright/test").Request) => {
    if (request.url().endsWith("/api/build")) builds.push(request.method());
  };
  page.on("request", listener);
  try {
    const response = page.waitForResponse((r) => r.url().endsWith("/api/plan"), { timeout: 90_000 });
    await launch.click();
    expect((await response).status()).toBe(200);
    const dialog = page.getByRole("dialog", { name: "核对形状与尺寸" });
    await expect(dialog).toBeVisible({ timeout: 1_500_000 });
    await expect(dialog.getByRole("img", { name: "零件外形草图" })).toBeVisible();
    const id = await page.evaluate(() => sessionStorage.getItem("factory.pendingPlan"));
    const data: unknown = await (await page.request.get("/api/plans/" + id)).json();
    if (!designPlan(data)) throw Error("未返回可核对的真实方案");
    expect(data.llm_calls).toBeGreaterThan(0);
    await expect(dialog).toContainText(data.spec.title);
    await expect(dialog.locator(".review-row")).toHaveCount(Object.keys(data.spec.params).length + 1);
    expect(builds).toEqual([]);
    return data;
  } finally {
    page.off("request", listener);
  }
}
