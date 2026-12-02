/** Coordinates session checks that can overlap with auth state changes. */
export class SessionRequestGuard {
  private generation = 0;
  private recheckPending = false;

  begin(): number {
    this.generation += 1;
    return this.generation;
  }

  requestRecheck(): boolean {
    if (this.recheckPending) return false;
    this.recheckPending = true;
    this.generation += 1;
    return true;
  }

  invalidate(): void {
    this.generation += 1;
    this.recheckPending = false;
  }

  isCurrent(requestGeneration: number): boolean {
    return requestGeneration === this.generation;
  }

  finish(requestGeneration: number): void {
    if (this.isCurrent(requestGeneration)) this.recheckPending = false;
  }
}
