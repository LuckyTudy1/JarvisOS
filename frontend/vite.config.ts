import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built into the backend package and served by jarvisd at "/". In development, `npm run dev`
// proxies the API to a local jarvisd on port 8780.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "../backend/jarvis/static",
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 600,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8780", ws: true },
    },
  },
});
