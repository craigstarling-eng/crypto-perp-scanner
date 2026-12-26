# Crypto perp scanner

Scans the top 30 coins by market cap (stablecoins, gold tokens and wrapped or staked copies left out)
that have a MEXC USDT perp, on the 1D, 4H and 1H charts. When 3 of these 5 line up it sends an alert
with entry, stop, two targets, a leverage figure and a position size:

| Indicator | Long trigger (shorts are the mirror) |
|---|---|
| RSI 14 | crosses up through 30 or 50, still between 30 and 70 |
| MACD 12/26/9 | MACD crosses above signal, still above |
| EMA 20/50 | 20 crosses above 50, or price reclaims the 20 while 20 > 50 |
| Bollinger 20/2 | close back above the lower band, or a squeeze breakout above the upper band |
| Volume | green candle on 1.5x the 20-candle average volume |

An indicator counts if it fired in the last 3 candles and still holds. An alert goes out on the candle
where the count first reaches 3.

**Trade plan.** Stop 1.5 x ATR(14). 1D: close when Supertrend (10, 3) flips, with an exit push. 4H and 1H: stop to entry at 1R, targets 2R and 3R. Leverage is the highest that keeps the isolated
liquidation price at least 1.5x the stop distance away, capped at 20x and at MEXC's own max.
Sizing assumes 1% risk on a $1,000 account (change `ACCOUNT_SIZE` / `RISK_PCT` in `scanner/config.py`).

**When it runs.** GitHub Actions, 7 minutes past every hour UTC. 1H every run, 4H every 4th hour,
1D at 00:07 UTC (11:07am Sydney in summer, 10:07am in winter). Hourly runs with nothing found stay quiet;
the daily run always reports.

**Where alerts go.** Push notifications through ntfy, one topic per timeframe (turn them on from the app's settings).
Telegram is switched off for now. To bring it back: set `TELEGRAM_ON=1` in the Scan workflow and add the secret `TELEGRAM_BOT_TOKEN`. Every alert is also saved in `signals/`.

**Backtest.** Actions > Backtest > Run workflow. Results land in `backtest/results.md`.

Public market data only. It never connects to an exchange account and never places a trade.
