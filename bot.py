"""Unified Telegram Bot & Mini App Controller for Shorts Studio Pro."""
import os
import sys
import re
import uuid
import time
import logging
import asyncio
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, 
    WebAppInfo, MenuButtonWebApp
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

from PIL import Image, ImageDraw
import config
import server
from pipeline import db, watcher, ingest, script, tts, captions, render, upload, story_generator, insforge_client

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
# Silence spammy HTTP polling access logs from drowning out pipeline logs on Render
logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger("bot")

# Regex helpers
URL_REGEX = re.compile(r'https?://\S+')
RANGE_REGEX = re.compile(r'\b(\d+)\s*-\s*(\d+)\b')

def get_webapp_url() -> str:
    """Returns accessible WebApp URL (fallback to local server)."""
    return config.WEBAPP_URL or f"http://localhost:{config.WEBAPP_PORT}"

async def guard(update: Update) -> bool:
    """Checks if the user is authorized when ALLOWED_USER_IDS is set."""
    if update.effective_chat:
        db.set_setting("notification_chat_id", str(update.effective_chat.id))

    if not config.ALLOWED_USER_IDS:
        return True
    uid = update.effective_user.id
    if uid in config.ALLOWED_USER_IDS:
        return True
    if update.effective_message:
        await update.effective_message.reply_text(
            f"⛔ Not authorized. Your Telegram ID is `{uid}`.\nAdd it to `ALLOWED_USER_IDS` in `.env` to enable access.",
            parse_mode="Markdown"
        )
    return False

def get_preset_markup(job_id: str) -> InlineKeyboardMarkup:
    """Generates inline buttons for style presets."""
    buttons = []
    for key, p in config.PRESETS.items():
        buttons.append([InlineKeyboardButton(p["title"], callback_data=f"preset:{job_id}:{key}")])
    return InlineKeyboardMarkup(buttons)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start command welcome handler; configures the Telegram Mini App Menu Button."""
    if not await guard(update):
        return

    webapp_url = get_webapp_url()

    # Configure Telegram Chat Menu Button to launch Mini App directly if valid HTTPS
    if webapp_url.startswith("https://"):
        try:
            await context.bot.set_chat_menu_button(
                chat_id=update.effective_chat.id,
                menu_button=MenuButtonWebApp(text="🚀 Shorts Studio", web_app=WebAppInfo(url=webapp_url))
            )
        except Exception as e:
            logger.warning(f"Could not set chat menu button: {e}")

    welcome_text = (
        "🎬 **Welcome to Shorts Studio Pro & Social Media Cross-Poster!**\n\n"
        "Transform raw videos and social clips from TikTok, Instagram, Twitter/X, and YouTube into **viral 9:16 Shorts**.\n\n"
        "⚡ **Features & Automation:**\n"
        "• 🤖 **Social Media Watcher**: Automatically monitor profiles on TikTok, Instagram, X, or YouTube and auto-repost!\n"
        "• 🛡️ **Mode A (Approval)**: System prepares video, SEO & captions, then sends preview to Telegram for your 1-tap approval.\n"
        "• ⚡ **Mode B (Auto-Pilot)**: Fully autonomous publishing to YouTube as soon as a post goes live.\n"
        "• 📱 **Mini App (Up to 500MB)**: In-app visual timeline scrubber and multi-preset rendering.\n\n"
        "📌 **Quick Commands:**\n"
        "• `/story <topic>` — Generate a complete faceless AI Short with scenes, voiceover & captions\n"
        "• `/mode` — Switch between Approval Mode and Auto-Pilot\n"
        "• `/watch` — Add/list monitored social accounts (`/watch add tiktok @user`)\n"
        "• `/queue` — View all pending approval videos and scheduled drips\n"
        "• `/privacy` — Set YouTube upload privacy (`public`, `unlisted`, `private`)\n"
        "• `/settings` — View system status and configuration"
    )

    keyboard = []
    if webapp_url.startswith("https://"):
        keyboard.append([InlineKeyboardButton("🚀 Launch Shorts Studio (Mini App)", web_app=WebAppInfo(url=webapp_url))])
    elif webapp_url:
        keyboard.append([InlineKeyboardButton("🌐 Open Web App", url=webapp_url)])
    
    keyboard.append([
        InlineKeyboardButton("⚙️ Mode Toggle", callback_data="btn_mode"),
        InlineKeyboardButton("📡 Monitored Accounts", callback_data="btn_watch")
    ])
    keyboard.append([
        InlineKeyboardButton("📋 View Queues", callback_data="btn_queue"),
        InlineKeyboardButton("⚙️ System Status", callback_data="btn_settings")
    ])

    try:
        await update.message.reply_text(
            welcome_text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.exception(f"Error sending start message with keyboard: {e}")
        await update.message.reply_text(welcome_text, parse_mode="Markdown")

async def mode_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View and toggle posting mode (Approval vs Auto-Pilot)."""
    if not await guard(update):
        return

    current_mode = db.get_setting("global_mode", "approval")
    mode_label = "🛡️ Mode A: Human-in-the-Loop Approval" if current_mode == "approval" else "⚡ Mode B: 100% Real-Time Auto-Pilot"

    text = (
        f"⚙️ **System Posting Mode Configuration**\n\n"
        f"• **Current Setting**: **{mode_label}**\n\n"
        f"**Posting Modes:**\n"
        f"1️⃣ **Mode A: Human-in-the-Loop (Recommended)**\n"
        f"Detects new posts on TikTok/Instagram/Twitter, formats to 9:16, generates AI title/description, and sends the video preview to this chat with `[Approve]` / `[Discard]` buttons.\n\n"
        f"2️⃣ **Mode B: 100% Real-Time Auto-Pilot**\n"
        f"Autonomous. Detects new clips, formats them, and uploads directly to YouTube without waiting for human approval.\n\n"
        f"Select your desired posting mode:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🛡️ Mode A (Approval)", callback_data="set_mode:approval"),
            InlineKeyboardButton("⚡ Mode B (Auto-Pilot)", callback_data="set_mode:autopilot")
        ]
    ])
    if update.message:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")

