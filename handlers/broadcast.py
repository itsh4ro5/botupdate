# -*- coding: utf-8 -*-
import asyncio
from datetime import datetime, timedelta
import io
import os
import re
import traceback
import time
import urllib.parse
import logging
import json
import config
from config import *
import telepyro_plus as tp
import pyrogram
from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import (
    ChatAdminRequired,
    FloodWait,
    InputUserDeactivated,
    PeerIdInvalid,
    RPCError,
    SessionPasswordNeeded,
    UserIsBlocked,
    UserNotParticipant,
)
from pyrogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    ChatJoinRequest,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaAnimation,
    InputMediaAudio,
    InputMediaDocument,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
    WebAppInfo,
)

from bot_api_bridge import (
    send_ephemeral_reply,
    send_html_widget,
    edit_widget_data,
    get_topic_deeplink,
    build_demands_console_card,
    build_giveaway_claim_card,
    build_interactive_broadcast_card,
    build_student_wallet_widget,
    build_batch_details_widget,
    build_leaderboard_widget,
    to_pyrogram_markup,
)

logger = logging.getLogger(__name__)
from .common import *
from .common import _SYNC_IN_PROGRESS, _BOT_SELF_ID

_BROADCAST_CANCEL_EVENTS: dict[int, asyncio.Event] = {}

_BC_AUDIENCE_OPTIONS = [
    ("all", "🌐 All Students"),
    ("vip", "👑 VIP Only"),
    ("normal", "👤 Normal Students"),
    ("free_locked", "🔒 Non-Unlocked Free Tier"),
]

_BC_TTL_OPTIONS = [
    (0, "♾️ Permanent"),
    (60, "⏱️ 60s Ephemeral"),
    (1800, "⏳ 30 Mins"),
    (3600, "🕐 1 Hour"),
    (21600, "🕒 6 Hours"),
    (86400, "📅 24 Hours"),
]

_BC_EFFECT_OPTIONS = [
    ("auto", "✨ Auto Celebration", "🎉"),
    ("fire", "🔥 Fire Boost", "🔥"),
    ("heart", "❤️ Appreciation", "❤️"),
    ("thumbs", "👍 Like Effect", "👍"),
    ("off", "🚫 No Effect", None),
]


def _resolve_broadcast_targets(audience: str = "all") -> list[int]:
    """Resolve unique integer user IDs filtered by Broadcast Studio v2 audience."""
    targets: list[int] = []
    seen: set[int] = set()
    blocked_set = {str(x) for x in DB.get("BLOCKED_USERS", [])}
    for raw_uid, udata in DB.get("USER_DATA", {}).items():
        if not str(raw_uid).lstrip("-").isdigit():
            continue
        uid_int = int(raw_uid)
        if uid_int in seen or str(uid_int) in blocked_set:
            continue
        tier = (udata or {}).get("tier", "normal")
        if audience == "vip" and tier != "vip":
            continue
        if audience == "normal" and tier == "vip":
            continue
        if audience == "free_locked" and (udata or {}).get("free_unlocked", False):
            continue
        seen.add(uid_int)
        targets.append(uid_int)
    return targets


def _cycle_option(options: list[tuple], current):
    for i, opt in enumerate(options):
        if opt[0] == current:
            return options[(i + 1) % len(options)]
    return options[0]


def _opt_label(options: list[tuple], current) -> str:
    for opt in options:
        if opt[0] == current:
            return opt[1]
    return options[0][1]


