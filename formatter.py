"""
Formats analysis results into the TOKEN RISK REPORT style.
"""

import re
from typing import Any


def format_trending(data: dict) -> str:
    """Format the 🔥 Emerging Narrative report."""
    if not data:
        return "⚠️ Could not fetch trending data right now. Try again in a moment."

    narrative: str = data.get("narrative", "Unknown")
    tokens: list = data.get("tokens", [])
    buys_24h: int = data.get("buys_24h", 0)
    change_24h: float = data.get("change_24h", 0)

    sign = "+" if change_24h >= 0 else ""
    lines = [
        "🔥 *Emerging Narrative*",
        "",
        f"*{narrative}*",
        f"_Sector up {sign}{change_24h:.1f}% in 24h_",
        "",
        "💼 *Smart Wallets Buying:*",
    ]

    for symbol in tokens:
        lines.append(f"• {symbol}")

    lines += [
        "",
        "📊 *Last 24h:*",
        f"{buys_24h} Smart Wallet Purchases",
        "",
        "⚡️ Data via CoinGecko · Use `/scan <address>` to audit any token",
    ]

    return "\n".join(lines)


def _ai_verdict_block(risks: list[str], warnings: list[str], positives: list[str], score: int) -> str:
    all_signals = risks + warnings

    is_honeypot = any("HONEYPOT" in r.upper() for r in risks)

    concerns: list[str] = []

    # Wallet concentration
    for s in all_signals:
        if "holders control" in s.lower() or ("top holder" in s.lower() and "%" in s):
            m = re.search(r"(\d+\.?\d*)%", s)
            pct = f"{float(m.group(1)):.0f}%" if m else "high"
            concerns.append(f"Wallet concentration is high ({pct} in top holders)")
            break

    # Ownership
    if "Ownership renounced" not in positives:
        if any("hidden owner" in r.lower() for r in risks):
            concerns.append("Hidden owner detected — ownership backdoor present")
        elif any("reclaim ownership" in r.lower() for r in risks):
            concerns.append("Owner can reclaim ownership")
        else:
            concerns.append("Ownership is not renounced")

    # Mint authority
    if any("minted" in r.lower() or "mint authority active" in r.lower() for r in risks):
        concerns.append("Mint authority is active — supply can be inflated")

    # Liquidity lock
    if any("not locked" in s.lower() for s in all_signals):
        concerns.append("Liquidity is not locked")

    # Self-destruct
    if any("self-destruct" in r.lower() for r in risks):
        concerns.append("Contract has a self-destruct function")

    # Proxy
    if any("proxy" in s.lower() for s in all_signals):
        concerns.append("Proxy contract — logic can be changed by the owner")

    # Blacklist
    if any("blacklist" in s.lower() for s in all_signals):
        concerns.append("Owner can blacklist wallet addresses")

    # Transfers pausable
    if any("paused" in r.lower() for r in risks):
        concerns.append("Owner can pause all transfers")

    # Unverified source
    if any("not verified" in r.lower() for r in risks):
        concerns.append("Source code is unverified — cannot audit logic")

    # Overall risk label
    if score >= 85:
        risk_label = "Very High"
    elif score >= 70:
        risk_label = "High"
    elif score >= 50:
        risk_label = "Moderate to High"
    elif score >= 30:
        risk_label = "Moderate"
    else:
        risk_label = "Low"

    lines = ["🤖 *AI Verdict*", ""]
    if is_honeypot:
        lines.append("⚠️ This token *is a honeypot* — selling is blocked.")
    else:
        lines.append("This token is not a honeypot.")

    if concerns:
        lines.append("")
        lines.append("However:")
        for c in concerns[:4]:
            lines.append(f"- {c}")

    lines += ["", "Overall Risk:", f"*{risk_label}*"]
    return "\n".join(lines)


def _risk_score_label(score: int) -> str:
    if score >= 70:
        return "HIGH RISK"
    if score >= 40:
        return "MEDIUM RISK"
    return "LOW RISK"


def _is_unverified(risks: list) -> bool:
    return any("not verified" in r.lower() for r in risks)


def _risk_score_from_signals(risks: list, warnings: list) -> int:
    """Derive a 0-100 score from GoPlus/RugCheck signals when AI isn't used."""
    score = 0
    score += min(len(risks) * 18, 72)
    score += min(len(warnings) * 6, 24)
    # Unverified source = HIGH RISK by default, floor at 70
    if _is_unverified(risks):
        score = max(score, 70)
    return min(score, 100)


