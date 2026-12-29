import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, type Page } from "@playwright/test";
import { file, type Part } from "../src/lib/types";

/** Only persist a full bundle once all artifacts match the published revision. */
export async function captureBundle(page: Page, part: Part) {
  const dir = process.env.FACTORY_EVIDENCE_DIR;
  expect(part.id).toMatch(/^[a-f0-9]{32}$/);
  const bundle = await Promise.all(
    (["stl", "step", "py", "json"] as const).map(async (kind) => {
      const response = await page.request.get(file(part.id, kind));
      expect(response.ok()).toBe(true);
      const bytes = await response.body();
      if (kind === "json") expect(JSON.parse(bytes.toString("utf8"))).toEqual(part);
      else if (kind === "py") expect(bytes.toString("utf8").trim()).toBe(part.code.trim());
      else expect(createHash("sha256").update(bytes).digest("hex")).toBe(part.sha256[kind]);
      return { kind, bytes };
    }),
  );
  if (!dir) return;
  await mkdir(dir, { recursive: true, mode: 0o700 });
  for (const { kind, bytes } of bundle) {
    await writeFile(join(dir, part.id + "." + kind), bytes, { flag: "wx", mode: 0o600 });
  }
}
