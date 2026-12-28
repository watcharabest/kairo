# Wave 5 Orthogonal Spot-Long CASH-Regime R&D Report (OB-08)

Generated UTC: `2026-12-28T14:10:02.149623+00:00`

## 1. Executive Summary & PASS/FAIL Verdicts

| Candidate | Primary Strategy | Pass Gate | Best Variant | Verdict |
| --- | --- | --- | --- | --- |
| Candidate 2 (Primary) | HAA-Simple (TIP 13612U canary -> SPY/QQQ/GLD/DBC, else USD FCD) | OOS 2022-2026 net CAGR >= 7.5%, MaxDD <= 15%, switches <= 8/yr | `HAA_Top2_PosFilter` | **PASS** |
| Candidate 3 (Secondary) | ^VIX/^VIX3M normalization + 722-stock breadth thrust bridge | 2022 MaxDD <= 12%, OOS MaxDD <= 12%, OOS net alpha vs FCD > 0% | `SPY_VIX_lt100_Handoff63` | **FAIL** |
| Candidate 4 (Satellite) | SEC EDGAR Form 4 non-10b5-1 code-P cluster buys | Full causal OOS with `acceptanceDateTime+1 open` | `Form4_P_Non10b51_2ins_100k_42td` | **SAMPLE_BOUNDED_INCONCLUSIVE** |

## 2. Hard Economic & Causal Execution Guardrails

- **Dime! Baseline Round-Trip Fee:** `0.421%` (`0.2105%` per side).
- **KKP Dime! USD FCD Carry Rate:** `4.50%` p.a. (`0%` switch fee). All defensive/idle cash slots map strictly to native USD FCD.
- **Round-Trip Fee Breakeven Carry:** `34.1` calendar days / `23.6` US trading days of FCD carry per round-trip trade.
- **SGOV Allocation:** Strictly `0%` (excluded by mandate; 4.03% yield loses to native USD FCD 4.50% after Dime! RT fee).
- **SPY RSI(2) Mean Reversion:** Strictly excluded (not tested).
- **Causal Fill Contract:** All signals evaluated strictly at `t` close -> fills executed strictly at `t+1` open. SEC Form 4 enters strictly at `acceptanceDateTime` (US/Eastern) + 1 trading day open (never `TRANS_DATE`).
- **Engine Isolation:** `0` imports from `app.engine`; `0` bytes diff in `backend/app/engine/`.

## 3. Candidate 2 (Primary): Tactical Canary ETF Rotation (HAA-Simple)

### 3.1 Walk-Forward Performance (0.421% Baseline RT Fee)

| Variant | IS 2013-2021 CAGR | 2022 Ret | 2022 MaxDD | OOS 2022-2026 CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | OOS DSR | Switches/yr | Fee Drag/yr | Kairo CASH Slice (OOS) | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `HAA_Top1_PosFilter` | +12.16% | +17.69% | 13.15% | +20.30% | +15.80% | 19.21% | 1.12 | 0.8732 | 2.52 | 1.06% | -3.28% (DD 27.95%) | **FAIL** |
| `HAA_Top2_PosFilter` | +12.32% | +7.39% | 9.70% | +15.23% | +10.73% | 14.64% | 1.20 | 0.9077 | 4.84 | 1.04% | -12.42% (DD 35.36%) | **PASS** |
| `HAA_Top1_NoFilter` | +12.16% | +17.69% | 13.15% | +20.30% | +15.80% | 19.21% | 1.12 | 0.8732 | 2.52 | 1.06% | -3.28% (DD 27.95%) | **FAIL** |
| `HAA_Top2_NoFilter` | +13.57% | +7.39% | 9.70% | +15.23% | +10.73% | 14.64% | 1.20 | 0.9077 | 4.84 | 1.04% | -12.42% (DD 35.36%) | **PASS** |
| `HAA_Top1_CashOnly` | +8.67% | +10.46% | 13.15% | +5.61% | +1.11% | 28.52% | 0.51 | 0.4346 | 1.51 | 0.64% | +6.06% (DD 18.41%) | **FAIL** |
| `HAA_Top2_CashOnly` | +8.05% | +7.18% | 9.70% | +4.74% | +0.24% | 13.70% | 0.62 | 0.5262 | 3.03 | 0.64% | +3.28% (DD 11.58%) | **FAIL** |

