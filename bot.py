"""
Telegram bot: Ethereum & Solana security analyzer.
"""

import re
import logging
import threading
from flask import Flask
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode

import config
from analyzer import analyze_address, detect_chain
from formatter import format_report, format_ai_report, format_ai_explain, format_trending, format_verdict
from ai_auditor import run_ai_scan, run_ai_explain
from trending import fetch_trending_narrative
from macro_engine import fetch_macro_snapshot, format_macro
from wallet_monitor import WalletMonitor

monitor = WalletMonitor()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

WELCOME_MSG = (
    "👋 *Welcome to the Crypto Security Analyzer Bot!*\n\n"
    "Send me any Ethereum or Solana address and I'll analyze it for security risks.\n\n"
    "*Commands:*\n"
    "• Paste an address — instant security check\n"
    "• `/scan <address>` — AI security audit of contract source\n"
    "• `/verdict <address>` — 🤖 instant AI verdict for any token\n"
    "• `/explain <address>` — plain-English explanation of what a contract does\n"
    "• `/trending` — 🔥 hottest emerging narrative right now\n"
    "• `/macro` — 📊 market snapshot + macro bias signal (RISK-ON / OFF / NEUTRAL)\n"
    "• `/watch <address>` — 👀 monitor a smart wallet for live alerts\n"
    "• `/unwatch <address>` — stop monitoring a wallet\n"
    "• `/help` — detailed usage guide\n\n"
    "Supported formats:\n"
    "• Ethereum: `0x...` (42 chars)\n"
    "• Solana: base58 (32–44 chars)"
)

HELP_MSG = (
    "🔍 *How to use this bot*\n\n"
    "*Paste any address* — instant GoPlus check:\n"
    "• Honeypot detection\n"
    "• Buy/sell tax analysis\n"
    "• Mint & ownership status\n"
    "• Liquidity & holder concentration\n"
    "• Proxy / self-destruct functions\n\n"
    "*/scan <address>* — AI security audit (Ethereum):\n"
    "• GPT-4 reads the actual Solidity source code\n"
    "• Pattern detection (mint, blacklist, proxy, etc.)\n"
    "• Risk score 0–100 with verdict\n\n"
    "*/explain <address>* — plain-English explainer (Ethereum):\n"
    "• What the contract is and what it does\n"
    "• Who controls it and what they can do\n"
    "• Red flags explained without jargon\n\n"
    "*/macro* — 📊 macro market snapshot:\n"
    "• Macro bias signal: RISK-ON / RISK-OFF / NEUTRAL\n"
    "• News sentiment score (requires NEWS_API_KEY)\n"
    "• Market environment from BTC dominance\n"
    "• Fear & Greed, global market cap, BTC & ETH prices\n\n"
    "*/trending* — 🔥 hottest emerging narrative:\n"
    "• Top gaining sector by 24h market cap\n"
    "• Smart wallet coin picks in that narrative\n\n"
    "*/watch <address>* — 👀 smart wallet monitoring:\n"
    "• Real-time alerts for buys, sells & transfers\n"
    "• Detects DEX trades vs plain transfers\n"
    "• Works for Ethereum & Solana wallets\n\n"
    "*/unwatch <address>* — stop monitoring a wallet\n\n"
    "*Supported chains:*\n"
    "• Ethereum (0x...) · Solana (base58)\n\n"
    "_Data: GoPlus, Etherscan, RugCheck.xyz, GPT-4.1-mini_\n"
    "_Always DYOR before investing._"
)


def _extract_address(text: str) -> str | None:
    eth_match = re.search(r"0x[0-9a-fA-F]{40}", text)
    if eth_match:
        return eth_match.group(0)
    sol_match = re.search(r"[1-9A-HJ-NP-Za-km-z]{32,44}", text)
    if sol_match:
        candidate = sol_match.group(0)
        if detect_chain(candidate) == "solana":
            return candidate
    return None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(WELCOME_MSG, parse_mode=ParseMode.MARKDOWN)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_MSG, parse_mode=ParseMode.MARKDOWN)