def _build_preset_rich_msg(mode: str, raw_text: str):
    """Build a TelePyro+ campaign card from '|' delimited admin input."""
    parts = [p.strip() for p in (raw_text or "").split("|")]
    if mode == "promo":
        title = parts[0] or "🔥 Special Study Offer"
        desc = parts[1] if len(parts) > 1 and parts[1] else "Limited-time batch unlock & bonus study rewards live now!"
        new_p = parts[2] if len(parts) > 2 and parts[2] else None
        old_p = parts[3] if len(parts) > 3 and parts[3] else None
        coupon = parts[4].upper() if len(parts) > 4 and parts[4] else None
        hrs = int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else 24
        return tp.promo_card(
            title,
            desc,
            new_price=new_p,
            old_price=old_p,
            ends_at=timedelta(hours=hrs) if hrs > 0 else None,
            coupon=coupon,
            cta_buttons=[
                tp.btn("🌟 Open Student Hub", "u_main", style=tp.Style.SUCCESS),
                tp.btn("🎟️ Redeem Voucher", "redeem_voucher_btn", style=tp.Style.PRIMARY),
            ],
        )
    if mode == "release":
        version = parts[0] or "v2.0"
        highlights = parts[1] if len(parts) > 1 and parts[1] else "Major speed, interactive UI & AI Tutor upgrades are now live!"
        raw_changes = parts[2] if len(parts) > 2 else ""
        changes = [c.strip() for c in raw_changes.split(";") if c.strip()]
        return tp.release_card(
            version,
            highlights,
            changes=changes,
            cta_buttons=[
                tp.btn("🚀 Explore Updates", "u_main", style=tp.Style.PRIMARY),
                tp.btn("🤖 Try AI Tutor", "menu_ai_tutor", style=tp.Style.SUCCESS),
            ],
        )
    if mode == "alert":
        title = parts[0] or "⚠️ Important Bot Notice"
        msg_text = parts[1] if len(parts) > 1 and parts[1] else raw_text
        level = parts[2].lower() if len(parts) > 2 and parts[2].lower() in ("info", "warn", "danger") else "warn"
        mins = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        return tp.alert_card(
            title,
            msg_text,
            level=level,
            ends_at=timedelta(minutes=mins) if mins > 0 else None,
            cta_buttons=[tp.btn("🏠 Main Menu", "u_main", style=tp.Style.PRIMARY)],
        )
    # digest
    title = parts[0] or "📰 Daily Study Digest"
    subtitle = parts[1] if len(parts) > 1 and parts[1] else "Curated Exam Updates & Active Batches"
    sec_raw = parts[2] if len(parts) > 2 else raw_text
    sections = []
    for chunk in sec_raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            k, v = chunk.split(":", 1)
            sections.append((k.strip(), v.strip()))
        else:
            sections.append(("📌 Update", chunk))
    if not sections:
        sections = [("📌 Highlights", subtitle)]
    return tp.digest_card(
        title,
        sections,
        subtitle=subtitle,
        summary_stats={
            "Students": str(len(DB.get("USER_DATA", {}))),
            "Batches": str(len(DB.get("ALL_CHATS", {}))),
        },
        cta_buttons=[
            tp.btn("🌐 All Batches", "all_batches_0", style=tp.Style.PRIMARY),
            tp.btn("🧠 Quick Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS),
        ],
    )


def _build_studio_home_card():
    return tp.card(
        "📡 Broadcast Studio v2 (TelePyro+)",
        subtitle="Select a Smart Campaign Preset OR send any custom text/media directly",
        blocks=[
            tp.para(
                "Aap direct koi bhi ",
                tp.bold("text, photo, video, ya document"),
                " yahan bhej sakte hain — ya niche se ek ",
                tp.bold("Interactive Card Template"),
                " chunein:",
            ),
            tp.callout(
                "• Auto-Delete TTL Timer (60s se 24h tak self-destruct)\n"
                "• Celebration Message Effects & Dry-Run Audience Preview\n"
                "• Live Progress Bar with Instant Cancel & CSV Delivery Report",
                title="Studio v2 Superpowers",
                kind="tip",
            ),
        ],
        buttons_rows=[
            *tp.button_grid(
                [
                    tp.btn("🎯 Promo Offer Card", "bcs_mode_promo", style=tp.Style.SUCCESS),
                    tp.btn("🚀 Release Notes Card", "bcs_mode_release", style=tp.Style.PRIMARY),
                    tp.btn("⚠️ Alert / ETA Card", "bcs_mode_alert", style=tp.Style.DANGER),
                    tp.btn("📰 Study Digest Card", "bcs_mode_digest", style=tp.Style.PRIMARY),
                    tp.btn("📊 Live Poll / Quiz", "bcs_mode_poll", style=tp.Style.SUCCESS),
                    tp.btn("❌ Cancel", "bc_no", style=tp.Style.DANGER),
                ],
                cols=2,
            )
        ],
    )


def _build_preflight_card(state: dict):
    audience = state.get("audience", "all")
    ttl = int(state.get("ttl", 0))
    effect = state.get("effect", "auto")
    mode = state.get("mode", "custom")
    targets = _resolve_broadcast_targets(audience)
    mode_labels = {
        "custom": "📝 Custom Media / Message",
        "promo": "🎯 Promo Offer Card",
        "release": "🚀 Feature Release Card",
        "alert": "⚠️ Alert / ETA Card",
        "digest": "📰 Study Digest Card",
    }
    return tp.card(
        "🛫 Broadcast Pre-Flight Configurator",
        subtitle="Tune audience, self-destruct timer & celebration effects before launch",
        blocks=[
            tp.kv_table(
                {
                    "Template Mode": mode_labels.get(mode, mode.title()),
                    "Audience": f"{_opt_label(_BC_AUDIENCE_OPTIONS, audience)} ({len(targets)} users)",
                    "Self-Destruct": _opt_label(_BC_TTL_OPTIONS, ttl),
                    "Message Effect": _opt_label(_BC_EFFECT_OPTIONS, effect),
                },
            ),
            tp.callout(
                "Tap buttons below to switch Audience / Auto-Delete / Effect, preview in DM, or run a safe Dry-Run!",
                kind="info",
            ),
        ],
        buttons_rows=[
            tp.buttons(
                tp.btn(f"👥 Audience: {_opt_label(_BC_AUDIENCE_OPTIONS, audience)}", "bcs_aud_cycle", style=tp.Style.PRIMARY),
            ),
            tp.buttons(
                tp.btn(f"⏳ TTL: {_opt_label(_BC_TTL_OPTIONS, ttl)}", "bcs_ttl_cycle", style=tp.Style.DEFAULT),
                tp.btn(f"✨ Effect: {_opt_label(_BC_EFFECT_OPTIONS, effect)}", "bcs_fx_cycle", style=tp.Style.DEFAULT),
            ),
            tp.buttons(
                tp.btn("👁️ Preview", "bcs_preview", style=tp.Style.PRIMARY),
                tp.btn("🧪 Dry Run", "bcs_dryrun", style=tp.Style.DEFAULT),
            ),
            tp.buttons(
                tp.btn("🚀 Launch Broadcast", "bc_yes", style=tp.Style.SUCCESS),
                tp.btn("❌ Cancel", "bc_no", style=tp.Style.DANGER),
            ),
        ],
    )


async def _resolve_broadcast_effect(client: Client, effect_mode: str):
    if effect_mode == "off":
        return None
    emoji = None
    for key, _, em in _BC_EFFECT_OPTIONS:
        if key == effect_mode:
            emoji = em
            break
    if not emoji:
        return None
    try:
        return await tp.pick_effect(client, emoji)
    except Exception:
        return None


async def cmd_broadcast_start(client: Client, message: Message, user_id: int | None = None):
    uid = user_id or (message.from_user.id if message.from_user else None)
    if not uid:
        return
    ADMIN_WIZARD.pop(uid, None)
    BROADCAST_STATE[uid] = {
        "type": "broadcast",
        "step": "wait_msg",
        "mode": "custom",
        "audience": "all",
        "ttl": 0,
        "effect": "auto",
        "content": None,
        "rich_msg": None,
    }
    await send_card_reply(client, message, _build_studio_home_card())


async def cmd_post_start(client: Client, message: Message, user_id: int | None = None):
    uid = user_id or (message.from_user.id if message.from_user else None)
    if not uid:
        return
    ADMIN_WIZARD.pop(uid, None)
    BROADCAST_STATE[uid] = {"type": "post", "step": "wait_msg"}
    await send_card_reply(
        client,
        message,
        tp.card(
            "📣 Channel & Supergroup Post",
            blocks=[tp.callout("Sabhi batch channels aur supergroups ke 📢 Announcements topic me publish karne ke liye post bhejein:", kind="info")],
        ),
    )


async def get_batch_broadcast_kb(client: Client, cid: int, cname: str):
    import config
    import urllib.parse
    bot_username = getattr(config, 'BOT_USERNAME', None)
    if not bot_username:
        try:
            bot_username = (await client.get_me()).username
        except Exception:
            bot_username = "bot"
    deep_link = f"https://t.me/{bot_username}?start=batch_{cid}"
    share_text = f"🔥 Check out new batch: {cname} on our Bot!"
    share_url = f"https://t.me/share/url?url={urllib.parse.quote(deep_link)}&text={urllib.parse.quote(share_text)}"
    return tp.inline_markup(
        [tp.inline_btn("🚀 Get Access Here", url=deep_link, style=tp.Style.PRIMARY)],
        [tp.inline_btn("📢 Share Batch", url=share_url, style=tp.Style.SUCCESS)],
    )


async def build_batch_announcement_rich_post(
    client: Client,
    cid: int,
    cname: str,
    b_type: str,
    category: str,
    coin_cost: int = None,
    price: str = None,
    photo_path: str = None
):
    """
    Builds a full TelePyro+ Rich Message post with branded headers, dividers,
    and colorful rich buttons (Primary Blue for Get Access, Success Green for Share).
    Returns (rich_msg, fallback_caption, fallback_reply_markup).
    """
    import config
    import os
    import urllib.parse

    bot_username = getattr(config, 'BOT_USERNAME', None)
    if not bot_username:
        try:
            bot_username = (await client.get_me()).username
        except Exception:
            bot_username = "bot"

    deep_link = f"https://t.me/{bot_username}?start=batch_{cid}"
    share_text = f"🔥 Check out new batch: {cname} on our Bot!"
    share_url = f"https://t.me/share/url?url={urllib.parse.quote(deep_link)}&text={urllib.parse.quote(share_text)}"

    type_badge = b_type.upper()
    paid_price = price or DB.get("BATCH_PRICES", {}).get(str(cid))
    cost_text = ""
    if b_type.lower() == 'special' and coin_cost:
        cost_text = f"{coin_cost} Coins"
    elif b_type.lower() == 'paid' and paid_price:
        cost_text = str(paid_price)

    # 1. TelePyro+ 1.2.0 Styled Inline Fallback Keyboard
    kb = tp.inline_markup(
        [tp.inline_btn("🚀 Get Access Here", url=deep_link, style=tp.Style.PRIMARY)],
        [tp.inline_btn("📢 Share Batch", url=share_url, style=tp.Style.SUCCESS)],
    )

    # 2. Standard Fallback HTML Caption
    cost_line = f"\n💰 <b>Price / Cost:</b> <code>{cost_text}</code>" if cost_text else ""
    caption = (
        f"🎉 <b>NEW {type_badge} BATCH ADDED!</b>\n\n"
        f"📦 <b>Name:</b> <code>{cname}</code>\n"
        f"🏷️ <b>Type:</b> <code>{type_badge}</code>\n"
        f"📂 <b>Category:</b> <code>{category}</code>"
        f"{cost_line}\n\n"
        "👉 <i>Click below to get direct access via our Bot:</i>"
    )

    # 3. TelePyro+ Blocks Message
    blocks = []
    if photo_path and os.path.exists(photo_path):
        try:
            blocks.append(tp.photo_block(tp.photo_media(photo_path)))
        except Exception:
            pass

    blocks.append(tp.heading(f"🎉 NEW {type_badge} BATCH ADDED!"))
    blocks.append(tp.divider())
    blocks.append(tp.para("📦 ", tp.bold("Batch Name: "), tp.code(cname)))
    blocks.append(tp.para("🏷️ ", tp.bold("Access Tier: "), tp.bold(f"[{type_badge}]")))
    blocks.append(tp.para("📂 ", tp.bold("Category: "), tp.italic(category)))

    if b_type.lower() == 'special' and coin_cost:
        blocks.append(tp.para("🪙 ", tp.bold("Unlock Cost: "), tp.code(f"{coin_cost} Coins")))
    elif b_type.lower() == 'paid' and paid_price:
        blocks.append(tp.para("💰 ", tp.bold("Enrollment Fee: "), tp.code(str(paid_price))))
    elif b_type.lower() == 'free':
        blocks.append(tp.para("🆓 ", tp.bold("Access: "), tp.bold("100% Free For Everyone")))

    blocks.append(tp.divider())
    blocks.append(tp.para(tp.italic("👉 Click below to get direct access via our Bot:")))
    blocks.append(
        tp.buttons(
            tp.url_btn("🚀 Get Access Here", deep_link, style=tp.Style.PRIMARY),
            tp.url_btn("📢 Share Batch", share_url, style=tp.Style.SUCCESS),
        )
    )

    rich_msg = tp.message(*blocks)
    return rich_msg, caption, kb


async def send_rich_batch_post(
    client: Client,
    chat_id: int | str,
    rich_msg,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
    photo_path: str = None,
    message_thread_id: int = None
):
    """
    Sends the announcement using TelePyro+ Rich Message (with colorful buttons).
    Falls back cleanly to photo or standard message if rich message is not supported.
    """
    cid = int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
    kwargs = {}
    if message_thread_id:
        kwargs["message_thread_id"] = int(message_thread_id)

    # 1. Try sending as Rich Message via telepyro_plus (supports message_thread_id & safe fallback)
    try:
        sent = await tp.send(
            client,
            cid,
            rich_msg,
            **kwargs
        )
        if sent:
            return sent
    except Exception as e:
        logger.debug(f"tp.send rich post failed for {cid}, falling back: {e}")

    # 2. Fallback: tp.send_photo compiles rich_msg into <=1024-char UTF-16 caption + colored InlineKeyboardMarkup
    if photo_path and os.path.exists(photo_path):
        try:
            return await tp.send_photo(client, cid, photo_path, rich_msg, **kwargs)
        except Exception as pe:
            logger.debug(f"tp.send_photo failed for {cid}, falling back to HTML send_photo: {pe}")
            try:
                return await client.send_photo(
                    cid,
                    photo=photo_path,
                    caption=caption,
                    reply_markup=reply_markup,
                    parse_mode=ParseMode.HTML,
                    **kwargs
                )
            except Exception as pe2:
                logger.debug(f"send_photo fallback failed for {cid}: {pe2}")

    # 3. Fallback: standard send_message
    return await client.send_message(
        cid,
        text=caption,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        **kwargs
    )


async def send_batch_update_post(client: Client, cid: int, cname: str, b_type: str, category: str, coin_cost: int = None, price: str = None):
    import config
    import os
    import urllib.parse
    update_channel = getattr(config, 'BATCH_UPDATE_CHANNEL_ID', 0) or config.DB.get('BATCH_UPDATE_CHANNEL_ID', 0) or -1004304703943

    bot_username = getattr(config, 'BOT_USERNAME', None)
    if not bot_username:
        try:
            bot_username = (await client.get_me()).username
        except Exception:
            bot_username = "bot"

    deep_link = f"https://t.me/{bot_username}?start=batch_{cid}"
    type_badge = b_type.upper()

    photo_path = None
    try:
        chat_info = await client.get_chat(cid)
        if chat_info.photo:
            photo_path = await client.download_media(chat_info.photo.big_file_id)
    except Exception:
        pass

    rich_msg, caption, kb = await build_batch_announcement_rich_post(
        client, cid, cname, b_type, category, coin_cost=coin_cost, price=price, photo_path=photo_path
    )

    # 1. Send to dedicated Update Channel (if configured)
    if update_channel:
        try:
            await send_rich_batch_post(client, int(update_channel), rich_msg, caption, kb, photo_path=photo_path)
        except Exception as e:
            logger.error(f"Failed to send to batch update channel: {e}")

    # 2. Send to all Supergroups' Announcements Topics (with 3-day auto-delete TTL)
    candidate_sgs = set()
    for s_id in DB.get("SUPERGROUPS", {}).keys():
        try: candidate_sgs.add(int(s_id))
        except Exception: pass
    for a_id in DB.get("ANNOUNCEMENT_TOPICS", {}).keys():
        try: candidate_sgs.add(int(a_id))
        except Exception: pass

    from .wizards import _check_and_setup_supergroup_announcements

    for g_cid in candidate_sgs:
        try:
            if g_cid == cid:
                continue
            topic_id = DB.get("ANNOUNCEMENT_TOPICS", {}).get(str(g_cid))
            if not topic_id:
                # Auto setup topic on the fly if not created yet
                await _check_and_setup_supergroup_announcements(client, g_cid)
                topic_id = DB.get("ANNOUNCEMENT_TOPICS", {}).get(str(g_cid))

            sent_ann = await send_rich_batch_post(
                client, g_cid, rich_msg, caption, kb, photo_path=photo_path,
                message_thread_id=int(topic_id) if topic_id else None
            )
            if sent_ann:
                DB.setdefault("SCHEDULED_DELETES", []).append({
                    "c": g_cid,
                    "m": sent_ann.id,
                    "t": time.time() + 259200,  # 3 days auto-delete
                })
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Failed to send announcement to group {g_cid}: {e}")

    if photo_path and os.path.exists(photo_path):
        try:
            os.remove(photo_path)
        except Exception:
            pass

    # Auto-notify users who requested this batch
    reqs = DB.get("BATCH_REQUESTS", {})
    matched_uids = set()
    cname_lower = cname.lower()
    for req_text, uids in list(reqs.items()):
        if req_text.lower() in cname_lower or cname_lower in req_text.lower():
            for u in uids:
                matched_uids.add(int(u))

    effect = await tp.pick_effect(client, "🎉") if matched_uids else None
    effect_id = getattr(effect, "id", None) if effect else None

    for target_uid in matched_uids:
        notify_card = tp.card(
            "🎉 Requested Batch Is Now Live!",
            blocks=[
                tp.kv_table(
                    {
                        "Batch Name": str(cname),
                        "Access Tier": tp.badge(type_badge, "live"),
                    },
                ),
                tp.callout(
                    "Aapne is batch ki demand submit ki thi. Ab yeh bot me uplabdh hai!",
                    kind="success",
                ),
            ],
            buttons_rows=[
                tp.buttons(tp.url_btn("🚀 Open Your Requested Batch", deep_link, style=tp.Style.PRIMARY))
            ],
        )
        try:
            await tp.send(client, target_uid, notify_card, effect_id=effect_id)
        except Exception:
            if effect_id is not None:
                try:
                    await tp.send(client, target_uid, notify_card)
                except Exception:
                    pass


async def process_updatepost(client: Client, message: Message):
    raw_id = message.text.strip()
    try:
        cid = int(raw_id)
    except ValueError:
        return await message.reply_text("❌ Error: Batch ID numbers me honi chahiye.", parse_mode=ParseMode.MARKDOWN)

    import config
    cname = config.DB.get("ALL_CHATS", {}).get(cid)
    if not cname:
        return await message.reply_text("❌ Error: Ye Batch ID database me nahi mili.", parse_mode=ParseMode.MARKDOWN)

    b_type = "unknown"
    if cid in config.DB.get("FREE_CHANNELS", {}):
        b_type = "free"
    elif cid in config.DB.get("PAID_CHANNELS", {}):
        b_type = "paid"
    elif cid in config.DB.get("SPECIAL_CHANNELS", {}):
        b_type = "special"

    category = config.DB.get("BATCH_CATEGORIES", {}).get(str(cid), "Other Batches")
    coin_cost = config.DB.get("BATCH_COINS", {}).get(str(cid)) if b_type == "special" else None

    msg = await message.reply_text(f"⏳ Generating update post for `{cname}`...", parse_mode=ParseMode.MARKDOWN)
    await send_batch_update_post(client, cid, cname, b_type, category, coin_cost)
    await msg.edit_text("✅ **Update post successfully sent to the channel!**", parse_mode=ParseMode.MARKDOWN)


async def handle_broadcast_flow(client: Client, message: Message):
    if not message.from_user or message.from_user.id not in BROADCAST_STATE:
        return False
    state = BROADCAST_STATE[message.from_user.id]
    if state["step"] == "wait_preset_input":
        raw_txt = (message.text or message.caption or "").strip()
        if not raw_txt:
            await send_card_reply(
                client,
                message,
                tp.card("⚠️ Empty Input", blocks=[tp.callout("Kripya template format ke hisaab se text bhejein.", kind="warn")]),
            )
            return True
        state["rich_msg"] = _build_preset_rich_msg(state.get("mode", "promo"), raw_txt)
        state["content"] = None
        state["step"] = "confirm"
        await send_card_reply(client, message, _build_preflight_card(state))
        return True

    if state["step"] == "wait_msg":
        state["content"] = message
        state["rich_msg"] = None
        state["step"] = "confirm"
        if state["type"] == "post":
            ttl_card = tp.card(
                "📢 Channel & Supergroup Post Configuration",
                blocks=[
                    tp.callout(
                        "Yeh post sabhi channels aur supergroups ke 📢 Announcements topic me publish hogi.",
                        title="Auto-Delete Timer (Self-Destruct)",
                        kind="info",
                    ),
                    tp.para("⏳ ", tp.bold("Aap is post ko kitne samay baad automatically delete karna chahte hain?")),
                ],
                buttons_rows=[
                    *tp.button_grid(
                        [
                            tp.btn("⏱️ 3 Hours", "post_ttl_3", style=tp.Style.PRIMARY),
                            tp.btn("⏱️ 6 Hours", "post_ttl_6", style=tp.Style.PRIMARY),
                            tp.btn("⏱️ 12 Hours", "post_ttl_12", style=tp.Style.PRIMARY),
                            tp.btn("⏱️ 24 Hours (1 Day)", "post_ttl_24", style=tp.Style.PRIMARY),
                            tp.btn("⏱️ 3 Days", "post_ttl_72", style=tp.Style.SUCCESS),
                            tp.btn("⏱️ 7 Days (1 Wk)", "post_ttl_168", style=tp.Style.SUCCESS),
                        ],
                        cols=2,
                    ),
                    tp.buttons(tp.btn("♾️ Never Delete (Permanent)", "post_ttl_0", style=tp.Style.DEFAULT)),
                    tp.buttons(tp.btn("❌ Cancel Post", "bc_no", style=tp.Style.DANGER)),
                ],
            )
            await send_card_reply(client, message, ttl_card)
            return True
        else:
            await send_card_reply(client, message, _build_preflight_card(state))
            return True
    return False


async def broadcast_callback(client: Client, q: CallbackQuery):
    uid = q.from_user.id
    if q.data == "bcs_cancel":
        ev = _BROADCAST_CANCEL_EVENTS.get(uid)
        if ev:
            ev.set()
            return await q.answer("🛑 Stopping broadcast cleanly...", show_alert=True)
        return await q.answer("No active broadcast to cancel.")

    if uid not in BROADCAST_STATE:
        return await q.answer("Expired")
    state = BROADCAST_STATE[uid]

    if q.data == "bc_no":
        del BROADCAST_STATE[uid]
        return await tp.safe_edit(
            client,
            q.message.chat.id,
            q.message.id,
            tp.card("❌ Action Cancelled", blocks=[tp.callout("Broadcast / Post studio session closed.", kind="info")]),
        )

    if q.data.startswith("bcs_mode_"):
        mode = q.data.replace("bcs_mode_", "", 1)
        if mode == "poll":
            await q.answer()
            BROADCAST_STATE.pop(uid, None)
            return await tp.safe_edit(
                client,
                q.message.chat.id,
                q.message.id,
                tp.card(
                    "📊 Live Poll & Quiz Broadcaster",
                    blocks=[
                        tp.callout(
                            "Seedha command chalayein aur instant interactive Poll Card + Broadcast button payein:\n\n"
                            "/createpoll Aaj konsa subject revise karein? | Polity | Science | Current Affairs | PYQs",
                            title="One-Line Command",
                            kind="tip",
                        )
                    ],
                    buttons_rows=[tp.buttons(tp.btn("🔙 Back to Studio", "dash_comms", style=tp.Style.DANGER))],
                ),
            )
        prompts = {
            "promo": "Title | Description | NewPrice | OldPrice | Coupon | Hours\nExample:\nSSC JE Maha Offer | Complete Non-Tech + Civil Notes | 199 | 499 | SSC50 | 24",
            "release": "Version | Highlights | Feature 1 ; Feature 2 ; Feature 3\nExample:\nv2.5 | AI Doubt Solver & Live Quiz Live! | Live Streaming AI ; Auto-Delete Invites ; Instant Polls",
            "alert": "Title | Message | level(info/warn/danger) | ETA_Minutes\nExample:\nServer Maintenance | Bot 15 min baad restart hoga | warn | 15",
            "digest": "Title | Subtitle | Section1: Summary1 ; Section2: Summary2\nExample:\nWeekly Exam Digest | Top Highlights | Polity: Art 315 Notes Added ; Vacancy: RRB JE 2026 Live",
        }
        state["mode"] = mode
        state["step"] = "wait_preset_input"
        await q.answer()
        return await tp.safe_edit(
            client,
            q.message.chat.id,
            q.message.id,
            tp.card(
                f"✍️ Enter Details for {mode.title()} Card",
                blocks=[
                    tp.callout(prompts.get(mode, "Title | Message"), title="Format Guide", kind="info"),
                    tp.para("Ab upar diye format me apna message type karke bhejein:"),
                ],
                buttons_rows=[tp.buttons(tp.btn("❌ Cancel", "bc_no", style=tp.Style.DANGER))],
            ),
        )

    if q.data == "bcs_aud_cycle":
        state["audience"] = _cycle_option(_BC_AUDIENCE_OPTIONS, state.get("audience", "all"))[0]
        await q.answer("👥 Audience updated")
        return await tp.safe_edit(client, q.message.chat.id, q.message.id, _build_preflight_card(state))

    if q.data == "bcs_ttl_cycle":
        state["ttl"] = _cycle_option(_BC_TTL_OPTIONS, int(state.get("ttl", 0)))[0]
        await q.answer("⏳ Self-Destruct timer updated")
        return await tp.safe_edit(client, q.message.chat.id, q.message.id, _build_preflight_card(state))

    if q.data == "bcs_fx_cycle":
        state["effect"] = _cycle_option(_BC_EFFECT_OPTIONS, state.get("effect", "auto"))[0]
        await q.answer("✨ Message Effect updated")
        return await tp.safe_edit(client, q.message.chat.id, q.message.id, _build_preflight_card(state))

    if q.data == "bcs_preview":
        await q.answer("👁️ Preview sent to DM!")
        eff_obj = await _resolve_broadcast_effect(client, state.get("effect", "auto"))
        eff_id = getattr(eff_obj, "id", None) if eff_obj else None
        if state.get("rich_msg") is not None:
            send_kw = {"effect_id": eff_id} if eff_id else {}
            try:
                await tp.send(client, q.message.chat.id, state["rich_msg"], **send_kw)
            except Exception:
                await tp.send(client, q.message.chat.id, state["rich_msg"])
        elif state.get("content") is not None:
            try:
                await client.copy_message(
                    q.message.chat.id, uid, state["content"].id, **({"effect_id": eff_id} if eff_id else {})
                )
            except Exception:
                await client.copy_message(q.message.chat.id, uid, state["content"].id)
        return

    if q.data == "bcs_dryrun":
        await q.answer("🧪 Running Dry-Run...")
        targets = _resolve_broadcast_targets(state.get("audience", "all"))
        sample_msg = state.get("rich_msg") or tp.card("📝 Custom Message Dry-Run", blocks=[tp.para("Custom copied message ready.")])
        dry_report = await tp.broadcast(client, targets, sample_msg, dry_run=True)
        dry_card = dry_report.to_card(
            title="🧪 Dry-Run Simulation Report",
            footer_text="Zero actual messages were sent — tap Launch Broadcast when ready!",
        )
        dry_card = tp.patch_message(
            dry_card,
            replace_buttons=[
                tp.buttons(
                    tp.btn("🚀 Launch Broadcast", "bc_yes", style=tp.Style.SUCCESS),
                    tp.btn("❌ Cancel", "bc_no", style=tp.Style.DANGER),
                )
            ],
        )
        return await tp.safe_edit(client, q.message.chat.id, q.message.id, dry_card)

    # ---------------------------------------------------------
    # DYNAMIC AUTO-DELETE CHANNELS & SUPERGROUPS POST FLOW
    # ---------------------------------------------------------
    if q.data.startswith("post_ttl_"):
        await q.answer()
        try:
            ttl_hours = int(q.data.split("_")[2])
        except Exception:
            ttl_hours = 0
        ttl_seconds = ttl_hours * 3600
        ttl_label = f"{ttl_hours} Hours" if ttl_hours in [3, 6, 12, 24] else (f"{ttl_hours // 24} Days" if ttl_hours > 24 else "Permanent (Never Delete)")

        await q.edit_message_text(f"⏳ **Publishing Post to Channels & Supergroups...**\n⏱️ Auto-Delete: `{ttl_label}`")

        # Collect unique target channels & supergroups
        target_dict = {}
        for col in ["FREE_CHANNELS", "PAID_CHANNELS", "SPECIAL_CHANNELS", "ALL_CHATS"]:
            for cid, name in DB.get(col, {}).items():
                try:
                    target_dict[int(cid)] = name
                except Exception:
                    pass

        targets = list(target_dict.keys())
        total_targets = len(targets)
        count = 0
        failed_count = 0
        scheduled_count = 0

        for index, tid in enumerate(targets):
            topic_id = DB.get("ANNOUNCEMENT_TOPICS", {}).get(str(tid))
            kwargs = {"message_thread_id": int(topic_id)} if topic_id else {}
            sent_msg = None
            try:
                sent_msg = await client.copy_message(
                    chat_id=int(tid),
                    from_chat_id=uid,
                    message_id=BROADCAST_STATE[uid]["content"].id,
                    **kwargs
                )
                count += 1
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
                try:
                    sent_msg = await client.copy_message(
                        chat_id=int(tid),
                        from_chat_id=uid,
                        message_id=BROADCAST_STATE[uid]["content"].id,
                        **kwargs
                    )
                    count += 1
                except Exception:
                    failed_count += 1
            except Exception as e:
                failed_count += 1
                logger.error(f"Post error in chat {tid}: {e}")

            if sent_msg and ttl_seconds > 0:
                DB.setdefault("SCHEDULED_DELETES", []).append({
                    "c": int(tid),
                    "m": sent_msg.id,
                    "t": time.time() + ttl_seconds,
                })
                scheduled_count += 1

            await asyncio.sleep(0.05)

            if index > 0 and index % 25 == 0:
                try:
                    pct = min(100, int((index / max(1, total_targets)) * 100))
                    prog_card = tp.card(
                        "📡 Publishing Post...",
                        blocks=[
                            tp.meter("Publish Progress", pct),
                            tp.kv_table(
                                {
                                    "Sent": f"{count} / {total_targets}",
                                    "Failed": str(failed_count),
                                    "Self-Destruct": ttl_label,
                                },
                                code_values=True,
                            ),
                        ],
                    )
                    await tp.safe_edit(client, q.message.chat.id, q.message.id, prog_card)
                except Exception:
                    pass

        await save_data_async()
        del BROADCAST_STATE[uid]

        post_summary = tp.card(
            "✅ Post Successfully Published!",
            blocks=[
                tp.kv_table(
                    {
                        "Status": tp.badge("PUBLISHED", "ok"),
                        "Sent To": f"{count} chats",
                        "Failed": str(failed_count),
                        "Auto-Delete Timer": ttl_label,
                        "Scheduled Cleanup": f"{scheduled_count} messages",
                    },
                    code_values=True,
                ),
                tp.callout(
                    "Supergroups me post unke '📢 Announcements' topic me gayi hai, aur channels me direct broadcast hui hai.",
                    kind="success",
                ),
            ],
        )
        await tp.safe_edit(client, q.message.chat.id, q.message.id, post_summary)
        return

    # ---------------------------------------------------------
    # USER BROADCAST FLOW (BROADCAST STUDIO v2)
    # ---------------------------------------------------------
    if q.data == "bc_yes":
        await q.answer("🚀 Launching Broadcast...")
        is_user_broadcast = state.get("type", "broadcast") == "broadcast"
        audience = state.get("audience", "all")
        ttl_secs = int(state.get("ttl", 0))
        eff_obj = await _resolve_broadcast_effect(client, state.get("effect", "auto"))
        eff_id = getattr(eff_obj, "id", None) if eff_obj else None
        rich_msg = state.get("rich_msg")
        raw_content = state.get("content")

        if is_user_broadcast:
            targets = _resolve_broadcast_targets(audience)
        else:
            targets = [
                int(c)
                for c in (
                    list(DB.get("FREE_CHANNELS", {}).keys())
                    + list(DB.get("PAID_CHANNELS", {}).keys())
                    + list(DB.get("SPECIAL_CHANNELS", {}).keys())
                )
                if str(c).lstrip("-").isdigit()
            ]

        cancel_event = asyncio.Event()
        _BROADCAST_CANCEL_EVENTS[uid] = cancel_event

        try:
            # Fast path: Pure Rich Message without long-term DB TTL -> native tp.broadcast()
            if rich_msg is not None and ttl_secs == 0:
                await tp.safe_edit(
                    client,
                    q.message.chat.id,
                    q.message.id,
                    tp.card(
                        "📡 Launching TelePyro+ Broadcaster...",
                        blocks=[tp.callout(f"Target audience: {len(targets)} recipients. Live progress message niche dikhega.", kind="info")],
                    ),
                )
                send_kw = {"effect_id": eff_id} if eff_id else {}
                try:
                    report = await tp.broadcast(
                        client,
                        targets,
                        rich_msg,
                        rate_limit=25.0,
                        admin_chat_id=q.message.chat.id,
                        cancel_event=cancel_event,
                        cancel_callback_data="bcs_cancel",
                        **send_kw,
                    )
                except TypeError:
                    report = await tp.broadcast(
                        client,
                        targets,
                        rich_msg,
                        rate_limit=25.0,
                        admin_chat_id=q.message.chat.id,
                        cancel_event=cancel_event,
                        cancel_callback_data="bcs_cancel",
                    )
            else:
                # Unified Studio loop supporting raw media copy_message + Self-Destruct TTL + Live ProgressCard
                prog = tp.ProgressCard(
                    "📡 Broadcast Studio v2 Delivery",
                    steps=["Resolve Targets", "Deliver Messages", "Schedule Self-Destruct", "Finalize CSV"],
                    bar_width=14,
                    min_interval=1.5,
                )
                prog.client = client
                prog.chat_id = q.message.chat.id
                prog.message_id = q.message.id
                cancel_row = tp.buttons(tp.btn("🛑 Stop Broadcast", "bcs_cancel", style=tp.Style.DANGER))
                await prog.update(2, f"Starting delivery to {len(targets)} recipients...", completed_steps=1, buttons_row=cancel_row, force=True)

                report = tp.BroadcastReport(total=len(targets))
                t0 = time.monotonic()
                delete_at = int(time.time() + ttl_secs) if ttl_secs > 0 else 0

                for idx, tid in enumerate(targets, 1):
                    if cancel_event.is_set():
                        report.cancelled = True
                        break

                    sent_msg = None
                    try:
                        if rich_msg is not None:
                            if 0 < ttl_secs <= 120:
                                handle = await tp.send_temp(
                                    client,
                                    int(tid),
                                    rich_msg,
                                    ttl=float(ttl_secs),
                                    on_expire="delete",
                                    **({"effect_id": eff_id} if eff_id else {}),
                                )
                                sent_msg = getattr(handle, "message", None)
                            else:
                                try:
                                    sent_msg = await tp.send(client, int(tid), rich_msg, **({"effect_id": eff_id} if eff_id else {}))
                                except Exception:
                                    sent_msg = await tp.send(client, int(tid), rich_msg)
                        elif raw_content is not None:
                            try:
                                sent_msg = await client.copy_message(
                                    int(tid), uid, raw_content.id, **({"effect_id": eff_id} if eff_id else {})
                                )
                            except Exception:
                                sent_msg = await client.copy_message(int(tid), uid, raw_content.id)
                        report.sent.append(tid)
                        if ttl_secs > 120 and sent_msg is not None:
                            DB.setdefault("SCHEDULED_DELETES", []).append({
                                "chat_id": int(tid),
                                "msg_id": sent_msg.id,
                                "delete_at": delete_at,
                            })
                        await asyncio.sleep(0.04)
                    except FloodWait as e:
                        report.flood_waits += 1
                        await asyncio.sleep(min(float(e.value) + 1.0, 60.0))
                        try:
                            if rich_msg is not None:
                                sent_msg = await tp.send(client, int(tid), rich_msg)
                            elif raw_content is not None:
                                sent_msg = await client.copy_message(int(tid), uid, raw_content.id)
                            report.sent.append(tid)
                            if ttl_secs > 120 and sent_msg is not None:
                                DB.setdefault("SCHEDULED_DELETES", []).append({
                                    "chat_id": int(tid),
                                    "msg_id": sent_msg.id,
                                    "delete_at": delete_at,
                                })
                        except Exception as exc2:
                            report.failed[tid] = str(exc2)[:80]
                    except UserIsBlocked:
                        report.blocked.append(tid)
                    except InputUserDeactivated:
                        report.deactivated.append(tid)
                    except PeerIdInvalid:
                        report.invalid.append(tid)
                    except Exception as exc:
                        err_txt = str(exc)
                        if "USER_IS_BLOCKED" in err_txt or "blocked" in err_txt.lower():
                            report.blocked.append(tid)
                        elif "DEACTIVATED" in err_txt:
                            report.deactivated.append(tid)
                        else:
                            report.failed[tid] = err_txt[:80]

                    if idx % 20 == 0 or idx == len(targets):
                        pct = int((idx / max(1, len(targets))) * 100)
                        await prog.update(
                            pct,
                            f"Sent {len(report.sent)}/{len(targets)} (Blocked: {len(report.blocked)})",
                            completed_steps=2,
                            buttons_row=cancel_row,
                        )

                report.elapsed_seconds = time.monotonic() - t0
                if ttl_secs > 120:
                    await save_data_async()

            summary_card = report.to_card(
                title="✅ Broadcast Studio v2 Report",
                footer_text=(
                    f"Auto-Delete active ({_opt_label(_BC_TTL_OPTIONS, ttl_secs)})"
                    if ttl_secs > 0
                    else "Blocked/deactivated users removed from batch access automatically."
                ),
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, summary_card)

            if report.blocked or report.deactivated or report.failed or len(targets) >= 10:
                try:
                    doc_media = report.to_document(
                        filename=f"broadcast_report_{int(time.time())}.csv",
                        caption="📊 Broadcast Studio v2 Full Delivery Report",
                    )
                    await client.send_document(
                        q.message.chat.id,
                        doc_media.media,
                        file_name=getattr(doc_media.media, "name", "broadcast_report.csv"),
                        caption=doc_media.caption,
                    )
                except Exception:
                    pass

            blocked_to_kick = [int(x) for x in (report.blocked + report.deactivated) if str(x).lstrip("-").isdigit()]
            if is_user_broadcast and blocked_to_kick:
                async def _kick_blocked_batch(uids):
                    sem = asyncio.Semaphore(3)
                    async def _kick_worker(u_id):
                        async with sem:
                            try:
                                from config import execute_universal_kick
                                await execute_universal_kick(u_id, client, permanent_ban=True)
                            except Exception:
                                pass
                            await asyncio.sleep(0.5)
                    await asyncio.gather(*[_kick_worker(u) for u in uids], return_exceptions=True)

                asyncio.create_task(_kick_blocked_batch(blocked_to_kick))
        finally:
            _BROADCAST_CANCEL_EVENTS.pop(uid, None)
            BROADCAST_STATE.pop(uid, None)


def _check_admin_privilege(member, perm_name: str) -> bool:
    """Helper to check administrative permissions across Pyrogram versions."""
    if not member:
        return False
    if getattr(member, "status", None) == ChatMemberStatus.OWNER:
        return True
    if getattr(member, "status", None) != ChatMemberStatus.ADMINISTRATOR:
        return False
    privs = getattr(member, "privileges", None)
    if privs and hasattr(privs, perm_name):
        return bool(getattr(privs, perm_name))
    return bool(getattr(member, perm_name, False))


async def _is_sender_admin(client: Client, message: Message) -> bool:
    """
    Checks if message sender is a bot admin or group administrator.
    Supports regular users, group admins, and anonymous admins (sender_chat).
    """
    if message.from_user:
        uid = message.from_user.id
        if is_admin(uid):
            return True
        if message.chat and message.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
            try:
                m = await client.get_chat_member(message.chat.id, uid)
                if m.status in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]:
                    return True
            except Exception:
                pass
    elif message.sender_chat:
        if message.chat and message.sender_chat.id == message.chat.id:
            return True
        if is_admin(message.sender_chat.id):
            return True
    return False