### 3.2 Candidate 2 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)

| Variant | RT Fee | OOS CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | Switches/yr | Fee Drag/yr | Full CAGR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `HAA_Top1_PosFilter` | 0.421% | +20.30% | +15.80% | 19.21% | 1.12 | 2.52 | 1.06% | +15.03% |
| `HAA_Top1_PosFilter` | 0.500% | +20.08% | +15.58% | 19.31% | 1.11 | 2.52 | 1.26% | +14.78% |
| `HAA_Top1_PosFilter` | 0.600% | +19.80% | +15.30% | 19.63% | 1.09 | 2.52 | 1.51% | +14.48% |
| `HAA_Top2_PosFilter` | 0.421% | +15.23% | +10.73% | 14.64% | 1.20 | 4.84 | 1.04% | +13.39% |
| `HAA_Top2_PosFilter` | 0.500% | +15.02% | +10.52% | 14.78% | 1.19 | 4.84 | 1.23% | +13.18% |
| `HAA_Top2_PosFilter` | 0.600% | +14.75% | +10.25% | 14.95% | 1.17 | 4.84 | 1.48% | +12.91% |
| `HAA_Top1_NoFilter` | 0.421% | +20.30% | +15.80% | 19.21% | 1.12 | 2.52 | 1.06% | +15.03% |
| `HAA_Top1_NoFilter` | 0.500% | +20.08% | +15.58% | 19.31% | 1.11 | 2.52 | 1.26% | +14.78% |
| `HAA_Top1_NoFilter` | 0.600% | +19.80% | +15.30% | 19.63% | 1.09 | 2.52 | 1.51% | +14.48% |
| `HAA_Top2_NoFilter` | 0.421% | +15.23% | +10.73% | 14.64% | 1.20 | 4.84 | 1.04% | +14.20% |
| `HAA_Top2_NoFilter` | 0.500% | +15.02% | +10.52% | 14.78% | 1.19 | 4.84 | 1.23% | +13.99% |
| `HAA_Top2_NoFilter` | 0.600% | +14.75% | +10.25% | 14.95% | 1.17 | 4.84 | 1.48% | +13.73% |
| `HAA_Top1_CashOnly` | 0.421% | +5.61% | +1.11% | 28.52% | 0.51 | 1.51 | 0.64% | +7.58% |
| `HAA_Top1_CashOnly` | 0.500% | +5.49% | +0.99% | 28.58% | 0.50 | 1.51 | 0.76% | +7.41% |
| `HAA_Top1_CashOnly` | 0.600% | +5.34% | +0.84% | 28.65% | 0.49 | 1.51 | 0.91% | +7.21% |
| `HAA_Top2_CashOnly` | 0.421% | +4.74% | +0.24% | 13.70% | 0.62 | 3.03 | 0.64% | +6.87% |
| `HAA_Top2_CashOnly` | 0.500% | +4.62% | +0.12% | 13.84% | 0.60 | 3.03 | 0.76% | +6.72% |
| `HAA_Top2_CashOnly` | 0.600% | +4.47% | -0.03% | 14.01% | 0.58 | 3.03 | 0.91% | +6.54% |

## 4. Candidate 3 (Secondary): ^VIX/^VIX3M Normalization + 722-Stock Breadth Thrust Bridge

- Breadth universe loaded: `723` symbols (OOS median active: `713`, OOS thrust-true days: `952/1250`).
- Note: 722-stock OHLCV cache starts 2021-12-20; IS breadth-filtered variants use RSP > EMA20 proxy (clearly labeled).

