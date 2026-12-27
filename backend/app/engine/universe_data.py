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

# Self-contained U2_EXPANDED_ATR2 US equity universe (722 verified active NYSE/Nasdaq tickers:
# S&P 500 + Nasdaq 100 + Russell 1000 / MidCap liquid cohort; promoted in v0.10.0 OB-05).
_RAW_U2_EXPANDED_ATR2_US_UNIVERSE: tuple[str, ...] = (
    "AA", "AAPL", "ABBV", "ABNB", "ABT", "ACGL", "ACHC", "ACHR", "ACLS", "ACN",
    "ADBE", "ADC", "ADI", "ADM", "ADP", "ADSK", "AEE", "AEO", "AEP", "AES",
    "AFL", "AFRM", "AGCO", "AIG", "AIZ", "AJG", "AKAM", "ALAB", "ALB", "ALGN",
    "ALHC", "ALL", "ALLE", "ALLY", "ALNY", "ALSN", "AMAT", "AMCR", "AMD", "AME",
    "AMGN", "AMP", "AMT", "AMZN", "ANET", "ANF", "ANSS", "AON", "AOS", "APA",
    "APD", "APH", "APP", "APTV", "AR", "ARCO", "ARE", "ARES", "ARM", "ASML",
    "ASTS", "ATI", "ATO", "AVAV", "AVB", "AVGO", "AVY", "AWK", "AXON", "AXP",
    "AZN", "AZO", "AZTA", "BA", "BAC", "BALL", "BAM", "BAX", "BBY", "BDX",
    "BE", "BEN", "BF-B", "BFH", "BG", "BIIB", "BILL", "BIO", "BIRK", "BJ",
    "BKNG", "BKR", "BLDR", "BLK", "BMBL", "BMRN", "BMY", "BOKF", "BR", "BRK-B",
    "BRKR", "BRO", "BROS", "BSX", "BWA", "BX", "BXP", "C", "CAG", "CAH",
    "CARR", "CASY", "CAT", "CAVA", "CB", "CBOE", "CBRE", "CC", "CCEP", "CCI",
    "CCL", "CDNS", "CDW", "CE", "CEG", "CENX", "CF", "CFG", "CFR", "CG",
    "CHD", "CHRD", "CHRW", "CHTR", "CI", "CINF", "CL", "CLS", "CLX", "CMC",
    "CMCSA", "CME", "CMG", "CMI", "CMS", "CNC", "CNH", "CNP", "COF", "COHR",
    "COIN", "COLD", "COO", "COP", "COR", "COST", "CPAY", "CPB", "CPRT", "CPT",
    "CRDO", "CRL", "CRM", "CROX", "CRS", "CRUS", "CRWD", "CSCO", "CSGP", "CSX",
    "CTAS", "CTSH", "CTVA", "CUBE", "CVS", "CVX", "CW", "CYH", "CZR", "D",
    "DAL", "DASH", "DCI", "DD", "DDOG", "DE", "DECK", "DELL", "DG", "DGX",
    "DHI", "DHR", "DINO", "DIS", "DLR", "DLTR", "DOC", "DOCS", "DOCU", "DOV",
    "DOW", "DPZ", "DRI", "DRS", "DT", "DTE", "DUK", "DUOL", "DVA", "DVN",
    "DXCM", "DY", "EA", "EAT", "EBAY", "ECL", "ED", "EFX", "EG", "EGP",
    "EIX", "EL", "ELV", "EME", "EMN", "EMR", "ENPH", "ENSG", "EOG", "EPAM",
    "EQIX", "EQR", "EQT", "ERIE", "ES", "ESS", "ESTC", "ETN", "ETR", "EVR",
    "EVRG", "EW", "EWBC", "EXC", "EXEL", "EXP", "EXPD", "EXPE", "EXR", "F",
    "FANG", "FAST", "FCX", "FDS", "FDX", "FE", "FFIN", "FFIV", "FHN", "FICO",
    "FIS", "FITB", "FIVE", "FIX", "FLEX", "FMC", "FN", "FOX", "FOXA", "FR",
    "FRT", "FSLR", "FTNT", "FTV", "FWONK", "GAP", "GBCI", "GD", "GDDY", "GE",
    "GEHC", "GEN", "GEV", "GFS", "GGG", "GILD", "GIS", "GL", "GLW", "GM",
    "GMED", "GNRC", "GOOG", "GOOGL", "GPC", "GPN", "GRMN", "GS", "GTLB", "GWW",
    "HAE", "HAL", "HALO", "HAS", "HBAN", "HCA", "HD", "HEI", "HIG", "HII",
    "HIMS", "HLI", "HLT", "HON", "HOOD", "HPE", "HPQ", "HRL", "HSIC", "HST",
    "HSY", "HUBB", "HUBS", "HUM", "HUN", "HWM", "IBKR", "IBM", "ICE", "ICLR",
    "IDXX", "IESC", "IEX", "IFF", "INCY", "INSP", "INTC", "INTU", "INVH", "IONS",
    "IOT", "IP", "IQV", "IR", "IRM", "ISRG", "IT", "ITT", "ITW", "IVZ",
    "J", "JBHT", "JBL", "JCI", "JEF", "JKHY", "JNJ", "JOBY", "JPM", "KBH",
    "KDP", "KEY", "KEYS", "KHC", "KIM", "KKR", "KLAC", "KMB", "KMI", "KMX",
    "KNSL", "KNX", "KO", "KR", "KRYS", "KTOS", "KVUE", "L", "LAC", "LAZ",
    "LDOS", "LECO", "LEN", "LH", "LHX", "LIF", "LII", "LIN", "LITE", "LKQ",
    "LLY", "LMAT", "LMT", "LNT", "LNTH", "LOW", "LPLA", "LRCX", "LSCC", "LSTR",
    "LULU", "LUV", "LVS", "LW", "LYB", "LYV", "MA", "MAA", "MAR", "MAS",
    "MATX", "MC", "MCD", "MCHP", "MCK", "MCO", "MDB", "MDLZ", "MDT", "MEDP",
    "MELI", "MET", "META", "MGM", "MHK", "MKC", "MKSI", "MKTX", "MLM", "MMM",
    "MMSI", "MNST", "MO", "MOH", "MOS", "MP", "MPC", "MPWR", "MRK", "MRNA",
    "MRVL", "MS", "MSCI", "MSFT", "MSI", "MSTR", "MTB", "MTCH", "MTD", "MTDR",
    "MTH", "MTZ", "MU", "MUSA", "NBIX", "NCLH", "NDAQ", "NDSN", "NEE", "NEM",
    "NET", "NFLX", "NI", "NKE", "NNN", "NOC", "NOW", "NRG", "NSC", "NTAP",
    "NTNX", "NTRS", "NUE", "NVDA", "NVR", "NVST", "NWS", "NWSA", "NXPI", "NXT",
    "O", "ODFL", "OHI", "OKE", "OKTA", "OLLI", "OLN", "OMC", "ON", "ONON",
    "ONTO", "ORCL", "ORLY", "OSCR", "OSK", "OTIS", "OWL", "OXY", "PANW", "PARA",
    "PARR", "PATH", "PAYC", "PAYX", "PB", "PBF", "PCAR", "PCG", "PCVX", "PDD",
    "PEG", "PEN", "PEP", "PFE", "PFG", "PG", "PGR", "PH", "PHM", "PIPR",
    "PKG", "PL", "PLD", "PLNT", "PLTR", "PM", "PNC", "PNFP", "PNR", "PNTG",
    "PNW", "PODD", "POOL", "PPG", "PPL", "PR", "PRIM", "PRU", "PSA", "PSX",
    "PTC", "PWR", "PYPL", "QCOM", "QLYS", "QRVO", "RARE", "RBC", "RBLX", "RCL",
    "REG", "REGN", "REXR", "RF", "RGEN", "RH", "RJF", "RKLB", "RL", "RMBS",
    "RMD", "RNR", "ROK", "ROL", "ROP", "ROST", "RPD", "RRC", "RS", "RSG",
    "RTX", "RUN", "RVTY", "RXO", "RYAN", "S", "SAIA", "SANM", "SBAC", "SBUX",
    "SCHW", "SF", "SFM", "SHAK", "SHOP", "SHW", "SITE", "SJM", "SLAB", "SLB",
    "SM", "SMCI", "SNA", "SNDR", "SNOW", "SNPS", "SO", "SOFI", "SOLV", "SPG",
    "SPGI", "SPOT", "SQM", "SRE", "SRPT", "STAG", "STE", "STLD", "STRL", "STT",
    "STX", "STZ", "SW", "SWK", "SWKS", "SYF", "SYK", "SYY", "T", "TAP",
    "TDG", "TDY", "TEAM", "TECH", "TEL", "TENB", "TER", "TFC", "TFX", "TGT",
    "THC", "TJX", "TLN", "TMO", "TMUS", "TNDM", "TOL", "TOST", "TPG", "TPR",
    "TRGP", "TRMB", "TROW", "TRV", "TSCO", "TSLA", "TSM", "TSN", "TT", "TTC",
    "TTD", "TTWO", "TWLO", "TXN", "TXRH", "TXT", "TYL", "UAA", "UAL", "UBER",
    "UDR", "UHS", "ULTA", "UMBF", "UNH", "UNP", "UPS", "UPST", "URBN", "URI",
    "USB", "UTHR", "V", "VEEV", "VICI", "VLO", "VLTO", "VMC", "VRNS", "VRSK",
    "VRSN", "VRT", "VRTX", "VST", "VTR", "VTRS", "VZ", "WAB", "WAL", "WAT",
    "WBD", "WDAY", "WDC", "WEC", "WELL", "WFC", "WING", "WLK", "WM", "WMB",
    "WMT", "WOLF", "WRB", "WSM", "WSO", "WST", "WTFC", "WTW", "WWD", "WY",
    "WYNN", "XEL", "XOM", "XPO", "XYL", "YUM", "YUMC", "ZBH", "ZBRA", "ZION",
    "ZS", "ZTS",
)

U2_EXPANDED_ATR2_US_UNIVERSE: tuple[str, ...] = tuple(
    sorted(dict.fromkeys(sym.strip().upper() for sym in _RAW_U2_EXPANDED_ATR2_US_UNIVERSE if sym.strip()))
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


def get_u2_expanded_universe() -> list[str]:
    """Return the deduplicated sorted U2_EXPANDED_ATR2 universe (722 liquid US equities)."""
    return list(U2_EXPANDED_ATR2_US_UNIVERSE)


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
