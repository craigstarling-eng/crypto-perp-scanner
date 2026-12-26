# Token unlocks vs the live 1D rule (top 30)

Source: DefiLlama's public emissions dataset. Coins with a schedule: BTC, BNB, SOL, TRX, HYPE, DOGE, LINK, CC, LTC, NEAR, UNI, AVAX, SUI, GRAM, HBAR, TAO, ENA, VVV, AAVE.
Held out: signals since 2025-12-26.

| test                                              |   IS trades |   IS avgR |   IS DD |   OOS trades |   OOS avgR |   OOS DD | keep     |
|:--------------------------------------------------|------------:|----------:|--------:|-------------:|-----------:|---------:|:---------|
| Live rule, all trades                             |         565 |     0.149 |   -42.7 |          195 |      0.399 |    -22.7 | baseline |
| only coins with unlock data                       |         308 |     0.244 |   -19.2 |          113 |      0.492 |    -12.6 |          |
| longs with 1%+ unlocking in the next 14 days      |          11 |    -0.01  |    -3   |            0 |    nan     |    nan   |          |
| shorts with 1%+ unlocking in the next 14 days     |          11 |     0.381 |    -2   |            3 |     -0.736 |     -1.2 |          |
| Skip longs with 1%+ unlocking in the next 14 days |         554 |     0.152 |   -40.7 |          195 |      0.399 |    -22.7 |          |
| longs with 2%+ unlocking in the next 14 days      |           8 |     0.115 |    -2   |            0 |    nan     |    nan   |          |
| shorts with 2%+ unlocking in the next 14 days     |           4 |     0.29  |    -2   |            2 |     -0.598 |     -1   |          |
| Skip longs with 2%+ unlocking in the next 14 days |         557 |     0.149 |   -41.7 |          195 |      0.399 |    -22.7 |          |

Kept: none