async def cmd_add_group(client: Client, message: Message):
    """
    Manually register supergroups into the bot database.
    Can be run inside a supergroup directly (/addgroup) or with IDs/usernames.
    """
    if not await _is_sender_admin(client, message):
        return await message.reply_text("❌ **Access Denied:** Yeh command keval Group Admins ya Bot Admins ke liye hai.", parse_mode=ParseMode.MARKDOWN)

    args = message.command[1:] if message.command else []
    target = None

    if args:
        targets_to_add = args
    elif message.chat and message.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
        targets_to_add = [str(message.chat.id)]
    else:
        return await message.reply_text(
            "ℹ️ **Add Supergroup Usage:**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "• **Is group me direct send karein:** `/addgroup`\n"
            "• **Ya Private me ID dekar:** `/addgroup -1001234567890`\n"
            "• **Ya Username dekar:** `/addgroup @group_username`\n\n"
            "💡 *Multiple groups bhi add kar sakte hain:* `/addgroup -100123... -100456...`",
            parse_mode=ParseMode.MARKDOWN
        )

    added = []
    errors = []

    for t in targets_to_add:
        try:
            tid = int(t) if str(t).lstrip('-').isdigit() else t
            chat = await client.get_chat(tid)
            DB.setdefault("SUPERGROUPS", {})[str(chat.id)] = chat.title or str(chat.id)
            is_forum = getattr(chat, "is_forum", False)
            forum_detail = "Forum Mode OFF ❌"
            if is_forum:
                topic_id = DB.get("ANNOUNCEMENT_TOPICS", {}).get(str(chat.id))
                if not topic_id:
                    from config import safe_create_forum_topic
                    topic_id = await safe_create_forum_topic(client, chat.id, "📢 Announcements")
                    if topic_id:
                        DB.setdefault("ANNOUNCEMENT_TOPICS", {})[str(chat.id)] = int(topic_id)
                        try:
                            banner_rich = tp.message(
                                tp.heading("📢 Official Announcements Channel"),
                                tp.divider(),
                                tp.para("👋 ", tp.bold("Welcome to the Official Announcements topic!")),
                                tp.para(
                                    "📌 Sabhi official batch updates, new releases, timetable alerts, "
                                    "aur important notices isi topic me aayenge."
                                ),
                                tp.divider(),
                                tp.para(tp.italic("🔔 Is topic ke notifications ON rakhein taaki koi important update miss na ho!"))
                            )
                            banner = None
                            try:
                                banner = await tp.send(
                                    client,
                                    chat.id,
                                    banner_rich,
                                    message_thread_id=int(topic_id)
                                )
                            except Exception:
                                pass
                            if not banner:
                                banner = await client.send_message(
                                    chat_id=chat.id,
                                    message_thread_id=int(topic_id),
                                    text=(
                                        "📢 **Official Announcements Channel**\n"
                                        "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                                        "👋 **Welcome to the Official Announcements topic!**\n\n"
                                        "📌 Sabhi official batch updates, new releases, timetable alerts, "
                                        "aur important notices isi topic me aayenge.\n\n"
                                        "🔔 *Is topic ke notifications ON rakhein taaki koi important update miss na ho!*"
                                    ),
                                    parse_mode=ParseMode.MARKDOWN,
                                )
                            if banner:
                                try:
                                    await client.pin_chat_message(chat_id=chat.id, message_id=banner.id)
                                except Exception:
                                    pass
                            forum_detail = "Forum ON ✅ (📢 Announcements Topic Created & Pinned)"
                        except Exception:
                            forum_detail = "Forum ON ✅ (Topic Created)"
                    else:
                        forum_detail = "Forum ON ⚠️ (Topic Create Permission Missing)"
                else:
                    forum_detail = "Forum ON ✅ (Topic Linked)"
            added.append(f"• **{chat.title}** (`{chat.id}`) — *{forum_detail}*")
        except Exception as e:
            errors.append(f"• `{t}`: {e}")

    await save_data_async()

    resp = []
    if added:
        resp.append(f"✅ **{len(added)} Supergroup(s) Added Successfully:**\n" + "\n".join(added))
        resp.append("\n👉 Ab `/setupannouncements` run karke Topics setup aur permissions audit check karein!")
    if errors:
        resp.append(f"\n⚠️ **Failed to Add:**\n" + "\n".join(errors))
        resp.append("\n💡 *Tip: Agar bot group me admin nahi hai to pehle use group me Admin banayein.*")

    await message.reply_text("\n".join(resp), parse_mode=ParseMode.MARKDOWN)


