"""
Macro market signals engine.
Fetches Fear & Greed Index, BTC dominance, global market cap,
BTC/ETH prices, news sentiment, and produces a macro bias signal.
"""

import asyncio
import aiohttp
from typing import Any

import config

FEAR_GREED_API = "https://api.alternative.me/fng/?limit=1"
COINGECKO_GLOBAL = "https://api.coingecko.com/api/v3/global"
COINGECKO_PRICES = (
    "https://api.coingecko.com/api/v3/simple/price"
    "?ids=bitcoin,ethereum&vs_currencies=usd&include_24hr_change=true"
)
NEWS_API_URL = "https://newsapi.org/v2/everything"

BULLISH_KEYWORDS = ["adoption", "growth", "etf", "surge", "rate cut", "bullish", "ath", "rally"]
BEARISH_KEYWORDS = ["crash", "ban", "hike", "inflation", "recession", "hack", "lawsuit", "selloff"]


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get(session: aiohttp.ClientSession, url: str, **kwargs) -> Any:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10), **kwargs) as r:
            if r.status == 200:
                return await r.json()
    except Exception:
        pass
    return {}


# ── News sentiment ─────────────────────────────────────────────────────────────

async def get_news_sentiment(session: aiohttp.ClientSession) -> int:
    """
    Score crypto/macro headlines: +1 per bullish keyword, -1 per bearish.
    Returns 0 if NEWS_API_KEY is not configured.
    """
    if not config.NEWS_API_KEY:
        return 0

    data = await _get(session, NEWS_API_URL, params={
        "q": "bitcoin OR inflation OR fed OR crypto",
        "sortBy": "publishedAt",
        "pageSize": 10,
        "apiKey": config.NEWS_API_KEY,
    })

    score = 0
    for article in data.get("articles", [])[:10]:
        title = (article.get("title") or "").lower()
        for word in BULLISH_KEYWORDS:
            if word in title:
                score += 1
        for word in BEARISH_KEYWORDS:
            if word in title:
                score -= 1
    return score


# ── Risk environment ───────────────────────────────────────────────────────────

def get_risk_environment(btc_dominance: float | None) -> str:
    """
    Derive risk environment from BTC dominance.
    High dominance = flight to safety (risk-off).
    Low dominance  = altcoin appetite (risk-on).
    Replace with DXY / SP500 API when available.
    """
    if btc_dominance is None:
        return "neutral"
    if btc_dominance > 55:
        return "risk_off"
    if btc_dominance < 45:
        return "risk_on"
    return "neutral"


# ── Macro bias ─────────────────────────────────────────────────────────────────

def get_macro_bias(sentiment_score: int, risk_env: str) -> dict[str, Any]:
    bias_score = 0

    if sentiment_score > 3:
        bias_score += 1
    elif sentiment_score < -3:
        bias_score -= 1

    if risk_env == "risk_on":
        bias_score += 1
    elif risk_env == "risk_off":
        bias_score -= 1

    if bias_score >= 2:
        bias = "🟢 RISK-ON (Bullish)"
    elif bias_score <= -2:
        bias = "🔴 RISK-OFF (Bearish)"
    else:
        bias = "⚪ NEUTRAL (Wait)"

    return {
        "bias": bias,
        "bias_score": bias_score,
        "risk_env": risk_env,
        "sentiment": sentiment_score,
    }


# ── Main snapshot ──────────────────────────────────────────────────────────────

