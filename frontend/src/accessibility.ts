/** Keep useful visible context when an aria-label replaces interactive child text. */
export function accessibleActionName(action: string, ...details: string[]): string {
  const normalizeSentence = (value: string) => value.trim().replace(/[.!?…]+$/u, "");
  const context = details.map(normalizeSentence).filter(Boolean).join(". ");
  const nextAction = normalizeSentence(action);
  return context ? `${context}. ${nextAction}.` : `${nextAction}.`;
}