async def cmd_del_group(client: Client, message: Message):
    """
    Remove a supergroup from the tracking database, or list currently tracked groups.
    """
    if not await _is_sender_admin(client, message):
        return await message.reply_text("❌ **Access Denied.**", parse_mode=ParseMode.MARKDOWN)

    args = message.command[1:] if message.command else []
    groups = DB.get("SUPERGROUPS", {})

    if not args:
        if not groups:
            return await message.reply_text("ℹ️ Koi bhi Supergroup saved nahi hai. Add karne ke liye `/addgroup` use karein.")
        list_str = "\n".join([f"• `{gid}`: **{name}**" for gid, name in groups.items()])
        return await message.reply_text(
            f"📋 **Tracked Supergroups ({len(groups)}):**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n{list_str}\n\n"
            f"👉 Kisi group ko remove karne ke liye: `/delgroup <chat_id>`",
            parse_mode=ParseMode.MARKDOWN
        )

    target_id = str(args[0].strip())
    if target_id in groups:
        name = groups.pop(target_id)
        if target_id in DB.get("ANNOUNCEMENT_TOPICS", {}):
            del DB["ANNOUNCEMENT_TOPICS"][target_id]
        await save_data_async()
        await message.reply_text(f"✅ Removed `{name}` (`{target_id}`) from supergroups database.")
    else:
        await message.reply_text(f"❌ Group ID `{target_id}` database me nahi mila.")


