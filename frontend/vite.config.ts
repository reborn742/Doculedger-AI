import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// If the backend has API_KEY set, put the same value in frontend/.env.local:
//   API_KEY=your-secret
// The dev proxy adds it server-side, so the key never reaches the browser bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const headers: Record<string, string> = env.API_KEY
    ? { "X-API-Key": env.API_KEY }
    : {};

  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: 5173,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:8001",
          changeOrigin: true,
          headers,
        },
        "/health": {
          target: "http://127.0.0.1:8001",
          changeOrigin: true,
        },
      },
    },
  };
});
