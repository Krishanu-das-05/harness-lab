import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `vite` (dev) proxies /api to `harness serve`; `vite build --mode static` reads the JSON
// snapshot written by `harness export` from /data instead (see src/api.ts).
export default defineConfig(({ mode }) => ({
  // Relative asset/data paths so the static build works under any Pages sub-path.
  base: mode === "static" ? "./" : "/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  build: { sourcemap: false },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
}));
