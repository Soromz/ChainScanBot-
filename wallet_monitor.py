"""
Smart wallet monitoring engine.
Polls Ethereum (Etherscan) and Solana (RPC) every 60 s and fires
Telegram alerts for buys, sells, transfers, and new positions.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any
import config

import aiohttp

logger = logging.getLogger(__name__)

DATA_FILE = Path(__file__).parent / "data" / "watches.json"
ETHERSCAN_API = "https://api.etherscan.io/api"
SOLANA_RPC = "https://api.mainnet-beta.solana.com"
POLL_INTERVAL = 60  # seconds

# Known DEX router addresses (lowercase) for buy/sell classification
DEX_ROUTERS = {
    "0x7a250d5630b4cf539739df2c5dacb4c659f2488d",  # Uniswap v2
    "0xe592427a0aece92de3edee1f18e0157c05861564",  # Uniswap v3
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45",  # Uniswap Universal
    "0x1111111254fb6c44bac0bed2854e76f90643097d",  # 1inch v4
    "0x1111111254eeb25477b68fb85ed929f73a960582",  # 1inch v5
    "0xdef1c0ded9bec7f1a1670819833240f027b25eff",  # 0x Proxy
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad",  # Uniswap Universal v2
}


class WalletMonitor:
    def __init__(self):
        self._watches: dict[str, dict[str, dict]] = {}
        DATA_FILE.parent.mkdir(exist_ok=True)
        self._load()

    # ── Persistence ────────────────────────────────────────────────────────────

    def _load(self) -> None:
        if DATA_FILE.exists():
            try:
                self._watches = json.loads(DATA_FILE.read_text())
            except Exception:
                self._watches = {}

    def _save(self) -> None:
        DATA_FILE.write_text(json.dumps(self._watches, indent=2))

    # ── Public API ─────────────────────────────────────────────────────────────

    def add_watch(self, user_id: int, address: str, chain: str) -> bool:
        """Add or refresh a watch. Returns True if it was a new entry."""
        uid = str(user_id)
        norm = address.lower() if chain == "ethereum" else address
        if uid not in self._watches:
            self._watches[uid] = {}
        is_new = norm not in self._watches[uid]
        self._watches[uid][norm] = {"chain": chain, "last_tx": None, "last_sig": None}
        self._save()
        return is_new

    def remove_watch(self, user_id: int, address: str) -> bool:
        """Remove a watch. Returns True if something was removed."""
        uid = str(user_id)
        bucket = self._watches.get(uid, {})
        for key in [address.lower(), address]:
            if key in bucket:
                del bucket[key]
                self._save()
                return True
        return False

    def list_watches(self, user_id: int) -> list[tuple[str, str]]:
        uid = str(user_id)
        return [
            (addr, state["chain"])
            for addr, state in self._watches.get(uid, {}).items()
        ]

    # ── Polling loop ───────────────────────────────────────────────────────────

    async def start(self, app: Any) -> None:
        asyncio.create_task(self._poll_loop(app))

    async def _poll_loop(self, app: Any) -> None:
        while True:
            await asyncio.sleep(POLL_INTERVAL)
            for uid, wallets in list(self._watches.items()):
                for address, state in list(wallets.items()):
                    try:
                        if state["chain"] == "ethereum":
                            await self._check_eth(app, int(uid), address, state)
                        else:
                            await self._check_sol(app, int(uid), address, state)
                    except Exception as e:
                        logger.error("Monitor error %s: %s", address, e)

    # ── Ethereum ───────────────────────────────────────────────────────────────

    async def _check_eth(
        self, app: Any, user_id: int, address: str, state: dict
    ) -> None:
        api_key = config.ETHERSCAN_API_KEY or None

        base: dict = {"address": address, "sort": "desc", "page": 1, "offset": 20}
        if api_key:
            base["apikey"] = api_key

        async with aiohttp.ClientSession() as session:
            async def etherscan(action: str) -> list:
                params = {**base, "module": "account", "action": action}
                try:
                    async with session.get(
                        ETHERSCAN_API,
                        params=params,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ) as r:
                        data = await r.json()
                        result = data.get("result")
                        return result if isinstance(result, list) else []
                except Exception:
                    return []

            txns, toks = await asyncio.gather(
                etherscan("txlist"), etherscan("tokentx")
            )

        last_tx: str | None = state.get("last_tx")

        # First poll: initialise cursor, no alerts
        if last_tx is None:
            state["last_tx"] = txns[0]["hash"] if txns else ""
            self._save()
            return

        alerts: list[str] = []
        short = f"`{address[:6]}...{address[-4:]}`"

        # ── ETH transfers ──────────────────────────────────────────────────────
        for tx in txns:
            if tx["hash"] == last_tx:
                break
            val = int(tx.get("value", 0))
            if val <= 0:
                continue
            eth = val / 10**18
            is_in = tx["to"].lower() == address
            icon = "📥" if is_in else "📤"
            direction = "RECEIVED" if is_in else "SENT"
            alerts.append(
                f"🔄 *TRANSFER*\n"
                f"Wallet: {short}\n"
                f"{icon} {direction}: `{eth:.4f} ETH`\n"
                f"[View on Etherscan](https://etherscan.io/tx/{tx['hash']})"
            )

        # ── ERC-20 token activity ──────────────────────────────────────────────
        seen: set[str] = set()
        for tx in toks:
            if tx["hash"] == last_tx:
                break
            if tx["hash"] in seen:
                continue
            seen.add(tx["hash"])

            symbol = tx.get("tokenSymbol", "?")
            decimals = int(tx.get("tokenDecimal", 18))
            amount = int(tx.get("value", 0)) / 10**decimals
            is_in = tx["to"].lower() == address
            counterparty = (tx["from"] if is_in else tx["to"]).lower()
            link = f"[View Tx](https://etherscan.io/tx/{tx['hash']})"

            if counterparty in DEX_ROUTERS:
                if is_in:
                    alerts.append(
                        f"🟢 *BUY DETECTED*\n"
                        f"Wallet: {short}\n"
                        f"Token: *{symbol}*\n"
                        f"Amount: `{amount:,.4f}`\n"
                        f"{link}"
                    )
                else:
                    alerts.append(
                        f"🔴 *SELL DETECTED*\n"
                        f"Wallet: {short}\n"
                        f"Token: *{symbol}*\n"
                        f"Amount: `{amount:,.4f}`\n"
                        f"{link}"
                    )
            else:
                icon = "📥" if is_in else "📤"
                alerts.append(
                    f"🔄 *TOKEN TRANSFER*\n"
                    f"Wallet: {short}\n"
                    f"{icon} *{symbol}*: `{amount:,.4f}`\n"
                    f"{link}"
                )

        # Update cursor
        if txns:
            state["last_tx"] = txns[0]["hash"]
            self._save()

        for msg in alerts[:5]:  # cap to avoid spam bursts
            await app.bot.send_message(
                user_id, msg, parse_mode="Markdown", disable_web_page_preview=True
            )

    # ── Solana ─────────────────────────────────────────────────────────────────

    async def _check_sol(
        self, app: Any, user_id: int, address: str, state: dict
    ) -> None:
        params: dict = {"limit": 10}
        if state.get("last_sig"):
            params["until"] = state["last_sig"]

        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [address, params],
        }

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(
                    SOLANA_RPC,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as r:
                    data = await r.json()
            except Exception:
                return

        sigs: list = data.get("result") or []

        # First poll: initialise cursor, no alerts
        if state.get("last_sig") is None:
            state["last_sig"] = sigs[0]["signature"] if sigs else ""
            self._save()
            return

        if not sigs:
            return

        short = f"`{address[:4]}...{address[-4:]}`"
        for sig_info in reversed(sigs[:5]):
            sig = sig_info["signature"]
            err = sig_info.get("err")
            status = "❌ Failed" if err else "✅ Confirmed"
            await app.bot.send_message(
                user_id,
                f"⚡ *SOL ACTIVITY*\n"
                f"Wallet: {short}\n"
                f"Status: {status}\n"
                f"[View on Solscan](https://solscan.io/tx/{sig})",
                parse_mode="Markdown",
                disable_web_page_preview=True,
            )

        state["last_sig"] = sigs[0]["signature"]
        self._save()
