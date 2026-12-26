# Liquidity levels (live 1D rule, top 30)

Held out: signals since 2025-12-26.

| test                                                    |   IS trades |   IS avgR |   IS DD |   OOS trades |   OOS avgR |   OOS DD | keep     |
|:--------------------------------------------------------|------------:|----------:|--------:|-------------:|-----------:|---------:|:---------|
| Live rule as it is (1.5 ATR stop, 2R/3R)                |         565 |     0.149 |   -43.7 |          195 |      0.399 |    -22.7 | baseline |
| Stop just past the nearest swing low/high               |         565 |     0.182 |   -25.8 |          195 |      0.374 |    -17.9 |          |
| Final target into the nearest equal highs/lows          |         565 |     0.144 |   -43.1 |          195 |      0.412 |    -22.7 |          |
| Skip if equal highs/lows sit before TP1                 |         244 |     0.042 |   -18   |           72 |      0.498 |     -9.1 |          |
| Only when estimated liquidations pull toward the target |          72 |     0.33  |    -6.2 |           24 |      0.434 |     -5.1 | yes      |

Kept: liquidation magnet
