# Round 3: keepers together, top 30 vs 31-100 (1D)

In-sample before 2025-12-26, out-of-sample after. 29 top-30 coins, 34 coins ranked 31-100 with a MEXC perp.
Every rule takes the plain 3-of-5 signals and keeps only those the listed filters agree with.

| coins   | rule                        |   IS trades |   IS avgR |   IS DD |   OOS trades |   OOS avgR |   OOS DD |   OOS win% | beats plain   |
|:--------|:----------------------------|------------:|----------:|--------:|-------------:|-----------:|---------:|-----------:|:--------------|
| top30   | Plain 3 of 5                |        1048 |     0.072 |   -76.7 |          388 |      0.214 |    -37   |       41.5 |               |
| top30   | Supertrend                  |         450 |     0.103 |   -32.8 |          162 |      0.399 |    -15.2 |       46.3 | yes           |
| top30   | OBV                         |         721 |     0.123 |   -60.2 |          270 |      0.308 |    -22.4 |       43.3 | yes           |
| top30   | Ichimoku                    |         493 |     0.108 |   -39.4 |          176 |      0.399 |    -17.7 |       47.7 | yes           |
| top30   | Breakout                    |         152 |     0.139 |   -18   |           49 |      0.358 |     -7.2 |       40.8 | yes           |
| top30   | Supertrend + OBV            |         389 |     0.088 |   -31.5 |          129 |      0.474 |    -10.2 |       48.1 | yes           |
| top30   | Ichimoku + OBV              |         410 |     0.072 |   -36.3 |          143 |      0.472 |    -12.5 |       48.3 |               |
| top30   | Supertrend + Ichimoku + OBV |         305 |     0.046 |   -26.8 |          108 |      0.524 |    -10.1 |       49.1 |               |
| top30   | Any 2 of the 4              |         565 |     0.149 |   -44.8 |          195 |      0.399 |    -20.3 |       46.7 | yes           |
| 31-100  | Plain 3 of 5                |         858 |     0.033 |   -81.9 |          530 |      0.085 |    -29.5 |       37.7 |               |
| 31-100  | Supertrend                  |         379 |     0.141 |   -51.2 |          231 |      0.096 |    -21.4 |       39   | yes           |
| 31-100  | OBV                         |         588 |     0.043 |   -69.5 |          372 |      0.166 |    -16.5 |       40.1 | yes           |
| 31-100  | Ichimoku                    |         416 |     0.11  |   -77.4 |          248 |      0.172 |    -28.2 |       41.1 | yes           |
| 31-100  | Breakout                    |         103 |     0.001 |   -12.3 |           85 |      0.06  |    -10.6 |       36.5 |               |
| 31-100  | Supertrend + OBV            |         318 |     0.101 |   -46.3 |          199 |      0.147 |    -19.8 |       40.7 | yes           |
| 31-100  | Ichimoku + OBV              |         346 |     0.083 |   -64.7 |          215 |      0.216 |    -16.3 |       42.8 | yes           |
| 31-100  | Supertrend + Ichimoku + OBV |         266 |     0.115 |   -45.2 |          156 |      0.139 |    -19.1 |       41   | yes           |
| 31-100  | Any 2 of the 4              |         466 |     0.115 |   -65   |          289 |      0.164 |    -19.7 |       40.8 | yes           |
