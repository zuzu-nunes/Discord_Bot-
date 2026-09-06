import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Discord serves the Activity from https://{clientId}.discordsays.com and routes
// all traffic through its proxy. In production the Python bot serves the built
// client + /api + /ws behind one Cloudflare tunnel.
//
// For LOCAL dev WITHOUT Discord (mock mode), the dev server proxies /api + /ws to
// the bot and injects the shared ACTIVITY_API_SECRET as a Bearer token on the
// server side — so the secret never ships to the browser, yet the client can hit
// the trusted server-to-server path. See docs/DISCORD_ACTIVITY_PLAN.md §B.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const botUrl = env.BOT_API_URL || "http://127.0.0.1:8765";
  const secret = env.ACTIVITY_API_SECRET;

  return {
    plugins: [react()],
    server: {
      host: true,
      port: 5173,
      proxy: {
        "/api": {
          target: botUrl,
          changeOrigin: true,
          configure: (proxy) => {
            if (secret) {
              proxy.on("proxyReq", (proxyReq) => {
                // Only set if the client didn't already send a token.
                if (!proxyReq.getHeader("authorization")) {
                  proxyReq.setHeader("Authorization", `Bearer ${secret}`);
                }
              });
            }
          },
        },
        "/ws": {
          target: botUrl.replace(/^http/, "ws"),
          ws: true,
          changeOrigin: true,
          configure: (proxy) => {
            if (secret) {
              // Browsers can't set WS headers; inject the trusted secret on the
              // upgrade request server-side for mock-mode dev.
              proxy.on("proxyReqWs", (proxyReq) => {
                if (!proxyReq.getHeader("authorization")) {
                  proxyReq.setHeader("Authorization", `Bearer ${secret}`);
                }
              });
            }
          },
        },
      },
    },
    build: {
      outDir: "dist",
    },
  };
});
