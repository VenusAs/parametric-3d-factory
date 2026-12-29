import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { bootstrap } from "../src/lib/contracts";
import { readEvent } from "../src/lib/api";

type Sample = [number, number, number];
type Recorder = Window & { samples: Sample[]; active: boolean; lastPaint: number };

test.use({ reducedMotion: "no-preference" });

test("orbit performance of a real compiled or published part", async ({ page }, info) => {
  test.skip(!process.env.FACTORY_PROFILE_ORBIT, "Opt in on a server with a published part.");
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  if (process.env.FACTORY_PASSWORD) {
    const login = await page.request.post("/api/login", {
      data: { password: process.env.FACTORY_PASSWORD },
    });
    expect(login.ok()).toBeTruthy();
  }
  const boot: unknown = await (await page.request.get("/api/bootstrap")).json();
  if (!bootstrap(boot)) throw Error("Invalid bootstrap data");
  let part = boot.part;
  if (process.env.FACTORY_PROFILE_PROGRAM) {
    const code = await readFile(process.env.FACTORY_PROFILE_PROGRAM, "utf-8");
    const stream = await page.request.post("/api/build", { data: { mode: "code", code }, timeout: 120000 });
    const end = (await stream.text()).trim().split("\n\n").at(-1)!;
    if (!end.startsWith("event: complete")) throw Error(end.slice(-600));
    const message = readEvent("complete", end.split("\ndata: ")[1]);
    if (message.event !== "complete") throw Error("No compiled part");
    part = message.data.part;
    expect(part.llm_calls).toBe(0);
  }
  if (!part)
    throw new Error("Supply a verified .py via FACTORY_PROFILE_PROGRAM or use a published design.");
  await page.goto("/");
  await page.locator(".measurements text").first().waitFor({ timeout: 100_000 });
  await page.evaluate(() => document.fonts.ready);
  const canvas = page.locator(".viewport canvas");
  const box = (await canvas.boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  const meta = await canvas.evaluate((element: HTMLCanvasElement) => {
    const gl = element.getContext("webgl2")!;
    const debug = gl.getExtension("WEBGL_debug_renderer_info");
    const renderer = debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
    const w = window as unknown as Recorder;
    w.samples = [];
    w.active = true;
    w.lastPaint = performance.now();
    let painted = false;
    let drawnWidth = 0;
    let drawnHeight = 0;
    // Count only animation frames containing actual WebGL work. All original
    // draw calls and arguments pass through, including instanced geometry.
    for (const key of ["drawElements", "drawArrays", "drawElementsInstanced", "drawArraysInstanced"]) {
      const draw = Reflect.get(gl, key);
      Reflect.set(gl, key, (...args: unknown[]) => {
        painted = true;
        drawnWidth = element.width;
        drawnHeight = element.height;
        return Reflect.apply(draw, gl, args);
      });
    }
    function tick(t: number) {
      if (painted) {
        w.samples.push([t, drawnWidth, drawnHeight]);
        w.lastPaint = performance.now();
        painted = false;
      }
      if (w.active) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
    return {
      renderer,
      width: element.width,
      height: element.height,
      view: [innerWidth, innerHeight],
      dpr: devicePixelRatio,
    };
  });
  // Let material and environment compilation finish before recording input.
  await page.waitForFunction(() => performance.now() - (window as unknown as Recorder).lastPaint > 1200);
  await page.evaluate(() => {
    (window as unknown as Recorder).samples = [];
  });
  await page.mouse.down();
  for (let i = 0; i <= 84; i++) {
    const theta = (2 * Math.PI * i) / 84;
    await page.mouse.move(x + Math.sin(theta) * 145, y + Math.cos(2 * theta) * 54);
  }
  await page.mouse.up();
  const { frames, release } = await page.evaluate(() => ({
    frames: (window as unknown as Recorder).samples,
    release: performance.now(),
  }));
  expect(frames.length).toBeGreaterThan(3);
  await page.waitForFunction(
    ({ width, height }) => {
      const c = document.querySelector<HTMLCanvasElement>(".viewport canvas")!;
      const w = window as unknown as Recorder;
      // A restored canvas size may precede the first full-size WebGL draw.
      // Require both the buffer and the most recent draw to have recovered.
      const last = w.samples.at(-1);
      return (
        c.width === width &&
        c.height === height &&
        last?.[1] === width &&
        last?.[2] === height &&
        performance.now() - w.lastPaint > 500
      );
    },
    meta,
    { timeout: 15_000 },
  );
  const finish = await page.evaluate(() => {
    const w = window as unknown as Recorder;
    w.active = false;
    return w.samples.at(-1)!;
  });
  const ms = frames
    .slice(1)
    .map((v, i) => v[0] - frames[i][0])
    .sort((a, b) => a - b);
  const elapsed = frames.at(-1)![0] - frames[0][0];
  const stats = {
    id: part.id,
    triangles: part.dfm.triangles,
    ...meta,
    frames: frames.length,
    elapsedMs: +elapsed.toFixed(1),
    ms50: +ms[Math.floor(ms.length * 0.5)].toFixed(1),
    ms95: +ms[Math.floor(ms.length * 0.95)].toFixed(1),
    rasterWidths: [...new Set(frames.map((f) => f[1]))],
    lastDrawAfterReleaseMs: Math.max(0, +(finish[0] - release).toFixed(1)),
    finish: finish.slice(1),
    errors,
    drawFps: +((ms.length * 1000) / elapsed).toFixed(2),
  };
  console.log(JSON.stringify(stats));
  await info.attach("orbit.json", {
    contentType: "application/json",
    body: JSON.stringify({ ...stats, times: frames }, null, 2),
  });
  expect(stats.finish).toEqual([meta.width, meta.height]);
  if (process.env.FACTORY_PROFILE_PROGRAM)
    expect((await page.request.delete("/api/parts/" + part.id)).ok()).toBe(true);
  expect(errors).toEqual([]);
});
