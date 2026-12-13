import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Vite is the build tool: `npm run dev` serves the app while you edit, `npm run build` writes the finished files to dist/.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    // "@/lib/api" means "src/lib/api", from any folder
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: { chunkSizeWarningLimit: 900 },
});
