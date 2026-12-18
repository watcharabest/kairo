from __future__ import annotations

# Deduplicated S&P 500 + Nasdaq 100 baseline US equity universe.
# Normalized for yfinance (uppercase, hyphens instead of dots, e.g. BRK-B, BF-B).
_RAW_SP500_AND_NASDAQ100_US_UNIVERSE: tuple[str, ...] = (
    "AAPL", "ABBV", "ABNB", "ABT", "ACGL", "ACN", "ADBE", "ADI", "ADM", "ADP",
    "ADSK", "AEE", "AEP", "AES", "AFL", "AIG", "AIZ", "AJG", "AKAM", "ALB",
    "ALGN", "ALL", "ALLE", "AMAT", "AMCR", "AMD", "AME", "AMGN", "AMP", "AMT",
    "AMZN", "ANET", "ANSS", "AON", "AOS", "APA", "APD", "APH", "APP", "APTV",
    "ARE", "ARM", "ASML", "ATO", "AVB", "AVGO", "AVY", "AWK", "AXON", "AXP",
    "AZN", "AZO", "BA", "BAC", "BALL", "BAX", "BBY", "BDX", "BEN", "BF-B",
    "BG", "BIIB", "BIO", "BK", "BKNG", "BKR", "BLDR", "BLK", "BMY", "BR",
    "BRK-B", "BRO", "BSX", "BWA", "BX", "BXP", "C", "CAG", "CAH", "CARR",
    "CAT", "CB", "CBOE", "CBRE", "CCEP", "CCI", "CCL", "CDNS", "CDW", "CE",
    "CEG", "CF", "CFG", "CHD", "CHRW", "CHTR", "CI", "CINF", "CL", "CLX",
    "CMCSA", "CME", "CMG", "CMI", "CMS", "CNC", "CNP", "COF", "COO", "COP",
    "COR", "COST", "CPAY", "CPB", "CPRT", "CPT", "CRL", "CRM", "CRWD", "CSCO",
    "CSGP", "CSX", "CTAS", "CTLT", "CTRA", "CTSH", "CTVA", "CVS", "CVX", "CZR",
    "D", "DAL", "DASH", "DAY", "DD", "DDOG", "DE", "DECK", "DELL", "DFS",
    "DG", "DGX", "DHI", "DHR", "DIS", "DLR", "DLTR", "DOC", "DOV", "DOW",
    "DPZ", "DRI", "DTE", "DUK", "DVA", "DVN", "DXCM", "EA", "EBAY", "ECL",
    "ED", "EFX", "EG", "EIX", "EL", "ELV", "EMN", "EMR", "ENPH", "EOG",
    "EPAM", "EQIX", "EQR", "EQT", "ERIE", "ES", "ESS", "ETN", "ETR", "EVRG",
    "EW", "EXC", "EXPD", "EXPE", "EXR", "F", "FANG", "FAST", "FCX", "FDS",
    "FDX", "FE", "FFIV", "FI", "FICO", "FIS", "FITB", "FMC", "FOX", "FOXA",
    "FRT", "FSLR", "FTNT", "FTV", "GD", "GDDY", "GE", "GEHC", "GEN", "GEV",
    "GFS", "GILD", "GIS", "GL", "GLW", "GM", "GNRC", "GOOG", "GOOGL", "GPC",
    "GPN", "GRMN", "GS", "GWW", "HAL", "HAS", "HBAN", "HCA", "HD", "HES",
    "HIG", "HII", "HLT", "HOLX", "HON", "HPE", "HPQ", "HRL", "HSIC", "HST",
    "HSY", "HUBB", "HUM", "HWM", "IBM", "ICE", "IDXX", "IEX", "IFF", "INCY",
    "INTC", "INTU", "INVH", "IP", "IPG", "IQV", "IR", "IRM", "ISRG", "IT",
    "ITW", "IVZ", "J", "JBHT", "JBL", "JCI", "JKHY", "JNJ", "JNPR", "JPM",
    "K", "KDP", "KEY", "KEYS", "KHC", "KIM", "KKR", "KLAC", "KMB", "KMI",
    "KMX", "KO", "KR", "KVUE", "L", "LDOS", "LEN", "LH", "LHX", "LIN",
    "LKQ", "LLY", "LMT", "LNT", "LOW", "LRCX", "LULU", "LUV", "LVS", "LW",
    "LYB", "LYV", "MA", "MAA", "MAR", "MAS", "MCD", "MCHP", "MCK", "MCO",
    "MDLZ", "MDT", "MELI", "MET", "META", "MGM", "MHK", "MKC", "MKTX", "MLM",
    "MMC", "MMM", "MNST", "MO", "MOH", "MOS", "MPC", "MPWR", "MRK", "MRNA",
    "MRO", "MRVL", "MS", "MSCI", "MSFT", "MSI", "MTB", "MTCH", "MTD", "MU",
    "NCLH", "NDAQ", "NDSN", "NEE", "NEM", "NFLX", "NI", "NKE", "NOC", "NOW",
    "NRG", "NSC", "NTAP", "NTRS", "NUE", "NVDA", "NVR", "NWS", "NWSA", "NXPI",
    "O", "ODFL", "OKE", "OMC", "ON", "ORCL", "ORLY", "OTIS", "OXY", "PANW",
    "PARA", "PAYC", "PAYX", "PCAR", "PCG", "PDD", "PEG", "PEP", "PFE", "PFG",
    "PG", "PGR", "PH", "PHM", "PKG", "PLD", "PLTR", "PM", "PNC", "PNR",
    "PNW", "PODD", "POOL", "PPG", "PPL", "PRU", "PSA", "PSX", "PTC", "PWR",
    "PYPL", "QCOM", "QRVO", "RCL", "REG", "REGN", "RF", "RJF", "RL", "RMD",
    "ROK", "ROL", "ROP", "ROST", "RSG", "RTX", "RVTY", "SBAC", "SBUX", "SCHW",
    "SHW", "SJM", "SLB", "SMCI", "SNA", "SNPS", "SO", "SOLV", "SPG", "SPGI",
    "SRE", "STE", "STLD", "STT", "STX", "STZ", "SW", "SWK", "SWKS", "SYF",
    "SYK", "SYY", "T", "TAP", "TDG", "TDY", "TEAM", "TECH", "TEL", "TER",
    "TFC", "TFX", "TGT", "TJX", "TMO", "TMUS", "TPR", "TRGP", "TRMB", "TROW",
    "TRV", "TSCO", "TSLA", "TSM", "TSN", "TT", "TTD", "TTWO", "TXN", "TXT",
    "TYL", "UAL", "UBER", "UDR", "UHS", "ULTA", "UNH", "UNP", "UPS", "URI",
    "USB", "V", "VICI", "VLO", "VLTO", "VMC", "VRSK", "VRSN", "VRTX", "VST",
    "VTR", "VTRS", "VZ", "WAB", "WAT", "WBA", "WBD", "WDAY", "WDC", "WEC",
    "WELL", "WFC", "WM", "WMB", "WMT", "WRB", "WST", "WTW", "WY", "WYNN",
    "XEL", "XOM", "XYL", "YUM", "ZBH", "ZBRA", "ZS", "ZTS",
)

