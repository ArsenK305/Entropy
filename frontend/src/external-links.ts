/** Return a normalized public HTTPS URL suitable for a user-initiated link. */
export function safeExternalHttpsHref(value: string): string | null {
  if (!value || value.length > 2_048 || value.trim() !== value) return null;
  if ([...value].some((character) =>
    character === "\\" || /\s/u.test(character) || character.charCodeAt(0) < 32,
  )) return null;

  try {
    const url = new URL(value);
    if (
      url.protocol !== "https:"
      || !url.hostname
      || url.username
      || url.password
      || url.port
    ) {
      return null;
    }

    const hostname = url.hostname.toLowerCase().replace(/\.$/u, "");
    const isIpLiteral = hostname.startsWith("[") || /^\d+(?:\.\d+){3}$/u.test(hostname);
    const isLocalName =
      !hostname.includes(".")
      || hostname === "localhost"
      || hostname.endsWith(".localhost")
      || hostname.endsWith(".local")
      || hostname.endsWith(".internal")
      || hostname.endsWith(".test")
      || hostname.endsWith(".example")
      || hostname.endsWith(".invalid")
      || hostname.endsWith(".home.arpa");

    if (isIpLiteral || isLocalName) return null;
    return url.href;
  } catch {
    return null;
  }
}
