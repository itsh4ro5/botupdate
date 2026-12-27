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
from .economy import process_successful_referral

async def cmd_id(client: Client, message: Message):
    chat, user = message.chat, message.from_user
    kv = {}
    copy_val = None
    if chat.type == ChatType.PRIVATE and user:
        kv["Your User ID"] = str(user.id)
        copy_val = str(user.id)
    else:
        kv["Chat ID"] = str(chat.id)
        copy_val = str(chat.id)
        if message.message_thread_id:
            kv["Topic ID"] = str(message.message_thread_id)
        if user:
            kv["Your User ID"] = str(user.id)
    id_card = tp.card(
        "🆔 Telegram Identity",
        blocks=[tp.kv_table(kv, code_values=True)],
        buttons_rows=[tp.buttons(tp.copy_btn("📋 Copy ID", copy_val, style=tp.Style.PRIMARY))] if copy_val else [],
    )
    try:
        await send_card_reply(client, message, id_card)
    except Exception:
        pass
    if user and is_admin(user.id):
        await schedule_delete(client, message)


async def cmd_start(client: Client, message: Message):
    await start(client, message)


async def cmd_webapp(client: Client, message: Message):
    uid = message.from_user.id if message.from_user else message.chat.id
    if not is_admin(uid) and not config.is_tester(uid):
        locked_card = tp.card(
            "🔒 Study Portal Locked",
            blocks=[tp.callout("Study Portal abhi private maintenance me hai.", kind="warn")],
            buttons_rows=[tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER))],
        )
        return await send_card_reply(client, message, locked_card)

    url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
    direct_app_url = f"{url}?uid={uid}"

    if str(uid) == str(config.OWNER_ID):
        role_label = "👑 Owner Console"
        role_badge = tp.badge("OWNER", "pro")
    elif is_admin(uid):
        role_label = "⚡ Admin Desk"
        role_badge = tp.badge("ADMIN", "ok")
    else:
        role_label = "🧪 Authorized Tester Portal"
        role_badge = tp.badge("TESTER", "info")

    portal_card = tp.card(
        "📱 Study & Control Portal",
        subtitle=role_label,
        blocks=[
            tp.kv_table({"Access Level": role_badge, "Portal": "Mini App & Web"}),
            tp.callout("Portal open karne ke liye niche buttons par tap karein:", kind="info"),
        ],
        buttons_rows=[
            tp.buttons(tp.webapp_btn("🚀 Launch Mini App (TWA)", direct_app_url, style=tp.Style.PRIMARY)),
            tp.buttons(tp.url_btn("🌐 Open in Web Browser", direct_app_url, style=tp.Style.SUCCESS)),
            tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
        ],
    )
    await send_card_reply(client, message, portal_card)


async def cmd_study(client: Client, message: Message):
    study_card = tp.card(
        "📚 Study Hub & Batches",
        blocks=[tp.callout("Apne batches aur courses access karne ke liye niche options chunein:", kind="info")],
        buttons_rows=[
            tp.buttons(
                tp.btn("📚 My Batches", "my_batches_0", style=tp.Style.SUCCESS),
                tp.btn("🌐 All Batches", "all_batches_0", style=tp.Style.PRIMARY),
            ),
            tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
        ],
    )
    await send_card_reply(client, message, study_card)


async def cmd_vacancies(client: Client, message: Message):
    url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
    uid = message.from_user.id if message.from_user else message.chat.id
    vac_app_url = f"{url}?uid={uid}&tab=vacancies"

    vacs = DB.get("EXAM_VACANCIES", config.DEFAULT_VACANCIES)
    blocks = [
        tp.callout("Live recruitment radar for competitive aspirants:", title="2026 Exam Vacancies", kind="info")
    ]
    vac_rows = []
    apply_btns = []
    for idx, v in enumerate(vacs[:5], 1):
        vac_rows.append((
            f"{idx}. {v.get('org')}",
            f"{v.get('title')} • Posts: {v.get('total_posts')} • Last: {v.get('last_date')}",
        ))
        if v.get("apply_link"):
            apply_btns.append(tp.url_btn(f"🚀 Apply: {v.get('org')}", v.get("apply_link"), style=tp.Style.SUCCESS))

    if vac_rows:
        blocks.append(tp.kv_table(vac_rows, key_header="Commission", val_header="Details"))

    btn_rows = list(tp.button_grid(apply_btns, cols=2)) if apply_btns else []
    btn_rows.append(tp.buttons(tp.webapp_btn("📱 Open Full Vacancy Radar (Mini App)", vac_app_url, style=tp.Style.PRIMARY)))
    btn_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))

    vac_card = tp.card(
        "📢 2026 Active Govt Exam Vacancies",
        blocks=blocks,
        buttons_rows=btn_rows,
    )
    await send_card_reply(client, message, vac_card)


async def cmd_quiz(client: Client, message: Message):
    url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
    uid = message.from_user.id if message.from_user else message.chat.id
    quiz_app_url = f"{url}?uid={uid}&tab=study"

    quiz_card = tp.card(
        "🧠 Multi-Subject Exam Practice Quiz Arena",
        subtitle="Daily Challenge • Earn +1.0 Study Coin",
        blocks=[
            tp.kv_table(
                {
                    "🏛️ Indian Polity": "Articles, Writs, Amendments",
                    "📜 Modern History": "Freedom Struggle & Movements",
                    "🌍 Geography": "Rivers, Passes, National Parks",
                    "📈 Indian Economy": "RBI, Inflation, Budget",
                    "📐 CSAT & Reasoning": "Speed Math, Ratios, Puzzles",
                    "🧬 Science & CA": "Physics, Bio, 2026 Milestones",
                },
            ),
            tp.callout("Score >= 3 in daily quiz challenge to claim +1.0 Study Coins!", kind="success"),
        ],
        buttons_rows=[
            tp.buttons(tp.webapp_btn("🧠 Launch Multi-Subject Quiz Arena", quiz_app_url, style=tp.Style.PRIMARY)),
            tp.buttons(
                tp.btn("🏆 Top Leaderboard", "show_leaderboard", style=tp.Style.SUCCESS),
                tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
            ),
        ],
    )
    await send_card_reply(client, message, quiz_card)


