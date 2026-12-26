# Round 4: exits and risk (live 1D rule, top 30)

Out-of-sample = signals since 2025-12-26. CPI dates read: 0. FOMC dates: 32.
Drawdown ordered by signal date.

| test                                                           |   IS trades |   IS avgR |   IS totalR |   IS DD |   OOS trades |   OOS avgR |   OOS totalR |   OOS DD | keep     |
|:---------------------------------------------------------------|------------:|----------:|------------:|--------:|-------------:|-----------:|-------------:|---------:|:---------|
| Current exit: half at 2R, stop to entry, rest at 3R            |         565 |     0.149 |        83.9 |   -42.7 |          195 |      0.399 |         77.8 |    -22.7 | baseline |
| All out at 2R                                                  |         565 |     0.147 |        83.2 |   -40.3 |          195 |      0.31  |         60.5 |    -20.4 |          |
| Stop to entry at 1R, then half 2R / rest 3R                    |         565 |     0.197 |       111.4 |   -29.5 |          195 |      0.411 |         80.1 |    -22.8 | yes      |
| Trail 2 ATR behind the best close after 1R                     |         565 |     0.152 |        85.7 |   -32.4 |          195 |      0.79  |        154   |    -20.4 | yes      |
| Half at 2R, trail the rest 2 ATR                               |         565 |     0.171 |        96.6 |   -31.7 |          195 |      0.551 |        107.4 |    -22.9 | yes      |
| Exit when Supertrend flips                                     |         565 |     0.591 |       334.1 |   -60.8 |          195 |      0.659 |        128.6 |    -25.1 |          |
| Max 3 same-direction trades open                               |         275 |     0.198 |        54.6 |   -29.4 |           93 |      0.185 |         17.2 |    -14.3 |          |
| Max 5 same-direction trades open                               |         381 |     0.172 |        65.4 |   -38.5 |          128 |      0.331 |         42.4 |    -13.8 |          |
| Skip entries within a day of Fed days (CPI dates not readable) |         524 |     0.102 |        53.2 |   -55   |          175 |      0.493 |         86.3 |    -17.7 |          |

Token unlocks: DefiLlama emissions not reachable (HTTPError)
Long/short ratio: OKX long/short history: 100 days back to 2026-09-17 per request
Kept exits: Stop to entry at 1R, then half 2R / rest 3R, Trail 2 ATR behind the best close after 1R, Half at 2R, trail the rest 2 ATR. Kept caps: none. Skip CPI/Fed days: False
