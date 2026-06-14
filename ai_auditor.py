"""
AI-powered smart contract auditor using OpenAI.
Fetches source code from Etherscan, runs pattern detection,
then asks GPT to produce a structured security report.
"""

import re
import asyncio
import aiohttp
from openai import AsyncOpenAI
import config

ETHERSCAN_API = "https://api.etherscan.io/api"

client = AsyncOpenAI(api_key=config.OPENAI_API_KEY)


async def fetch_source_code(address: str, etherscan_key: str | None = None) -> str | None:
    params: dict = {
        "module": "contract",
        "action": "getsourcecode",
        "address": address,
    }
    if etherscan_key:
        params["apikey"] = etherscan_key

    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(
                ETHERSCAN_API,
                params=params,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                result = data.get("result", [])
                if isinstance(result, list) and result:
                    source = result[0].get("SourceCode", "")
                    if source and source.strip() and source != "Contract source code not verified":
                        return source
        except Exception:
            pass
    return None


def detect_patterns(code: str) -> dict[str, bool]:
    c = code.lower()
    return {
        "mint_function": bool(re.search(r"\bmint\s*\(", code)),
        "owner_control": "onlyowner" in c,
        "blacklist": "blacklist" in c,
        "whitelist": "whitelist" in c,
        "proxy_delegatecall": "delegatecall" in c,
        "upgradeable": "upgrade" in c,
        "selfdestruct": "selfdestruct" in c or "suicide(" in c,
        "transfer_pausable": "pause" in c,
        "fee_on_transfer": "fee" in c and "transfer" in c,
        "tax": "tax" in c,
        "hidden_owner": bool(re.search(r"address\s+private\s+\w*owner", c)),
        "reentrancy_guard": "reentrancyguard" in c or "nonreentrant" in c,
        "access_control": "accesscontrol" in c or "role" in c,
    }


def _flags_summary(flags: dict[str, bool]) -> str:
    detected = [k for k, v in flags.items() if v]
    not_detected = [k for k, v in flags.items() if not v]
    lines = []
    if detected:
        lines.append("DETECTED: " + ", ".join(detected))
    if not_detected:
        lines.append("NOT DETECTED: " + ", ".join(not_detected))
    return "\n".join(lines)


async def ai_audit(address: str, source_code: str, flags: dict[str, bool]) -> str:
    flags_text = _flags_summary(flags)
    truncated_code = source_code[:12000]

    prompt = f"""You are an expert smart contract security auditor. Analyze this Ethereum token contract and produce a clear, structured report.

CONTRACT ADDRESS: {address}

PATTERN FLAGS DETECTED:
{flags_text}

CONTRACT SOURCE CODE (truncated to 12,000 chars):
{truncated_code}

Return your report in exactly this format:

RISK SCORE: [0-100]
(0 = safe, 100 = extremely dangerous)

CRITICAL ISSUES:
- [list each critical issue, or "None detected"]

WARNINGS:
- [list each warning, or "None"]

POSITIVE SIGNALS:
- [list security positives like audits, renounced ownership, etc., or "None"]

PLAIN ENGLISH SUMMARY:
[2-3 sentences explaining the risks in simple terms a non-technical user can understand]

Be concise. Do not repeat yourself. Focus on actual risks, not theoretical ones."""

    response = await client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=800,
        temperature=0.2,
    )
    return response.choices[0].message.content or "No response from AI."


def parse_ai_report(raw: str) -> dict:
    """Parse the structured AI output into sections for formatting."""
    sections = {
        "risk_score": None,
        "critical": [],
        "warnings": [],
        "positives": [],
        "summary": "",
    }

    score_match = re.search(r"RISK SCORE:\s*(\d+)", raw)
    if score_match:
        sections["risk_score"] = int(score_match.group(1))

    def extract_list(header: str) -> list[str]:
        pattern = rf"{header}:\s*\n((?:[-•]\s*.+\n?)+)"
        m = re.search(pattern, raw, re.IGNORECASE)
        if not m:
            return []
        items = re.findall(r"[-•]\s*(.+)", m.group(1))
        cleaned = [i.strip() for i in items if i.strip().lower() not in ("none", "none detected", "none.")]
        return cleaned

    sections["critical"] = extract_list("CRITICAL ISSUES")
    sections["warnings"] = extract_list("WARNINGS")
    sections["positives"] = extract_list("POSITIVE SIGNALS")

    summary_match = re.search(r"PLAIN ENGLISH SUMMARY:\s*\n(.+?)(?:\n\n|\Z)", raw, re.DOTALL)
    if summary_match:
        sections["summary"] = summary_match.group(1).strip()

    return sections


async def run_ai_scan(address: str) -> dict:
    """Full pipeline: fetch source → detect patterns → AI audit → parse."""
    etherscan_key = config.ETHERSCAN_API_KEY or None

    source_code = await fetch_source_code(address, etherscan_key)

    if not source_code:
        return {
            "has_source": False,
            "address": address,
            "error": "Source code not verified on Etherscan. AI audit requires verified source code.",
        }

    flags = detect_patterns(source_code)
    raw_report = await ai_audit(address, source_code, flags)
    parsed = parse_ai_report(raw_report)

    return {
        "has_source": True,
        "address": address,
        "flags": flags,
        "parsed": parsed,
        "raw": raw_report,
    }


async def ai_explain(address: str, source_code: str) -> str:
    """Ask GPT to explain what a contract does in plain English for beginners."""
    truncated = source_code[:12000]

    prompt = f"""You are a crypto security expert protecting everyday people from losing money on bad tokens.

Your job is to explain this smart contract and give an honest, direct opinion on whether someone should buy it.
Be specific. Be blunt. If there are backdoors or liquidity risks, say so clearly.

CONTRACT ADDRESS: {address}

CONTRACT SOURCE CODE:
{truncated}

Structure your response exactly like this:

WHAT IT IS:
[One sentence: what type of token/contract this is]

BACKDOORS FOUND:
- [List every owner privilege that could be used against buyers: hidden mint, ability to freeze accounts, blacklisting, pausable transfers, self-destruct, upgradeable proxy, fee changes, etc.]
- [If none found, say "No obvious backdoors detected"]

LIQUIDITY RISKS:
- [Is liquidity locked or can the owner pull it? Can the owner drain funds? Any honeypot mechanics that prevent selling?]
- [If none found, say "No obvious liquidity risks detected"]

OTHER RED FLAGS:
- [Anything else suspicious: high taxes, whale concentration, unverified deployer, copied scam contract patterns, etc.]
- [If none, say "None"]

SHOULD YOU BUY IT:
[Give a direct YES / NO / CAUTION verdict, then explain in 2-3 plain sentences why — specifically what could go wrong and how an owner could exploit buyers]

Use plain language. Be direct. A beginner should understand exactly what the danger is."""

    response = await client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=600,
        temperature=0.3,
    )
    return response.choices[0].message.content or "No explanation generated."


async def run_ai_explain(address: str) -> dict:
    """Full pipeline: fetch source → AI explain."""
    etherscan_key = config.ETHERSCAN_API_KEY or None
    source_code = await fetch_source_code(address, etherscan_key)

    if not source_code:
        return {
            "has_source": False,
            "address": address,
            "error": "No verified source code found for this contract. This token may not be verified on Etherscan.",
        }

    explanation = await ai_explain(address, source_code)
    return {
        "has_source": True,
        "address": address,
        "explanation": explanation,
    }
