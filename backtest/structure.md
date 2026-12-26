# Market structure and range trading (1D, top 30)

Held out: signals since 2025-12-26.
Range trading is judged on its own: it needs a positive average on both periods.

| test                                                |   IS trades |   IS avgR |   IS DD |   OOS trades |   OOS avgR |   OOS DD | keep     |
|:----------------------------------------------------|------------:|----------:|--------:|-------------:|-----------:|---------:|:---------|
| Live rule (any 2 of 4 trend filters)                |         565 |     0.149 |   -42.7 |          195 |      0.399 |    -22.7 | baseline |
| Live rule + market structure must agree             |         136 |     0.198 |   -12.6 |           40 |      0.795 |     -4.5 | yes      |
| Market structure as a 5th trend filter (any 2 of 5) |         585 |     0.158 |   -44.8 |          208 |      0.382 |    -22.5 |          |
| Plain 3 of 5 + market structure only                |         177 |     0.136 |   -16.9 |           64 |      0.553 |     -5.1 |          |
| Range trading (separate setup, sideways coins)      |           4 |    -1.015 |    -3   |            2 |     -1.021 |     -1   |          |

Kept: Live rule + market structure must agree
