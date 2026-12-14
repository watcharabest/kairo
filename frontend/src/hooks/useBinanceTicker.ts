"use client";

import { useEffect, useRef, useState } from "react";

export type TickerDirection = "up" | "down" | "flat";

export type BinanceConnectionState =
  | "connecting"
  | "live"
  | "reconnecting"
  | "offline";

export interface BinanceTickerItem {
  streamSymbol: string;
  symbol: string;
  price: number | null;
  open24h: number | null;
  changePct: number | null;
  direction: TickerDirection;
  tickSeq: number;
  updatedAt: number | null;
}

const CORE_STREAM_SYMBOLS = [
  { streamSymbol: "BTCUSDT", symbol: "BTC" },
  { streamSymbol: "ETHUSDT", symbol: "ETH" },
  { streamSymbol: "SOLUSDT", symbol: "SOL" },
  { streamSymbol: "BNBUSDT", symbol: "BNB" },
] as const;

const MAX_RECONNECT_ATTEMPTS = 6;

function buildInitialMap(): Record<string, BinanceTickerItem> {
  const initial: Record<string, BinanceTickerItem> = {};
  for (const item of CORE_STREAM_SYMBOLS) {
    initial[item.streamSymbol] = {
      streamSymbol: item.streamSymbol,
      symbol: item.symbol,
      price: null,
      open24h: null,
      changePct: null,
      direction: "flat",
      tickSeq: 0,
      updatedAt: null,
    };
  }
  return initial;
}

interface BinanceMiniTickerPayload {
  stream?: string;
  data?: {
    s?: string;
    c?: string;
    o?: string;
    E?: number;
  };
}

export function useBinanceTicker(extraSymbols: string[] = []) {
  const [tickersMap, setTickersMap] =
    useState<Record<string, BinanceTickerItem>>(buildInitialMap);
  const [extraPrices, setExtraPrices] = useState<Record<string, number>>({});
  const [connectionState, setConnectionState] =
    useState<BinanceConnectionState>("connecting");

  const extraKey = Array.from(
    new Set(
      extraSymbols
        .map((s) => s.trim().toUpperCase())
        .filter((s) => s.endsWith("USDT"))
    )
  )
    .sort()
    .join(",");

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attemptsRef = useRef(0);
  const unmountedRef = useRef(false);

  useEffect(() => {
    unmountedRef.current = false;

    const clearReconnectTimer = () => {
      if (reconnectTimerRef.current !== null) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };

    const connect = () => {
      if (unmountedRef.current) return;
      clearReconnectTimer();

      try {
        if (attemptsRef.current === 0) {
          setConnectionState("connecting");
        } else {
          setConnectionState("reconnecting");
        }

        const coreStreams = CORE_STREAM_SYMBOLS.map(
          (s) => `${s.streamSymbol.toLowerCase()}@miniTicker`
        );
        const extraStreams = extraKey
          ? extraKey
              .split(",")
              .filter(Boolean)
              .map((s) => `${s.toLowerCase()}@miniTicker`)
          : [];
        const allStreams = Array.from(new Set([...coreStreams, ...extraStreams]));
        const wsUrl = `wss://stream.binance.com:9443/stream?streams=${allStreams.join("/")}`;

        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          if (unmountedRef.current) {
            ws.close();
            return;
          }
          attemptsRef.current = 0;
          setConnectionState("live");
        };

        ws.onmessage = (event) => {
          if (unmountedRef.current) return;
          try {
            const parsed = JSON.parse(
              String(event.data)
            ) as BinanceMiniTickerPayload;
            const d = parsed?.data;
            if (!d || typeof d.s !== "string") return;

            const streamSymbol = d.s.toUpperCase();
            const nextPrice = Number.parseFloat(d.c ?? "");
            const openPrice = Number.parseFloat(d.o ?? "");
            if (!Number.isFinite(nextPrice)) return;

            const changePct =
              Number.isFinite(openPrice) && openPrice > 0
                ? ((nextPrice - openPrice) / openPrice) * 100
                : null;

            setExtraPrices((prev) =>
              prev[streamSymbol] === nextPrice
                ? prev
                : { ...prev, [streamSymbol]: nextPrice }
            );

            setTickersMap((prev) => {
              const current = prev[streamSymbol];
              if (!current) return prev;

              let direction: TickerDirection = "flat";
              if (current.price !== null) {
                if (nextPrice > current.price) direction = "up";
                else if (nextPrice < current.price) direction = "down";
              }

              return {
                ...prev,
                [streamSymbol]: {
                  ...current,
                  price: nextPrice,
                  open24h: Number.isFinite(openPrice) ? openPrice : current.open24h,
                  changePct,
                  direction,
                  tickSeq: current.tickSeq + 1,
                  updatedAt: typeof d.E === "number" ? d.E : Date.now(),
                },
              };
            });
          } catch {
            // Ignore malformed frame
          }
        };

        ws.onerror = () => {
          if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
            ws.close();
          }
        };

        ws.onclose = () => {
          if (unmountedRef.current) return;
          wsRef.current = null;

          if (attemptsRef.current >= MAX_RECONNECT_ATTEMPTS) {
            setConnectionState("offline");
            return;
          }

          attemptsRef.current += 1;
          setConnectionState("reconnecting");
          const delayMs = Math.min(30000, 1000 * Math.pow(2, attemptsRef.current - 1));
          reconnectTimerRef.current = setTimeout(connect, delayMs);
        };
      } catch {
        setConnectionState("offline");
      }
    };

    connect();

    return () => {
      unmountedRef.current = true;
      clearReconnectTimer();
      if (wsRef.current) {
        wsRef.current.onopen = null;
        wsRef.current.onmessage = null;
        wsRef.current.onerror = null;
        wsRef.current.onclose = null;
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [extraKey]);

  const tickers = CORE_STREAM_SYMBOLS.map((item) => tickersMap[item.streamSymbol]);
  const pricesBySymbol: Record<string, number> = { ...extraPrices };
  for (const item of tickers) {
    if (typeof item.price === "number" && Number.isFinite(item.price)) {
      pricesBySymbol[item.streamSymbol] = item.price;
      pricesBySymbol[item.symbol] = item.price;
    }
  }

  return {
    tickers,
    pricesBySymbol,
    connectionState,
  };
}
