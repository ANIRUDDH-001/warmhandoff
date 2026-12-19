import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Local development talks to an API through a dev-server proxy at /api, so the browser stays same-origin and
// the deployed API never has to allow http://localhost in CORS (red-team F-07). Set API_PROXY_TARGET in
// .env.local to the API base URL and VITE_API_URL=/api. Production builds call VITE_API_URL directly.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.API_PROXY_TARGET;
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: target
        ? {
            "/api": {
              target,
              changeOrigin: true,
              rewrite: (path) => path.replace(/^\/api/, ""),
              configure: (proxy) => proxy.on("proxyReq", (req) => req.removeHeader("origin")),
            },
          }
        : undefined,
    },
    build: { sourcemap: false, chunkSizeWarningLimit: 1200 },
  };
});