async def cmd_setup_announcements(client: Client, message: Message):
    """
    Audits all supergroups and channels, creates/pins '📢 Announcements' topic
    in all forum supergroups, identifies missing permissions, and generates a
    downloadable .txt report for manual permission approval.
    """
    if not await _is_sender_admin(client, message):
        return await message.reply_text("❌ **Access Denied:** Yeh command keval Group Admins ya Bot Admins ke liye hai.", parse_mode=ParseMode.MARKDOWN)

    status_msg = await message.reply_text(
        "🔍 **Supergroups & Channels Audit Starting...**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "⏳ 1. Userbot dialogs & database scan...\n"
        "⏳ 2. Supergroups me '📢 Announcements' topic creation...\n"
        "⏳ 3. Permissions audit report generation...",
        parse_mode=ParseMode.MARKDOWN
    )

    async def _safe_edit(text):
        try:
            await status_msg.edit_text(text, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            pass

    try:
        me = await client.get_me()
        bot_id = me.id
        bot_username = me.username or "Bot"
    except Exception:
        bot_id = 0
        bot_username = "Bot"

    # Step 1: Userbot Dialog Scan (with strict 5-second timeout so it never hangs)
    session_string = DB.get("USERBOT_SESSION") or os.environ.get("SESSION_STRING")
    ub_discovered_groups = {}
    ub_discovered_channels = {}

    if session_string and getattr(config, "API_ID", 0) and getattr(config, "API_HASH", ""):
        try:
            await _safe_edit(
                "🔍 **Scanning Telegram Dialogs via Userbot...**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "⏳ Userbot session se aapke account ke saare Supergroups aur Channels auto-discover ho rahe hain..."
            )
            async def _run_ub():
                userbot = Client(
                    "setup_userbot_scanner",
                    api_id=config.API_ID,
                    api_hash=config.API_HASH,
                    session_string=session_string,
                    in_memory=True
                )
                await userbot.start()
                try:
                    async for dialog in userbot.get_dialogs():
                        c = dialog.chat
                        if c.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
                            ub_discovered_groups[c.id] = c.title or str(c.id)
                            DB.setdefault("SUPERGROUPS", {})[str(c.id)] = c.title or str(c.id)
                        elif c.type == ChatType.CHANNEL:
                            ub_discovered_channels[c.id] = c.title or str(c.id)
                finally:
                    try:
                        await userbot.stop()
                    except Exception:
                        pass
            await asyncio.wait_for(_run_ub(), timeout=5.0)
        except Exception as ub_e:
            logger.warning(f"Userbot dialog scan warning: {ub_e}")

    # Step 2: Collect all candidate chats (Supergroups and Channels)
    all_candidate_chats = {}
    for gid, name in DB.get("SUPERGROUPS", {}).items():
        try: all_candidate_chats[int(gid)] = name
        except Exception: pass
    for gid in DB.get("ANNOUNCEMENT_TOPICS", {}).keys():
        try: all_candidate_chats[int(gid)] = all_candidate_chats.get(int(gid), f"Group {gid}")
        except Exception: pass
    for col in ["FREE_CHANNELS", "PAID_CHANNELS", "SPECIAL_CHANNELS", "ALL_CHATS"]:
        for cid, name in DB.get(col, {}).items():
            try: all_candidate_chats[int(cid)] = name
            except Exception: pass
    for gid, name in ub_discovered_groups.items():
        all_candidate_chats[int(gid)] = name
    for cid, name in ub_discovered_channels.items():
        all_candidate_chats[int(cid)] = name
    supp_id = getattr(config, "SUPPORT_GROUP_ID", 0)
    if supp_id:
        try: all_candidate_chats[int(supp_id)] = all_candidate_chats.get(int(supp_id), "Support Group")
        except Exception: pass
    if message.chat:
        all_candidate_chats[message.chat.id] = message.chat.title or str(message.chat.id)
    cmd_args = message.command[1:] if message.command else []
    for arg in cmd_args:
        try:
            tid = int(arg) if str(arg).lstrip('-').isdigit() else arg
            all_candidate_chats[int(tid)] = str(arg)
        except Exception: pass

    # Sort into Supergroups and Channels based on actual Telegram chat type
    supergroups_to_scan = {}
    channels_to_scan = {}

    for cid, default_name in all_candidate_chats.items():
        chat = None
        try:
            chat = await client.get_chat(cid)
        except Exception:
            pass

        if chat:
            if chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
                supergroups_to_scan[cid] = chat.title or default_name
                DB.setdefault("SUPERGROUPS", {})[str(cid)] = chat.title or default_name
            elif chat.type == ChatType.CHANNEL:
                channels_to_scan[cid] = chat.title or default_name
        else:
            if str(cid) in DB.get("SUPERGROUPS", {}) or str(cid) in DB.get("ANNOUNCEMENT_TOPICS", {}):
                supergroups_to_scan[cid] = default_name
            else:
                channels_to_scan[cid] = default_name

    total_scanned_count = len(supergroups_to_scan) + len(channels_to_scan)
    await _safe_edit(
        f"🔍 **Auditing Permissions & Setting Up Topics...**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Supergroups Found: `{len(supergroups_to_scan)}`\n"
        f"📢 Channels Found: `{len(channels_to_scan)}`\n"
        f"⏳ Verifying bot permissions and creating topics..."
    )

    supergroups_audit = []
    channels_audit = []
    topics_created = 0
    topics_existing = 0

    # Step 4: Audit Supergroups
    for cid, default_name in supergroups_to_scan.items():
        chat = None
        try:
            chat = await client.get_chat(cid)
        except Exception as ce:
            logger.warning(f"Could not get chat {cid} directly: {ce}")

        chat_title = (chat.title if chat and chat.title else None) or default_name or str(cid)
        is_forum = bool(getattr(chat, "is_forum", False)) if chat else False

        member = None
        bot_in_group = False
        if chat:
            try:
                member = await client.get_chat_member(cid, bot_id)
                bot_in_group = True
            except Exception:
                bot_in_group = False

        if not bot_in_group:
            supergroups_audit.append({
                "id": cid,
                "title": chat_title,
                "is_forum": is_forum,
                "status": "NOT_IN_GROUP",
                "can_manage_topics": False,
                "can_pin": False,
                "can_delete": False,
                "can_send": False,
                "missing": [f"Add @{bot_username} as Administrator to this group"],
                "topic_id": None,
                "topic_status": "Bot Not In Group",
            })
            continue

        is_admin_user = getattr(member, "status", None) in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]
        can_manage_topics = _check_admin_privilege(member, "can_manage_topics")
        can_pin = _check_admin_privilege(member, "can_pin_messages")
        can_delete = _check_admin_privilege(member, "can_delete_messages")
        can_send = _check_admin_privilege(member, "can_send_messages") or is_admin_user

        missing_perms = []
        if not is_admin_user:
            missing_perms.append("Promote Bot to Administrator")
        if not can_manage_topics:
            missing_perms.append("Manage Topics (can_manage_topics)")
        if not can_pin:
            missing_perms.append("Pin Messages (can_pin_messages)")
        if not can_delete:
            missing_perms.append("Delete Messages (can_delete_messages)")
        if not can_send:
            missing_perms.append("Send Messages (can_send_messages)")

        topic_status = "None"
        topic_id = DB.get("ANNOUNCEMENT_TOPICS", {}).get(str(cid))

        if topic_id:
            topics_existing += 1
            topic_status = f"Active (ID: {topic_id})"
            is_forum = True
        else:
            from config import safe_create_forum_topic
            topic_id = await safe_create_forum_topic(client, cid, "📢 Announcements")

            # Fallback to Userbot session if bot failed
            if not topic_id:
                try:
                    from config import DB as cDB, API_ID, API_HASH
                    session = cDB.get("USERBOT_SESSION") or getattr(config, "SESSION_STRING", None)
                    api_id = API_ID or getattr(config, "API_ID", None)
                    api_hash = API_HASH or getattr(config, "API_HASH", None)
                    if session and api_id and api_hash:
                        from pyrogram import Client as PyroClient
                        async with PyroClient("temp_ann_scan", api_id=int(api_id), api_hash=str(api_hash), session_string=str(session), in_memory=True) as ub:
                            topic_id = await safe_create_forum_topic(ub, cid, "📢 Announcements")
                except Exception as ube:
                    logger.warning(f"Userbot fallback creation failed for {cid}: {ube}")

            if topic_id:
                DB.setdefault("ANNOUNCEMENT_TOPICS", {})[str(cid)] = int(topic_id)
                topics_created += 1
                topic_status = f"Created & Pinned (ID: {topic_id})"
                is_forum = True

                try:
                    banner = await client.send_message(
                        chat_id=cid,
                        message_thread_id=int(topic_id),
                        text=(
                            "📢 **Official Announcements Channel**\n"
                            "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                            "👋 **Welcome to the Official Announcements topic!**\n\n"
                            "📌 Sabhi official batch updates, new releases, timetable alerts, "
                            "aur important notices isi topic me aayenge.\n\n"
                            "🔔 *Is topic ke notifications ON rakhein taaki koi important update miss na ho!*"
                        ),
                        parse_mode=ParseMode.MARKDOWN,
                    )
                    try:
                        await client.pin_chat_message(chat_id=cid, message_id=banner.id)
                    except Exception:
                        pass
                except Exception as e:
                    logger.error(f"Failed to send/pin banner in {cid} topic {topic_id}: {e}")
            else:
                if not can_manage_topics:
                    topic_status = "Missing 'Manage Topics' Permission (or Forum Mode OFF)"
                else:
                    topic_status = "Topics Disabled in Group Settings"

        supergroups_audit.append({
            "id": cid,
            "title": chat_title,
            "is_forum": is_forum,
            "status": getattr(member, "status", "Unknown"),
            "can_manage_topics": can_manage_topics,
            "can_pin": can_pin,
            "can_delete": can_delete,
            "can_send": can_send,
            "missing": missing_perms,
            "topic_id": topic_id,
            "topic_status": topic_status,
        })
        await asyncio.sleep(0.05)

    # Step 5: Audit Channels
    for cid, default_name in channels_to_scan.items():
        chat = None
        try:
            chat = await client.get_chat(cid)
        except Exception:
            pass

        chat_title = (chat.title if chat and chat.title else None) or default_name or str(cid)

        member = None
        bot_in_channel = False
        if chat:
            try:
                member = await client.get_chat_member(cid, bot_id)
                bot_in_channel = True
            except Exception:
                bot_in_channel = False

        if not bot_in_channel:
            channels_audit.append({
                "id": cid,
                "title": chat_title,
                "status": "NOT_IN_CHANNEL",
                "can_post": False,
                "can_delete": False,
                "missing": [f"Add @{bot_username} as Administrator to this channel"],
            })
            continue

        is_admin_user = getattr(member, "status", None) in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]
        can_post = _check_admin_privilege(member, "can_post_messages") or _check_admin_privilege(member, "can_send_messages")
        can_delete = _check_admin_privilege(member, "can_delete_messages")

        ch_missing = []
        if not is_admin_user:
            ch_missing.append("Make Bot Administrator")
        if not can_post:
            ch_missing.append("Post Messages (can_post_messages)")
        if not can_delete:
            ch_missing.append("Delete Messages (can_delete_messages)")

        channels_audit.append({
            "id": cid,
            "title": chat_title,
            "status": getattr(member, "status", "Unknown"),
            "can_post": can_post,
            "can_delete": can_delete,
            "missing": ch_missing,
        })
        await asyncio.sleep(0.04)

    await save_data_async()

    # Step 6: Build TXT Audit Report
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    report_lines = [
        "=" * 80,
        "           TELEGRAM SUPERGROUPS & CHANNELS PERMISSIONS AUDIT REPORT",
        "=" * 80,
        f"Generated At: {now_str}",
        f"Bot Account:  @{bot_username} (ID: {bot_id})",
        f"Total Chats Scanned: {len(supergroups_audit) + len(channels_audit)}",
        f"Supergroups Audited: {len(supergroups_audit)}",
        f"Channels Audited:    {len(channels_audit)}",
        f"Announcement Topics: {topics_created} Created New, {topics_existing} Already Active",
        "=" * 80,
        "",
        "================================================================================",
        "1. SUPERGROUPS AUDIT (Forum Topics & Bot Permissions)",
        "================================================================================",
    ]

    sg_attention_count = 0
    if not supergroups_audit:
        report_lines.append("\n⚠️ Koi bhi Supergroup scan nahi hua.")
        report_lines.append("• Agar aapke supergroups hain to unhe add karne ke liye:")
        report_lines.append(f"  👉 Group me jaakar /addgroup likhein, ya fir: /addgroup <chat_id>")
        report_lines.append("• Ya /setupannouncements <chat_id_1> <chat_id_2> direct pass karein.\n")
    else:
        for idx, sg in enumerate(supergroups_audit, start=1):
            has_issue = bool(sg["missing"] or not sg["is_forum"])
            if has_issue:
                sg_attention_count += 1
                status_flag = "⚠️ ACTION REQUIRED"
            else:
                status_flag = "✅ FULLY CONFIGURED & READY"

            report_lines.append(f"\n[SUPERGROUP #{idx}] {sg['title']}")
            report_lines.append(f"  • Chat ID:        {sg['id']}")
            report_lines.append(f"  • Status Flag:    {status_flag}")
            report_lines.append(f"  • Forum Mode:     {'ENABLED ✅' if sg['is_forum'] else 'DISABLED ❌ (Topics off in group settings)'}")
            report_lines.append(f"  • Bot Role:       {str(sg['status']).replace('ChatMemberStatus.', '')}")
            report_lines.append(f"  • Announcement:   {sg['topic_status']}")

            report_lines.append("  • Current Permissions:")
            report_lines.append(f"      - Manage Topics:   {'✅ ALLOWED' if sg['can_manage_topics'] else '❌ MISSING'}")
            report_lines.append(f"      - Pin Messages:    {'✅ ALLOWED' if sg['can_pin'] else '❌ MISSING'}")
            report_lines.append(f"      - Delete Messages: {'✅ ALLOWED' if sg['can_delete'] else '❌ MISSING'}")
            report_lines.append(f"      - Send Messages:   {'✅ ALLOWED' if sg['can_send'] else '❌ MISSING'}")

            if sg["missing"]:
                report_lines.append("  • 🔧 Missing Permissions To Grant Manually in Telegram:")
                for m in sg["missing"]:
                    report_lines.append(f"      👉 {m}")
                report_lines.append("  • How To Fix:")
                report_lines.append("      Telegram -> Open Group -> Edit (Pencil) -> Administrators -> Tap Bot")
                report_lines.append("      Enable the missing permissions listed above -> Save.")

            if not sg["is_forum"]:
                report_lines.append("  • 🔧 Forum Mode Fix:")
                report_lines.append("      Telegram -> Open Group -> Edit (Pencil) -> Topics -> Turn ON.")

            report_lines.append("-" * 80)

    report_lines.extend([
        "",
        "================================================================================",
        "2. BROADCAST CHANNELS AUDIT",
        "================================================================================",
        "(Note: Normal channels do not have topics. Batch updates and /post broadcasts",
        " are published directly to the channel root feed.)",
        "",
    ])

    for idx, ch in enumerate(channels_audit, start=1):
        ch_flag = "✅ ALL PERMISSIONS OK" if not ch["missing"] else "⚠️ ACTION REQUIRED"
        report_lines.append(f"[CHANNEL #{idx}] {ch['title']}")
        report_lines.append(f"  • Channel ID:     {ch['id']}")
        report_lines.append(f"  • Status Flag:    {ch_flag}")
        report_lines.append(f"  • Bot Role:       {str(ch['status']).replace('ChatMemberStatus.', '')}")
        report_lines.append(f"  • Post Messages:  {'✅ ALLOWED' if ch['can_post'] else '❌ MISSING'}")
        report_lines.append(f"  • Delete Message: {'✅ ALLOWED' if ch['can_delete'] else '❌ MISSING'}")
        if ch["missing"]:
            report_lines.append("  • 🔧 Missing Channel Permissions:")
            for m in ch["missing"]:
                report_lines.append(f"      👉 {m}")
        report_lines.append("-" * 80)

    report_lines.extend([
        "",
        "=" * 80,
        "SUMMARY & NEXT STEPS FOR ADMIN:",
        "1. Supergroups add karne ke liye:",
        "   - Group me jaakar /addgroup likhein,",
        "   - Ya private chat me /addgroup <group_id> ya @username bhejein,",
        "   - Ya /setupannouncements <id1> <id2> direct pass karein.",
        "2. Jo groups upar '⚠️ ACTION REQUIRED' mark hain, unme Telegram khol kar",
        "   bataye gaye missing permissions allow karein.",
        "3. Agar kisi group me 'Topics off' hai to Group Edit -> Topics ON karein.",
        "4. Permissions allow karne ke baad wapas /setupannouncements run karein,",
        "   bot bache hue supergroups me '📢 Announcements' topic turant create kar dega!",
        "=" * 80,
    ])

    report_content = "\n".join(report_lines)

    try:
        with open("supergroups_permissions_audit.txt", "w", encoding="utf-8") as f:
            f.write(report_content)
    except Exception:
        pass

    doc_io = io.BytesIO(report_content.encode("utf-8"))
    doc_io.name = "supergroups_permissions_audit.txt"

    summary_card = tp.card(
        "📊 Supergroup & Channel Audit Report",
        blocks=[
            tp.kv_table(
                {
                    "Supergroups Audited": str(len(supergroups_audit)),
                    "Channels Audited": str(len(channels_audit)),
                    "Topics Created": f"{topics_created} new ({topics_existing} active)",
                    "Attention Needed": f"{sg_attention_count} group(s)",
                },
                code_values=True,
            ),
            tp.callout(
                "Audit file attached: supergroups_permissions_audit.txt. "
                "Koi supergroup missing ho toh group me /addgroup likhein.",
                kind="info",
            ),
        ],
    )

    try:
        await tp.send_document(
            client,
            message.chat.id,
            doc_io,
            summary_card,
            message_thread_id=getattr(message, "message_thread_id", None),
        )
        try:
            await status_msg.delete()
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Failed to send audit report document: {e}")
        try:
            await status_msg.edit_text(f"❌ Failed to send audit report document: `{e}`", parse_mode=ParseMode.MARKDOWN)
        except Exception:
            await message.reply_text(f"❌ Failed to send audit report document: `{e}`")




