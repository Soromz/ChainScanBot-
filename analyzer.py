"""
Security analysis logic for Ethereum and Solana addresses.
Uses free public APIs: Etherscan, GoPlus, Solana RPC, RugCheck.
"""

import re
import aiohttp
import asyncio
from typing import Any
import config

ETH_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
SOL_ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

ETHERSCAN_API = "https://api.etherscan.io/api"
GOPLUS_ETH_API = "https://api.gopluslabs.io/api/v1/token_security/1"
GOPLUS_SOL_API = "https://api.gopluslabs.io/api/v1/solana/token_security"
SOLANA_RPC = "https://api.mainnet-beta.solana.com"
RUGCHECK_API = "https://api.rugcheck.xyz/v1/tokens/{}/report/summary"


def detect_chain(address: str) -> str | None:
    if ETH_ADDRESS_RE.match(address):
        return "ethereum"
    if SOL_ADDRESS_RE.match(address):
        return "solana"
    return None


async def fetch_json(session: aiohttp.ClientSession, url: str, **kwargs) -> dict:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10), **kwargs) as resp:
            if resp.status == 200:
                return await resp.json(content_type=None)
    except Exception:
        pass
    return {}


async def fetch_post_json(session: aiohttp.ClientSession, url: str, payload: dict) -> dict:
    try:
        async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status == 200:
                return await resp.json(content_type=None)
    except Exception:
        pass
    return {}


# ─── Ethereum ────────────────────────────────────────────────────────────────