def _verdict(score: int) -> str:
    if score >= 70:
        return "❌ AVOID"
    if score >= 40:
        return "⚠️ HIGH CAUTION"
    if score >= 20:
        return "🟡 PROCEED WITH CAUTION"
    return "✅ LOOKS RELATIVELY SAFE"


def _honeypot_label(risks: list) -> str:
    for r in risks:
        if "honeypot" in r.lower():
            return "CONFIRMED 🚨"
    for r in risks:
        if "sell" in r.lower() or "tax" in r.lower():
            return "POSSIBLE ⚠️"
    return "LOW ✅"


def _liquidity_label(positives: list, warnings: list) -> str:
    for p in positives:
        if "locked" in p.lower():
            return "LOCKED ✅"
    for w in warnings:
        if "locked" in w.lower() or "liquidity" in w.lower():
            return "UNLOCKED 🔴"
    return "UNKNOWN ❓"


def _whale_label(risks: list, warnings: list) -> str:
    for r in risks + warnings:
        if "whale" in r.lower() or "holder" in r.lower() or "%" in r:
            try:
                pct = float(r.split("%")[0].split()[-1])
                if pct >= 50:
                    return "CRITICAL 🚨"
                if pct >= 20:
                    return "HIGH ⚠️"
            except Exception:
                return "HIGH ⚠️"
    return "LOW ✅"


def format_verdict(data: dict[str, Any]) -> str:
    """Standalone 🤖 AI Verdict report for /verdict command."""
    address = data.get("address", "")
    chain = data.get("chain", "")
    risks: list[str] = data.get("risks", [])
    warnings: list[str] = data.get("warnings", [])
    positives: list[str] = data.get("positives", [])
    score = _risk_score_from_signals(risks, warnings)
    chain_icon = "⟠" if chain == "Ethereum" else "◎"
    short = f"{address[:6]}...{address[-4:]}" if len(address) > 10 else address

    header = [
        f"🤖 *AI Verdict*",
        f"{chain_icon} {chain} · `{short}`",
        "",
    ]
    return "\n".join(header) + _ai_verdict_block(risks, warnings, positives, score)


def format_report(data: dict[str, Any]) -> str:
    if data.get("error") == "unrecognized":
        return (
            "❓ *Unrecognized address format*\n\n"
            "Please send a valid:\n"
            "• Ethereum address (starts with `0x`, 42 chars)\n"
            "• Solana address (base58, 32–44 chars)"
        )

    chain = data.get("chain", "Unknown")
    address = data.get("address", "")
    risks: list[str] = data.get("risks", [])
    warnings: list[str] = data.get("warnings", [])
    positives: list[str] = data.get("positives", [])

    score = _risk_score_from_signals(risks, warnings)
    score_label = _risk_score_label(score)
    score_emoji = "🔴" if score >= 70 else ("🟡" if score >= 40 else "🟢")

    chain_icon = "⟠" if chain == "Ethereum" else "◎"

    lines = []
    lines.append(f"🧠 *TOKEN RISK REPORT*")
    lines.append(f"{chain_icon} {chain} · `{address[:6]}...{address[-4:]}`")
    lines.append("")

    if _is_unverified(risks):
        lines.append("⚠️ *This token is unverified — HIGH RISK by default*")
        lines.append("")

    lines.append(f"{score_emoji} *Risk Score: {score}/100 ({score_label})*")
    lines.append("")

    all_issues = risks + [w for w in warnings if w not in risks]
    if all_issues:
        lines.append("🚨 *Issues Found:*")
        for issue in all_issues[:8]:
            lines.append(f"- {issue}")
        lines.append("")

    if positives:
        lines.append("✅ *Positive Signals:*")
        for p in positives[:5]:
            lines.append(f"- {p}")
        lines.append("")

    name = data.get("token_name")
    symbol = data.get("token_symbol")
    holders = data.get("holder_count")
    supply = data.get("total_supply")

    if any([name and name != "Unknown", holders, supply]):
        if name and name != "Unknown":
            label = name + (f" ({symbol})" if symbol and symbol != "Unknown" else "")
            lines.append(f"🪙 Token: {label}")
        if holders:
            lines.append(f"👥 Holders: {holders}")
        if supply and supply != "Unknown":
            try:
                s = float(supply)
                if s >= 1_000_000_000:
                    supply_str = f"{s/1_000_000_000:.2f}B"
                elif s >= 1_000_000:
                    supply_str = f"{s/1_000_000:.2f}M"
                else:
                    supply_str = f"{s:,.0f}"
                lines.append(f"📦 Supply: {supply_str}")
            except Exception:
                lines.append(f"📦 Supply: {supply}")
        lines.append("")

    eth_balance = data.get("eth_balance")
    if eth_balance is not None:
        lines.append(f"💰 ETH Balance: {eth_balance:.4f} ETH")
        lines.append("")

    sol_balance = data.get("sol_balance")
    if sol_balance is not None:
        lines.append(f"💰 SOL Balance: {sol_balance:.4f} SOL")
        lines.append("")

    lines.append(f"💧 Liquidity: {_liquidity_label(positives, warnings)}")
    lines.append(f"🐋 Whale Risk: {_whale_label(risks, warnings)}")
    lines.append(f"🧨 Honeypot Risk: {_honeypot_label(risks)}")
    lines.append("")

    lines.append(f"📌 *Verdict: {_verdict(score)}*")
    lines.append("")
    lines.append("─────────────────────")
    lines.append("")
    lines.append(_ai_verdict_block(risks, warnings, positives, score))
    lines.append("")
    lines.append("─────────────────────")

    rugcheck = data.get("rugcheck_score")
    source_note = "GoPlus · Etherscan · RugCheck" + (f" ({rugcheck})" if rugcheck else "")
    lines.append(f"_Sources: {source_note}_")
    lines.append("_Use /scan <address> for AI deep audit_")
    lines.append("_Always DYOR before investing._")

    return "\n".join(lines)


