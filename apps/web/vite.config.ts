import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { viteStaticCopy } from "vite-plugin-static-copy";

const apiTarget = process.env.VITE_API_PROXY_TARGET || "http://localhost:8000";
const cesiumDir = path.resolve(__dirname, "node_modules/cesium/Build/Cesium");

const MIME_TYPES: Record<string, string> = {
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".wasm": "application/wasm",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".gif": "image/gif",
  ".ktx2": "image/ktx2",
  ".glb": "model/gltf-binary",
  ".gltf": "model/gltf+json"
};

function cesiumDevStaticPlugin(): Plugin {
  return {
    name: "cesium-dev-static",
    configureServer(server) {
      server.middlewares.use("/cesium", (req, res, next) => {
        const cleanUrl = (req.url || "/").split("?")[0];
        const filePath = path.join(cesiumDir, decodeURIComponent(cleanUrl));
        if (!filePath.startsWith(cesiumDir)) {
          res.statusCode = 403;
          res.end("Forbidden");
          return;
        }
        if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
          const ext = path.extname(filePath).toLowerCase();
          res.setHeader("Content-Type", MIME_TYPES[ext] || "application/octet-stream");
          fs.createReadStream(filePath).pipe(res);
          return;
        }
        next();
      });
    }
  };
}

export default defineConfig({
  plugins: [
    react(),
    cesiumDevStaticPlugin(),
    viteStaticCopy({
      targets: [
        { src: "node_modules/cesium/Build/Cesium/Workers", dest: "cesium" },
        { src: "node_modules/cesium/Build/Cesium/ThirdParty", dest: "cesium" },
        { src: "node_modules/cesium/Build/Cesium/Assets", dest: "cesium" },
        { src: "node_modules/cesium/Build/Cesium/Widgets", dest: "cesium" }
      ]
    })
  ],
  define: {
    CESIUM_BASE_URL: JSON.stringify("/cesium")
  },
  server: {
    port: 3000,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        ws: true
      },
      "/health": {
        target: apiTarget,
        changeOrigin: true
      },
      "/ready": {
        target: apiTarget,
        changeOrigin: true
      }
    }
  }
});
