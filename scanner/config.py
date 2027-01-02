"""All the knobs in one place. Change these, not the code."""
import os

TOP_N = int(os.getenv("TOP_N", "100"))         # coins to scan (stablecoins excluded)
TIMEFRAMES = ["1D", "4H"]   # 1H dropped 29 Dec (his call: it lost money in every test)                 # scanned timeframes
# Timeframes that can raise an alert. The others still count as "also lined up on" confirmation.
ALERT_TFS = os.getenv("ALERT_TFS", "1D 4H").split()
# Timeframes that go to Telegram. Push alerts (ntfy) have one topic per timeframe, so you pick them in the ntfy app.
TELEGRAM_TFS = os.getenv("TELEGRAM_TFS", "1D").split()
ALERT_SOURCE = os.getenv("ALERT_SOURCE", "bots")   # 2 Jan (his yes): "bots" = #1 Binance Daily/8H/12H bots push; "live" = the old live-rule alerts
PUSH_TFS = {x for x in os.getenv("PUSH_TFS", "1D").split(",") if x}   # 2 Jan (his "Remove the 4h alert"): 4H pushes off; add 4H back here to restore
TELEGRAM_ON = os.getenv("TELEGRAM_ON", "0") == "1"   # off for now; set to 1 (and add the bot token secret) to bring it back
MIN_SIGNALS = int(os.getenv("MIN_SIGNALS", "3"))  # how many of the 5 indicators must agree
WINDOW = int(os.getenv("WINDOW", "3"))          # an indicator counts if it fired in the last N candles

ATR_LEN = 14
ATR_STOP_MULT = float(os.getenv("ATR_STOP_MULT", "1.5"))
TARGETS_R = (2.0, 3.0)

MAX_LEVERAGE = int(os.getenv("MAX_LEVERAGE", "20"))  # hard cap Trappy asked for
LIQ_BUFFER = 1.5          # liquidation must sit at least 1.5x the stop distance away
DEFAULT_MMR = 0.005       # maintenance margin rate if MEXC doesn't say

ACCOUNT_SIZE = float(os.getenv("ACCOUNT_SIZE", "1000"))  # used for the example sizing line
RISK_PCT = float(os.getenv("RISK_PCT", "1.0"))           # % of account risked per trade

FEE_ROUND_TRIP = 0.002    # 0.2% of position per trade: 0.1% fees + 0.05% slippage getting in and 0.05% getting out (29 Dec)

# MEXC interval names and candle length in seconds
TF_INTERVAL = {"1D": "Day1", "4H": "Hour4", "1H": "Min60", "1W": "Week1", "8H": "Hour8"}   # MEXC has no 12 hour: built from 4 hour
TF_SECONDS = {"1D": 86400, "4H": 14400, "1H": 3600, "1W": 604800, "8H": 28800, "12H": 43200}

# Stablecoins, gold tokens, wrapped and staked copies. Also pulled live from CoinGecko categories.
EXCLUDE_SYMBOLS = {
    "USDT", "USDC", "USDS", "DAI", "USDE", "FDUSD", "PYUSD", "TUSD", "USD1", "RLUSD", "USDD",
    "USDTB", "BUSD", "GUSD", "FRAX", "USDF", "USD0", "EURC", "EURT", "USDP", "USDX", "SUSDE",
    "BSC-USD", "BFUSD", "USDG", "USDY", "USDL", "LUSD", "CRVUSD", "GHO", "SUSDS", "USYC", "BUIDL",
    "XAUT", "PAXG", "WBTC", "WETH", "STETH", "WSTETH", "WEETH", "CBBTC", "WBETH", "RETH",
    "JITOSOL", "MSOL", "BNSOL", "LBTC", "SOLVBTC", "CLBTC", "WBNB", "METH", "EZETH", "RSETH",
    "TBTC", "FBTC", "OSETH", "LSETH", "SAVAX", "STHYPE", "KHYPE", "WHYPE", "USDT0", "SYRUPUSDC",
}
EXCLUDE_CATEGORIES = ["stablecoins", "wrapped-tokens", "liquid-staking-tokens", "tokenized-gold"]

# Extra filters that tested better on 1D (see backtest/filters.md). Applied to 1D setups only.
FILTERS_ON = os.getenv("FILTERS_ON", "1") == "1"
OI_MIN_CHG = 0.0          # open interest must have risen over the last 3 days (%)
FUNDING_MAX = 0.0001      # skip longs if funding > +0.01% per 8h, shorts if < -0.01%
FG_LONG_MAX = 50          # longs only when Fear & Greed <= 50
FG_SHORT_MIN = 50         # shorts only when Fear & Greed >= 50
FILTER_TFS = ["1D"]
# Technical filters from round 2/3 tests (names from indicators_test.CANDIDATES), applied to FILTER_TFS setups.
TECH_FILTERS = [x for x in os.getenv("TECH_FILTERS", "Supertrend,OBV,Ichimoku cloud,Range breakout on volume").split(",") if x]
TECH_MIN_AGREE = int(os.getenv("TECH_MIN_AGREE", "2"))   # round 3: "any 2 of the 4" held up best on both coin groups
# Paper tracker limits (per timeframe): skip new paper trades for the day after this many R lost, or with this many open.
DAILY_LOSS_R = float(os.getenv("DAILY_LOSS_R", "3"))
MAX_OPEN = int(os.getenv("MAX_OPEN", "5"))
# Indicator settings profile per timeframe (scanner/signals.PROFILES), from params_test.py (Dec 2026).
TF_PROFILE = {"1D": "standard", "4H": "slow", "1H": "standard"}
BE_AT_R = 1.0   # move the stop to entry once price reaches 1R (round 4 test)
# Exit rule per timeframe. "supertrend": hard ATR stop, otherwise close at the candle close when Supertrend(10,3)
# flips against the trade, 60-candle time limit (round 4 test on 1D). "targets": stop to entry at 1R, half at 2R, rest at 3R.
# "safer" (1D, Trappy chose it 26 Dec): hard ATR stop, stop to entry once up the risk, half off at TP1 (2x the risk),
# Supertrend flip closes the rest. Trades opened before keep the rule they started with.
EXIT_MODE = {"1D": "safer", "4H": "targets", "1H": "targets"}
# Only the highest-scored setups that pass the filters each scan count as live (Trappy chose "best 2 a day", 27 Dec).
# The rest still show in the app as filtered out and are paper tracked as such.
BEST_PER_DAY = {"1D": 2}
# 29 Dec, his yes ("Switch it"): live 1D rule adds the perp premium skip and size by volatility.
# To switch back, set PREM_MAX_1D=0 and VOL_SIZE_1D=0 (repo variables or here).
PREM_MAX = {"1D": float(os.getenv("PREM_MAX_1D", "0.1"))}   # skip longs when the perp is this % above spot (shorts: below)
VOL_SIZE = {"1D": os.getenv("VOL_SIZE_1D", "1") == "1"}     # calm coins get more of the % a trade, jumpy ones less
VOL_SIZE_MED = 0.0685        # median daily ATR as a share of price across the backtest's signals
VOL_SIZE_RANGE = (0.5, 2.0)
ST_TIME_STOP = 60
UNLOCK_WARN_PCT = 1.0   # warn when 1%+ of unlocked supply unlocks in the next 14 days
UNLOCK_SKIP_LONGS = False  # set True only if unlock_test.py shows skipping helps
