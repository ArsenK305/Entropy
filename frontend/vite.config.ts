import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { isPublicTunnelApiRouteAllowed } from "./src/public-tunnel-api";
import { backendApiProxyTarget, watchApiProxyContract } from "./src/vite-proxy-target";

const publicTunnelHost = process.env.ENTROPY_PUBLIC_TUNNEL_HOST?.trim().toLowerCase();
const backendTarget = backendApiProxyTarget(process.env.ENTROPY_BACKEND_PORT);
const responseSecurityHeaders = {
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "SAMEORIGIN",
  "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
};

const serveAngelPaintDirectory: Plugin = {
  name: "entropy-angel-paint-static-entry",
  configureServer(server) {
    server.middlewares.use((request, _response, next) => {
      if (request.method !== "GET" && request.method !== "HEAD") {
        next();
        return;
      }

      const [pathname, search = ""] = (request.url || "").split("?", 2);
      if (pathname === "/angel-paint/app" || pathname === "/angel-paint/app/" || pathname === "/demo/angel-paint/app/" || pathname === "/demo/angel-paint/app/index.html") {
        request.url = `/angel-paint/app/index.html${search ? `?${search}` : ""}`;
      }
      next();
    });
  },
};

const limitPublicTunnelApi: Plugin = {
  name: "entropy-miniapp-tunnel-api-limit",
  configureServer(server) {
    if (!publicTunnelHost) return;

    server.middlewares.use((request, response, next) => {
      const requestHost = (request.headers.host || "").replace(/:\d+$/, "").toLowerCase();
      if (requestHost !== publicTunnelHost || !request.url?.startsWith("/api/")) {
        next();
        return;
      }

      let pathname: string;
      try {
        pathname = new URL(request.url, "http://localhost").pathname;
      } catch {
        response.writeHead(400, {
          ...responseSecurityHeaders,
          "Content-Type": "application/json",
        });
        response.end(JSON.stringify({ error: "Invalid request path." }));
        return;
      }

      if (isPublicTunnelApiRouteAllowed(request.method, pathname)) {
        next();
        return;
      }

      response.writeHead(403, {
        ...responseSecurityHeaders,
        "Content-Type": "application/json",
      });
      response.end(JSON.stringify({ error: "This API route is not available through the Mini App tunnel." }));
    });
  },
};

export default defineConfig({
  plugins: [react(), serveAngelPaintDirectory, limitPublicTunnelApi],
  publicDir: resolve(__dirname, "public"),
  build: {
    outDir: resolve(__dirname, "dist"),
    emptyOutDir: true,
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    allowedHosts: publicTunnelHost ? [publicTunnelHost] : [],
    headers: responseSecurityHeaders,
    watch: {
      // Angel Paint rebuilds this generated tree. Watching it can crash the
      // Windows dev server when a build replaces a file that is still watched.
      ignored: ["**/public/angel-paint/app/**"],
    },
    proxy: {
      "/api": {
        target: backendTarget,
        configure: (proxy) => watchApiProxyContract(proxy, backendTarget),
      },
    },
  },
  preview: {
    headers: responseSecurityHeaders,
  },
});
