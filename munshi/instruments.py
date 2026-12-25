"""Map Munshi names to exchange-specific market and research identifiers."""

INDICES = {
    "NIFTY": ("NSE:NIFTY50-INDEX", "^NSEI"),
    "BANKNIFTY": ("NSE:NIFTYBANK-INDEX", "^NSEBANK"),
    "SENSEX": ("BSE:SENSEX-INDEX", "^BSESN"),
    "INDIAVIX": ("NSE:INDIAVIX-INDEX", "^INDIAVIX"),
}
WATCH = (
    *INDICES,
    "RELIANCE.NS",
    "HDFCBANK.NS",
    "ICICIBANK.NS",
    "SBIN.NS",
    "TCS.NS",
    "INFY.NS",
    "ITC.NS",
    "LT.NS",
    "BHARTIARTL.NS",
    "M&M.NS",
)


def exchange(symbol):
    if symbol in INDICES:
        return INDICES[symbol][0][:3]
    return {".NS": "NSE", ".BO": "BSE"}.get(symbol[-3:], "NYSE")


def yahoo(symbol):
    return INDICES[symbol][1] if symbol in INDICES else symbol


def broker(symbol):
    if symbol.startswith("NSE:"):
        return symbol
    if symbol in INDICES:
        return INDICES[symbol][0]
    venue = exchange(symbol)
    if venue == "NYSE":
        raise ValueError("Choose an Indian ticker such as RELIANCE.NS.")
    return f"{venue}:{symbol[:-3]}-EQ"
