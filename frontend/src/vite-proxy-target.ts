import { API_CONTRACT_HEADER, API_CONTRACT_VERSION } from "./api-contract";

const DEFAULT_BACKEND_PORT = 8765;
const API_CONTRACT_HEADER_LOWERCASE = API_CONTRACT_HEADER.toLowerCase();
const API_CONTRACT_VERSION_VALUE = String(API_CONTRACT_VERSION);

type ApiProxyResponse = {
  headers: Record<string, string | string[] | undefined>;
};

type ApiProxyServer = {
  on: (event: "proxyRes", listener: (response: ApiProxyResponse) => void) => void;
};

export function backendApiProxyTarget(configuredPort?: string): string {
  const value = configuredPort?.trim();
  if (!value) return `http://127.0.0.1:${DEFAULT_BACKEND_PORT}`;
  if (!/^\d{1,5}$/.test(value)) {
    throw new Error("ENTROPY_BACKEND_PORT must be a valid local TCP port.");
  }

  const port = Number(value);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("ENTROPY_BACKEND_PORT must be a valid local TCP port.");
  }

  return `http://127.0.0.1:${port}`;
}

export function watchApiProxyContract(
  proxy: ApiProxyServer,
  target: string,
  warn: (message: string) => void = (message) => console.warn(message),
): void {
  let warningShown = false;

  proxy.on("proxyRes", (response) => {
    if (warningShown || response.headers[API_CONTRACT_HEADER_LOWERCASE] === API_CONTRACT_VERSION_VALUE) return;

    warningShown = true;
    warn(
      `[Entropy] API proxy target ${target} returned a missing or unsupported API contract. `
        + "This backend may be from an older checkout. Check ENTROPY_BACKEND_PORT and restart the intended backend.",
    );
  });
}