async def cmd_currentaffairs(client: Client, message: Message):
    url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
    uid = message.from_user.id if message.from_user else message.chat.id
    ca_app_url = f"{url}?uid={uid}&tab=study"

    ca_list = DB.get("CURRENT_AFFAIRS", config.DEFAULT_CURRENT_AFFAIRS)
    blocks = [
        tp.callout("Curated high-yield capsules for UPSC, SSC, Railways & State PSCs:", title="Daily Digest", kind="info")
    ]
    for idx, item in enumerate(ca_list[:5], 1):
        blocks.append(
            tp.para(
                tp.bold(f"{idx}. [{item.get('topic')}] {item.get('title')}\n"),
                tp.italic(f"{item.get('snippet')}\n"),
                "🗓️ ",
                tp.code(str(item.get("date"))),
            )
        )

    ca_card = tp.card(
        "📰 Daily High-Yield Current Affairs Digest",
        blocks=blocks,
        buttons_rows=[
            tp.buttons(tp.webapp_btn("📖 Open Digest & Notes in Mini App", ca_app_url, style=tp.Style.PRIMARY)),
            tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
        ],
    )
    await send_card_reply(client, message, ca_card)


def build_tnc_msg():
    """Shared strict Terms & Conditions card with bilingual collapsible accordion."""
    return tp.card(
        f"⚠️ {tp.small_caps('Strict Warning & Terms')}",
        blocks=[
            *tp.accordion(
                [
                    (
                        "🇬🇧 English Terms",
                        "If you leave the Main Channel or block this bot, you will be INSTANTLY REMOVED from ALL joined groups and channels.",
                    ),
                    (
                        "🇮🇳 Hindi Terms / नियम",
                        "Agar aapne Main Channel ko chhoda (leave kiya) ya is bot ko block kiya, toh aapko sabhi groups aur channels se TURANT NIKAL diya jayega.",
                    ),
                ],
                open_first=True,
            ),
            tp.callout(
                "Click '✅ I Read & Accept' only if you agree to these terms.",
                kind="warn",
            ),
        ],
        buttons_rows=[tp.buttons(tp.btn("✅ I Read & Accept", "accept_tnc", style=tp.Style.SUCCESS))],
    )


async def show_tnc_menu(client: Client, message: Message):
    await send_card_reply(client, message, build_tnc_msg())


async def show_tnc_menu_cb(client: Client, q: CallbackQuery):
    await tp.safe_edit(client, q.message.chat.id, q.message.id, build_tnc_msg())


