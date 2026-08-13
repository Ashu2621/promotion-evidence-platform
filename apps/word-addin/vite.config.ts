import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import devCerts from "office-addin-dev-certs";

export default defineConfig(async ({ command, mode }) => ({
  plugins: [react()],
  server: {
    host: "localhost",
    port: 3000,
    strictPort: true,
    https: command === "serve" && mode !== "test"
      ? await devCerts.getHttpsServerOptions()
      : undefined,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
  test: { environment: "jsdom", globals: true },
}));