### 4.1 Walk-Forward & 2022 Repeated-Inversion Stress Test (0.421% Baseline RT Fee)

| Variant | IS 2013-2021 CAGR | 2022 Ret | 2022 MaxDD | OOS 2022-2026 CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | OOS Trades | WR | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `SPY_VIX_lt100_Fixed42` | +8.48% | -8.82% | 19.47% | +5.28% | +0.78% | 19.47% | 0.46 | 8 | 75.0% | **FAIL** |
| `SPY_VIX_lt100_Handoff63` | +10.50% | +8.81% | 19.23% | +8.75% | +4.25% | 19.23% | 0.70 | 11 | 81.8% | **FAIL** |
| `SPY_VIX_le095_Reinv63` | +7.65% | +2.29% | 10.74% | +1.53% | -2.97% | 14.10% | 0.23 | 14 | 57.1% | **FAIL** |
| `SPY_VIX_lt100_Reinv63_B722` | +5.22% | +11.19% | 15.62% | +8.15% | +3.65% | 15.62% | 0.99 | 10 | 70.0% | **FAIL** |
| `QQQ_VIX_lt100_Fixed42` | +10.56% | -24.36% | 30.48% | +4.16% | -0.34% | 30.48% | 0.33 | 8 | 75.0% | **FAIL** |
| `QQQ_VIX_le095_Reinv63` | +7.80% | -1.15% | 15.61% | +1.70% | -2.80% | 15.61% | 0.21 | 14 | 64.3% | **FAIL** |
| `QQQ_VIX_lt100_Reinv63_B722` | +5.02% | +3.82% | 22.62% | +8.55% | +4.05% | 22.62% | 0.79 | 10 | 70.0% | **FAIL** |
| `SPY_VIX_le095_Fixed21_B722` | +6.83% | -0.01% | 13.16% | +2.67% | -1.83% | 14.17% | 0.29 | 14 | 42.9% | **FAIL** |

### 4.2 Candidate 3 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)