async def scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text(
            "⚠️ Usage: `/scan <ethereum_address>`\n\nExample:\n`/scan 0xdAC17F958D2ee523a2206206994597C13D831ec7`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    raw = " ".join(args).strip()
    address = _extract_address(raw) or raw

    if not re.match(r"^0x[0-9a-fA-F]{40}$", address):
        await update.message.reply_text(
            "❌ AI audit only supports *Ethereum* contract addresses (`0x...`).\n\n"
            "For Solana addresses, just paste the address for a standard security check.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    thinking_msg = await update.message.reply_text(
        "🤖 Running AI audit — fetching source code and analyzing...\n"
        "_(This may take 10–20 seconds)_",
        parse_mode=ParseMode.MARKDOWN,
    )

    try:
        result = await run_ai_scan(address)
        report = format_ai_report(result)
    except Exception as e:
        logger.error("AI scan failed for %s: %s", address, e)
        report = (
            "⚠️ *AI audit failed*\n\n"
            "Could not complete the analysis. Please try again in a moment."
        )

    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def explain_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text(
            "⚠️ Usage: `/explain <ethereum_address>`\n\nExample:\n`/explain 0xdAC17F958D2ee523a2206206994597C13D831ec7`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    raw = " ".join(args).strip()
    address = _extract_address(raw) or raw

    if not re.match(r"^0x[0-9a-fA-F]{40}$", address):
        await update.message.reply_text(
            "❌ `/explain` only supports *Ethereum* contract addresses (`0x...`).\n\n"
            "For Solana addresses, paste the address for a standard security check.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    thinking_msg = await update.message.reply_text(
        "🧠 Reading the contract and preparing an explanation...\n"
        "_(This may take 10–20 seconds)_",
        parse_mode=ParseMode.MARKDOWN,
    )

    try:
        result = await run_ai_explain(address)
        report = format_ai_explain(result)
    except Exception as e:
        logger.error("Explain failed for %s: %s", address, e)
        report = (
            "⚠️ *Explanation failed*\n\n"
            "Could not complete the analysis. Please try again in a moment."
        )

    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.message.text or "").strip()
    if not text:
        return

    address = _extract_address(text)

    if not address:
        await update.message.reply_text(
            "❓ I couldn't find a valid address in your message.\n\n"
            "Please send:\n"
            "• An Ethereum address starting with `0x` (42 chars)\n"
            "• A Solana address in base58 format (32–44 chars)\n\n"
            "Or use `/scan <address>` for an AI-powered deep audit.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    thinking_msg = await update.message.reply_text("🔍 Analyzing address, please wait...")

    try:
        result = await analyze_address(address)
        report = format_report(result)
    except Exception as e:
        logger.error("Analysis failed for %s: %s", address, e)
        report = (
            "⚠️ *Analysis failed*\n\n"
            "Could not retrieve security data right now. "
            "Please try again in a moment."
        )

    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def verdict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    address = _extract_address(" ".join(context.args) if context.args else "")
    if not address:
        await update.message.reply_text(
            "⚠️ Usage: `/verdict <address>`\n\nWorks for Ethereum and Solana tokens.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    thinking_msg = await update.message.reply_text("🤖 Generating AI verdict...")
    try:
        data = await analyze_address(address)
        report = format_verdict(data)
    except Exception:
        report = "⚠️ Could not analyze that address. Please try again."
    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def macro_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    thinking_msg = await update.message.reply_text("📊 Fetching market data...")
    try:
        data = await fetch_macro_snapshot()
        report = format_macro(data)
    except Exception:
        report = "⚠️ Could not fetch macro data right now. Try again in a moment."
    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def trending_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    thinking_msg = await update.message.reply_text("🔥 Scanning narratives...")
    try:
        data = await fetch_trending_narrative()
        report = format_trending(data)
    except Exception:
        report = "⚠️ Could not fetch trending data right now. Try again in a moment."
    try:
        await thinking_msg.edit_text(report, parse_mode=ParseMode.MARKDOWN)
    except Exception:
        await update.message.reply_text(report, parse_mode=ParseMode.MARKDOWN)


async def watch_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    address = _extract_address(" ".join(context.args) if context.args else "")
    if not address:
        await update.message.reply_text(
            "⚠️ Please provide a valid address.\n"
            "Usage: `/watch 0x...` or `/watch <solana address>`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    chain = detect_chain(address)
    if chain not in ("ethereum", "solana"):
        await update.message.reply_text("⚠️ Unsupported address format.")
        return

    monitor.add_watch(update.effective_user.id, address, chain)

    short = f"{address[:6]}...{address[-4:]}"
    chain_label = "Ethereum" if chain == "ethereum" else "Solana"
    msg = (
        f"👀 *Smart Wallet Monitoring Enabled*\n\n"
        f"Wallet:\n`{short}`\n"
        f"Chain: {chain_label}\n\n"
        f"Alerts:\n"
        f"• Buys ✅\n"
        f"• Sells ✅\n"
        f"• Transfers ✅\n"
        f"• New Positions ✅\n\n"
        f"_You'll receive alerts here as activity is detected._"
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)


async def unwatch_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    address = _extract_address(" ".join(context.args) if context.args else "")
    if not address:
        # Show current watches if no address given
        watches = monitor.list_watches(update.effective_user.id)
        if not watches:
            await update.message.reply_text("You have no active wallet monitors.")
            return
        lines = ["👀 *Active monitors:*\n"]
        for addr, chain in watches:
            lines.append(f"• `{addr[:6]}...{addr[-4:]}` ({chain.capitalize()})")
        lines.append("\nUse `/unwatch <address>` to stop one.")
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)
        return

    removed = monitor.remove_watch(update.effective_user.id, address)
    short = f"{address[:6]}...{address[-4:]}"
    if removed:
        await update.message.reply_text(
            f"🛑 Monitoring stopped for `{short}`.",
            parse_mode=ParseMode.MARKDOWN,
        )
    else:
        await update.message.reply_text(
            f"⚠️ `{short}` was not in your watch list.",
            parse_mode=ParseMode.MARKDOWN,
        )


web = Flask(__name__)


@web.route("/")
def home():
    return "Bot is alive ✅"


@web.route("/health")
def health():
    return {"status": "ok", "bot": "running"}


def run_web():
    web.run(host="0.0.0.0", port=config.PORT, use_reloader=False)


def main() -> None:
    token = config.TELEGRAM_BOT_TOKEN
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN environment variable is not set")

    # Start Flask in a background thread so it doesn't block polling
    threading.Thread(target=run_web, daemon=True).start()
    logger.info("Web server started")

    async def post_init(app: Application) -> None:
        await app.bot.set_my_commands([
            ("start",    "Welcome message & command list"),
            ("scan",     "AI security audit of a contract"),
            ("verdict",  "🤖 Instant AI verdict for any token"),
            ("explain",  "Plain-English contract explainer"),
            ("trending", "🔥 Hottest emerging narrative right now"),
            ("macro",    "📊 Market snapshot + RISK-ON/OFF bias signal"),
            ("watch",    "👀 Monitor a wallet for live alerts"),
            ("unwatch",  "Stop monitoring a wallet"),
            ("help",     "Detailed usage guide"),
        ])
        await monitor.start(app)
        logger.info("Wallet monitor started")

    app = Application.builder().token(token).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("scan", scan_command))
    app.add_handler(CommandHandler("verdict", verdict_command))
    app.add_handler(CommandHandler("explain", explain_command))
    app.add_handler(CommandHandler("trending", trending_command))
    app.add_handler(CommandHandler("macro", macro_command))
    app.add_handler(CommandHandler("watch", watch_command))
    app.add_handler(CommandHandler("unwatch", unwatch_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
