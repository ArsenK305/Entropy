import { safeExternalHttpsHref } from "./external-links";

const EMAIL_LOCAL_PART = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$/u;

/** Normalize a conservative public email address, or return null if it is unsafe. */
export function normalizeContactEmail(value: string): string | null {
  if (!value || value.length > 254 || value.trim() !== value) return null;
  const separator = value.lastIndexOf("@");
  if (separator <= 0 || value.indexOf("@") !== separator) return null;

  const local = value.slice(0, separator);
  const domain = value.slice(separator + 1);
  if (
    local.length > 64
    || local.startsWith(".")
    || local.endsWith(".")
    || local.includes("..")
    || !EMAIL_LOCAL_PART.test(local)
    || !domain
    || /[\\/:?#@%\s\u0000-\u001f]/u.test(domain)
  ) return null;

  const safeDomainUrl = safeExternalHttpsHref(`https://${domain}/`);
  if (!safeDomainUrl) return null;
  const normalizedDomain = new URL(safeDomainUrl).hostname.toLowerCase().replace(/\.$/u, "");
  const labels = normalizedDomain.split(".");
  if (
    normalizedDomain.length > 253
    || labels.length < 2
    || labels.some((label) =>
      label.length > 63
      || !/^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/u.test(label),
    )
    || /^\d+$/u.test(labels[labels.length - 1])
    || /^0x[0-9a-f]+$/u.test(labels[labels.length - 1])
  ) return null;
  const normalized = `${local}@${normalizedDomain}`;
  return normalized.length <= 254 ? normalized : null;
}

export function isValidContactEmail(value: string): boolean {
  return normalizeContactEmail(value) !== null;
}

/** Build a mailto URL with the local part percent-encoded as an address component. */
export function safeContactEmailHref(value: string): string | null {
  const normalized = normalizeContactEmail(value);
  if (!normalized) return null;
  const separator = normalized.lastIndexOf("@");
  const local = normalized.slice(0, separator);
  const domain = normalized.slice(separator + 1);
  const encodedLocal = encodeURIComponent(local).replace(/[!'()*]/gu, (character) =>
    `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );
  return `mailto:${encodedLocal}@${domain}`;
}

/** Build a safe, unsent mail-client draft for a validated contact address. */
export function safeContactEmailDraftHref(
  value: string,
  subject: string,
  body: string,
): string | null {
  const recipientHref = safeContactEmailHref(value);
  if (!recipientHref || !body.trim()) return null;

  const params = new URLSearchParams();
  const safeSubject = subject.replace(/[\r\n]+/gu, " ").trim().slice(0, 200);
  if (safeSubject) params.set("subject", safeSubject);
  params.set("body", body);

  // mailto query components use URI encoding; spaces must not stay form-style '+'.
  return `${recipientHref}?${params.toString().replace(/\+/gu, "%20")}`;
}
