/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The recipe admin (ADR-0028 rule 5): its own small app, built next to the
// public one so they share the toolchain, served by `recipe-app admin`. In
// development the admin API runs on :8080 and /api is proxied to it.
const ADMIN_API_URL = process.env["ADMIN_API_URL"] ?? "http://localhost:8080";

export default defineConfig({
  root: "admin",
  plugins: [react()],
  // Nothing inlined as data: URLs: the page's CSP allows fonts and images
  // from its own origin only (src/recipe_app/admin/pages.py).
  build: { outDir: "../dist-admin", emptyOutDir: true, assetsInlineLimit: 0 },
  server: { port: 5174, proxy: { "/api": ADMIN_API_URL } },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    globals: true,
    setupFiles: ["../src/test/setup.ts"],
  },
});
