# Round 2: extra indicators and patterns on 1D

In-sample before 2025-12-26, out-of-sample after. 29 coins. Split exit, 0.1% costs.
filter = only take 3-of-5 signals the candidate agrees with. vote = candidate counts as a 6th vote (3 of 6).
Kept only if better on both periods (avg R up, drawdown no deeper; votes may add trades but must lift total R).

| test                                   |   IS trades |   IS avgR |   IS DD |   OOS trades |   OOS avgR |   OOS DD | keep   |
|:---------------------------------------|------------:|----------:|--------:|-------------:|-----------:|---------:|:-------|
| Plain 3 of 5 (baseline)                |        1048 |     0.072 |   -76.7 |          388 |      0.214 |    -37   |        |
| 50/200 MA trend (filter)               |         564 |    -0.053 |  -105.2 |          210 |      0.049 |    -42.1 |        |
| 50/200 MA trend (vote)                 |        1882 |    -0.061 |  -239.6 |          781 |     -0.017 |   -101.7 |        |
| Supertrend (filter)                    |         450 |     0.103 |   -31.8 |          162 |      0.399 |    -14.2 | yes    |
| Supertrend (vote)                      |        1794 |     0.036 |  -117.9 |          706 |      0.066 |    -90.3 |        |
| Stochastic RSI (filter)                |         671 |    -0.022 |   -63.5 |          246 |      0.223 |    -16.8 |        |
| Stochastic RSI (vote)                  |        2275 |     0.044 |   -96.8 |          932 |      0.027 |    -91.7 |        |
| OBV (filter)                           |         721 |     0.123 |   -60.2 |          270 |      0.308 |    -23   | yes    |
| OBV (vote)                             |        2207 |     0.07  |  -120.9 |          866 |     -0.003 |   -107.3 |        |
| Ichimoku cloud (filter)                |         493 |     0.108 |   -40.4 |          176 |      0.399 |    -17.7 | yes    |
| Ichimoku cloud (vote)                  |        1837 |     0.05  |  -106.2 |          708 |      0.084 |    -97.1 |        |
| Candles at support/resistance (filter) |         376 |    -0.018 |   -24.9 |          172 |      0.28  |    -18.3 |        |
| Candles at support/resistance (vote)   |        1657 |     0.03  |   -78.9 |          665 |      0.116 |    -71.4 |        |
| Range breakout on volume (filter)      |         152 |     0.139 |   -18   |           49 |      0.358 |     -7.2 | yes    |
| Range breakout on volume (vote)        |        1191 |     0.084 |   -90.2 |          448 |      0.199 |    -35.5 |        |
| RSI/MACD divergence (filter)           |         236 |    -0.001 |   -31.8 |           89 |      0.108 |    -13.9 |        |
| RSI/MACD divergence (vote)             |        1432 |     0.017 |  -105.7 |          585 |      0.105 |    -46.8 |        |

Kept: Supertrend (filter), OBV (filter), Ichimoku cloud (filter), Range breakout on volume (filter)
