type ClipboardWriter = (text: string) => Promise<void>;

function browserClipboardWriter(): ClipboardWriter | undefined {
  if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) return undefined;
  return navigator.clipboard.writeText.bind(navigator.clipboard);
}

export async function copyTextToClipboard(text: string, writeText = browserClipboardWriter()): Promise<void> {
  if (!writeText) throw new Error("Clipboard API is unavailable");
  await writeText(text);
}
