export type LiveTickMarket = "US" | "CRYPTO";
export type LiveTickDirection = "up" | "down" | "flat";

export interface LiveTickEvent {
  symbol: string;
  market: LiveTickMarket;
  direction: LiveTickDirection;
  price: number;
  ts: number;
}

const listeners = new Set<(event: LiveTickEvent) => void>();

export function emitLiveTick(event: LiveTickEvent): void {
  for (const listener of listeners) {
    try {
      listener(event);
    } catch {
      // Isolate subscriber errors so high-frequency ticks never break other listeners
    }
  }
}

export function subscribeLiveTick(
  listener: (event: LiveTickEvent) => void
): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