| Variant | RT Fee | 2022 Ret | 2022 MaxDD | OOS CAGR | OOS Alpha vs FCD | OOS MaxDD | OOS Sharpe | Switches/yr |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `SPY_VIX_lt100_Fixed42` | 0.421% | -8.82% | 19.47% | +5.28% | +0.78% | 19.47% | 0.46 | 1.82 |
| `SPY_VIX_lt100_Fixed42` | 0.500% | -9.07% | 19.53% | +5.13% | +0.63% | 19.53% | 0.45 | 1.82 |
| `SPY_VIX_lt100_Fixed42` | 0.600% | -9.39% | 19.61% | +4.94% | +0.44% | 19.61% | 0.43 | 1.82 |
| `SPY_VIX_lt100_Handoff63` | 0.421% | +8.81% | 19.23% | +8.75% | +4.25% | 19.23% | 0.70 | 2.32 |
| `SPY_VIX_lt100_Handoff63` | 0.500% | +8.55% | 19.30% | +8.55% | +4.05% | 19.30% | 0.69 | 2.32 |
| `SPY_VIX_lt100_Handoff63` | 0.600% | +8.22% | 19.38% | +8.30% | +3.80% | 19.38% | 0.67 | 2.32 |
| `SPY_VIX_le095_Reinv63` | 0.421% | +2.29% | 10.74% | +1.53% | -2.97% | 14.10% | 0.23 | 2.93 |
| `SPY_VIX_le095_Reinv63` | 0.500% | +2.13% | 10.74% | +1.29% | -3.21% | 14.64% | 0.20 | 2.93 |
| `SPY_VIX_le095_Reinv63` | 0.600% | +1.92% | 10.74% | +1.00% | -3.50% | 15.32% | 0.16 | 2.93 |
| `SPY_VIX_lt100_Reinv63_B722` | 0.421% | +11.19% | 15.62% | +8.15% | +3.65% | 15.62% | 0.99 | 2.12 |
| `SPY_VIX_lt100_Reinv63_B722` | 0.500% | +11.01% | 15.62% | +7.97% | +3.47% | 15.62% | 0.97 | 2.12 |
| `SPY_VIX_lt100_Reinv63_B722` | 0.600% | +10.79% | 15.62% | +7.74% | +3.24% | 15.62% | 0.95 | 2.12 |
| `QQQ_VIX_lt100_Fixed42` | 0.421% | -24.36% | 30.48% | +4.16% | -0.34% | 30.48% | 0.33 | 1.82 |
| `QQQ_VIX_lt100_Fixed42` | 0.500% | -24.57% | 30.65% | +4.02% | -0.48% | 30.65% | 0.32 | 1.82 |
| `QQQ_VIX_lt100_Fixed42` | 0.600% | -24.83% | 30.86% | +3.83% | -0.67% | 30.86% | 0.31 | 1.82 |
| `QQQ_VIX_le095_Reinv63` | 0.421% | -1.15% | 15.61% | +1.70% | -2.80% | 15.61% | 0.21 | 2.93 |
| `QQQ_VIX_le095_Reinv63` | 0.500% | -1.31% | 15.61% | +1.46% | -3.04% | 15.61% | 0.19 | 2.93 |
| `QQQ_VIX_le095_Reinv63` | 0.600% | -1.51% | 15.61% | +1.16% | -3.34% | 15.61% | 0.16 | 2.93 |
| `QQQ_VIX_lt100_Reinv63_B722` | 0.421% | +3.82% | 22.62% | +8.55% | +4.05% | 22.62% | 0.79 | 2.12 |
| `QQQ_VIX_lt100_Reinv63_B722` | 0.500% | +3.65% | 22.62% | +8.36% | +3.86% | 22.62% | 0.78 | 2.12 |
| `QQQ_VIX_lt100_Reinv63_B722` | 0.600% | +3.45% | 22.62% | +8.13% | +3.63% | 22.62% | 0.76 | 2.12 |
| `SPY_VIX_le095_Fixed21_B722` | 0.421% | -0.01% | 13.16% | +2.67% | -1.83% | 14.17% | 0.29 | 3.03 |
| `SPY_VIX_le095_Fixed21_B722` | 0.500% | -0.36% | 13.23% | +2.43% | -2.07% | 14.30% | 0.27 | 3.03 |
| `SPY_VIX_le095_Fixed21_B722` | 0.600% | -0.81% | 13.31% | +2.12% | -2.38% | 14.48% | 0.24 | 3.03 |

## 5. Candidate 4 (Satellite): SEC EDGAR Form 4 Discretionary Cluster Buys

- **Live `EDGAR_IDENTITY` env var present:** `False`
- **Data source:** `synthetic_pipeline_fixture_only` (`is_synthetic_fixture=True`)
- **Fetch probe summary:** attempted `2`, ok `0`, errors `2`
- **SEC response note:** `HTTP 403 from https://data.sec.gov/submissions/CIK0001045810.json
Suggestions: a 404 means the path is wrong — it is not the same as a filing that does not exist, a 403 from SEC usually means the identity or the request rate was rejected`
- **Verdict reason:** EDGAR_IDENTITY env var is absent locally and live SEC probe returned HTTP 403; causal XML parser and cluster-buy backtester verified on synthetic fixture only. Run wave5_colab_runner.ipynb with a real EDGAR_IDENTITY for the 722-stock sweep.

### 5.1 Causal Backtest Summary (0.421% Baseline RT Fee)

