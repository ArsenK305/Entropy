const publicTunnelApiRoutes = new Set([
  "GET /api/miniapp/catalog",
  "POST /api/miniapp/orders",
  "POST /api/observability/events",
]);

export function isPublicTunnelApiRouteAllowed(method: string | undefined, pathname: string) {
  if (!method) return false;
  return publicTunnelApiRoutes.has(`${method.toUpperCase()} ${pathname}`);
}
