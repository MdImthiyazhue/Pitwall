import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// In development the API runs separately (uvicorn on :8000); in production FastAPI serves this build.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
  // Plotly (~3.5 MB) is split into its own chunk by the lazy import in PlotChart.tsx.
  build: { chunkSizeWarningLimit: 5000 },
});
