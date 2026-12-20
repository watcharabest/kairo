"use client";

import { useEffect, useState } from "react";
import { motion } from "motion/react";
import {
  DEFAULT_TIME_STOP_TRADING_DAYS,
  previewClosePnl,
  previewConfirmedFill,
  type USDeskCandidateRow,
  type USDeskPositionRow,
} from "@/lib/usDeskMath";

function getTodayUsEasternIso(): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

function formatUsd(val: number): string {
  return `$${val.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

interface ConfirmFillModalProps {
  candidate: USDeskCandidateRow;
  slotUsd: number;
  demoMode?: boolean;
  onClose: () => void;
  onConfirmed: (position: USDeskPositionRow) => void;
}

export function ConfirmFillModal({
  candidate,
  slotUsd,
  demoMode = false,
  onClose,
  onConfirmed,
}: ConfirmFillModalProps) {
  const [fillPrice, setFillPrice] = useState<string>(candidate.close_price.toFixed(2));
  const [notionalInput, setNotionalInput] = useState<string>("");
  const [entryDate, setEntryDate] = useState<string>(() => getTodayUsEasternIso());
  const [note, setNote] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const parsedPrice = Number(fillPrice);
  const preview = previewConfirmedFill({
    actualEntryPrice: parsedPrice,
    signalClosePrice: candidate.close_price,
    atr14: candidate.atr14,
    entryDateIso: entryDate,
    slotUsd,
  });

  const parsedNotional = notionalInput.trim()
    ? Number(notionalInput)
    : (preview?.sizing.notionalUsd ?? 0);
  const effectiveNotional =
    Number.isFinite(parsedNotional) && parsedNotional > 0 ? parsedNotional : 0;
  const effectiveShares =
    parsedPrice > 0 && effectiveNotional > 0 ? effectiveNotional / parsedPrice : 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!preview || effectiveNotional <= 0) {
      setErrorMsg("Enter a valid positive fill price and USD allocation.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);

    if (demoMode) {
      const mockPos: USDeskPositionRow = {
        id: `demo-pos-${Date.now()}`,
        candidate_id: candidate.id,
        sleeve_code: candidate.sleeve_code,
        symbol: candidate.symbol,
        status: "OPEN",
        signal_close_price: candidate.close_price,
        actual_entry_price: Number(parsedPrice.toFixed(4)),
        entry_gap_pct: preview.entryGapPct,
        chase_warning: preview.chaseWarning,
        atr14_at_entry: candidate.atr14,
        stop_loss: preview.stopLoss,
        target_price: preview.targetPrice,
        notional_usd: Number(effectiveNotional.toFixed(2)),
        shares: Number(effectiveShares.toFixed(6)),
        entry_date: entryDate,
        time_stop_date: preview.timeStopDate,
        time_stop_trading_days: DEFAULT_TIME_STOP_TRADING_DAYS,
        exit_signal_reason: null,
        exit_signal_price: null,
        exit_signal_at: null,
        exit_alert_sent_at: null,
        exit_alert_status: null,
        actual_exit_price: null,
        actual_exit_date: null,
        used_free_quota_leg: false,
        dime_fee_usd: null,
        realized_pnl_usd: null,
        realized_pnl_pct: null,
        realized_r: null,
        close_reason: null,
        note: note.trim() || null,
        opened_at: new Date().toISOString(),
        closed_at: null,
      };
      onConfirmed(mockPos);
      return;
    }

    try {
      const res = await fetch("/api/us-desk/confirm-entry", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          symbol: candidate.symbol,
          candidate_id: candidate.id,
          actual_entry_price: parsedPrice,
          signal_close_price: candidate.close_price,
          atr14: candidate.atr14,
          notional_usd: effectiveNotional,
          entry_date: entryDate,
          note: note.trim() || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(String(data?.detail || `Request failed (${res.status}). Retry in a moment.`));
        setSubmitting(false);
        return;
      }
      onConfirmed(data.position as USDeskPositionRow);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? `${err.message} — check your connection and try again.`
          : "Network error confirming entry. Check your connection and try again."
      );
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-fill-title"
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
        style={{ transformOrigin: "center" }}
        className="max-h-[90dvh] w-full max-w-md overflow-y-auto overscroll-contain rounded-lg border border-[#27272A] bg-[#111114] p-5 text-[#FAFAFA]"
      >
        <div className="mb-4 flex items-start justify-between gap-3 border-b border-[#27272A] pb-3">
          <div>
            <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#22D3EE]">
              Confirm Buy Fill
            </p>
            <h2
              id="confirm-fill-title"
              className="mt-0.5 font-mono text-lg font-semibold tabular-nums"
            >
              <span translate="no">{candidate.symbol}</span>
              <span className="ml-2 text-xs font-normal text-[#A1A1AA]">
                Rank #{candidate.rank} · Score {candidate.conviction_score.toFixed(1)}
              </span>
            </h2>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="min-h-[44px] min-w-[48px] rounded-md border border-[#27272A] bg-[#18181B] px-2.5 font-mono text-[10px] text-[#A1A1AA] transition-[color,border-color,transform] duration-150 hover:border-[#3F3F46] hover:text-[#FAFAFA] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[36px]"
          >
            ESC
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3.5">
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                Actual Fill ($)
              </span>
              <input
                type="number"
                name="actualEntryPrice"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                step="0.01"
                min="0.01"
                required
                value={fillPrice}
                onChange={(e) => setFillPrice(e.target.value)}
                className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 font-mono text-sm tabular-nums text-[#FAFAFA] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
              />
            </label>

            <label className="block space-y-1">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                USD Invested (Opt)
              </span>
              <input
                type="number"
                name="notionalUsd"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                step="0.01"
                min="1"
                placeholder={preview ? `${preview.sizing.notionalUsd.toFixed(2)}…` : "184.00…"}
                value={notionalInput}
                onChange={(e) => setNotionalInput(e.target.value)}
                className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 font-mono text-sm tabular-nums text-[#FAFAFA] placeholder:text-[#52525B] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
              Entry Date (US Eastern)
            </span>
            <input
              type="date"
              name="entryDate"
              autoComplete="off"
              required
              value={entryDate}
              onChange={(e) => setEntryDate(e.target.value)}
              className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 font-mono text-sm tabular-nums text-[#FAFAFA] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
            />
          </label>

          {preview && (
            <div className="space-y-2 rounded-md border border-[#27272A] bg-[#18181B] p-3 font-mono text-xs tabular-nums">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[#A1A1AA]">Signal Close / Fill Gap</span>
                <span
                  className={
                    preview.chaseWarning ? "font-semibold text-[#F59E0B]" : "text-[#FAFAFA]"
                  }
                >
                  {formatUsd(candidate.close_price)} ({preview.entryGapPct >= 0 ? "+" : ""}
                  {preview.entryGapPct.toFixed(2)}%)
                </span>
              </div>
              {preview.chaseWarning && (
                <div
                  role="alert"
                  aria-live="polite"
                  className="rounded border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] font-medium text-[#F59E0B]"
                >
                  Chase warning: fill drifted beyond +3.0% above or -1.5x ATR below signal close.
                  Stop-loss and target will anchor to your actual fill.
                </div>
              )}
              <div className="grid grid-cols-3 gap-2 border-t border-[#27272A] pt-2">
                <div>
                  <span className="block text-[10px] text-[#71717A]">SL (-2 ATR)</span>
                  <strong className="text-[#F43F5E]">{formatUsd(preview.stopLoss)}</strong>
                </div>
                <div>
                  <span className="block text-[10px] text-[#71717A]">TP (+5 ATR)</span>
                  <strong className="text-[#10B981]">{formatUsd(preview.targetPrice)}</strong>
                </div>
                <div>
                  <span className="block text-[10px] text-[#71717A]">Time-Stop</span>
                  <strong className="text-[#FAFAFA]">{preview.timeStopDate}</strong>
                </div>
              </div>
              <div className="flex items-center justify-between border-t border-[#27272A] pt-2 text-[11px] text-[#A1A1AA]">
                <span>Est. Allocation / Shares</span>
                <span className="text-[#FAFAFA]">
                  {formatUsd(effectiveNotional)} ({effectiveShares.toFixed(4)} sh)
                </span>
              </div>
            </div>
          )}

          <label className="block space-y-1">
            <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
              Note (Optional)
            </span>
            <input
              type="text"
              name="entryNote"
              autoComplete="off"
              maxLength={240}
              placeholder="e.g. Dime! market order at open…"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 text-xs text-[#FAFAFA] placeholder:text-[#52525B] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
            />
          </label>

          {errorMsg && (
            <div
              role="alert"
              aria-live="polite"
              className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 font-mono text-xs text-[#F43F5E]"
            >
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="min-h-[44px] rounded-md border border-[#27272A] bg-[#18181B] px-4 font-mono text-xs text-[#A1A1AA] transition-[color,border-color,transform] duration-150 hover:border-[#3F3F46] hover:text-[#FAFAFA] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[40px]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || !preview}
              className="min-h-[44px] rounded-md bg-[#10B981] px-4 font-mono text-xs font-semibold text-zinc-950 transition-[opacity,transform] duration-150 hover:opacity-90 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:opacity-50 sm:min-h-[40px]"
            >
              {submitting ? "Locking Slot…" : "Confirm & Lock 1-Slot"}
            </button>
          </div>
        </form>
      </motion.div>
    </div>
  );
}

interface ClosePositionModalProps {
  position: USDeskPositionRow;
  demoMode?: boolean;
  onClose: () => void;
  onClosed: (closedPosition: USDeskPositionRow) => void;
}

export function ClosePositionModal({
  position,
  demoMode = false,
  onClose,
  onClosed,
}: ClosePositionModalProps) {
  const [exitPrice, setExitPrice] = useState<string>(
    (position.exit_signal_price ?? position.actual_entry_price).toFixed(2)
  );
  const [exitDate, setExitDate] = useState<string>(() => getTodayUsEasternIso());
  const [usedFreeLeg, setUsedFreeLeg] = useState<boolean>(false);
  const [note, setNote] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  const parsedExit = Number(exitPrice);
  const pnl = previewClosePnl({
    entryPrice: position.actual_entry_price,
    exitPrice: parsedExit,
    shares: position.shares,
    stopLoss: position.stop_loss,
    usedFreeQuotaLeg: usedFreeLeg,
  });

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pnl) {
      setErrorMsg("Enter a valid positive exit price.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);

    if (demoMode) {
      onClosed({
        ...position,
        status: "CLOSED",
        actual_exit_price: Number(parsedExit.toFixed(4)),
        actual_exit_date: exitDate,
        used_free_quota_leg: usedFreeLeg,
        dime_fee_usd: pnl.feeUsd,
        realized_pnl_usd: pnl.netPnlUsd,
        realized_pnl_pct: pnl.netPnlPct,
        realized_r: pnl.realizedR,
        close_reason: position.exit_signal_reason ?? "MANUAL_CLOSE",
        note: note.trim() || position.note,
        closed_at: new Date().toISOString(),
      });
      return;
    }

    try {
      const res = await fetch("/api/us-desk/close-position", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          position_id: position.id,
          actual_exit_price: parsedExit,
          actual_exit_date: exitDate,
          used_free_quota_leg: usedFreeLeg,
          close_reason: position.exit_signal_reason ?? "MANUAL_CLOSE",
          note: note.trim() || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(String(data?.detail || `Request failed (${res.status}). Retry in a moment.`));
        setSubmitting(false);
        return;
      }
      onClosed(data.position as USDeskPositionRow);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? `${err.message} — check your connection and try again.`
          : "Network error closing position. Check your connection and try again."
      );
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <motion.div
        role="dialog"
        aria-modal="true"
        aria-labelledby="close-pos-title"
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
        style={{ transformOrigin: "center" }}
        className="max-h-[90dvh] w-full max-w-md overflow-y-auto overscroll-contain rounded-lg border border-[#27272A] bg-[#111114] p-5 text-[#FAFAFA]"
      >
        <div className="mb-4 flex items-start justify-between gap-3 border-b border-[#27272A] pb-3">
          <div>
            <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#F59E0B]">
              Record Sell &amp; Close
            </p>
            <h2
              id="close-pos-title"
              className="mt-0.5 font-mono text-lg font-semibold tabular-nums"
            >
              <span translate="no">{position.symbol}</span>
              <span className="ml-2 text-xs font-normal text-[#A1A1AA]">
                Entry {formatUsd(position.actual_entry_price)} · {position.shares.toFixed(4)} sh
              </span>
            </h2>
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="min-h-[44px] min-w-[48px] rounded-md border border-[#27272A] bg-[#18181B] px-2.5 font-mono text-[10px] text-[#A1A1AA] transition-[color,border-color,transform] duration-150 hover:border-[#3F3F46] hover:text-[#FAFAFA] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[36px]"
          >
            ESC
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3.5">
          <div className="grid grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                Actual Exit ($)
              </span>
              <input
                type="number"
                name="actualExitPrice"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                step="0.01"
                min="0.01"
                required
                value={exitPrice}
                onChange={(e) => setExitPrice(e.target.value)}
                className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 font-mono text-sm tabular-nums text-[#FAFAFA] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
              />
            </label>
            <label className="block space-y-1">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                Exit Date (US Eastern)
              </span>
              <input
                type="date"
                name="exitDate"
                autoComplete="off"
                required
                value={exitDate}
                onChange={(e) => setExitDate(e.target.value)}
                className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 font-mono text-sm tabular-nums text-[#FAFAFA] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
              />
            </label>
          </div>

          <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 rounded-md border border-[#27272A] bg-[#18181B] px-3 py-2 text-xs text-[#FAFAFA]">
            <input
              type="checkbox"
              name="usedFreeQuotaLeg"
              checked={usedFreeLeg}
              onChange={(e) => setUsedFreeLeg(e.target.checked)}
              className="h-4 w-4 shrink-0 accent-[#10B981] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]"
            />
            <span>Used Dime! 1-Free-Leg monthly perk (waives entry fee)</span>
          </label>

          {pnl && (
            <div className="grid grid-cols-3 gap-2 rounded-md border border-[#27272A] bg-[#18181B] p-3 font-mono text-xs tabular-nums">
              <div>
                <span className="block text-[10px] text-[#71717A]">Dime! Fee</span>
                <strong className="text-[#A1A1AA]">{formatUsd(pnl.feeUsd)}</strong>
              </div>
              <div>
                <span className="block text-[10px] text-[#71717A]">Net PnL</span>
                <strong className={pnl.netPnlUsd >= 0 ? "text-[#10B981]" : "text-[#F43F5E]"}>
                  {pnl.netPnlUsd >= 0 ? "+" : "-"}{formatUsd(Math.abs(pnl.netPnlUsd))} (
                  {pnl.netPnlPct >= 0 ? "+" : ""}
                  {pnl.netPnlPct.toFixed(2)}%)
                </strong>
              </div>
              <div>
                <span className="block text-[10px] text-[#71717A]">Realized R</span>
                <strong className={pnl.realizedR >= 0 ? "text-[#10B981]" : "text-[#F43F5E]"}>
                  {pnl.realizedR >= 0 ? "+" : ""}
                  {pnl.realizedR.toFixed(2)}R
                </strong>
              </div>
            </div>
          )}

          <label className="block space-y-1">
            <span className="block font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
              Note (Optional)
            </span>
            <input
              type="text"
              name="exitNote"
              autoComplete="off"
              maxLength={240}
              placeholder="e.g. Executed TP limit on Dime!…"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="min-h-[44px] w-full rounded-md border border-[#27272A] bg-[#09090B] px-3 text-xs text-[#FAFAFA] placeholder:text-[#52525B] transition-colors duration-150 focus:border-[#22D3EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]/40"
            />
          </label>

          {errorMsg && (
            <div
              role="alert"
              aria-live="polite"
              className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 font-mono text-xs text-[#F43F5E]"
            >
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="min-h-[44px] rounded-md border border-[#27272A] bg-[#18181B] px-4 font-mono text-xs text-[#A1A1AA] transition-[color,border-color,transform] duration-150 hover:border-[#3F3F46] hover:text-[#FAFAFA] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[40px]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || !pnl}
              className="min-h-[44px] rounded-md bg-zinc-100 px-4 font-mono text-xs font-semibold text-zinc-950 transition-[opacity,transform] duration-150 hover:opacity-90 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:opacity-50 sm:min-h-[40px]"
            >
              {submitting ? "Closing…" : "Close & Free 1-Slot"}
            </button>
          </div>
        </form>
      </motion.div>
    </div>
  );
}
