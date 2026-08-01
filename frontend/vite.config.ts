import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  root: path.dirname(fileURLToPath(import.meta.url)),
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
  },
});
