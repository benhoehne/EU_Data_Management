import { svelte } from "@sveltejs/vite-plugin-svelte";
import { svelteTesting } from "@testing-library/svelte/vite";
import { defineConfig } from "vitest/config";

// Fixed dev port: tauri.conf.json devUrl points here.
export default defineConfig({
  plugins: [svelte(), svelteTesting()],
  clearScreen: false,
  // the logo files live in explorer/design/brand (brief 10.2) and are imported from there
  server: { port: 1420, strictPort: true, fs: { allow: [".", "../design/brand", "../src-tauri/src"] } },
  build: { target: "es2022", outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0 },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.ts"],
    exclude: ["e2e/**", "node_modules/**"],
  },
});