async def privacy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View and toggle YouTube default upload privacy."""
    if not await guard(update):
        return

    current_privacy = db.get_setting("youtube_privacy", "private")
    text = (
        f"🔒 **YouTube Upload Privacy Setting**\n\n"
        f"• **Current Privacy**: `{current_privacy}`\n\n"
        f"Select the default visibility for uploaded YouTube Shorts:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔒 Private (Safe Review)", callback_data="set_privacy:private"),
            InlineKeyboardButton("🔗 Unlisted", callback_data="set_privacy:unlisted"),
            InlineKeyboardButton("🌍 Public (Live)", callback_data="set_privacy:public")
        ]
    ])
    if update.message:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")


async def inspect_and_suggest_viral(update: Update, context: ContextTypes.DEFAULT_TYPE, source: dict):
    """Inspects a monitored account for its top viral videos and presents them with 1-tap queue actions."""
    target_msg = update.effective_message
    target_url = source.get("target_url") or ""
    source_id = source.get("id", 0)
    source_name = source.get("name") or target_url

    status_msg = await target_msg.reply_text(
        f"🔎 **Analyzing Top Viral Insights for {source_name}...**\nScanning views, episodes, and engagement data...",
        parse_mode="Markdown"
    )

    try:
        catalog = await asyncio.to_thread(watcher.inspect_source_catalog, target_url, limit=20, sort_by="views")
        if not catalog.get("ok") or not catalog.get("items"):
            await status_msg.edit_text(
                f"✅ **Account Added!**\nURL: `{target_url}`\n\n"
                f"ℹ️ *(Live scraper didn't return immediate items; background scanner will check periodically)*",
                parse_mode="Markdown"
            )
            return

        unprocessed = [x for x in catalog["items"] if not x.get("is_processed")]
        top_items = unprocessed[:3] if unprocessed else catalog["items"][:3]

        if not top_items:
            await status_msg.edit_text(
                f"✅ **Account Monitored!**\nAll current catalog videos have already been processed.",
                parse_mode="Markdown"
            )
            return

        # Cache in bot_data for 1-tap callback execution
        context.bot_data.setdefault("catalog_cache", {})[str(source_id)] = top_items

        ch_title = catalog.get("channel_title") or source_name
        text = f"🔥 **Top Viral Videos Detected for {ch_title}:**\n\n"
        for i, it in enumerate(top_items, 1):
            ep_badge = f" [Part {it['episode']}]" if it.get("episode") else ""
            dur = f" • ⏱️ `{it['duration_str']}`" if it.get("duration_str") and it["duration_str"] != "0:00" else ""
            views = it.get("views_str") or str(it.get("views", 0))
            text += f"{i}️⃣ **{it['title'][:45]}**{ep_badge}\n"
            text += f"   👁️ `{views} views`{dur}\n\n"

        text += "⚡ **Choose how you want to queue these viral videos:**"

        buttons = [
            [
                InlineKeyboardButton("🚀 Queue Top 3 (Mode A: Approval)", callback_data=f"cat_q:{source_id}:approval:0")
            ],
            [
                InlineKeyboardButton("⚡ Queue Top 3 (Mode B: Autopilot)", callback_data=f"cat_q:{source_id}:autopilot:0")
            ],
            [
                InlineKeyboardButton("📅 Drip Release (1 Video / Day)", callback_data=f"cat_q:{source_id}:approval:1")
            ]
        ]
        webapp_url = get_webapp_url()
        if webapp_url.startswith("https://"):
            buttons.append([
                InlineKeyboardButton("🎯 Select in Mini App", web_app=WebAppInfo(url=webapp_url))
            ])

        await status_msg.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="Markdown")

    except Exception as e:
        logger.error(f"Error in inspect_and_suggest_viral: {e}")
        await status_msg.edit_text(
            f"✅ **Account Monitored!**\nID: `#{source_id}`\nBackground watcher is active.",
            parse_mode="Markdown"
        )

async def watch_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manage monitored social media accounts & channels."""
    if not await guard(update):
        return

    args = context.args or []
    if not args or args[0].lower() == "list":
        sources = db.list_sources()
        if not sources:
            msg = (
                "📡 **No Monitored Social Accounts Yet.**\n\n"
                "To add accounts to automatically watch:\n"
                "• `/watch add tiktok @username`\n"
                "• `/watch add instagram @username`\n"
                "• `/watch add twitter @username`\n"
                "• `/watch add youtube @channel`\n\n"
                "Or provide any profile URL directly:\n"
                "• `/watch add https://www.tiktok.com/@dailyviral`"
            )
            if update.message:
                await update.message.reply_text(msg, parse_mode="Markdown")
            elif update.callback_query:
                await update.callback_query.message.reply_text(msg, parse_mode="Markdown")
            return

        text = f"📡 **Monitored Social Accounts ({len(sources)} total):**\n\n"
        buttons = []
        for s in sources:
            status_icon = "🟢 Active" if s["enabled"] else "⏸️ Paused"
            mode_tag = f"[{s['mode_override']}]" if s.get('mode_override') else f"[{db.get_setting('global_mode', 'approval')}]"
            last_checked = s.get("last_checked_at") or "Not yet"
            text += f"• **#{s['id']} {s['name']}** ({s['platform'].title()})\n"
            text += f"  Status: {status_icon} | Mode: {mode_tag}\n"
            text += f"  Target: `{s['target_url']}`\n"
            text += f"  Last Checked: {last_checked}\n\n"

            curr_mode = s.get('mode_override') or db.get_setting('global_mode', 'approval')
            next_mode = 'autopilot' if curr_mode == 'approval' else 'approval'
            mode_btn_label = '⚡ To Autopilot' if next_mode == 'autopilot' else '🛡️ To Approval'

            buttons.append([
                InlineKeyboardButton(f"🔍 Top Viral #{s['id']}", callback_data=f"src_insp:{s['id']}"),
                InlineKeyboardButton(f"{mode_btn_label} #{s['id']}", callback_data=f"src_mode_toggle:{s['id']}:{next_mode}"),
                InlineKeyboardButton(f"🗑️ Del #{s['id']}", callback_data=f"src_del:{s['id']}")
            ])

        buttons.append([InlineKeyboardButton("🔄 Scan All Accounts Now", callback_data="src_check_now")])

        if update.message:
            await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="Markdown")
        elif update.callback_query:
            await update.callback_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="Markdown")
        return

    subcmd = args[0].lower()
    if subcmd == "add":
        if len(args) < 2:
            await update.message.reply_text("Usage: `/watch add <platform> <username_or_url>`\nExample: `/watch add tiktok @viralclips`", parse_mode="Markdown")
            return

        if len(args) == 2:
            target = args[1]
            platform = "auto"
        else:
            platform = args[1]
            target = args[2]

        new_id = db.add_source(platform=platform, handle_or_url=target)
        source = db.get_source(new_id)
        await update.message.reply_text(
            f"✅ **Source Added Successfully!**\n\n"
            f"• **ID**: `#{new_id}`\n"
            f"• **Platform**: `{source['platform'].title()}`\n"
            f"• **URL**: `{source['target_url']}`\n"
            f"• **Check Interval**: Every {db.get_setting('check_interval_minutes', '15')} mins\n\n"
            f"The system will automatically detect new uploads from this profile!",
            parse_mode="Markdown"
        )
        # Automatically run instant viral catalog inspection for immediate top 3 queueing
        asyncio.create_task(inspect_and_suggest_viral(update, context, source))
        return

    elif subcmd in ("inspect", "viral", "top"):
        if len(args) < 2:
            await update.message.reply_text("Usage: `/watch inspect <source_id_or_url>`\nExample: `/watch inspect 1` or `/watch inspect tiktok @user`", parse_mode="Markdown")
            return
        
        target_arg = args[1]
        if target_arg.isdigit():
            source = db.get_source(int(target_arg))
        else:
            plat, norm_url = db.normalize_platform_url("auto", target_arg)
            source = {"id": 0, "platform": plat, "target_url": norm_url, "name": target_arg}

        if not source:
            await update.message.reply_text(f"❌ Source `{target_arg}` not found.", parse_mode="Markdown")
            return

        await inspect_and_suggest_viral(update, context, source)
        return

    elif subcmd == "mode":
        if len(args) < 3 or not args[1].isdigit():
            await update.message.reply_text("Usage: `/watch mode <source_id> <approval|autopilot>`\nExample: `/watch mode 1 autopilot`", parse_mode="Markdown")
            return
        sid = int(args[1])
        new_mode = args[2].lower()
        if new_mode not in ("approval", "autopilot"):
            await update.message.reply_text("Mode must be either `approval` (Mode A) or `autopilot` (Mode B).", parse_mode="Markdown")
            return
        if db.update_source_mode(sid, new_mode):
            label = "🛡️ Mode A (Approval Required)" if new_mode == "approval" else "⚡ Mode B (Real-Time Auto-Pilot)"
            await update.message.reply_text(f"✅ Source `#{sid}` mode updated to `{label}`!", parse_mode="Markdown")
        else:
            await update.message.reply_text(f"❌ Source `#{sid}` not found.", parse_mode="Markdown")
        return

    elif subcmd in ("check", "scan", "now"):
        status_msg = await update.message.reply_text("🔍 Scanning all monitored accounts for new posts...")
        res = await watcher.check_all_monitored_sources(context.application)
        await status_msg.edit_text(
            f"✅ **Scan Complete!**\n\n"
            f"• **Accounts Checked**: {res['sources_checked']}\n"
            f"• **New Posts Triggered**: {res['new_posts']}"
        )
        return

    elif subcmd in ("remove", "delete", "del"):
        if len(args) < 2 or not args[1].isdigit():
            await update.message.reply_text("Usage: `/watch remove <id>`\nExample: `/watch remove 1`", parse_mode="Markdown")
            return
        sid = int(args[1])
        if db.delete_source(sid):
            await update.message.reply_text(f"🗑️ Monitored source `#{sid}` deleted.", parse_mode="Markdown")
        else:
            await update.message.reply_text(f"❌ Source `#{sid}` not found.", parse_mode="Markdown")
        return