def format_ai_explain(data: dict[str, Any]) -> str:
    import re

    address = data.get("address", "")
    short = f"{address[:6]}...{address[-4:]}" if len(address) > 10 else address

    if not data.get("has_source"):
        return (
            f"🧠 *CONTRACT EXPLAINER*\n"
            f"⟠ `{short}`\n\n"
            f"🔴 *UNVERIFIED CONTRACT*\n\n"
            f"❌ Source code not available on Etherscan\n\n"
            f"⚠️ *RISK LEVEL: HIGH*\n\n"
            f"Reason:\n"
            f"- Hidden contract logic\n"
            f"- Cannot verify ownership rules\n"
            f"- Cannot detect mint or blacklist functions\n\n"
            f"💡 *Recommendation:*\n"
            f"Avoid interacting with this token unless liquidity + ownership is verified elsewhere."
        )

    explanation = data.get("explanation", "")

    def extract_section(header: str) -> str:
        m = re.search(rf"{re.escape(header)}:\s*\n(.+?)(?=\n[A-Z][A-Z ]+:|\Z)", explanation, re.DOTALL)
        return m.group(1).strip() if m else ""

    def extract_bullets(section_text: str) -> list[str]:
        items = re.findall(r"[-•]\s*(.+)", section_text)
        return [i.strip() for i in items if i.strip()]

    def is_clear(items: list[str]) -> bool:
        no_issue = {"none", "none obvious", "none obvious from reading the code",
                    "no obvious backdoors detected", "no obvious liquidity risks detected",
                    "no obvious backdoors found", "none found", "none detected"}
        return all(i.lower().rstrip(".") in no_issue for i in items) if items else True

    what_is      = extract_section("WHAT IT IS")
    backdoors    = extract_bullets(extract_section("BACKDOORS FOUND"))
    liq_risks    = extract_bullets(extract_section("LIQUIDITY RISKS"))
    other_flags  = extract_bullets(extract_section("OTHER RED FLAGS"))
    verdict_text = extract_section("SHOULD YOU BUY IT")

    lines = []
    lines.append("🧠 *CONTRACT EXPLAINER*")
    lines.append(f"⟠ `{short}`")
    lines.append("")

    if what_is:
        lines.append(f"📋 *What it is:*\n{what_is}")
        lines.append("")

    # Backdoors
    if backdoors and not is_clear(backdoors):
        lines.append("🚪 *Backdoors Found:*")
        for b in backdoors:
            lines.append(f"🔴 {b}")
    else:
        lines.append("🚪 *Backdoors:* ✅ None detected")
    lines.append("")

    # Liquidity
    if liq_risks and not is_clear(liq_risks):
        lines.append("💧 *Liquidity Risks:*")
        for r in liq_risks:
            lines.append(f"🔴 {r}")
    else:
        lines.append("💧 *Liquidity:* ✅ No obvious risks detected")
    lines.append("")

    # Other red flags
    if other_flags and not is_clear(other_flags):
        lines.append("🚩 *Other Red Flags:*")
        for f in other_flags:
            lines.append(f"🟡 {f}")
        lines.append("")

    # Verdict
    if verdict_text:
        verdict_upper = verdict_text.upper()
        if verdict_upper.startswith("NO"):
            verdict_emoji = "❌"
        elif verdict_upper.startswith("CAUTION"):
            verdict_emoji = "⚠️"
        else:
            verdict_emoji = "✅"
        lines.append(f"📌 *Should you buy it?*")
        lines.append(f"{verdict_emoji} {verdict_text}")
        lines.append("")

    lines.append("─────────────────────")
    lines.append("_AI: GPT-4.1-mini · Source: Etherscan_")
    lines.append("_Use /scan <address> for a full risk score_")

    return "\n".join(lines)


