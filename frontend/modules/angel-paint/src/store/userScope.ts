let activeUserScope = 'local'

export function setPaintUserScope(userId: string | null | undefined): void {
  const normalized = (userId || 'local').replace(/[^\w-]/gu, '').slice(0, 80)
  activeUserScope = normalized || 'local'
}

export function getPaintUserScope(): string {
  return activeUserScope
}