| Variant | Events | Trades | Win Rate | Profit Factor | Avg Net Ret | Avg Excess vs FCD | Avg Excess vs SPY | Slot Port CAGR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Form4_P_Non10b51_2ins_100k_42td` | 2 | 2 | 100.0% | 99.990 | +6.16% | +5.42% | +1.15% | +5.25% |
| `Form4_P_Non10b51_2ins_100k_63td` | 2 | 2 | 100.0% | 99.990 | +8.63% | +7.52% | +0.93% | +5.53% |
| `Form4_P_Non10b51_2ins_250k_42td` | 1 | 1 | 100.0% | 99.990 | +10.36% | +9.62% | +1.00% | +5.16% |
| `Form4_P_Non10b51_2ins_250k_63td` | 1 | 1 | 100.0% | 99.990 | +3.01% | +1.90% | -5.65% | +4.63% |

### 5.2 Lookahead Audit (`acceptanceDateTime + 1 open` vs `TRANS_DATE`)

| Variant | Causal Avg Net Ret | Forbidden TRANS_DATE Ret | Lookahead Delta |
| --- | --- | --- | --- |
| `Form4_P_Non10b51_2ins_100k_42td` | +6.16% | +9.78% | +3.62% |
| `Form4_P_Non10b51_2ins_100k_63td` | +8.63% | +10.07% | +1.45% |
| `Form4_P_Non10b51_2ins_250k_42td` | +10.36% | +11.63% | +1.28% |
| `Form4_P_Non10b51_2ins_250k_63td` | +3.01% | +6.22% | +3.21% |

### 5.3 Candidate 4 Fee-Sensitivity Matrix (0.421% / 0.50% / 0.60% RT)

| Variant | RT Fee | Trades | Avg Net Ret | Avg Excess vs FCD | Profit Factor | Slot Port CAGR |
| --- | --- | --- | --- | --- | --- | --- |
| `Form4_P_Non10b51_2ins_100k_42td` | 0.421% | 2 | +6.16% | +5.42% | 99.990 | +5.25% |
| `Form4_P_Non10b51_2ins_100k_42td` | 0.500% | 2 | +6.07% | +5.33% | 99.990 | +5.24% |
| `Form4_P_Non10b51_2ins_100k_42td` | 0.600% | 2 | +5.97% | +5.23% | 99.990 | +5.22% |
| `Form4_P_Non10b51_2ins_100k_63td` | 0.421% | 2 | +8.63% | +7.52% | 99.990 | +5.53% |
| `Form4_P_Non10b51_2ins_100k_63td` | 0.500% | 2 | +8.54% | +7.43% | 99.990 | +5.52% |
| `Form4_P_Non10b51_2ins_100k_63td` | 0.600% | 2 | +8.43% | +7.33% | 99.990 | +5.51% |
| `Form4_P_Non10b51_2ins_250k_42td` | 0.421% | 1 | +10.36% | +9.62% | 99.990 | +5.16% |
| `Form4_P_Non10b51_2ins_250k_42td` | 0.500% | 1 | +10.27% | +9.53% | 99.990 | +5.16% |
| `Form4_P_Non10b51_2ins_250k_42td` | 0.600% | 1 | +10.16% | +9.42% | 99.990 | +5.15% |
| `Form4_P_Non10b51_2ins_250k_63td` | 0.421% | 1 | +3.01% | +1.90% | 99.990 | +4.63% |
| `Form4_P_Non10b51_2ins_250k_63td` | 0.500% | 1 | +2.93% | +1.82% | 99.990 | +4.63% |
| `Form4_P_Non10b51_2ins_250k_63td` | 0.600% | 1 | +2.82% | +1.72% | 99.990 | +4.62% |

## 6. Colab Pro Handoff & Next Steps (OB-09 Gate)

- Use `backend/skills_rd/wave5/wave5_colab_runner.ipynb` on Colab Pro (200 CCU) to run `vectorbt` fee-drag heatmaps (`0.421%..0.60%` RT) and execute the full 722-ticker SEC EDGAR Form 4 sweep once a valid `EDGAR_IDENTITY` (`Name email@domain.com`) is provided.
- Do NOT promote any `FAIL` or `SAMPLE_BOUNDED_INCONCLUSIVE` sleeve into `backend/app/engine/`. Only verified `PASS` sleeves advance to OB-09.