async def analyze_ethereum(address: str) -> dict[str, Any]:
    async with aiohttp.ClientSession() as session:
        goplus_task = fetch_json(
            session,
            GOPLUS_ETH_API,
            params={"contract_addresses": address},
        )
        etherscan_task = fetch_json(
            session,
            ETHERSCAN_API,
            params={
                "module": "contract",
                "action": "getsourcecode",
                "address": address,
            },
        )
        etherscan_abi_task = fetch_json(
            session,
            ETHERSCAN_API,
            params={
                "module": "contract",
                "action": "getabi",
                "address": address,
            },
        )

        etherscan_key = config.ETHERSCAN_API_KEY or None
        balance_params: dict = {
            "module": "account",
            "action": "balance",
            "address": address,
            "tag": "latest",
        }
        if etherscan_key:
            balance_params["apikey"] = etherscan_key

        balance_task = fetch_json(session, ETHERSCAN_API, params=balance_params)

        goplus_data, etherscan_data, abi_data, balance_data = await asyncio.gather(
            goplus_task, etherscan_task, etherscan_abi_task, balance_task
        )

    # ETH balance (wei → ETH)
    eth_balance: float | None = None
    try:
        raw = balance_data.get("result")
        if raw and str(raw).isdigit():
            eth_balance = int(raw) / 10 ** 18
    except Exception:
        pass

    result: dict[str, Any] = {"chain": "Ethereum", "address": address}
    if eth_balance is not None:
        result["eth_balance"] = eth_balance
    risks: list[str] = []
    warnings: list[str] = []
    positives: list[str] = []

    # ── GoPlus token security
    token_info = {}
    gp_result = goplus_data.get("result", {})
    if isinstance(gp_result, dict):
        token_info = gp_result.get(address.lower(), {})

    if token_info:
        result["token_name"] = token_info.get("token_name", "Unknown")
        result["token_symbol"] = token_info.get("token_symbol", "Unknown")
        result["total_supply"] = token_info.get("total_supply", "Unknown")
        result["holder_count"] = token_info.get("holder_count", "Unknown")

        # Ownership
        if token_info.get("owner_address") in ("", "0x0000000000000000000000000000000000000000"):
            positives.append("Ownership renounced")
        else:
            owner = token_info.get("owner_address", "unknown")
            warnings.append(f"Owner: {owner[:10]}...")

        # Mint
        if token_info.get("can_take_back_ownership") == "1":
            risks.append("Owner can reclaim ownership (backdoor)")
        if token_info.get("hidden_owner") == "1":
            risks.append("Hidden owner detected")
        if token_info.get("selfdestruct") == "1":
            risks.append("Contract has self-destruct function")
        if token_info.get("external_call") == "1":
            warnings.append("External calls present (reentrancy risk)")

        # Trading
        if token_info.get("is_honeypot") == "1":
            risks.append("HONEYPOT: Cannot sell tokens")
        if token_info.get("buy_tax"):
            try:
                tax = float(token_info["buy_tax"]) * 100
                (risks if tax > 10 else warnings).append(f"Buy tax: {tax:.1f}%")
            except Exception:
                pass
        if token_info.get("sell_tax"):
            try:
                tax = float(token_info["sell_tax"]) * 100
                (risks if tax > 10 else warnings).append(f"Sell tax: {tax:.1f}%")
            except Exception:
                pass
        if token_info.get("is_mintable") == "1":
            risks.append("Token supply can be minted (inflation risk)")
        if token_info.get("transfer_pausable") == "1":
            risks.append("Transfers can be paused by owner")
        if token_info.get("trading_cooldown") == "1":
            warnings.append("Trading cooldown mechanism present")
        if token_info.get("is_blacklisted") == "1":
            warnings.append("Blacklist function exists (owner can block addresses)")
        if token_info.get("is_whitelisted") == "1":
            warnings.append("Whitelist function exists")
        if token_info.get("is_proxy") == "1":
            warnings.append("Proxy contract (logic can be upgraded)")

        # Liquidity
        dex_list = token_info.get("dex", [])
        if dex_list:
            dex_names = ", ".join(d.get("name", "?") for d in dex_list[:3])
            positives.append(f"Listed on DEX: {dex_names}")
        else:
            warnings.append("No DEX listing found")

        lp_holders = token_info.get("lp_holders", [])
        if lp_holders:
            top_lp = lp_holders[0]
            if top_lp.get("is_locked") == "1":
                positives.append("Liquidity locked")
            else:
                warnings.append("Liquidity not locked")

        top_holders = token_info.get("holders", [])
        if top_holders:
            top_pct = float(top_holders[0].get("percent", 0)) * 100
            if top_pct > 50:
                risks.append(f"Top holder owns {top_pct:.1f}% of supply (whale risk)")
            elif top_pct > 20:
                warnings.append(f"Top holder owns {top_pct:.1f}% of supply")

        # Source code
        if token_info.get("is_open_source") == "1":
            positives.append("Source code verified on Etherscan")
        else:
            risks.append("Source code NOT verified (unaudited contract)")

        if token_info.get("is_airdrop_scam") == "1":
            risks.append("Flagged as airdrop scam")

    else:
        # Fallback: Etherscan only
        src_result = etherscan_data.get("result", [])
        if isinstance(src_result, list) and src_result:
            src = src_result[0]
            if src.get("SourceCode"):
                positives.append("Source code verified on Etherscan")
                result["contract_name"] = src.get("ContractName", "Unknown")
                result["compiler"] = src.get("CompilerVersion", "Unknown")
                result["proxy"] = src.get("Proxy", "0")
                if src.get("Proxy") == "1":
                    warnings.append("Proxy contract — logic can be upgraded")
            else:
                risks.append("Source code NOT verified on Etherscan")
        else:
            warnings.append("Could not retrieve contract source (check address)")

        abi_result = abi_data.get("result", "")
        if abi_result and abi_result != "Contract source code not verified":
            positives.append("ABI available")

    result["risks"] = risks
    result["warnings"] = warnings
    result["positives"] = positives
    return result


# ─── Solana ───────────────────────────────────────────────────────────────────

