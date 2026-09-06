import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Component / integration tests for the Activity client. Runs in jsdom with no
// backend — game WebSockets and the REST API are mocked (see src/test/). The
// goal is to catch the render + client-logic bugs that keep cropping up (turn
// desync, wrong-player labels, reconnect behaviour, crashes) without needing
// the bot or a real browser.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
  },
});
