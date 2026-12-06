/** Public demo routing never changes server-side authentication. */
export const DEMO_SCENARIO_STORAGE_KEY = "entropy.public-demo:scenario.v1";

export function resetDemoScenario(): void {
  try { window.sessionStorage.removeItem(DEMO_SCENARIO_STORAGE_KEY); } catch { /* Optional storage. */ }
  window.location.assign("/demo/");
}

export function isDemoPath(pathname: string): boolean {
  return pathname === "/demo" || pathname.startsWith("/demo/");
}

export function isDemoPage(): boolean {
  return typeof window !== "undefined" && isDemoPath(window.location?.pathname ?? "");
}

export function workspacePath(pathname: string): string {
  if (!isDemoPath(pathname)) return pathname;
  return pathname.slice(5) || "/";
}

export function appHref(path: string): string {
  return isDemoPage() && path.startsWith("/") && !path.startsWith("//") && !isDemoPath(path)
    ? "/demo" + path
    : path;
}

export function scopedStorageKey(key: string): string {
  return isDemoPage() && !key.startsWith("entropy.public-demo:") ? "entropy.public-demo:" + key : key;
}
