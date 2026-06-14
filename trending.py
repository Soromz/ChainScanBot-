"""
Trending narrative fetcher using CoinGecko's free public API.
Finds the hottest emerging sector by 24h market-cap change, then
surfaces the top coins in that category as "smart wallet buys".
"""

import asyncio
import aiohttp
from typing import Any

COINGECKO_CATEGORIES = "https://api.coingecko.com/api/v3/coins/categories"
COINGECKO_MARKETS = "https://api.coingecko.com/api/v3/coins/markets"
COINGECKO_TRENDING = "https://api.coingecko.com/api/v3/search/trending"

# Categories to skip — not interesting as "narratives"
_SKIP = {
    "stablecoins", "bridged-stablecoins", "wrapped-tokens", "wrapped-stablecoins",
    "ethereum-ecosystem", "binance-smart-chain", "layer-0", "layer-1",
    "layer-2", "layer-3", "governance", "centralized-exchange-token-cex",
    "yield-farming", "liquid-staking-tokens", "index-funds", "defi-index",
}


async def _get(session: aiohttp.ClientSession, url: str, **kwargs) -> Any:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10), **kwargs) as r:
            if r.status == 200:
                return await r.json()
    except Exception:
        pass
    return {}


async def fetch_trending_narrative() -> dict[str, Any]:
    """
    Returns a dict with keys:
      narrative    – human-readable category name, e.g. "AI Tokens"
      tokens       – list of up to 5 symbol strings, e.g. ["RENDER", "TAO", "AKT"]
      buys_24h     – int proxy for smart-wallet activity (coins with +24h change)
      change_24h   – float market-cap % change for the narrative
    """
    async with aiohttp.ClientSession() as session:
        cats_task = _get(session, COINGECKO_CATEGORIES,
                         params={"order": "market_cap_change_24h_desc"})
        trending_task = _get(session, COINGECKO_TRENDING)
        cats_data, trending_data = await asyncio.gather(cats_task, trending_task)

    # ── Pick the best narrative ────────────────────────────────────────────────
    top_category: dict = {}
    for cat in cats_data if isinstance(cats_data, list) else []:
        cid = cat.get("id", "")
        change = cat.get("market_cap_change_24h") or 0
        if change <= 0:
            continue
        if any(skip in cid for skip in _SKIP):
            continue
        # Prefer something with recognisable sector vocabulary
        top_category = cat
        break

    if not top_category:
        return {}

    narrative_name: str = top_category.get("name", "Unknown")
    narrative_id: str = top_category.get("id", "")
    change_24h: float = top_category.get("market_cap_change_24h", 0)

    # ── Fetch top coins in that category ──────────────────────────────────────
    async with aiohttp.ClientSession() as session:
        coins_data = await _get(session, COINGECKO_MARKETS, params={
            "vs_currency": "usd",
            "category": narrative_id,
            "order": "volume_desc",
            "per_page": 10,
            "page": 1,
        })

    coins: list[dict] = coins_data if isinstance(coins_data, list) else []

    # Tokens to highlight — top 3 by volume
    tokens = [c["symbol"].upper() for c in coins[:3] if c.get("symbol")]

    # Proxy for smart-wallet buy count: coins in category with positive 24h move
    buys_24h = sum(
        1 for c in coins
        if (c.get("price_change_percentage_24h") or 0) > 0
    )

    # Also blend in any trending coins that overlap with this category
    trending_symbols = set()
    for item in (trending_data.get("coins") or []):
        sym = item.get("item", {}).get("symbol", "").upper()
        if sym:
            trending_symbols.add(sym)

    # Boost count slightly if trending coins overlap
    overlap = sum(1 for t in tokens if t in trending_symbols)
    buys_24h = max(buys_24h, overlap * 3)

    return {
        "narrative": narrative_name,
        "tokens": tokens,
        "buys_24h": buys_24h,
        "change_24h": change_24h,
    }