async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays system configuration status."""
    if not await guard(update):
        return

    curr_mode = db.get_setting("global_mode", "approval")
    mode_text = "🛡️ Mode A (Approval Required)" if curr_mode == "approval" else "⚡ Mode B (Real-Time Auto-Pilot)"
    curr_privacy = db.get_setting("youtube_privacy", "private")
    sources_count = len(db.list_sources(enabled_only=True))

    status_text = (
        "⚙️ **System Configuration Status:**\n\n"
        f"• **Posting Mode**: `{mode_text}`\n"
        f"• **YouTube Privacy**: `{curr_privacy}`\n"
        f"• **Monitored Sources**: `{sources_count} active`\n"
        f"• **Multimodal AI**: {'✅ Active (Gemini Vision)' if config.GEMINI_API_KEY else '❌ Missing API Key'}\n"
        f"• **YouTube API**: {'✅ Connected' if config.YOUTUBE_TOKEN_FILE.exists() else '⚠️ Run python -m pipeline.upload once'}\n"
        f"• **Channel Watermark**: `{config.DEFAULT_WATERMARK}`\n"
        f"• **Default Voice**: `{config.DEFAULT_VOICE}`\n"
        f"• **Target Resolution**: {config.TARGET_WIDTH}x{config.TARGET_HEIGHT} (9:16 Vertical)\n"
        f"• **Mini App URL**: `{get_webapp_url()}`"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚙️ Change Mode", callback_data="btn_mode"),
            InlineKeyboardButton("🔒 Change Privacy", callback_data="btn_privacy")
        ],
        [
            InlineKeyboardButton("📡 Manage Monitored Sources", callback_data="btn_watch")
        ]
    ])
    if update.message:
        await update.message.reply_text(status_text, reply_markup=kb, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(status_text, reply_markup=kb, parse_mode="Markdown")

async def clean_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cleans temporary work directories to free up storage space."""
    if not await guard(update):
        return

    cleaned = 0
    if config.WORK_DIR.exists():
        for item in config.WORK_DIR.iterdir():
            try:
                if item.is_dir():
                    import shutil
                    shutil.rmtree(item, ignore_errors=True)
                    cleaned += 1
                elif item.is_file() and item.name.startswith("source"):
                    item.unlink()
                    cleaned += 1
            except Exception:
                pass
    await update.message.reply_text(f"🧹 Cleaned up {cleaned} cached job folders from storage.")

async def logs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays real-time diagnostic execution logs directly in Telegram."""
    if not await guard(update):
        return

    logs = server.SYSTEM_LOGS[-25:]
    if not logs:
        text = "📋 **No execution logs recorded yet.**"
    else:
        log_text = "\n".join(logs)
        text = f"📋 **Recent Pipeline Logs ({len(logs)} entries):**\n\n```text\n{log_text}\n```"

    if len(text) > 4000:
        text = text[:3985] + "\n```"

    await update.message.reply_text(text, parse_mode="Markdown")

async def queue_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Displays all pending approval videos and scheduled drip releases."""
    if not await guard(update):
        return

    pending = db.get_pending_posts()
    scheduled = db.get_scheduled_queue(limit=15)

    target_msg = update.effective_message

    if not pending and not scheduled:
        msg = (
            "📭 **Your Queues are Empty!**\n\n"
            "• **Pending Approval**: `0` videos\n"
            "• **Scheduled Drips**: `0` videos\n\n"
            "To monitor handles or inspect content, tap **🚀 Launch Shorts Studio** or use `/watch list`."
        )
        await target_msg.reply_text(
            msg,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🚀 Launch Shorts Studio", web_app=WebAppInfo(url=get_webapp_url()))
            ]]),
            parse_mode="Markdown"
        )
        return

    text = "📋 **Shorts Studio Pro — Queue Dashboard**\n\n"

    # 1. Pending Approval
    if pending:
        text += f"🛡️ **Mode A: Awaiting Your Approval ({len(pending)} total):**\n"
        for p in pending[:5]:
            ep_tag = f" [Part {p['episode']}]" if p.get("episode") else ""
            title = p.get("seo_title") or p.get("title") or "Untitled Video"
            text += f"• **#{p['id']}**{ep_tag} {title[:40]}\n"
        text += "\n"

    # 2. Scheduled Drip Releases
    if scheduled:
        text += f"📅 **Upcoming Scheduled Drips ({len(scheduled)} total):**\n"
        for s in scheduled[:5]:
            ep_tag = f" [Part {s['episode']}]" if s.get("episode") else ""
            title = s.get("title") or "Scheduled Clip"
            sched = s.get("scheduled_for", "")[:16]
            text += f"• **#{s['id']}**{ep_tag} {title[:35]}\n  ⏰ Release: `{sched} UTC`\n"

    buttons = [
        [InlineKeyboardButton("🚀 Open Full Review Queue in Mini App", web_app=WebAppInfo(url=get_webapp_url()))]
    ]
    if pending:
        top_p = pending[0]
        buttons.append([
            InlineKeyboardButton(f"🚀 Quick Approve #{top_p['id']}", callback_data=f"auto_appr:{top_p['id']}"),
            InlineKeyboardButton(f"❌ Discard #{top_p['id']}", callback_data=f"auto_disc:{top_p['id']}")
        ])

    await target_msg.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="Markdown"
    )