async def fetch_macro_snapshot() -> dict[str, Any]:
    async with aiohttp.ClientSession() as session:
        fg_data, global_data, price_data, sentiment_score = await asyncio.gather(
            _get(session, FEAR_GREED_API),
            _get(session, COINGECKO_GLOBAL),
            _get(session, COINGECKO_PRICES),
            get_news_sentiment(session),
        )

    result: dict[str, Any] = {}

    # Fear & Greed
    try:
        fg = fg_data["data"][0]
        result["fg_value"] = int(fg["value"])
        result["fg_label"] = fg["value_classification"]
    except Exception:
        pass

    # Global market
    btc_dominance = None
    try:
        gdata = global_data.get("data", {})
        mcap = gdata.get("total_market_cap", {}).get("usd", 0)
        result["total_mcap"] = mcap / 1e12
        result["mcap_change_24h"] = gdata.get("market_cap_change_percentage_24h_usd", 0)
        btc_dominance = gdata.get("market_cap_percentage", {}).get("btc")
        result["btc_dominance"] = btc_dominance
        result["eth_dominance"] = gdata.get("market_cap_percentage", {}).get("eth", 0)
    except Exception:
        pass

    # BTC / ETH prices
    try:
        btc = price_data.get("bitcoin", {})
        result["btc_price"] = btc.get("usd", 0)
        result["btc_change_24h"] = btc.get("usd_24h_change", 0)
    except Exception:
        pass

    try:
        eth = price_data.get("ethereum", {})
        result["eth_price"] = eth.get("usd", 0)
        result["eth_change_24h"] = eth.get("usd_24h_change", 0)
    except Exception:
        pass

    # Macro bias
    risk_env = get_risk_environment(btc_dominance)
    bias = get_macro_bias(sentiment_score, risk_env)
    result.update(bias)
    result["news_api_active"] = bool(config.NEWS_API_KEY)

    return result


# ── Formatter ──────────────────────────────────────────────────────────────────

def format_macro(data: dict[str, Any]) -> str:
    if not data:
        return "⚠️ Could not fetch macro data right now. Try again in a moment."

    def signed(v: float) -> str:
        return f"+{v:.1f}%" if v >= 0 else f"{v:.1f}%"

    def price_fmt(p: float) -> str:
        return f"${p:,.0f}" if p >= 1000 else f"${p:,.2f}"

    # Bias
    bias = data.get("bias", "⚪ NEUTRAL (Wait)")
    sentiment = data.get("sentiment", 0)
    risk_env = data.get("risk_env", "neutral")
    risk_label = {"risk_on": "Risk-On 🟢", "risk_off": "Risk-Off 🔴"}.get(risk_env, "Neutral ⚪")
    news_active = data.get("news_api_active", False)
    sentiment_line = (
        f"📰 News Sentiment: `{'+' if sentiment >= 0 else ''}{sentiment}`"
        if news_active else
        "📰 News Sentiment: _add NEWS\\_API\\_KEY for live data_"
    )

    # Fear & Greed
    fg_val = data.get("fg_value")
    fg_label = data.get("fg_label", "Unknown")
    if fg_val is not None:
        fg_emoji = "🟢" if fg_val >= 75 else ("🟡" if fg_val >= 55 else ("🟠" if fg_val >= 45 else "🔴"))
        fg_line = f"{fg_emoji} *Fear & Greed:* {fg_val}/100 — _{fg_label}_"
    else:
        fg_line = "Fear & Greed: N/A"

    # Market cap
    mcap = data.get("total_mcap")
    mcap_ch = data.get("mcap_change_24h", 0)
    mcap_line = f"🌍 *Total Market Cap:* ${mcap:.2f}T  ({signed(mcap_ch)})" if mcap else ""

    # Dominance
    btc_dom = data.get("btc_dominance")
    eth_dom = data.get("eth_dominance")
    dom_line = f"₿ *BTC Dom:* {btc_dom:.1f}%   Ξ *ETH Dom:* {eth_dom:.1f}%" if btc_dom and eth_dom else ""

    # Prices
    btc_p = data.get("btc_price")
    btc_ch = data.get("btc_change_24h", 0)
    eth_p = data.get("eth_price")
    eth_ch = data.get("eth_change_24h", 0)
    btc_line = f"₿ *BTC:* {price_fmt(btc_p)}  ({signed(btc_ch)})" if btc_p else ""
    eth_line = f"Ξ *ETH:* {price_fmt(eth_p)}  ({signed(eth_ch)})" if eth_p else ""

    lines = [
        "📊 *Macro Market Snapshot*",
        "",
        f"*Macro Bias: {bias}*",
        f"Market Environment: {risk_label}",
        sentiment_line,
        "",
        fg_line,
        "",
        mcap_line,
        dom_line,
        "",
        btc_line,
        eth_line,
        "",
        "⚡️ Data via CoinGecko · Alternative.me" + (" · NewsAPI" if news_active else ""),
    ]
    return "\n".join(ln for ln in lines if ln)