SP500_AND_NASDAQ100_US_UNIVERSE: tuple[str, ...] = tuple(
    dict.fromkeys(sym.strip().upper() for sym in _RAW_SP500_AND_NASDAQ100_US_UNIVERSE if sym.strip())
)

STABLECOIN_AND_EXCLUDED_CRYPTO: frozenset[str] = frozenset(
    {
        "USDCUSDT",
        "FDUSDUSDT",
        "TUSDUSDT",
        "USDPUSDT",
        "DAIUSDT",
        "EURUSDT",
        "BUSDUSDT",
        "AEURUSDT",
        "USD1USDT",
        "USDEUSDT",
        "PYUSDUSDT",
        "XUSDUSDT",
        "RLUSDUSDT",
        "USDTUSDT",
        "USTCUSDT",
    }
)

EXCLUDED_CRYPTO_LEVERAGED_SUFFIXES: tuple[str, ...] = (
    "UPUSDT",
    "DOWNUSDT",
    "BULLUSDT",
    "BEARUSDT",
)

# Genuine crypto assets ending in BUSDT that must never be filtered out.
GENUINE_CRYPTO_BUSDT_ALLOWLIST: frozenset[str] = frozenset(
    {
        "BNBUSDT",
        "ARBUSDT",
        "SHIBUSDT",
        "BOBUSDT",
        "VIBUSDT",
        "MOBUSDT",
    }
)

# Explicit tokenized stock/ETF pairs (including leveraged ETFs and non-S&P500 tickers).
TOKENIZED_EQUITY_CRYPTO_SYMBOLS: frozenset[str] = frozenset(
    {
        "NVDABUSDT",
        "SOXLBUSDT",
        "SOXSBUSDT",
        "TSLABUSDT",
        "AAPLBUSDT",
        "COINBUSDT",
        "SPYBUSDT",
        "QQQBUSDT",
        "IWMBUSDT",
        "TQQQBUSDT",
        "SQQQBUSDT",
        "AMZNBUSDT",
        "MSFTBUSDT",
        "METABUSDT",
        "GOOGLBUSDT",
        "GOOGBUSDT",
        "MSTRBUSDT",
        "PLTRBUSDT",
        "AMDBUSDT",
        "INTCBUSDT",
        "NFLXBUSDT",
        "HOODBUSDT",
        "CRCLBUSDT",
        "GLDBUSDT",
        "SLVBUSDT",
        "TSMBUSDT",
        "ARMBUSDT",
        "BABABUSDT",
    }
)

_US_EQUITY_TICKER_SET: frozenset[str] = frozenset(
    sym.replace("-", "")
    for sym in SP500_AND_NASDAQ100_US_UNIVERSE
    if len(sym.replace("-", "")) >= 3
)


def get_us_baseline_universe() -> list[str]:
    """Return a deduplicated list of S&P 500 + Nasdaq 100 US tickers."""
    return list(SP500_AND_NASDAQ100_US_UNIVERSE)


def is_tokenized_equity_crypto_symbol(symbol: str) -> bool:
    """Return True if symbol is a tokenized/synthetic equity or ETF pair (e.g. NVDABUSDT, SOXLBUSDT)."""
    sym = str(symbol or "").strip().upper()
    if not sym or sym in GENUINE_CRYPTO_BUSDT_ALLOWLIST:
        return False
    if sym in TOKENIZED_EQUITY_CRYPTO_SYMBOLS:
        return True
    if sym.endswith("BUSDT"):
        stem = sym[:-5]
        if len(stem) >= 3 and stem in _US_EQUITY_TICKER_SET:
            return True
    return False


def is_excluded_crypto_symbol(symbol: str) -> bool:
    """Return True if symbol is not an eligible spot USDT pair."""
    sym = str(symbol or "").strip().upper()
    if not sym or not sym.endswith("USDT"):
        return True
    if sym in STABLECOIN_AND_EXCLUDED_CRYPTO:
        return True
    if is_tokenized_equity_crypto_symbol(sym):
        return True
    return sym.endswith(EXCLUDED_CRYPTO_LEVERAGED_SUFFIXES)