async def vault_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inspects Obsidian Content Vault status and triggers processing of ready ideas."""
    if not await guard(update):
        return

    from pipeline import obsidian_sync
    dirs = obsidian_sync.get_vault_dirs()
    pub_count = len(list(dirs["published"].glob("*.md")))
    queue_count = len(list(dirs["queue"].glob("*.md")))
    ideas_count = len(list(dirs["ideas"].glob("*.md")))
    disc_count = len(list(dirs["discarded"].glob("*.md")))

    # Check for #ready ideas
    ready_ideas = obsidian_sync.scan_ideas_vault()
    ready_msg = ""
    if ready_ideas:
        ready_msg = f"\n\n⚡ **Auto-Triggering {len(ready_ideas)} Ready Idea(s)...**"
        asyncio.create_task(watcher.check_all_monitored_sources(context.application))

    msg = (
        "📚 **Obsidian Content Vault Status:**\n\n"
        f"• **🎉 Published Shorts**: `{pub_count}`\n"
        f"• **⏳ In Review / Queue**: `{queue_count}`\n"
        f"• **💡 Content Ideas Bank**: `{ideas_count}`\n"
        f"• **📁 Total Notes Managed**: `{pub_count + queue_count + ideas_count}` (Archived: `{disc_count}`)\n"
        f"• **Directory**: `{config.OBSIDIAN_VAULT_DIR}`"
        f"{ready_msg}\n\n"
        "_Tip: Drop notes in `yt_shorts_vault/Ideas` with a video link and tag `#ready` to auto-produce!_"
    )
    obsidian_sync.update_vault_dashboard()
    await update.message.reply_text(msg, parse_mode="Markdown")

async def story_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generates a complete faceless video from a topic or text script."""
    if not await guard(update):
        return

    topic = " ".join(context.args).strip() if context.args else ""
    if not topic:
        return await update.message.reply_text(
            "🎬 **Faceless AI Video & Story Generator**\n\n"
            "Please provide a topic or script, e.g.:\n"
            "`/story 5 Dark Psychology Tricks That Actually Work`\n"
            "`/story Why the ocean is so terrifying`\n"
            "`/story The Untold Mystery of the Bermuda Triangle`",
            parse_mode="Markdown"
        )

    status_msg = await update.message.reply_text("🧠 **Step 1/4**: Crafting viral scene-by-scene script with Gemini...")
    asyncio.create_task(run_story_job(context.application, update.effective_chat.id, status_msg, topic))

