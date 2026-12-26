# Extra filters on 1D 3-of-5 signals

Coins with funding history: 30, with open interest history: 30.
Split exit (half at 2R, rest at 3R), 0.1% costs. A filter counts as better only if avg R goes up
and the worst drawdown doesn't get deeper, on the same dates.

| filter                                                                                                                       | period        |   trades |   win% |   avgR |   totalR |   maxDD_R |   worst_streak |   PF |
|:-----------------------------------------------------------------------------------------------------------------------------|:--------------|---------:|-------:|-------:|---------:|----------:|---------------:|-----:|
| Baseline (all 1D 3-of-5)                                                                                                     | 2023-01-17 on |     1638 |   39.6 |  0.117 |    191   |     -76.4 |             21 | 1.2  |
| ADX >= 20                                                                                                                    | 2023-01-17 on |      991 |   37.4 |  0.042 |     42   |     -52.7 |             18 | 1.07 |
| ADX >= 25                                                                                                                    | 2023-01-17 on |      650 |   36   | -0.012 |     -7.9 |     -73.4 |             18 | 0.98 |
| baseline, same dates as below                                                                                                | 2023-01-17 on |     1638 |   39.6 |  0.117 |    191   |     -76.4 |             21 | 1.2  |
| Fear&Greed not extreme against (long<=75, short>=25)                                                                         | 2023-01-17 on |     1515 |   39.6 |  0.136 |    205.8 |     -85.7 |             18 | 1.23 |
| baseline, same dates as below                                                                                                | 2023-01-17 on |     1638 |   39.6 |  0.117 |    191   |     -76.4 |             21 | 1.2  |
| Fear&Greed strict (long<=50, short>=50)                                                                                      | 2023-01-17 on |      866 |   40.5 |  0.149 |    128.7 |     -67.4 |             31 | 1.25 |
| baseline, same dates as below                                                                                                | 2025-07-05 on |      618 |   39.6 |  0.102 |     62.9 |     -43.4 |             14 | 1.17 |
| Funding not crowded (|rate| 0.03%/8h)                                                                                        | 2025-07-05 on |      604 |   39.2 |  0.096 |     57.7 |     -45.7 |             14 | 1.16 |
| baseline, same dates as below                                                                                                | 2025-07-05 on |      618 |   39.6 |  0.102 |     62.9 |     -43.4 |             14 | 1.17 |
| Funding not crowded (|rate| 0.01%/8h)                                                                                        | 2025-07-05 on |      574 |   39.7 |  0.112 |     64.2 |     -41.9 |             13 | 1.19 |
| baseline, same dates as below                                                                                                | 2024-01-03 on |     1153 |   38.9 |  0.102 |    117.9 |     -68.9 |             20 | 1.17 |
| Open interest rising over 3 days                                                                                             | 2024-01-03 on |      673 |   39.2 |  0.155 |    104   |     -36.5 |             17 | 1.26 |
| baseline, same dates as below                                                                                                | 2025-07-05 on |      569 |   40.4 |  0.123 |     69.9 |     -40.6 |             12 | 1.21 |
| Combined: Fear&Greed strict (long<=50, short>=50) + Funding not crowded (|rate| 0.01%/8h) + Open interest rising over 3 days | 2025-07-05 on |      182 |   39.6 |  0.172 |     31.3 |     -21.7 |             12 | 1.3  |

Better: Fear&Greed strict (long<=50, short>=50), Funding not crowded (|rate| 0.01%/8h), Open interest rising over 3 days