def format_ai_report(data: dict[str, Any]) -> str:
    address = data.get("address", "")
    short = f"{address[:6]}...{address[-4:]}" if len(address) > 10 else address

    if not data.get("has_source"):
        return (
            f"🧠 *TOKEN RISK REPORT (AI Audit)*\n"
            f"⟠ `{short}`\n\n"
            f"🟡 *Source Code Not Available*\n\n"
            f"- {data.get('error', 'Source code not verified on Etherscan.')}\n\n"
            f"📌 *Verdict: ❓ CANNOT AUDIT*\n\n"
            f"_Tip: paste the address for a GoPlus security check instead._"
        )

    parsed = data.get("parsed", {})
    flags: dict = data.get("flags", {})

    score = parsed.get("risk_score", 0)
    score_label = _risk_score_label(score)
    score_emoji = "🔴" if score >= 70 else ("🟡" if score >= 40 else "🟢")

    lines = []
    lines.append("🧠 *TOKEN RISK REPORT (AI Audit)*")
    lines.append(f"⟠ `{short}`")
    lines.append("")

    lines.append(f"{score_emoji} *Risk Score: {score}/100 ({score_label})*")
    lines.append("")

    critical = parsed.get("critical", [])
    ai_warnings = parsed.get("warnings", [])
    all_issues = critical + ai_warnings

    if all_issues:
        lines.append("🚨 *Issues Found:*")
        for issue in all_issues[:8]:
            lines.append(f"- {issue}")
        lines.append("")

    positives = parsed.get("positives", [])
    if positives:
        lines.append("✅ *Positive Signals:*")
        for p in positives[:5]:
            lines.append(f"- {p}")
        lines.append("")

    detected = [k.replace("_", " ") for k, v in flags.items() if v and k != "reentrancy_guard" and k != "access_control"]
    if detected:
        lines.append(f"🔍 Patterns: `{', '.join(detected)}`")
        lines.append("")

    honeypot = "POSSIBLE ⚠️" if any("honeypot" in i.lower() or "sell" in i.lower() for i in all_issues) else "LOW ✅"
    liquidity_risk = "HIGH 🔴" if any("liquidity" in i.lower() or "rug" in i.lower() for i in all_issues) else "UNKNOWN ❓"
    whale_risk = "HIGH ⚠️" if any("concentrat" in i.lower() or "whale" in i.lower() or "holder" in i.lower() for i in all_issues) else "LOW ✅"

    lines.append(f"💧 Liquidity: {liquidity_risk}")
    lines.append(f"🐋 Whale Risk: {whale_risk}")
    lines.append(f"🧨 Honeypot Risk: {honeypot}")
    lines.append("")

    lines.append(f"📌 *Verdict: {_verdict(score)}*")

    summary = parsed.get("summary", "")
    if summary:
        lines.append("")
        lines.append(f"💬 _{summary}_")

    lines.append("")
    lines.append("─────────────────────")
    lines.append("_AI: GPT-4.1-mini · Source: Etherscan_")
    lines.append("_Always DYOR before investing._")

    return "\n".join(lines)