async def run_story_job(app: Application, chat_id: int, status_msg, topic: str):
    """Executes the full scene-based faceless story creation pipeline."""
    job_id = f"story_{uuid.uuid4().hex[:6]}"
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Script & Scene Generation
        script_data = await asyncio.to_thread(story_generator.generate_scene_script, topic, target_scenes=4)
        scenes = script_data.get("scenes", [])
        if not scenes:
            raise RuntimeError("Gemini did not return visual scenes.")

        # 2. Scene Visual Assets
        await status_msg.edit_text(f"🎨 **Step 2/4**: Generating dynamic visual scenes ({len(scenes)} scenes)...")
        image_paths = []
        bg_colors = [(15, 23, 42), (17, 24, 39), (24, 24, 27), (30, 27, 75), (19, 35, 47)]
        for idx, s in enumerate(scenes):
            img_p = job_dir / f"scene_{idx:02d}.jpg"
            color = bg_colors[idx % len(bg_colors)]
            img = Image.new("RGB", (config.TARGET_WIDTH, config.TARGET_HEIGHT), color=color)
            d = ImageDraw.Draw(img)
            
            # Subtle cinematic vignette / border
            d.rectangle([(40, 40), (config.TARGET_WIDTH - 40, config.TARGET_HEIGHT - 40)], outline=(80, 90, 120), width=4)
            img.save(img_p, quality=95)
            image_paths.append(img_p)

        # 3. Assemble Ken Burns Video + Voice + Safe-Zone Subtitles (Semaphore Guarded)
        await status_msg.edit_text("🎬 **Step 3/4**: Rendering motion video, neural voiceover & karaoke subtitles...")
        async with server.RENDER_SEMAPHORE:
            out_video = await story_generator.assemble_faceless_short(
                job_dir=job_dir,
                image_paths=image_paths,
                script_data=script_data,
                watermark=config.DEFAULT_WATERMARK,
                caption_style="frosted_box"
            )

        # 4. Deliver to Telegram User
        await status_msg.edit_text("✅ **Step 4/4**: Uploading Faceless Short to Telegram...")
        caption = (
            f"🎬 **Faceless AI Short Ready!**\n\n"
            f"📌 **Title**: {script_data.get('title', topic)}\n"
            f"🎯 **Hook**: _{script_data.get('hook', '')}_\n\n"
            f"📝 **Scenes**: `{len(scenes)} visual scenes`\n"
            f"🏷️ **Hashtags**: #{' #'.join(script_data.get('hashtags', ['Shorts', 'Viral']))}"
        )

        app.bot_data.setdefault("jobs", {})[job_id] = {
            "output_video": out_video,
            "seo_title": script_data.get("title", f"{topic} #Shorts"),
            "seo_desc": script_data.get("full_narration", "") + "\n\n#Shorts #Viral",
            "seo_tags": script_data.get("hashtags", ["Shorts", "Viral"])
        }

        upload_kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("📤 Upload to YouTube Shorts", callback_data=f"up:{job_id}")
        ]])

        with open(out_video, "rb") as vf:
            await status_msg.reply_video(
                video=vf,
                caption=caption[:1024],
                parse_mode="Markdown",
                reply_markup=upload_kb,
                supports_streaming=True,
                width=config.TARGET_WIDTH,
                height=config.TARGET_HEIGHT
            )
        await status_msg.delete()

    except Exception as e:
        logger.exception(f"Story job {job_id} failed: {e}")
        await status_msg.edit_text(f"❌ Faceless Video Generation error: {str(e)[:300]}")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles video URLs sent in chat with optional range slicing."""
    if not await guard(update):
        return

    text = update.message.text or ""

    # Check if user is responding to title or description edit prompts
    if context.user_data.get("editing_title_post_id"):
        post_id = context.user_data.pop("editing_title_post_id")
        new_title = text.strip()
        db.update_post(post_id, seo_title=new_title)
        await update.message.reply_text(
            f"✅ **Title Updated!**\n\n✨ **New Title**: `{new_title}`\n\nReady to publish?",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("🚀 Approve & Publish", callback_data=f"auto_appr:{post_id}"),
                    InlineKeyboardButton("❌ Discard", callback_data=f"auto_disc:{post_id}")
                ]
            ]),
            parse_mode="Markdown"
        )
        return

    if context.user_data.get("editing_desc_post_id"):
        post_id = context.user_data.pop("editing_desc_post_id")
        new_desc = text.strip()
        db.update_post(post_id, seo_desc=new_desc)
        await update.message.reply_text(
            f"✅ **Description Updated!**\n\n📝 **New Description**:\n_{new_desc[:250]}..._\n\nReady to publish?",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("🚀 Approve & Publish", callback_data=f"auto_appr:{post_id}"),
                    InlineKeyboardButton("❌ Discard", callback_data=f"auto_disc:{post_id}")
                ]
            ]),
            parse_mode="Markdown"
        )
        return

    m = URL_REGEX.search(text)
    if not m:
        await update.message.reply_text(
            "Please send a valid video link or tap **🚀 Launch Shorts Studio** to upload large video files.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🚀 Launch Shorts Studio", web_app=WebAppInfo(url=get_webapp_url()))
            ]]),
            parse_mode="Markdown"
        )
        return

    url = m.group(0)
    rest = text.replace(url, " ")

    # Check for timestamp range like "30-65"
    r = RANGE_REGEX.search(rest)
    start, end = (int(r.group(1)), int(r.group(2))) if r else (None, None)
    note = RANGE_REGEX.sub("", rest).strip()

    job_id = uuid.uuid4().hex[:8]
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    status_msg = await update.message.reply_text("🔎 Inspecting video link...")
    info = await asyncio.to_thread(ingest.probe_source, url)

    slice_info = f"\n⏱️ **Slice Selected**: `{start}s - {end}s`" if start is not None else ""
    note_info = f"\n📝 **Angle**: _{note}_" if note else ""

    context.bot_data.setdefault("jobs", {})[job_id] = {
        "url": url,
        "job_dir": job_dir,
        "start": start,
        "end": end,
        "note": note,
        "info": info,
        "user_id": update.effective_user.id
    }

    await status_msg.edit_text(
        f"🔗 **Source Verified:**\n`{info.title}`\n📜 **License**: {info.license}{slice_info}{note_info}\n\nSelect a Transformation Preset to generate your YouTube Short:",
        reply_markup=get_preset_markup(job_id),
        parse_mode="Markdown"
    )

async def handle_video_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles direct video files sent to the bot (subject to Telegram 20MB bot limit)."""
    if not await guard(update):
        return

    msg = update.message
    video_obj = msg.video or msg.document
    if not video_obj:
        return

    if video_obj.file_size and video_obj.file_size > 20 * 1024 * 1024:
        await msg.reply_text(
            "⚠️ **File Exceeds Telegram's 20MB Bot Limit**\n\n"
            "The standard Telegram Bot API cannot download files larger than 20MB directly in chat.\n\n"
            "👉 **Solution**: Tap the button below to upload up to **500 MB** directly through the Mini App!",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🚀 Open Shorts Studio (Up to 500MB)", web_app=WebAppInfo(url=get_webapp_url()))
            ]]),
            parse_mode="Markdown"
        )
        return

    caption = msg.caption or ""
    r = RANGE_REGEX.search(caption)
    start, end = (int(r.group(1)), int(r.group(2))) if r else (None, None)
    note = RANGE_REGEX.sub("", caption).strip()

    status_msg = await msg.reply_text("📥 Receiving video file from Telegram...")
    job_id = uuid.uuid4().hex[:8]
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file_path = job_dir / "source.mp4"

    tg_file = await video_obj.get_file()
    await tg_file.download_to_drive(local_file_path)

    context.bot_data.setdefault("jobs", {})[job_id] = {
        "local_file": local_file_path,
        "job_dir": job_dir,
        "start": start,
        "end": end,
        "note": note,
        "title": caption[:60] if caption else f"Uploaded Video {job_id}",
        "user_id": update.effective_user.id
    }

    await status_msg.edit_text(
        "✅ **Video Received!**\nSelect a Transformation Preset to generate your YouTube Short:",
        reply_markup=get_preset_markup(job_id),
        parse_mode="Markdown"
    )

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles callback queries from inline buttons."""
    if not await guard(update):
        return

    query = update.callback_query
    await query.answer()

    data = query.data
    if data == "btn_settings":
        return await settings_command(update, context)
    elif data == "btn_mode":
        return await mode_command(update, context)
    elif data == "btn_privacy":
        return await privacy_command(update, context)
    elif data == "btn_watch":
        return await watch_command(update, context)
    elif data == "btn_queue":
        return await queue_command(update, context)

    # Posting Mode Toggles
    if data.startswith("set_mode:"):
        _, new_mode = data.split(":")
        db.set_setting("global_mode", new_mode)
        mode_label = "🛡️ Mode A: Approval Required" if new_mode == "approval" else "⚡ Mode B: 100% Real-Time Auto-Pilot"
        await query.edit_message_text(f"✅ **Posting Mode Updated to {mode_label}!**\nUse `/mode` or `/settings` anytime to change.", parse_mode="Markdown")
        return

    # Source Viral Inspection callback
    if data.startswith("src_insp:"):
        sid = int(data.split(":")[1])
        source = db.get_source(sid)
        if source:
            await inspect_and_suggest_viral(update, context, source)
        return

    # Source Mode Toggle callback
    if data.startswith("src_mode_toggle:"):
        parts = data.split(":")
        sid = int(parts[1])
        mode = parts[2]
        db.update_source_mode(sid, mode)
        label = "🛡️ Mode A (Approval)" if mode == "approval" else "⚡ Mode B (Autopilot)"
        await query.edit_message_text(f"✅ Source `#{sid}` updated to **{label}**!\nUse `/watch list` to review.", parse_mode="Markdown")
        return

    # Ingest Viral Catalog Selection callback
    if data.startswith("cat_q:"):
        parts = data.split(":")
        source_id = int(parts[1])
        mode = parts[2]
        cadence = int(parts[3])

        cached_items = context.bot_data.get("catalog_cache", {}).get(str(source_id), [])
        if not cached_items:
            source = db.get_source(source_id)
            if source:
                cat = await asyncio.to_thread(watcher.inspect_source_catalog, source["target_url"], limit=10, sort_by="views")
                cached_items = [x for x in cat.get("items", []) if not x.get("is_processed")][:3]

        if not cached_items:
            await query.edit_message_text("⚠️ No videos available to queue or catalog expired. Try `/watch inspect` again.", parse_mode="Markdown")
            return

        source = db.get_source(source_id) or {
            "id": source_id,
            "platform": cached_items[0].get("platform", "youtube"),
            "name": f"Source #{source_id}",
            "preset": "quick_transform",
            "mode_override": mode
        }

        res = await watcher.queue_catalog_items(
            source_id=source_id,
            items=cached_items,
            mode=mode,
            preset=source.get("preset", "quick_transform"),
            cadence_per_day=cadence,
            start_now=True,
            bot_app=context.application
        )

        mode_label = "🛡️ Mode A: Approval Required" if mode == "approval" else "⚡ Mode B: Autopilot (Direct Upload)"
        cad_label = f" (Drip {cadence} video/day)" if cadence > 0 else " (Processing now)"
        await query.edit_message_text(
            f"✅ **Queued {len(cached_items)} Viral Videos Successfully!**\n\n"
            f"• **Target Mode**: `{mode_label}`\n"
            f"• **Schedule**: `{cad_label}`\n\n"
            f"Rendering has started in the background. Use `/queue` to track approval and release status!",
            parse_mode="Markdown"
        )
        return

    # YouTube Privacy Toggles
    if data.startswith("set_privacy:"):
        _, new_privacy = data.split(":")
        db.set_setting("youtube_privacy", new_privacy)
        await query.edit_message_text(f"✅ **YouTube Upload Privacy Set to `{new_privacy}`!**", parse_mode="Markdown")
        return

    # Monitored Sources Controls
    if data.startswith("src_toggle:"):
        _, sid = data.split(":")
        db.toggle_source(int(sid))
        return await watch_command(update, context)
    elif data.startswith("src_del:"):
        _, sid = data.split(":")
        db.delete_source(int(sid))
        return await watch_command(update, context)
    elif data == "src_check_now":
        await query.edit_message_text("🔍 Scanning all accounts now...")
        res = await watcher.check_all_monitored_sources(context.application)
        await query.message.reply_text(
            f"✅ **Scan Complete!**\n• Checked: {res['sources_checked']} sources\n• New posts queued: {res['new_posts']}"
        )
        return

    # Post Approval Queue Handlers (Mode A)
    if data.startswith("auto_appr:"):
        _, post_id_str = data.split(":")
        post_id = int(post_id_str)
        post = db.get_post(post_id)

        # Extract fallback title and description from message caption if db record missing
        msg_caption = (query.message.caption or "") if query.message else ""
        seo_title = post.get("seo_title") if post else ""
        seo_desc = post.get("seo_desc") if post else ""
        seo_tags = post.get("seo_tags") if post else ["Shorts", "Viral"]

        if not seo_title and msg_caption:
            t_m = re.search(r'\*\*Title\*\*:\s*([^\n]+)', msg_caption)
            seo_title = t_m.group(1).strip() if t_m else "Viral YouTube Short #Shorts"
        if not seo_desc and msg_caption:
            d_m = re.search(r'\*\*Description\*\*:\s*([\s\S]+?)(?:👇|\Z)', msg_caption)
            seo_desc = d_m.group(1).strip() if d_m else "#Shorts #Viral"

        # Check if local video file exists on disk
        video_path = Path(post["rendered_video_path"]) if post and post.get("rendered_video_path") else None
        
        # If missing on disk (e.g. server rebooted or >2h passed), recover directly from Telegram Cloud!
        if not video_path or not video_path.exists():
            if query.message and query.message.video:
                try:
                    await query.edit_message_caption("⏳ **Restoring video from Telegram Cloud CDN...**")
                    temp_dir = config.WORK_DIR / f"recovery_{post_id}"
                    temp_dir.mkdir(parents=True, exist_ok=True)
                    video_path = temp_dir / "short.mp4"
                    tg_file = await query.message.video.get_file()
                    await tg_file.download_to_drive(video_path)
                    if post:
                        db.update_post(post_id, rendered_video_path=str(video_path))
                except Exception as dl_err:
                    logger.error(f"Failed to recover video from Telegram message: {dl_err}")
                    return await query.message.reply_text("❌ Rendered video file missing on disk and could not be recovered from Telegram.")
            else:
                return await query.message.reply_text("❌ Rendered video file missing on disk.")

        await query.edit_message_caption("🚀 **Uploading to YouTube Shorts via YouTube Data API...**")
        if post:
            db.update_post(post_id, status="uploading")
        
        privacy = db.get_setting("youtube_privacy", config.YOUTUBE_PRIVACY or "private")
        res = await asyncio.to_thread(
            upload.upload_short,
            video_path=video_path,
            title=seo_title or "Viral YouTube Short #Shorts",
            description=seo_desc or "#Shorts #Viral",
            tags=seo_tags or ["Shorts", "Viral"],
            privacy=privacy
        )

        if res.get("status") == "success":
            db.update_post(
                post_id,
                status="posted",
                youtube_video_id=res.get("video_id", ""),
                youtube_url=res.get("video_url", "")
            )
            # Promote Obsidian note from Queue to Published
            try:
                from pipeline import obsidian_sync
                obsidian_sync.promote_short_to_published(
                    identifier=f"post_{post_id}",
                    title=post.get("seo_title") or post.get("title"),
                    video_meta={
                        "title": post["seo_title"],
                        "youtube_url": res.get("video_url", ""),
                        "source_url": post.get("source_url", ""),
                        "topic_title": post.get("title", ""),
                        "description": post["seo_desc"],
                        "hashtags": post.get("seo_tags") or []
                    }
                )
            except Exception:
                pass

            # Dispatch n8n event for cross-posting
            try:
                from pipeline import n8n_client
                asyncio.create_task(n8n_client.dispatch_event("video.published", {
                    "post_id": post_id,
                    "title": post["seo_title"],
                    "youtube_url": res.get("video_url", ""),
                    "source_url": post.get("source_url", ""),
                    "privacy": res.get("privacy", privacy)
                }))
            except Exception:
                pass

            await query.edit_message_caption(
                f"🎉 **Published Successfully to YouTube Shorts!**\n\n"
                f"✨ **Title**: {post['seo_title']}\n"
                f"🔗 [Watch Short on YouTube]({res['video_url']})\n"
                f"🔒 Status: Saved as `{res['privacy']}`.",
                parse_mode="Markdown"
            )
        else:
            db.update_post(post_id, status="failed", error_message=res.get("message", "Upload error"))
            retry_kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 Retry Upload", callback_data=f"auto_appr:{post_id}"),
                InlineKeyboardButton("❌ Discard", callback_data=f"auto_disc:{post_id}")
            ]])
            await query.edit_message_caption(
                f"⚠️ **YouTube Upload Notice**:\n{res.get('message', 'Upload error')}",
                reply_markup=retry_kb
            )
        return

    elif data.startswith("auto_disc:"):
        _, post_id_str = data.split(":")
        post_id = int(post_id_str)
        post = db.get_post(post_id)
        db.update_post(post_id, status="discarded")
        if post and post.get("rendered_video_path"):
            try:
                Path(post["rendered_video_path"]).unlink(missing_ok=True)
            except Exception:
                pass

        # Move Obsidian note to Discarded
        try:
            from pipeline import obsidian_sync
            obsidian_sync.discard_short_note(
                identifier=f"post_{post_id}",
                title=post.get("seo_title") or (post.get("title") if post else "")
            )
        except Exception:
            pass

        # Dispatch n8n event
        try:
            from pipeline import n8n_client
            asyncio.create_task(n8n_client.dispatch_event("post.discarded", {
                "post_id": post_id,
                "title": post.get("seo_title") if post else ""
            }))
        except Exception:
            pass

        await query.edit_message_caption("❌ **Post Discarded.** This video will not be published to YouTube.")
        return

    elif data.startswith("auto_edittitle:"):
        _, post_id_str = data.split(":")
        context.user_data["editing_title_post_id"] = int(post_id_str)
        await query.message.reply_text(
            "✏️ **Edit Title**: Please type and send your revised YouTube title in this chat now:",
            parse_mode="Markdown"
        )
        return

    elif data.startswith("auto_editdesc:"):
        _, post_id_str = data.split(":")
        context.user_data["editing_desc_post_id"] = int(post_id_str)
        await query.message.reply_text(
            "📝 **Edit Description**: Please type and send your revised description in this chat now:",
            parse_mode="Markdown"
        )
        return

    if data.startswith("preset:"):
        _, job_id, preset_key = data.split(":")
        job = context.bot_data.get("jobs", {}).get(job_id)
        if not job:
            return await query.edit_message_text("❌ Session expired. Please send the link or video again.")

        preset = config.PRESETS.get(preset_key, config.PRESETS["recap"])
        status_msg = await query.edit_message_text(f"⏳ **Step 1/4**: Ingesting video stream ({preset['title']})...")

        # Run pipeline asynchronously in background task
        asyncio.create_task(run_chat_job(context.application, status_msg, job_id, preset_key, job))

    elif data.startswith("up:"):
        _, job_id = data.split(":")
        job = context.bot_data.get("jobs", {}).get(job_id)
        if not job or "output_video" not in job:
            return await query.message.reply_text("❌ Video file expired. Please generate it again.")

        status_msg = await query.message.reply_text("🚀 Uploading to YouTube Shorts via YouTube Data API...")
        res = await asyncio.to_thread(
            upload.upload_short,
            video_path=job["output_video"],
            title=job.get("seo_title", "Viral Short #Shorts"),
            description=job.get("seo_desc", "#Shorts #Viral"),
            tags=job.get("seo_tags", ["Shorts", "Viral"])
        )

        if res.get("status") == "success":
            await status_msg.edit_text(
                f"🎉 **Uploaded Successfully to YouTube!**\n\n"
                f"🔗 [Watch Short on YouTube]({res['video_url']})\n"
                f"📌 Status: Saved as `{res['privacy']}` for review in YouTube Studio.",
                parse_mode="Markdown"
            )
        else:
            await status_msg.edit_text(f"⚠️ **YouTube Upload Notice**:\n{res.get('message', 'Upload error')}")

async def run_chat_job(app: Application, status_msg, job_id: str, preset_key: str, job: dict):
    """Executes the pipeline for chat interactions with decoupled concurrency."""
    job_dir = job["job_dir"]
    preset = config.PRESETS.get(preset_key, config.PRESETS["recap"])
    meta_dict = {}

    try:
        # Step 1: Ingest or verify source
        if "local_file" in job:
            clip_path = job["local_file"]
            title = job.get("title", "Uploaded Video")
            meta_dict = {"title": title}
        else:
            clip_path, meta_dict = await asyncio.to_thread(
                ingest.download_clip, job["url"], job_dir, start=job.get("start"), end=job.get("end")
            )
            title = job["info"].title or meta_dict.get("title") or clip_path.stem

        dur_info = await asyncio.to_thread(render.probe_video_stream, clip_path)
        effective_dur = min(max(dur_info["duration"], 10.0), config.MAX_SHORT_DURATION)

        # Parse user note for optional custom movie, song, color grade, or watermark overrides
        note_text = job.get("note", "")
        custom_movie = ""
        custom_music = ""
        chosen_grade = "warm_blockbuster"
        chosen_pos = "top"

        m_movie = re.search(r'(?:movie|film|title)\s*:\s*([^,\n]+)', note_text, re.I)
        if m_movie:
            custom_movie = m_movie.group(1).strip()
        m_song = re.search(r'(?:song|music|audio)\s*:\s*([^,\n]+)', note_text, re.I)
        if m_song:
            custom_music = m_song.group(1).strip()
        m_grade = re.search(r'(?:grade|color|filter)\s*:\s*([a-zA-Z0-9_-]+)', note_text, re.I)
        if m_grade:
            raw_grade = m_grade.group(1).lower().strip()
            if raw_grade in config.COLOR_GRADES:
                chosen_grade = raw_grade
        m_pos = re.search(r'(?:logo|watermark|pos)\s*:\s*([a-zA-Z]+)', note_text, re.I)
        if m_pos:
            raw_pos = m_pos.group(1).lower().strip()
            if raw_pos in config.WATERMARK_POSITIONS or raw_pos == "none":
                chosen_pos = raw_pos

        # Step 2: AI Script & Audio Treatment
        chosen_audio_mode = "outro_hook"
        m_audio = re.search(r'(?:audio|voice|voiceover)\s*:\s*([a-zA-Z_-]+)', note_text, re.I)
        if m_audio:
            raw_audio = m_audio.group(1).lower().strip()
            if raw_audio in ("original", "raw", "original_only"):
                chosen_audio_mode = "original_only"
            elif raw_audio in ("recap", "full", "full_ai"):
                chosen_audio_mode = "full_ai"
            elif raw_audio in ("mute", "mute_original"):
                chosen_audio_mode = "mute_original"
            elif raw_audio in ("outro", "outro_hook", "hook"):
                chosen_audio_mode = "outro_hook"

        script_data = None
        voice_file = None
        ass_file = None
        voice_delay_sec = 0.0

        chosen_caption_style = "frosted_box"
        m_cap = re.search(r'(?:caption|sub|subtitle)\s*:\s*([a-zA-Z_-]+)', note_text, re.I)
        if m_cap:
            raw_c = m_cap.group(1).lower().strip()
            if raw_c in ("pop", "karaoke_pop", "classic"):
                chosen_caption_style = "karaoke_pop"
            elif raw_c in ("solid", "solid_box", "black"):
                chosen_caption_style = "solid_box"

        chosen_wm_style = "wide_torso"
        m_wm_style = re.search(r'(?:mask|delogo|cover)\s*:\s*([a-zA-Z_-]+)', note_text, re.I)
        if m_wm_style:
            raw_w = m_wm_style.group(1).lower().strip()
            if raw_w in ("cover", "top", "bottom"):
                chosen_wm_style = "cover"
            elif raw_w in ("clean", "transparent", "none"):
                chosen_wm_style = "transparent"

        if preset_key != "quick_transform":
            await status_msg.edit_text(f"🎙️ **Step 2/4**: Multimodal AI Vision & Scripting ({preset['title']})...")
            script_data = await asyncio.to_thread(
                script.generate_script,
                title=title,
                mode=preset_key,
                note=note_text,
                seconds=effective_dur,
                video_path=clip_path,
                job_dir=job_dir,
                custom_movie_title=custom_movie,
                custom_music_track=custom_music,
                outro_cta="comment_for_title",
                source_meta=meta_dict
            )

            voice = preset.get("voice", config.DEFAULT_VOICE)
            voice_path = job_dir / "voice.mp3"
            ass_path = job_dir / "cap.ass"

            if chosen_audio_mode == "original_only":
                voice_file = None
                ass_path = job_dir / "watermark.ass"
                captions.write_karaoke_ass([], ass_path, watermark=config.DEFAULT_WATERMARK, caption_style=chosen_caption_style)
                ass_file = "watermark.ass"
                voice_delay_sec = 0.0
            elif chosen_audio_mode == "outro_hook":
                outro_text = "Follow, like and comment for movie title and more videos!"
                words = await tts.synthesize_voiceover(outro_text, voice, voice_path)
                voice_info = await asyncio.to_thread(render.probe_video_stream, voice_path)
                voice_dur = voice_info.get("duration", 3.2)
                voice_delay_sec = max(0.0, effective_dur - voice_dur - 0.3)
                captions.write_karaoke_ass(words, ass_path, watermark=config.DEFAULT_WATERMARK, time_offset=voice_delay_sec, caption_style=chosen_caption_style)
                voice_file = "voice.mp3"
                ass_file = "cap.ass"
            else:
                words = await tts.synthesize_voiceover(script_data["narration"], voice, voice_path)
                captions.write_karaoke_ass(words, ass_path, watermark=config.DEFAULT_WATERMARK, time_offset=0.0, caption_style=chosen_caption_style)
                voice_file = "voice.mp3"
                ass_file = "cap.ass"
                voice_delay_sec = 0.0
        else:
            chosen_audio_mode = "original_only"
            ass_path = job_dir / "watermark.ass"
            captions.write_karaoke_ass([], ass_path, watermark=config.DEFAULT_WATERMARK, caption_style=chosen_caption_style)
            voice_file = None
            ass_file = "watermark.ass"

        chosen_format = "short"
        m_format = re.search(r'(?:format|type|length)\s*:\s*(long|full|short)', note_text, re.I)
        if m_format:
            chosen_format = "long" if m_format.group(1).lower() in ("long", "full") else "short"

        # Step 3: Pure FFmpeg Adaptive Render (CPU Semaphore Locked)
        format_label = "9:16 Short" if chosen_format == "short" else "Long-Form Video"
        await status_msg.edit_text(f"🎬 **Step 3/4**: Rendering {format_label} (anti-watermark shield & color grade)...")
        async with server.RENDER_SEMAPHORE:
            out_path = await asyncio.to_thread(
                render.render_short,
                job_dir=job_dir,
                clip_filename=clip_path.name,
                voice_filename=voice_file,
                subtitles_filename=ass_file,
                out_filename="short.mp4" if chosen_format == "short" else "video.mp4",
                mode=preset_key,
                color_grade=chosen_grade,
                watermark_pos=chosen_pos,
                video_format=chosen_format,
                audio_mode=chosen_audio_mode,
                voice_delay_sec=voice_delay_sec,
                watermark_style=chosen_wm_style
            )

        job["output_video"] = out_path
        seo_title = script_data["title"] if script_data else f"{title} #Shorts"
        content_type = "gist" if preset_key == "gist" else "movie"
        seo_desc = script_data["description"] if script_data else script.format_viral_description(custom_movie or title, custom_music or "Original Sound", ["Shorts", "Viral", "edit"], content_type=content_type)
        seo_tags = script_data.get("hashtags", ["Shorts", "Viral"]) if script_data else ["Shorts", "Viral"]

        job["seo_title"] = seo_title
        job["seo_desc"] = seo_desc
        job["seo_tags"] = seo_tags

        # Step 4: Deliver to Telegram User
        await status_msg.edit_text("✅ **Step 4/4**: Uploading video to Telegram...")

        caption_header = f"🎬 **Generated YouTube Short**\n\n📌 **Title**: {seo_title}\n"
        if script_data:
            if script_data.get("movie_title"):
                caption_header += f"🍿 **Movie**: {script_data['movie_title']}\n"
            if script_data.get("music_track"):
                caption_header += f"🎵 **Music**: {script_data['music_track']}\n"
            caption_header += f"\n📝 **Script**: _{script_data['narration']}_\n"

        upload_kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("📤 Upload to YouTube Shorts", callback_data=f"up:{job_id}")
        ]])

        with open(out_path, "rb") as video_file:
            await status_msg.reply_video(
                video=video_file,
                caption=caption_header[:1024],
                parse_mode="Markdown",
                reply_markup=upload_kb,
                supports_streaming=True,
                width=config.TARGET_WIDTH,
                height=config.TARGET_HEIGHT
            )
        await status_msg.delete()

    except Exception as e:
        logger.exception(f"Chat job {job_id} failed: {e}")
        await status_msg.edit_text(f"❌ Transformation error: {str(e)[:300]}")

async def post_init(application: Application):
    """Initializes the background web server and social watcher on bot startup."""
    await server.start_web_server()
    asyncio.create_task(watcher.start_watcher_background_loop(application))

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log the error and inform user if possible."""
    err_msg = str(context.error or "")
    if "Conflict" in err_msg:
        logger.warning(f"Transient polling conflict (normal during redeploy rollout): {err_msg}")
        return
    logger.error("Exception while handling an update:", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text("⚠️ An internal error occurred. Please try again.")
        except Exception:
            pass

def main():
    """Starts the Telegram Bot, Social Media Watcher, and background Mini App server."""
    if not config.TELEGRAM_BOT_TOKEN:
        print("❌ Error: TELEGRAM_BOT_TOKEN is missing in .env!", flush=True)
        return

    app = (
        Application.builder()
        .token(config.TELEGRAM_BOT_TOKEN)
        .post_init(post_init)
        .read_timeout(120)
        .write_timeout(120)
        .connect_timeout(30)
        .pool_timeout(60)
        .build()
    )

    app.add_handler(CommandHandler(["start", "help"], start_command))
    app.add_handler(CommandHandler("mode", mode_command))
    app.add_handler(CommandHandler("watch", watch_command))
    app.add_handler(CommandHandler(["queue", "pending"], queue_command))
    app.add_handler(CommandHandler("privacy", privacy_command))
    app.add_handler(CommandHandler("settings", settings_command))
    app.add_handler(CommandHandler("clean", clean_command))
    app.add_handler(CommandHandler("logs", logs_command))
    app.add_handler(CommandHandler(["vault", "syncvault"], vault_command))
    app.add_handler(CommandHandler(["story", "faceless"], story_command))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, handle_video_file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_error_handler(error_handler)

    print(f"🚀 Shorts Studio Pro Bot, Social Watcher & Mini App Server are running!", flush=True)
    app.run_polling()

if __name__ == "__main__":
    main()