def build_home_menu(user_key, user):
    """Normal users: standard half-width layout. VIPs: personalized greeting + exclusive full-width buttons."""
    
    # Check if user came from a Batch Share Link
    pending_batch = DB["USER_DATA"].get(user_key, {}).get("pending_batch")
    if pending_batch:
        bname = DB.get("ALL_CHATS", {}).get(int(pending_batch)) or DB.get("ALL_CHATS", {}).get(str(pending_batch)) or "Shared Batch"
        
        return tp.message(
            tp.heading("🎉 Invitation Received!"),
            tp.divider(),
            tp.para(
                "📌 ", tp.bold("Invitation Details:\n"),
                "➤ You have been invited by a friend to join this exclusive batch.\n",
                "➤ Click below to view details and join instantly."
            ),
            tp.buttons(
                tp.btn("🚀 Open Shared Batch", f"open_batch_{pending_batch}", style=tp.Style.SUCCESS),
                tp.btn("🏠 Main Menu", "clear_pending_batch", style=tp.Style.DANGER)
            )
        )

    vip = DB["USER_DATA"].get(user_key, {}).get("tier") == "vip"
    first_name = (user.first_name if user and user.first_name else "there")

    if vip:
        total_inv = DB["USER_DATA"].get(user_key, {}).get("total_invited", 0)
        pts = DB["USER_DATA"].get(user_key, {}).get("referral_count", 0)
        streak = DB["USER_DATA"].get(user_key, {}).get("streak", 0)
        return tp.message(
            tp.heading("👑 Elite VIP Dashboard"),
            tp.para("Welcome back, ", tp.bold(first_name), "!"),
            tp.divider(),
            tp.bento_grid(
                ("💎 VIP Wallet Balance", f"{pts} Coins"),
                [
                    ("👥 Total Referrals", str(total_inv)),
                    ("🔥 Daily Streak", f"{streak} Days"),
                ],
                columns=2,
            ),
            tp.expandable_quote([
                tp.bold("📌 VIP Privilege Pointers:\n\n"),
                tp.bold("• "), "📚 ", tp.bold("My Batches"), " — ", tp.italic("Aapke sabhi VIP aur unlocked batches\n\n"),
                tp.bold("• "), "🌐 ", tp.bold("All Batches"), " — ", tp.italic("Complete batches & engineering catalog\n\n"),
                tp.bold("• "), "🤖 ", tp.bold("AI Doubt Solver"), " — ", tp.italic("Live streaming AI tutor se concepts aur batch info puchhein\n\n"),
                tp.bold("• "), "🧠 ", tp.bold("Live Quick Quiz"), " — ", tp.italic("In-chat interactive MCQ poll & instant solution\n\n"),
                tp.bold("• "), "🔥 ", tp.bold("Daily Streak"), " — ", tp.italic("Roz login karke bonus points claim karein\n\n"),
                tp.bold("• "), "🏆 ", tp.bold("Leaderboard"), " — ", tp.italic("Top students aur referral champions ranking\n\n"),
                tp.bold("• "), "💎 ", tp.bold("VIP Materials"), " — ", tp.italic("Exclusive study notes aur lectures\n\n"),
                tp.bold("• "), "🎁 ", tp.bold("Monthly Bonus"), " — ", tp.italic("Har mahine VIP bonus rewards\n\n"),
                tp.bold("• "), "🚀 ", tp.bold("Refer & Earn"), " — ", tp.italic("Friends ko invite karein aur free coins earn karein\n\n"),
                tp.bold("• "), "🎟️ ", tp.bold("Redeem Voucher"), " — ", tp.italic("Promo codes se free coins activate karein\n\n"),
                tp.bold("• "), "🙋 ", tp.bold("Request Batch"), " — ", tp.italic("Naye batch ki demand direct submit karein\n\n"),
                tp.bold("• "), "ℹ️ ", tp.bold("My Profile"), " — ", tp.italic("Aapka account, balance aur join history")
            ]),
            tp.buttons(
                tp.btn("👑 My Batches", "my_batches_0", style=tp.Style.SUCCESS),
                tp.btn("🌟 All Batches", "all_batches_0", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("🤖 AI Doubt Solver", "menu_ai_tutor", style=tp.Style.PRIMARY),
                tp.btn("🧠 Live Quick Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS)
            ),
            tp.buttons(
                tp.btn("🎁 Mega Giveaway", "menu_giveaway", style=tp.Style.SUCCESS),
                tp.btn("🗳️ Batch Demands", "menu_batch_demands", style=tp.Style.PRIMARY)
            ),
            tp.buttons(
                tp.btn("🔥 Daily Streak", "claim_daily_streak", style=tp.Style.SUCCESS),
                tp.btn("🚀 Refer & Earn", "menu_refer", style=tp.Style.SUCCESS)
            ),
            tp.buttons(
                tp.btn("🏆 Leaderboard", "show_leaderboard", style=tp.Style.DEFAULT),
                tp.btn("🎟️ Redeem Code", "redeem_voucher_btn", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("💎 VIP Materials", "vip_materials", style=tp.Style.DEFAULT),
                tp.btn("🎁 Monthly Bonus", "vip_monthly_bonus", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("🙋 Request Batch", "req_batch_btn", style=tp.Style.DEFAULT),
                tp.btn("🤖 Test Bot", "test_bot", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("ℹ️ My Profile", "my_info", style=tp.Style.DEFAULT),
                tp.url_btn("📢 Updates", BATCH_UPDATE_CHANNEL_LINK, style=tp.Style.PRIMARY)
            )
        )
    else:
        streak = DB["USER_DATA"].get(user_key, {}).get("streak", 0)
        return tp.message(
            tp.heading("🌟 Premium Study Hub"),
            tp.para("Welcome, ", tp.bold(first_name), "! Niche diye gaye options se apna section chunein:"),
            tp.divider(),
            tp.expandable_quote([
                tp.bold("📌 Quick Feature Pointers:\n\n"),
                tp.bold("• "), "📚 ", tp.bold("My Batches"), " — ", tp.italic("Aapke unlocked aur enrolled study courses\n\n"),
                tp.bold("• "), "🌐 ", tp.bold("All Batches"), " — ", tp.italic("Complete batches & engineering catalog\n\n"),
                tp.bold("• "), "🤖 ", tp.bold("AI Doubt Solver"), " — ", tp.italic("Live streaming AI tutor se concepts aur batch info puchhein\n\n"),
                tp.bold("• "), "🧠 ", tp.bold("Live Quick Quiz"), " — ", tp.italic("In-chat interactive MCQ poll & instant solution\n\n"),
                tp.bold("• "), "🔥 ", tp.bold("Daily Streak"), " — ", tp.italic("Rozana login karke free coins claim karein\n\n"),
                tp.bold("• "), "🏆 ", tp.bold("Leaderboard"), " — ", tp.italic("Top students & referral rank dekhein\n\n"),
                tp.bold("• "), "🎁 ", tp.bold("Refer & Earn"), " — ", tp.italic("Dosto ko invite karein aur free courses payein\n\n"),
                tp.bold("• "), "🎟️ ", tp.bold("Redeem Voucher"), " — ", tp.italic("Promo codes se free coins activate karein\n\n"),
                tp.bold("• "), "🙋 ", tp.bold("Request Batch"), " — ", tp.italic("Apne manpasand batch ki request dalein\n\n"),
                tp.bold("• "), "🤖 ", tp.bold("Test Bot"), " — ", tp.italic("Practice test series solve karein\n\n"),
                tp.bold("• "), "ℹ️ ", tp.bold("Profile"), " — ", tp.italic("Wallet balance, streak & account details")
            ]),
            tp.buttons(
                tp.btn("📚 My Batches", "my_batches_0", style=tp.Style.SUCCESS),
                tp.btn("🌐 All Batches", "all_batches_0", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("🤖 AI Doubt Solver", "menu_ai_tutor", style=tp.Style.PRIMARY),
                tp.btn("🧠 Live Quick Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS)
            ),
            tp.buttons(
                tp.btn("🎁 Mega Giveaway", "menu_giveaway", style=tp.Style.SUCCESS),
                tp.btn("🗳️ Batch Demands", "menu_batch_demands", style=tp.Style.PRIMARY)
            ),
            tp.buttons(
                tp.btn("🔥 Daily Streak", "claim_daily_streak", style=tp.Style.SUCCESS),
                tp.btn("🎁 Refer & Earn", "menu_refer", style=tp.Style.SUCCESS)
            ),
            tp.buttons(
                tp.btn("🏆 Leaderboard", "show_leaderboard", style=tp.Style.DEFAULT),
                tp.btn("🎟️ Redeem Code", "redeem_voucher_btn", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("🙋 Request Batch", "req_batch_btn", style=tp.Style.DEFAULT),
                tp.btn("🤖 Test Bot", "test_bot", style=tp.Style.DEFAULT)
            ),
            tp.buttons(
                tp.btn("ℹ️ My Profile", "my_info", style=tp.Style.DEFAULT),
                tp.url_btn("📢 Updates", BATCH_UPDATE_CHANNEL_LINK, style=tp.Style.PRIMARY)
            )
        )


async def show_user_menu(client: Client, message: Message):
    user_key = message.from_user.id if message.from_user.id in DB["USER_DATA"] else str(message.from_user.id)
    msg = build_home_menu(user_key, message.from_user)
    await tp.send(client, message.chat.id, msg)


async def show_user_menu_cb(client: Client, q: CallbackQuery):
    user_key = q.from_user.id if q.from_user.id in DB["USER_DATA"] else str(q.from_user.id)
    msg = build_home_menu(user_key, q.from_user)
    await tp.edit(client, q.message.chat.id, q.message.id, msg)


def build_security_panel_msg():
    new_users = DB.get('NEW_USERS_ALLOWED', True)
    free_locked = DB.get('FREE_LOCKED', False)
    paid_locked = DB.get('PAID_LOCKED', False)
    testbot_locked = DB.get('TEST_BOT_LOCKED', False)
    maint_mode = DB.get('MAINTENANCE_MODE', False)
    tester_count = len(DB.get("TESTER_IDS", []))

    toggle_rows_blocks = tp.toggle_rows(
        [
            tp.ToggleOption("lockdown", "Lockdown", "🔐", on_text="LOCKED", off_text="OPEN"),
            tp.ToggleOption("free", "Free", "🆓", on_text="LOCK", off_text="OPEN"),
            tp.ToggleOption("paid", "Paid", "💰", on_text="LOCK", off_text="OPEN"),
            tp.ToggleOption("testbot", "Test Bot", "🤖", on_text="LOCK", off_text="OPEN"),
            tp.ToggleOption("maintenance", "Maint", "🛠️", on_text="ON", off_text="OFF"),
        ],
        {
            "lockdown": not new_users,
            "free": free_locked,
            "paid": paid_locked,
            "testbot": testbot_locked,
            "maintenance": maint_mode,
        },
        prefix="toggle_",
        columns=2,
        on_emoji="🔴",
        off_emoji="🟢",
        on_style=tp.Style.DANGER,
        off_style=tp.Style.SUCCESS,
    )
    testers_btn = tp.btn(
        f"🧪 Test Users ({tester_count})",
        "sec_testers",
        style=tp.Style.PRIMARY
    )

    return tp.message(
        tp.heading("🔒 Security & Access Control"),
        tp.divider(),
        tp.bento_grid(
            ("🛡️ Maintenance Mode", "🔴 ACTIVE (Bypass: Testers Only)" if maint_mode else "🟢 ONLINE (Live for Everyone)"),
            [
                ("🔐 New User Entry", "Closed" if not new_users else "Open"),
                ("🧪 Authorized Testers", str(tester_count)),
            ],
            columns=2,
        ),
        tp.expandable_quote([
            tp.bold("📌 Security Controls Pointers:\n\n"),
            tp.bold("• "), "🔒 ", tp.bold("Lockdown"), " — ", tp.italic("Naye users ko bot me aane se rokein ya allow karein\n\n"),
            tp.bold("• "), "🆓 ", tp.bold("Free Batches"), " — ", tp.italic("Free batches section ko instant lock/unlock karein\n\n"),
            tp.bold("• "), "💰 ", tp.bold("Paid Batches"), " — ", tp.italic("Paid courses catalog ko lock/unlock karein\n\n"),
            tp.bold("• "), "🤖 ", tp.bold("Test Bot"), " — ", tp.italic("Practice test bot access toggle karein\n\n"),
            tp.bold("• "), "🛠️ ", tp.bold("Maintenance"), " — ", tp.italic("ON karne par sabhi regular users ko har button, command & text par 'Under Maintenance' pop-up aayega\n\n"),
            tp.bold("• "), "🧪 ", tp.bold("Test Users"), " — ", tp.italic("Maintenance Mode me sirf Authorized Test Users & Staff freely bot aur WebApp use kar sakte hain")
        ]),
        *toggle_rows_blocks,
        tp.buttons(testers_btn),
        tp.buttons(tp.btn("🔙 Back to Terminal", "dash_home", style=tp.Style.DANGER))
    )


def build_database_panel_msg():
    return tp.message(
        tp.heading("💾 Database Management Tools"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Database Tools Pointers:\n\n"),
            tp.bold("• "), "📥 ", tp.bold("Download Backup"), " — ", tp.italic("Bot database ka poora JSON backup download karein\n\n"),
            tp.bold("• "), "🔄 ", tp.bold("Run Sync"), " — ", tp.italic("Storage aur MongoDB database sync karein\n\n"),
            tp.bold("• "), "👥 ", tp.bold("All Users List"), " — ", tp.italic("Sabhi registered users ki list export karein\n\n"),
            tp.bold("• "), "🔍 ", tp.bold("Specific User Data"), " — ", tp.italic("User ID ya username se complete details dekhein\n\n"),
            tp.bold("• "), "🎟️ ", tp.bold("Generate Redeem Code"), " — ", tp.italic("Referral coins/points ke naye promo voucher banayein\n\n"),
            tp.bold("• "), "📋 ", tp.bold("Active Vouchers"), " — ", tp.italic("Sabhi active redeem codes ki list dekhein\n\n"),
            tp.bold("• "), "🎁 ", tp.bold("Gift Coin"), " — ", tp.italic("User ke wallet me free coins credit karein\n\n"),
            tp.bold("• "), "🚫 ", tp.bold("Ban / Unban"), " — ", tp.italic("User access control manage karein\n\n"),
            tp.bold("• "), "🧪 ", tp.bold("Authorized Testers"), " — ", tp.italic("Bot & WebApp Maintenance Mode bypass ke liye Test User IDs manage karein\n\n"),
            tp.bold("• "), "📋 ", tp.bold("Request Batches"), " — ", tp.italic("User-requested batches ki complete checklist aur interactive status dekhein\n\n"),
            tp.bold("• "), "🗂️ ", tp.bold("Topic Arrangement"), " — ", tp.italic("Source channel se files caption ke Topic tag ke hisab se destination supergroup ke topics me auto-sort karein\n\n"),
            tp.bold("• "), "☢️ ", tp.bold("Hard Delete User"), " — ", tp.italic("User ka saara record database se delete karein")
        ]),
        tp.buttons(
            tp.btn("📥 Download Backup", "act_backup", style=tp.Style.DEFAULT),
            tp.btn("🔄 Run Sync", "act_sync", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("👥 All Users List", "act_allusers", style=tp.Style.DEFAULT),
            tp.btn("🔍 User Lookup", "input_userlookup", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🎟️ Gen Voucher", "input_genvoucher", style=tp.Style.DEFAULT),
            tp.btn("📋 Active Vouchers", "act_vouchers", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🎁 Gift Coin", "giftcoin_start", style=tp.Style.DEFAULT),
            tp.btn("☢️ Hard Delete", "input_deluser", style=tp.Style.DANGER)
        ),
        tp.buttons(
            tp.btn("🚫 Ban User", "input_ban", style=tp.Style.DANGER),
            tp.btn("✅ Unban User", "input_unban", style=tp.Style.SUCCESS)
        ),
        tp.buttons(
            tp.btn("🧪 Manage Testers", "dash_testers", style=tp.Style.PRIMARY),
            tp.btn("📋 Request Batches", "view_batch_requests", style=tp.Style.SUCCESS)
        ),
        tp.buttons(
            tp.btn("🗂️ Topic Arrangement", "start_topic_arranger", style=tp.Style.SUCCESS),
            tp.btn("🎁 Manage Giveaway", "dash_giveaway", style=tp.Style.PRIMARY)
        ),
        tp.buttons(tp.btn("🔙 Back to Terminal", "dash_home", style=tp.Style.DANGER))
    )


def build_testers_panel_msg(back_cb="dash_db"):
    testers = DB.get("TESTER_IDS", [])
    user_db = DB.get("USER_DATA", {})
    back_label = "🔙 Back to Security" if back_cb == "dash_locks" else "🔙 Back to Database Tools"
    is_maint = DB.get("MAINTENANCE_MODE", False)

    blocks = [
        tp.kv_table(
            {
                "Maintenance Mode": tp.badge("ACTIVE", "danger") if is_maint else tp.badge("OFF", "live"),
                "Authorized Testers": str(len(testers)),
            },
        ),
        tp.callout(
            "In sabhi Test Users ko Maintenance Mode ON hone par bhi Telegram Bot aur WebApp freely use karne ki full permission milti hai.",
            kind="info",
        ),
    ]
    if testers:
        t_rows = []
        for t_uid in testers[:15]:
            u_rec = user_db.get(t_uid) or user_db.get(str(t_uid)) or {}
            t_rows.append((str(t_uid), u_rec.get("name") or "Authorized User"))
        blocks.append(tp.kv_table(t_rows, key_header="User ID", val_header="Name", code_values=True))
    else:
        blocks.append(tp.callout("Abhi koi authorized test user add nahi hai. User ID ya @username se add karein.", kind="warn"))

    return tp.card(
        "🧪 Authorized Test Users",
        blocks=blocks,
        buttons_rows=[
            tp.buttons(
                tp.btn("➕ Add Test User", "input_addtester", style=tp.Style.SUCCESS),
                tp.btn("🗑️ Remove Test User", "input_deltester", style=tp.Style.DANGER),
            ),
            tp.buttons(tp.btn(back_label, back_cb, style=tp.Style.DANGER)),
        ],
    )


def build_batches_panel_msg(back_cb="dash_home"):
    back_text = "🔙 Back to Admin Panel" if back_cb == "goto_admin_panel" else "🔙 Back to Terminal"
    return tp.message(
        tp.heading("📦 Batches Management"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Batches Tools Pointers:\n\n"),
            tp.bold("• "), "➕ ", tp.bold("Add Batch"), " — ", tp.italic("Naya Free/Paid/Special batch link add karein\n\n"),
            tp.bold("• "), "🗑️ ", tp.bold("Delete Batch"), " — ", tp.italic("Existing batch catalog se remove karein\n\n"),
            tp.bold("• "), "📁 ", tp.bold("Categories"), " — ", tp.italic("Nayi category banayein ya remove karein\n\n"),
            tp.bold("• "), "🏷️ ", tp.bold("Set Category"), " — ", tp.italic("Batches ko unki specific category me assign karein\n\n"),
            tp.bold("• "), "🧹 ", tp.bold("Empty Batch"), " — ", tp.italic("Batch se un-approved users ko mass-kick karein\n\n"),
            tp.bold("• "), "📢 ", tp.bold("Post Update"), " — ", tp.italic("Batch channel me latest update notice post karein\n\n"),
            tp.bold("• "), "🚀 ", tp.bold("Super Forwarder"), " — ", tp.italic("Messages & lectures channel se auto copy karein\n\n"),
            tp.bold("• "), "🛡️ ", tp.bold("Clean Unverified"), " — ", tp.italic("Non-members ko batch se remove karein\n\n"),
            tp.bold("• "), "📝 ", tp.bold("Caption Changer"), " — ", tp.italic("Files ke captions automatically edit karein\n\n"),
            tp.bold("• "), "📊 ", tp.bold("Batch Stats"), " — ", tp.italic("Kisi batch ke total members aur active users dekhein")
        ]),
        tp.buttons(
            tp.btn("➕ Add Batch", "act_addbatch", style=tp.Style.SUCCESS),
            tp.btn("🗑️ Delete Batch", "input_delbatch", style=tp.Style.DANGER)
        ),
        tp.buttons(
            tp.btn("📁➕ Add Category", "input_addcat", style=tp.Style.DEFAULT),
            tp.btn("📁🗑️ Del Category", "act_delcat", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🏷️ Set Category", "input_setcat", style=tp.Style.DEFAULT),
            tp.btn("🧹 Empty Batch", "input_emptybatch", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("📢 Post Update", "input_updatepost", style=tp.Style.DEFAULT),
            tp.btn("🚀 Super Forwarder", "input_superfwd", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🛡️ Clean Unverified", "input_cleanbatch", style=tp.Style.DEFAULT),
            tp.btn("📝 Caption Changer", "input_advcap", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("📊 Batch Stats", "act_batchstats", style=tp.Style.DEFAULT),
            tp.btn("📋 Demands Checklist", "view_batch_requests", style=tp.Style.SUCCESS)
        ),
        tp.buttons(tp.btn(back_text, back_cb, style=tp.Style.DANGER))
    )


def build_staff_panel_msg(back_cb="dash_home"):
    back_text = "🔙 Back to Admin Panel" if back_cb == "goto_admin_panel" else "🔙 Back to Terminal"
    return tp.message(
        tp.heading("🧑‍💼 Staff & Admin Management"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Staff Tools Pointers:\n\n"),
            tp.bold("• "), "➕ ", tp.bold("Add Admin"), " — ", tp.italic("Kisi user ko bot me Admin rights grant karein\n\n"),
            tp.bold("• "), "➖ ", tp.bold("Remove Admin"), " — ", tp.italic("Kisi user se Admin permissions revoke karein\n\n"),
            tp.bold("• "), "📋 ", tp.bold("Admin List"), " — ", tp.italic("Current active admins aur unki IDs ki list dekhein")
        ]),
        tp.buttons(
            tp.btn("➕ Add Admin", "input_addadmin", style=tp.Style.SUCCESS),
            tp.btn("➖ Remove Admin", "input_deladmin", style=tp.Style.DANGER)
        ),
        tp.buttons(
            tp.btn("📋 Admin List", "act_adminlist", style=tp.Style.DEFAULT)
        ),
        tp.buttons(tp.btn(back_text, back_cb, style=tp.Style.DANGER))
    )


def build_comms_panel_msg(back_cb="dash_home"):
    back_text = "🔙 Back to Admin Panel" if back_cb == "goto_admin_panel" else "🔙 Back to Terminal"
    return tp.message(
        tp.heading("📢 Communications & Messaging"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Communications Pointers:\n\n"),
            tp.bold("• "), "📢 ", tp.bold("Broadcast"), " — ", tp.italic("Bot ke sabhi users ko mass message/media bhejein\n\n"),
            tp.bold("• "), "📝 ", tp.bold("Post Message"), " — ", tp.italic("Kisi specific channel ya group me message bhejein\n\n"),
            tp.bold("• "), "🤖 ", tp.bold("Set Test Bot"), " — ", tp.italic("Practice Test bot ka direct link configure karein\n\n"),
            tp.bold("• "), "👋 ", tp.bold("Set Welcome"), " — ", tp.italic("Kisi batch channel ke liye custom welcome message set karein")
        ]),
        tp.buttons(
            tp.btn("📢 Broadcast to All", "act_broadcast", style=tp.Style.DEFAULT),
            tp.btn("📝 Post Message", "act_post", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🤖 Set Test Bot Link", "input_settestbot", style=tp.Style.DEFAULT),
            tp.btn("👋 Set Welcome Msg", "input_setwelcome", style=tp.Style.DEFAULT)
        ),
        tp.buttons(tp.btn(back_text, back_cb, style=tp.Style.DANGER))
    )


def build_userbot_panel_msg(session, phone):
    if session:
        status_text = "🟢 Active & Ready"
        quote_text = [
            tp.bold("📌 Userbot Status & Tools:\n\n"),
            tp.bold("• "), "📞 ", tp.bold("Logged In Number: "), tp.code(phone), "\n\n",
            tp.bold("• "), "⚡ ", tp.bold("Ready Commands: "), tp.italic("Userbot /emptybatch, /clear, /joinall execute karne ke liye ready hai.")
        ]
        action_btn = tp.buttons(tp.btn("🚪 Logout (Delete Session)", "userbot_logout", style=tp.Style.DANGER))
    else:
        status_text = "🔴 Not Logged In"
        quote_text = [
            tp.bold("📌 Userbot Status:\n\n"),
            tp.bold("• "), "⚠️ ", tp.bold("No Session: "), tp.italic("Koi active userbot session nahi mila.\n\n"),
            tp.bold("• "), "🔑 ", tp.bold("Login Required: "), tp.italic("Userbot mass cleanup features use karne ke liye login karein.")
        ]
        action_btn = tp.buttons(
            tp.btn("🔑 Login (Phone + OTP)", "input_userbotphone", style=tp.Style.SUCCESS),
            tp.btn("📝 Paste Session String", "input_userbotsession", style=tp.Style.DEFAULT)
        )

    return tp.message(
        tp.heading("🤖 USERBOT CONTROL PANEL"),
        tp.para("Status: ", tp.bold(status_text)),
        tp.divider(),
        tp.expandable_quote(quote_text),
        action_btn,
        tp.buttons(tp.btn("🔙 Back to Terminal", "dash_home", style=tp.Style.DANGER))
    )


def build_admin_users_panel_msg(back_cb="goto_admin_panel"):
    back_text = "🔙 Back to Admin Panel" if back_cb == "goto_admin_panel" else "🔙 Back to Terminal"
    return tp.message(
        tp.heading("👥 User Management"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 User Tools Pointers:\n\n"),
            tp.bold("• "), "🚫 ", tp.bold("Ban / Unban"), " — ", tp.italic("User access control manage karein\n\n"),
            tp.bold("• "), "👢 ", tp.bold("Kick User"), " — ", tp.italic("Batch se member ko remove karein\n\n"),
            tp.bold("• "), "🔍 ", tp.bold("Find User"), " — ", tp.italic("Username ya ID se lookup karein\n\n"),
            tp.bold("• "), "♻️ ", tp.bold("Reset Data"), " — ", tp.italic("User stats aur demo reset karein")
        ]),
        tp.buttons(
            tp.btn("🚫 Ban User", "input_ban", style=tp.Style.DANGER),
            tp.btn("✅ Unban User", "input_unban", style=tp.Style.SUCCESS)
        ),
        tp.buttons(
            tp.btn("👢 Kick User", "input_kick", style=tp.Style.DANGER),
            tp.btn("🔍 Find User", "input_find", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("♻️ Reset User Data", "input_resetuser", style=tp.Style.DEFAULT)
        ),
        tp.buttons(tp.btn(back_text, back_cb, style=tp.Style.DANGER))
    )


def build_admin_approvals_panel_msg(back_cb="goto_admin_panel"):
    back_text = "🔙 Back to Admin Panel" if back_cb == "goto_admin_panel" else "🔙 Back to Terminal"
    return tp.message(
        tp.heading("✅ Access Approvals"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Approvals Guide Pointers:\n\n"),
            tp.bold("• "), "🕐 ", tp.bold("Approve Demo"), " — ", tp.italic("Demo access grant karein\n\n"),
            tp.bold("• "), "✅ ", tp.bold("Approve Perm"), " — ", tp.italic("Permanent access approve karein\n\n"),
            tp.bold("• "), "⏳ ", tp.bold("Extend Demo"), " — ", tp.italic("User ke time limit ko extend karein\n\n"),
            tp.bold("• "), "🔗 ", tp.bold("Generate Link"), " — ", tp.italic("3-hour demo invite link banayein")
        ]),
        tp.buttons(
            tp.btn("🕐 Approve Demo", "input_demo", style=tp.Style.SUCCESS),
            tp.btn("✅ Approve Perm", "input_perm", style=tp.Style.SUCCESS)
        ),
        tp.buttons(
            tp.btn("⏳ Extend Demo", "input_extend", style=tp.Style.DEFAULT),
            tp.btn("🔗 Gen Demo Link", "input_gendemo", style=tp.Style.DEFAULT)
        ),
        tp.buttons(tp.btn(back_text, back_cb, style=tp.Style.DANGER))
    )


def build_commands_manual_msg():
    return tp.card(
        "📖 Master Commands & Manual",
        subtitle="Tap any section below to expand",
        blocks=tp.accordion(
            [
                (
                    "🤖 Userbot & Cleanup Commands",
                    "/joinall — Userbot sabhi channels auto-join kare\n"
                    "/emptybatch <chat_id> — Un-approved users ko mass-kick karein\n"
                    "/clear — Mandatory channel chhod chuke users ko saaf karein\n"
                    "/del <N> — Pichle N messages delete karein (Ex: /del 10)",
                ),
                (
                    "🔑 Access & Approvals Commands",
                    "/demo <link> <time> — Temporary demo approve karein\n"
                    "/perm <link> — Permanent access approve karein\n"
                    "/gendemo <uid> <bid> — 3-hour demo invite link banayein\n"
                    "/extend <uid> <bid> <hours> — Active demo extend karein\n"
                    "/kick <uid> <bid> — User ko channel se remove karein",
                ),
                (
                    "💎 Batch & Config Commands",
                    "/setprice <bid> <price> — Paid Batch price update karein\n"
                    "/setrequestnote <msg> — Batch demand note customize karein\n"
                    "/setwelcome <bid> <msg> — Custom welcome message set karein\n"
                    "/settestbot <link> — Test bot link update karein",
                ),
                (
                    "💾 Database, Maintenance & Promo",
                    "/maint or /maintenance — Maintenance Mode ON/OFF toggle karein\n"
                    "/addtester / /deltester / /testers — Test users manage karein\n"
                    "/genvoucher <CODE> <PTS> <USES> — Promo voucher banayein\n"
                    "/vouchers / /batchrequests / /backup / /sync / /allusers",
                ),
            ],
            open_first=True,
        ),
        buttons_rows=[tp.buttons(tp.btn("🔙 Back to Terminal", "dash_home", style=tp.Style.DANGER))],
    )


def build_owner_panel_kb():
    user_cnt = len(DB.get("USER_DATA", {}))
    batch_cnt = len(DB.get("ALL_CHATS", {}))
    polls_cnt = len(DB.get("LIVE_POLLS", {}))
    is_maint = DB.get("MAINTENANCE_MODE", False)
    from .ai_studio import has_gemini_api_key
    ai_badge = tp.badge("GEMINI LIVE", "live") if has_gemini_api_key() else tp.badge("LOCAL SMART", "info")
    return tp.card(
        f"👑 {tp.small_caps('System Master Terminal')}",
        blocks=[
            tp.kv_table(
                {
                    "Students": str(user_cnt),
                    "Batches": str(batch_cnt),
                    "Live Polls": str(polls_cnt),
                    "AI Engine": ai_badge,
                    "Maintenance": tp.badge("ON", "danger") if is_maint else tp.badge("LIVE", "live"),
                },
                code_values=True,
            ),
            *tp.accordion(
                [
                    (
                        "📌 System Master Modules Pointers",
                        "• Security — Lockdown, locks, maintenance & testers\n"
                        "• Database — Backup, users, coins, vouchers & topic arranger\n"
                        "• Batches — Add/delete batches, supergroups & categories\n"
                        "• Comms — Broadcast Studio v2, presets, TTL & channel posts\n"
                        "• New Commands — /ai, /quickquiz, /createpoll, /tempmsg, /setgeminikey",
                    )
                ],
                open_first=False,
            ),
        ],
        buttons_rows=[
            tp.buttons(
                tp.btn("🔒 Security & Locks", "dash_locks", style=tp.Style.PRIMARY),
                tp.btn("💾 Database Tools", "dash_db", style=tp.Style.PRIMARY),
            ),
            tp.buttons(
                tp.btn("📦 Batches & Cats", "dash_batches", style=tp.Style.SUCCESS),
                tp.btn("🧑‍💼 Staff & Admins", "dash_staff", style=tp.Style.DEFAULT),
            ),
            tp.buttons(
                tp.btn("📢 Communications", "dash_comms", style=tp.Style.PRIMARY),
                tp.btn("📊 Analytics & Stats", "dash_stats", style=tp.Style.SUCCESS),
            ),
            tp.buttons(
                tp.btn("🤖 Userbot Login", "userbot_details", style=tp.Style.DEFAULT),
                tp.btn("📖 All Commands", "dash_commands", style=tp.Style.DEFAULT),
            ),
            tp.buttons(tp.btn("🔄 Switch Panel", "role_selector", style=tp.Style.SUCCESS)),
        ],
    )


def build_admin_panel_kb():
    return tp.message(
        tp.heading("🛡 ADMINISTRATOR DASHBOARD"),
        tp.divider(),
        tp.expandable_quote([
            tp.bold("📌 Admin Tools Pointers:\n\n"),
            tp.bold("• "), "👥 ", tp.bold("Users"), " — ", tp.italic("Ban, Unban, Kick, Find & Reset user data\n\n"),
            tp.bold("• "), "✅ ", tp.bold("Approvals"), " — ", tp.italic("Demo aur Permanent access request approval\n\n"),
            tp.bold("• "), "📦 ", tp.bold("Batches"), " — ", tp.italic("Add/Delete batches & categories\n\n"),
            tp.bold("• "), "📢 ", tp.bold("Comms"), " — ", tp.italic("Broadcast announcements & custom posts")
        ]),
        tp.buttons(
            tp.btn("👥 Users Management", "adash_users", style=tp.Style.DEFAULT),
            tp.btn("✅ Approvals Center", "adash_approvals", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("📦 Batches Management", "adash_batches", style=tp.Style.DEFAULT),
            tp.btn("📢 Communications", "adash_comms", style=tp.Style.DEFAULT)
        ),
        tp.buttons(
            tp.btn("🔄 Switch Panel", "role_selector", style=tp.Style.SUCCESS)
        )
    )


def build_role_selector_kb(user_id):
    is_owner = str(user_id) == str(OWNER_ID)
    owner_btn = []
    if is_owner:
        owner_btn = [tp.buttons(tp.btn("👑 Owner Panel", "goto_owner_panel", style=tp.Style.DEFAULT))]
        
    return tp.message(
        tp.heading("🎛 Select Panel"),
        tp.para(tp.bold("Aap kis panel me jaana chahte hain?")),
        tp.divider(),
        *owner_btn,
        tp.buttons(
            tp.btn("🛡 Admin Panel", "goto_admin_panel", style=tp.Style.DEFAULT),
            tp.btn("👤 User Panel", "goto_user_panel", style=tp.Style.DEFAULT)
        )
    )


async def show_role_selector(client: Client, message: Message, user):
    msg = build_role_selector_kb(user.id)
    await tp.send(client, message.chat.id, msg)


async def show_role_selector_cb(client: Client, q: CallbackQuery):
    msg = build_role_selector_kb(q.from_user.id)
    await tp.edit(client, q.message.chat.id, q.message.id, msg)


async def goto_owner_panel_cb(client: Client, q: CallbackQuery):
    if str(q.from_user.id) != str(OWNER_ID):
        return await q.answer("  Access Denied! Owner Only.", show_alert=True)
    await q.answer()
    msg = build_owner_panel_kb()
    await tp.edit(client, q.message.chat.id, q.message.id, msg)


async def goto_admin_panel_cb(client: Client, q: CallbackQuery):
    if not is_admin(q.from_user.id):
        return await q.answer("  Access Denied! Admins Only.", show_alert=True)
    await q.answer()
    msg = build_admin_panel_kb()
    await tp.edit(client, q.message.chat.id, q.message.id, msg)


async def goto_user_panel_cb(client: Client, q: CallbackQuery):
    await q.answer()
    await show_user_menu_cb(client, q)


def build_force_join_msg():
    """Shared TelePyro+ Rich Card requiring mandatory main channel membership before unlocking the bot."""
    btn_rows = []
    if MANDATORY_CHANNEL_LINK and str(MANDATORY_CHANNEL_LINK).startswith(("http://", "https://", "tg://")):
        btn_rows.append(tp.buttons(tp.url_btn("📢 Join Channel", str(MANDATORY_CHANNEL_LINK), style=tp.Style.PRIMARY)))
    btn_rows.append(tp.buttons(tp.btn("✅ I've Joined", "verify", style=tp.Style.SUCCESS)))

    return tp.card(
        "📢 Join Main Channel First",
        subtitle="पहले Main Channel Join Karein",
        blocks=[
            *tp.accordion(
                [
                    (
                        "🇬🇧 English Instructions",
                        "1️⃣ Tap '📢 Join Channel' below and join our main channel.\n"
                        "2️⃣ Come back here and tap '✅ I've Joined' to unlock full access.",
                    ),
                    (
                        "🇮🇳 Hindi Instructions / निर्देश",
                        "1️⃣ Neeche '📢 Join Channel' par tap karke main channel join karein.\n"
                        "2️⃣ Wapas yahan aakar '✅ I've Joined' par tap karein aur bot unlock karein.",
                    ),
                ],
                open_first=True,
            ),
            tp.callout("This unlocks batches, free demos, giveaways, and referral rewards.", kind="tip"),
        ],
        buttons_rows=btn_rows,
    )


def _build_entry_closed_msg():
    return tp.card(
        "🚫 Entry Closed!",
        blocks=[tp.callout("Naye users ke liye entry abhi admin dwara temporarily band ki gayi hai.", kind="danger")],
    )


async def start(client: Client, message: Message):
    user = message.from_user
    await safe_reaction(client, message.chat.id, message.id, "🎉")
    await set_role_based_commands(user.id, client)
    
    user_key = user.id if user.id in DB.get("USER_DATA", {}) else (str(user.id) if str(user.id) in DB.get("USER_DATA", {}) else user.id)
    
    # STRICT NEW USER CHECK FLAG
    is_new_user = False
    
    if user_key not in DB["USER_DATA"]:
        is_new_user = True
        DB["USER_DATA"][user_key] = {
            "name": f"{user.first_name or ''} {user.last_name or ''}".strip(),
            "username": user.username,
            "joined_at": time.time(),
            "demos": {},
            "tnc_accepted": False,
            "unlocked_batches": [],
            "referral_count": 0,
            "total_invited": 0
        }
        await save_data_async()

    DB["USER_DATA"][user_key].setdefault("unlocked_batches", [])

    # --- CHECK REFERRAL DEEP LINK PARAMETER ---
    args = get_args(message)
    target_batch_to_open = None
    
    if args:
        param = args[0].strip()
        referrer_id = None
        
        # Case A: Batch Share Link (batch_CID_UID)
        if param.startswith("batch_"):
            parts = param.split("_")
            if len(parts) >= 3:
                target_batch_to_open = parts[1]
                if parts[2].isdigit():
                    referrer_id = int(parts[2])
            elif len(parts) == 2 and parts[1].lstrip("-").isdigit():
                target_batch_to_open = parts[1]
                
        # Case B: Standard Referral
        elif param.isdigit():
            referrer_id = int(param)
        elif param.startswith("ref_"):
            parts = param.split("_")
            if len(parts) >= 2 and parts[-1].isdigit():
                referrer_id = int(parts[-1])

        # Case C: Giveaway Candidate Vote Link (vote_CANDIDATEID)
        elif param.startswith("vote_"):
            parts = param.split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                cand_id = parts[1]
                if str(cand_id) != str(user.id):
                    referrer_id = int(cand_id)
                    DB["USER_DATA"][user_key]["pending_vote"] = cand_id

        # Case D: Batch Demand Campaign Vote Link (demand_INDEX)
        elif param.startswith("demand_"):
            parts = param.split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                demand_idx = parts[1]
                DB["USER_DATA"][user_key]["pending_demand"] = demand_idx

        # Save pending referral if it's a new user
        if is_new_user and referrer_id and str(referrer_id) != str(user.id):
            DB["USER_DATA"][user_key]["pending_referral"] = referrer_id
            
        # Save pending batch to show immediately after mandatory checks
        if target_batch_to_open:
            DB["USER_DATA"][user_key]["pending_batch"] = target_batch_to_open
            
        await save_data_async()

    await get_or_create_topic(user, client)

    # --- LOADING ANIMATION ---
    loading_msg = await tp.send(
        client, 
        message.chat.id, 
        tp.message(tp.para("⏳ ", tp.italic("Loading, please wait...")))
    )
    await asyncio.sleep(0.7)

    if str(user.id) == str(OWNER_ID) or is_admin(user.id):
        # Owner ko 3 panel (Owner/Admin/User) aur Admin ko 2 panel (Admin/User) dikhega
        msg = build_role_selector_kb(user.id)
        await tp.safe_edit(client, loading_msg.chat.id, loading_msg.id, msg)
    elif await check_membership_pyro(user.id, client):
        if not DB["USER_DATA"].get(user_key, {}).get("tnc_accepted", False):
            await tp.safe_edit(client, message.chat.id, loading_msg.id, build_tnc_msg())
        else:
            if "pending_referral" in DB["USER_DATA"][user_key]:
                referrer_id = DB["USER_DATA"][user_key].pop("pending_referral")
                await save_data_async()
                await process_successful_referral(client, user.id, referrer_id)

            if "pending_vote" in DB["USER_DATA"][user_key]:
                cand_id = DB["USER_DATA"][user_key].pop("pending_vote")
                await save_data_async()
                from .economy import cast_giveaway_vote
                await cast_giveaway_vote(client, user, cand_id)

            if "pending_demand" in DB["USER_DATA"][user_key]:
                d_idx = DB["USER_DATA"][user_key].pop("pending_demand")
                await save_data_async()
                bname = DB.get("DEMAND_SLUGS", {}).get(str(d_idx))
                if bname:
                    from .batches import cast_batch_demand_vote
                    await cast_batch_demand_vote(client, user.id, bname)

            msg = build_home_menu(user_key, user)
            await tp.safe_edit(client, loading_msg.chat.id, loading_msg.id, msg)
    else:
        if not DB.get("NEW_USERS_ALLOWED", True):
            return await tp.safe_edit(client, loading_msg.chat.id, loading_msg.id, _build_entry_closed_msg())
        await tp.safe_edit(client, loading_msg.chat.id, loading_msg.id, build_force_join_msg())


async def start_from_cb(client: Client, q: CallbackQuery):
    user = q.from_user
    user_key = user.id if user.id in DB.get("USER_DATA", {}) else (str(user.id) if str(user.id) in DB.get("USER_DATA", {}) else user.id)
    if user_key not in DB.setdefault("USER_DATA", {}):
        DB["USER_DATA"][user_key] = {
            "name": f"{user.first_name or ''} {user.last_name or ''}".strip(),
            "username": user.username,
            "joined_at": time.time(),
            "demos": {},
            "tnc_accepted": False,
            "unlocked_batches": [],
            "referral_count": 0,
            "total_invited": 0,
        }
        await save_data_async()
        try:
            await get_or_create_topic(user, client)
        except Exception:
            pass
    await set_role_based_commands(user.id, client)
    
    if str(user.id) == str(OWNER_ID):
        msg = build_owner_panel_kb()
        await tp.safe_edit(client, q.message.chat.id, q.message.id, msg)
    elif is_admin(user.id):
        msg = build_admin_panel_kb()
        await tp.safe_edit(client, q.message.chat.id, q.message.id, msg)
    elif await check_membership_pyro(user.id, client):
        if not DB["USER_DATA"].get(user_key, {}).get("tnc_accepted", False):
            await show_tnc_menu_cb(client, q)
        else:
            if "pending_referral" in DB["USER_DATA"].get(user_key, {}):
                referrer_id = DB["USER_DATA"][user_key].pop("pending_referral")
                await save_data_async()
                await process_successful_referral(client, user.id, referrer_id)
            await show_user_menu_cb(client, q)
    else:
        if not DB.get("NEW_USERS_ALLOWED", True):
            return await tp.safe_edit(client, q.message.chat.id, q.message.id, _build_entry_closed_msg())
        await tp.safe_edit(client, q.message.chat.id, q.message.id, build_force_join_msg())


