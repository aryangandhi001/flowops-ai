/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The dev server and `vite preview` forward /api to the FastAPI app, so the browser sees one
// origin and the backend needs no CORS configuration.
const api = { "/api": { target: "http://localhost:8000", changeOrigin: false } };

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: api },
  preview: { port: 4173, proxy: api },
  test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"], css: false },
});
