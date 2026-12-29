import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 150_000,
  workers: 1,
  retries: 0,
  expect: { timeout: 30_000 },
  use: {
    baseURL: process.env.FACTORY_ORIGIN || "http://127.0.0.1:3210",
    browserName: "chromium",
    locale: "zh-CN",
    colorScheme: "dark",
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
    screenshot: "only-on-failure",
    launchOptions: {
      executablePath: process.env.CHROMIUM_PATH || undefined,
      // Allow a software WebGL fallback without forcing every 2D CSS layer
      // through the same software renderer. The orbit test reads the GPU id.
      args: process.env.FACTORY_NATIVE_GL
        ? ["--disable-dev-shm-usage"]
        : ["--enable-unsafe-swiftshader", "--disable-dev-shm-usage"],
    },
  },
});