async def analyze_solana(address: str) -> dict[str, Any]:
    async with aiohttp.ClientSession() as session:
        goplus_task = fetch_json(
            session,
            GOPLUS_SOL_API,
            params={"contract_addresses": address},
        )
        rpc_task = fetch_post_json(session, SOLANA_RPC, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getAccountInfo",
            "params": [address, {"encoding": "jsonParsed"}],
        })
        balance_task = fetch_post_json(session, SOLANA_RPC, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "getBalance",
            "params": [address],
        })
        rugcheck_task = fetch_json(session, RUGCHECK_API.format(address))

        goplus_data, rpc_data, balance_data, rugcheck_data = await asyncio.gather(
            goplus_task, rpc_task, balance_task, rugcheck_task
        )

    # SOL balance (lamports → SOL)
    sol_balance: float | None = None
    try:
        lamports = balance_data.get("result", {}).get("value")
        if lamports is not None:
            sol_balance = lamports / 10 ** 9
    except Exception:
        pass

    result: dict[str, Any] = {"chain": "Solana", "address": address}
    if sol_balance is not None:
        result["sol_balance"] = sol_balance
    risks: list[str] = []
    warnings: list[str] = []
    positives: list[str] = []

    # ── GoPlus token security
    token_info = {}
    gp_result = goplus_data.get("result", {})
    if isinstance(gp_result, dict):
        token_info = gp_result.get(address, {})

    if token_info:
        result["token_name"] = token_info.get("token_name", "Unknown")
        result["token_symbol"] = token_info.get("token_symbol", "Unknown")
        result["total_supply"] = token_info.get("total_supply", "Unknown")
        result["holder_count"] = token_info.get("holder_count", "Unknown")

        if token_info.get("mintable") == "1":
            risks.append("Mint authority active (supply can be inflated)")
        else:
            positives.append("Mint authority disabled (fixed supply)")

        if token_info.get("freezable") == "1":
            risks.append("Freeze authority active (tokens can be frozen)")
        else:
            positives.append("Freeze authority disabled")

        if token_info.get("can_freeze_account") == "1":
            risks.append("Owner can freeze individual accounts")

        if token_info.get("is_honeypot") == "1":
            risks.append("HONEYPOT: Cannot sell tokens")

        top_holders = token_info.get("top10HolderPercent")
        if top_holders:
            try:
                pct = float(top_holders) * 100
                if pct > 80:
                    risks.append(f"Top 10 holders control {pct:.1f}% of supply")
                elif pct > 60:
                    warnings.append(f"Top 10 holders control {pct:.1f}% of supply")
            except Exception:
                pass

        if token_info.get("is_true_token") == "1":
            positives.append("Verified as authentic token")

        lp_holders = token_info.get("lp_holders", [])
        if lp_holders:
            locked = any(h.get("is_locked") == "1" for h in lp_holders)
            if locked:
                positives.append("Liquidity locked")
            else:
                warnings.append("Liquidity not locked")

    # ── RugCheck.xyz
    if rugcheck_data:
        score = rugcheck_data.get("score")
        if score is not None:
            result["rugcheck_score"] = score
            if score > 500:
                risks.append(f"High rug risk score on RugCheck: {score}")
            elif score > 200:
                warnings.append(f"Moderate risk score on RugCheck: {score}")
            else:
                positives.append(f"Low risk score on RugCheck: {score}")

        rugs = rugcheck_data.get("risks", [])
        for r in rugs[:5]:
            level = r.get("level", "warn")
            name = r.get("name", "")
            if level in ("danger", "critical"):
                risks.append(f"RugCheck: {name}")
            else:
                warnings.append(f"RugCheck: {name}")

    # ── Solana RPC fallback
    rpc_value = rpc_data.get("result", {})
    if rpc_value and not token_info and not rugcheck_data:
        if rpc_value.get("value"):
            account = rpc_value["value"]
            parsed = account.get("data", {}).get("parsed", {})
            info = parsed.get("info", {})
            if info:
                result["token_name"] = "SPL Token"
                mint_auth = info.get("mintAuthority")
                freeze_auth = info.get("freezeAuthority")
                if mint_auth:
                    risks.append(f"Mint authority: {str(mint_auth)[:10]}...")
                else:
                    positives.append("Mint authority disabled")
                if freeze_auth:
                    warnings.append(f"Freeze authority: {str(freeze_auth)[:10]}...")
                else:
                    positives.append("Freeze authority disabled")
                supply = info.get("supply")
                if supply:
                    result["total_supply"] = supply
        else:
            warnings.append("Account not found on-chain — verify the address")
    elif not token_info and not rugcheck_data:
        warnings.append("Limited data available — address may not be a known token")

    result["risks"] = risks
    result["warnings"] = warnings
    result["positives"] = positives
    return result


# ─── Entry point ─────────────────────────────────────────────────────────────

async def analyze_address(address: str) -> dict[str, Any]:
    chain = detect_chain(address.strip())
    if chain == "ethereum":
        return await analyze_ethereum(address.strip())
    elif chain == "solana":
        return await analyze_solana(address.strip())
    else:
        return {"error": "unrecognized", "address": address}
