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

async def process_successful_referral(client: Client, referee_id: int, referrer_id: int):
    # Strict key check (integer and string types handles both safely)
    referrer_key = str(referrer_id) if str(referrer_id) in DB["USER_DATA"] else (referrer_id if referrer_id in DB["USER_DATA"] else str(referrer_id))
    referee_key = str(referee_id) if str(referee_id) in DB["USER_DATA"] else (referee_id if referee_id in DB["USER_DATA"] else str(referee_id))
    
    if referrer_key not in DB["USER_DATA"]:
        return

    # Coins (referral_count) and Invites badhayein instantly
    DB["USER_DATA"][referrer_key]["referral_count"] = DB["USER_DATA"][referrer_key].get("referral_count", 0) + 1
    DB["USER_DATA"][referrer_key]["total_invited"] = DB["USER_DATA"][referrer_key].get("total_invited", 0) + 1

    # Har 5 refers par +1 bonus coin logic
    milestone_hit = DB["USER_DATA"][referrer_key]["total_invited"] % 5 == 0
    if milestone_hit:
        DB["USER_DATA"][referrer_key]["referral_count"] += 1

    total_now = DB["USER_DATA"][referrer_key]["total_invited"]
    newly_vip = total_now >= 25 and DB["USER_DATA"][referrer_key].get("tier") != "vip"
    if newly_vip:
        DB["USER_DATA"][referrer_key]["tier"] = "vip"

    if referee_key in DB["USER_DATA"]:
        DB["USER_DATA"][referee_key]["referred_by"] = referrer_id
        DB["USER_DATA"][referee_key].setdefault("welcome_bonus_claimed", False)

    await save_data_async()

    # --- NAYA LOGIC: SUPPORT GROUP TOPIC NOTIFICATION ---
    from config import SUPPORT_GROUP_ID, get_or_create_topic
    if SUPPORT_GROUP_ID:
        try:
            referrer_user = await client.get_users(int(referrer_id))
            topic_id = await get_or_create_topic(referrer_user, client)
            if topic_id:
                await client.send_message(
                    chat_id=int(SUPPORT_GROUP_ID),
                    text=f"🎉 <b>{total_now} refers successful by the user</b>",
                    message_thread_id=topic_id,
                    parse_mode=ParseMode.HTML
                )
        except Exception as e:
            logger.error(f"Support topic notification failed: {e}")

    # Welcome bonus check for the referrer if they were pending
    if not DB["USER_DATA"][referrer_key].get("welcome_bonus_claimed", True) and DB["USER_DATA"][referrer_key].get("referred_by"):
        DB["USER_DATA"][referrer_key]["referral_count"] = DB["USER_DATA"][referrer_key].get("referral_count", 0) + 1
        DB["USER_DATA"][referrer_key]["welcome_bonus_claimed"] = True
        await save_data_async()
        try:
            await client.send_message(
                referrer_id,
                "🔓 **WELCOME BONUS UNLOCKED!**\n\n"
                "Aapne apna pehla successful refer kar diya, isliye aapka pending **1 Coin Welcome Bonus** bhi ab wallet me add ho gaya hai! 🎉",
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception:
            pass

    # Referrer message
    try:
        await client.send_message(
            referrer_id,
            f"🎉 **REFERRAL SUCCESSFUL!**\n\n"
            f"Aapke bheje gaye link se ek naye user ne saare steps complete kar liye hain! Aapko **1 Coin** mil gaya hai. 🎁\n"
            f"💰 Total Balance: `{DB['USER_DATA'][referrer_key]['referral_count']}` Coins",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception:
        pass

    if milestone_hit:
        try:
            await client.send_message(
                referrer_id,
                f"🏆 **MILESTONE BONUS!**\n\n"
                f"Aapne **{total_now} successful refers** poore kar liye hain — har 5 refers par 1 EXTRA Coin milta hai. "
                f"Aapke wallet me **+1 Bonus Coin** add ho gaya hai! 🎁",
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception:
            pass

    if newly_vip:
        try:
            await client.send_message(
                referrer_id,
                "👑 **VIP REFERRER UNLOCKED!**\n\n"
                "Aapne 25+ dosto ko refer kar diya hai! Aapko ab bot ke andar **👑 VIP Referrer** tag mil gaya hai — "
                "yeh 'My Info' aur 'Refer & Earn' section me dikhega.",
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception:
            pass

    if DB["USER_DATA"][referrer_key].get("tier") == "vip":
        await send_vip_treat(client, referrer_id)

    try:
        await client.send_message(
            referee_id,
            "👋 **WELCOME!**\n\n"
            "Aapne referral link se join kiya hai. Apna **1 Coin Welcome Bonus** paane ke liye, "
            "aapko bhi apna khud ka referral link kam se kam ek dost ko bhejna hoga aur unse join karwana hoga. 🎁\n"
            "Apna link paane ke liye 'Refer & Earn' button dabayein.",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception:
        pass


async def cmd_genvoucher(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if len(args) < 3:
        return await message.reply_text(
            "🎟️ **Usage:** `/genvoucher <CODE> <POINTS> <MAX_USES>`\n"
            "Example: `/genvoucher DIWALI2026 5 100`",
            parse_mode=ParseMode.MARKDOWN
        )
    code = args[0].upper().strip()
    try:
        pts = float(args[1])
        max_uses = int(args[2])
    except ValueError:
        return await message.reply_text("❌ Error: Points aur Max Uses numeric hone chahiye.")

    DB.setdefault("VOUCHERS", {})[code] = {
        "points": pts,
        "max_uses": max_uses,
        "used_by": [],
        "created_at": time.time()
    }
    await save_data_async()

    card = build_giveaway_claim_card(code, pts, max_uses, 0)
    pyro_kb = to_pyrogram_markup(card["reply_markup"])
    copy_btn = make_copy_button(f"📋 Copy: {code}", code)
    pyro_kb.inline_keyboard.append([
        copy_btn,
        InlineKeyboardButton("📢 Broadcast Giveaway", callback_data=f"bc_giveaway_{code}")
    ])

    await message.reply_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)


async def cmd_list_vouchers(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    vouchers = DB.get("VOUCHERS", {})
    if not vouchers:
        return await message.reply_text("📭 Abhi tak koi vouchers create nahi kiye gaye hain.")
    txt = "🎟️ **ACTIVE PROMO VOUCHERS**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    for code, data in vouchers.items():
        used = len(data.get("used_by", []))
        max_u = data.get("max_uses", 1)
        pts = data.get("points", 0)
        txt += f"• `{code}`: `{pts} Coins` | `{used}/{max_u} Used`\n"
    if len(txt) > 3500:
        f = io.BytesIO(txt.encode("utf-8"))
        f.name = "active_vouchers.txt"
        f.seek(0)
        await message.reply_document(document=f, caption="🎟️ Active Vouchers List (File)")
    else:
        await message.reply_text(txt, parse_mode=ParseMode.MARKDOWN)


async def cmd_genvoucher_from_wizard(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    parts = (message.text or "").strip().split()
    if len(parts) < 3:
        return await message.reply_text(
            "❌ Format invalid! Kripya is format me bhejein:\n`<CODE> <COINS> <MAX_USES>`\nExample: `DIWALI 5 100`",
            parse_mode=ParseMode.MARKDOWN
        )
    code = parts[0].upper().strip()
    try:
        pts = float(parts[1])
        max_uses = int(parts[2])
    except ValueError:
        return await message.reply_text("❌ Error: Coins aur Max Uses numeric hone chahiye.")

    DB.setdefault("VOUCHERS", {})[code] = {
        "points": pts,
        "max_uses": max_uses,
        "used_by": [],
        "created_at": time.time()
    }
    await save_data_async()

    card = build_giveaway_claim_card(code, pts, max_uses, 0)
    pyro_kb = to_pyrogram_markup(card["reply_markup"])
    copy_btn = make_copy_button(f"📋 Copy: {code}", code)
    pyro_kb.inline_keyboard.append([
        copy_btn,
        InlineKeyboardButton("📢 Broadcast Giveaway", callback_data=f"bc_giveaway_{code}")
    ])

    await message.reply_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)


def build_leaderboard_card(user_id: int, page: int = 0):
    """
    Live Hall of Fame & Referral Leaderboard rendered with a structured TelePyro+ table.
    """
    user_db = DB.get("USER_DATA", {})
    ranked = []
    for uid, udata in user_db.items():
        inv = int(udata.get("total_invited", 0))
        coins = round(float(udata.get("referral_count", 0)), 1)
        if inv > 0 or coins > 0:
            ranked.append({
                "id": str(uid),
                "name": str(udata.get("name") or f"Student {uid}"),
                "invites": inv,
                "coins": coins,
            })

    ranked.sort(key=lambda x: (x["invites"], x["coins"]), reverse=True)
    total_ranked = len(ranked)

    my_rank = "N/A"
    my_invites = 0
    my_coins = 0.0
    for idx, r in enumerate(ranked, start=1):
        if r["id"] == str(user_id):
            my_rank = f"#{idx}"
            my_invites = r["invites"]
            my_coins = r["coins"]
            break

    per_page = 8
    total_pages = max(1, (total_ranked + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    items = ranked[page * per_page : (page + 1) * per_page]

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    blocks = [
        tp.kv_table(
            {
                "Competitors": f"{total_ranked} Students",
                "Your Rank": f"{my_rank} ({my_invites} Invites • {my_coins} Coins)",
                "Page": f"{page + 1} / {total_pages}",
            },
            code_values=True,
        ),
    ]

    if items:
        table_rows = [[
            tp.table_cell("Rank", is_header=True),
            tp.table_cell("Student", is_header=True),
            tp.table_cell("Invites", is_header=True, align="right"),
            tp.table_cell("Coins", is_header=True, align="right"),
        ]]
        for idx, item in enumerate(items, start=page * per_page + 1):
            badge = medals.get(idx, f"#{idx}")
            cname = item["name"][:18]
            if item["id"] == str(user_id):
                cname = f"{cname[:15]} 📍"
            table_rows.append([
                tp.table_cell(badge),
                tp.table_cell(cname),
                tp.table_cell(str(item["invites"]), align="right"),
                tp.table_cell(str(item["coins"]), align="right"),
            ])
        blocks.append(tp.table(table_rows, bordered=True, striped=True, compact=True))
    else:
        blocks.append(
            tp.callout(
                "Abhi koi ranking record nahi hai. Dosto ko invite karke #1 banein!",
                kind="info",
            )
        )

    blocks.append(
        tp.callout(
            "Har dost ko invite karne par Coins milte hain jisse batches unlock hote hain!",
            kind="tip",
        )
    )

    btn_rows = []
    nav_row = []
    if page > 0:
        nav_row.append(tp.btn("◀ Prev", f"lb_page_{page - 1}", style=tp.Style.DEFAULT))
    nav_row.append(tp.btn(f"📄 {page + 1}/{total_pages}", f"lb_page_{page}", style=tp.Style.DEFAULT))
    if page < total_pages - 1:
        nav_row.append(tp.btn("Next ▶", f"lb_page_{page + 1}", style=tp.Style.PRIMARY))
    if nav_row:
        btn_rows.append(tp.buttons(*nav_row))

    btn_rows.append(
        tp.buttons(
            tp.btn("👥 Invite & Climb Rank", "menu_refer", style=tp.Style.SUCCESS),
            tp.btn("🔄 Live Refresh", f"lb_page_{page}", style=tp.Style.PRIMARY),
        )
    )
    btn_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))

    return tp.card(
        "🏆 Live Hall of Fame & Leaderboard",
        subtitle="Top Referring Students",
        blocks=blocks,
        buttons_rows=btn_rows,
    )


def build_student_wallet_card(uid: int, user_obj_or_name=None, u_data: dict = None):
    """Shared TelePyro+ Student Wallet & Pass card for /myinfo, my_info, and wallet_refresh_."""
    if u_data is None:
        user_key = uid if uid in DB["USER_DATA"] else str(uid)
        u_data = DB["USER_DATA"].get(user_key, {})

    coins = round(float(u_data.get("referral_count", 0)), 2)
    invites = int(u_data.get("total_invited", 0))
    streak = int(u_data.get("streak", 0))
    is_vip = u_data.get("tier") == "vip"
    fallback_name = (
        getattr(user_obj_or_name, "first_name", None)
        if user_obj_or_name and not isinstance(user_obj_or_name, str)
        else (user_obj_or_name or f"Student {uid}")
    )
    name = u_data.get("name") or fallback_name
    vip_pct = min(100, int((invites / 25) * 100))

    return tp.card(
        "💳 Live Student Wallet & Pass",
        subtitle=f"{name} • ID {uid}",
        blocks=[
            tp.kv_table(
                {
                    "Tier Status": tp.badge("VIP ELITE", "pro") if is_vip else tp.badge("REGULAR", "info"),
                    "Study Coins": f"{coins} Coins",
                    "Daily Streak": f"{streak} Days Active",
                    "Total Invited": f"{invites} Friends",
                },
                code_values=True,
            ),
            tp.meter("VIP Goal", vip_pct),
            tp.callout(
                "Coins se aap koi bhi Special/Premium Course Batch unlock kar sakte hain!",
                kind="tip",
            ),
        ],
        buttons_rows=[
            *tp.button_grid(
                [
                    tp.btn("🔥 Claim Daily Streak", "wallet_claim_streak", style=tp.Style.SUCCESS),
                    tp.btn("🎟️ Redeem Code", "redeem_voucher_btn", style=tp.Style.PRIMARY),
                    tp.btn("👥 Invite & Earn", "menu_refer", style=tp.Style.SUCCESS),
                    tp.btn("📚 Browse Batches", "all_batches_0", style=tp.Style.PRIMARY),
                    tp.btn("🔄 Live Refresh", f"wallet_refresh_{uid}", style=tp.Style.PRIMARY),
                    tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                ],
                cols=2,
            ),
        ],
    )


async def cmd_myinfo(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    user_key = uid if uid in DB["USER_DATA"] else str(uid)
    u_data = DB["USER_DATA"].get(user_key, {})
    wallet_card = build_student_wallet_card(uid, message.from_user, u_data)
    await send_card_reply(client, message, wallet_card)


async def cmd_user_details(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    try:
        target_id = int(args[0])
    except Exception:
        return await message.reply_text("Usage: /user [id]")
    info = DB["USER_DATA"].get(target_id, {})
    r = (
        f"USER DETAILS: {target_id}\nName: {info.get('name', 'Unknown')}\n\n"
        + ("  BLOCKED\n\n" if target_id in DB.get("BLOCKED_USERS", []) else "")
        + "--- MEMBERSHIP ---\n"
    )
    all_target_cids = list(set(
        list(DB.get("ALL_CHATS", {}).keys())
        + list(DB.get("FREE_CHANNELS", {}).keys())
        + list(DB.get("PAID_CHANNELS", {}).keys())
        + list(DB.get("SPECIAL_CHANNELS", {}).keys())
    ))
    found = False
    sem = asyncio.Semaphore(5)

    async def _check_membership(cid):
        async with sem:
            try:
                m = await client.get_chat_member(int(cid), target_id)
                if m.status in [
                    ChatMemberStatus.MEMBER,
                    ChatMemberStatus.ADMINISTRATOR,
                    ChatMemberStatus.OWNER,
                    ChatMemberStatus.RESTRICTED,
                ]:
                    chat_name = DB.get('ALL_CHATS', {}).get(cid, cid)
                    return f"{chat_name}: Joined\n"
            except Exception:
                pass
            return None

    results = await asyncio.gather(*[_check_membership(cid) for cid in all_target_cids], return_exceptions=True)
    for res in results:
        if isinstance(res, str) and res:
            r += res
            found = True
    if not found:
        r += "Not found in any batch.\n"
    if "demo_history" in info:
        r += "\n--- DEMO HISTORY ---\n" + "\n".join([f"  {h}" for h in info["demo_history"]])
    f = io.BytesIO(r.encode("utf-8"))
    f.name = f"scan_{target_id}.txt"
    f.seek(0)
    await message.reply_document(document=f, caption="  Deep Scan")


# =====================================================================
# 🎁 VIRAL FREE BATCH GIVEAWAY & VOTING ENGINE
# =====================================================================

def build_giveaway_hub_msg(user_id: int, bot_username: str = "H4R_Contact_bot"):
    """
    Builds the interactive Giveaway Hub message.
    - If user entered: displays their target batch, votes count, rank, and shareable vote link.
    - If user not entered: checks coins (3 coins required). If < 3, shows invite link to earn coins.
      If >= 3, shows button to register candidate batch.
    """
    cfg = DB.get("GIVEAWAY_CONFIG", {"active": True, "title": "🎉 Free Batch Mega Giveaway", "required_coins": 3})
    title = cfg.get("title", "🎉 Free Batch Mega Giveaway")
    is_active = cfg.get("active", True)
    req_coins = cfg.get("required_coins", 3)
    
    if not is_active:
        return tp.message(
            tp.heading("🎁 Mega Free Batch Giveaway"),
            tp.divider(),
            tp.expandable_quote([
                tp.bold("⚠️ Giveaway Paused:\n\n"),
                "Abhi koi active giveaway nahi chal raha hai.\n",
                "Next mega giveaway jald hi announce hoga. Tab tak ke liye daily streak aur referral coins collect karte rahein! 🚀"
            ]),
            tp.divider(),
            tp.buttons(
                tp.btn("🏆 Previous Leaderboard", "giveaway_leaderboard", style=tp.Style.PRIMARY),
                tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)
            )
        )

    user_key = str(user_id) if str(user_id) in DB.get("USER_DATA", {}) else user_id
    user_coins = DB.get("USER_DATA", {}).get(user_key, {}).get("referral_count", 0)
    participants = DB.get("GIVEAWAY_PARTICIPANTS", {})
    entry = participants.get(str(user_id))

    if entry:
        target_batch = entry.get("batch", "Any Batch of Choice")
        votes = entry.get("votes", 0)
        
        sorted_p = sorted(participants.items(), key=lambda x: x[1].get("votes", 0), reverse=True)
        rank = 1
        for idx, (p_id, p_data) in enumerate(sorted_p, start=1):
            if str(p_id) == str(user_id):
                rank = idx
                break
        
        vote_link = f"https://t.me/{bot_username}?start=vote_{user_id}"
        share_url = f"https://t.me/share/url?url={urllib.parse.quote(vote_link)}&text={urllib.parse.quote(f'🔥 Bhaiyon, mujhe Free Batch Giveaway me vote karein! Mera target batch: {target_batch}. Ek vote se mera batch unlock hoga! 🗳️')}"

        return tp.message(
            tp.heading(title),
            tp.divider(),
            tp.marked(f" 🎟️ Candidate Status: REGISTERED | 🏆 Current Rank: #{rank} "),
            tp.table(
                rows=[
                    [tp.table_cell("Target Batch", is_header=True), tp.table_cell("Total Votes", is_header=True), tp.table_cell("Leaderboard Rank", is_header=True)],
                    [tp.table_cell(f"🎯 {target_batch[:16]}"), tp.table_cell(f"🗳️ {votes} Votes"), tp.table_cell(f"🏅 #{rank}")]
                ],
                bordered=True, striped=True
            ),
            tp.divider(),
            tp.expandable_quote([
                tp.bold("📢 Apne Votes Badhayein (Viral Strategy):\n\n"),
                "1. Neeche diye gaye ", tp.bold("Share & Rally Votes"), " button ko apne college WhatsApp & Telegram groups me bhejein.\n",
                "2. Har student jo aapke link par click karke bot start karega, aapko ", tp.bold("+1 Vote"), " milega!\n",
                "3. Contest end hone par sabse zyada votes wale candidate ko unka manpasand batch bilkul ", tp.bold("100% FREE"), " unlock ho jayega! 🎁"
            ]),
            tp.para("🔗 ", tp.bold("Your Personal Voting Link:\n"), tp.code(vote_link)),
            tp.divider(),
            tp.buttons(
                tp.url_btn("📤 Share & Rally Votes", share_url, style=tp.Style.PRIMARY),
                tp.btn("🏆 Live Leaderboard", "giveaway_leaderboard", style=tp.Style.SUCCESS)
            ),
            tp.buttons(
                tp.btn("🔄 Refresh Status", "menu_giveaway", style=tp.Style.PRIMARY),
                tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)
            )
        )
    else:
        vote_count_total = len(DB.get("GIVEAWAY_VOTES", {}))
        contestant_count = len(participants)

        if user_coins < req_coins:
            needed = req_coins - user_coins
            ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}"
            share_ref = f"https://t.me/share/url?url={urllib.parse.quote(ref_link)}&text={urllib.parse.quote('Join H4R Contact Bot for Free SSC JE & Engineering Batches, Notes & Quizzes! 📚')}"
            
            return tp.card(
                title,
                subtitle="Win ANY Course/Batch 100% FREE!",
                blocks=[
                    tp.kv_table(
                        {
                            "Contest Status": tp.badge("LIVE", "live"),
                            "Total Contestants": str(contestant_count),
                            "Total Votes Cast": str(vote_count_total),
                            "Your Wallet": f"{user_coins} / {req_coins} Coins",
                        },
                        code_values=True,
                    ),
                    tp.meter("Entry Coins", min(100, int((user_coins / max(1, req_coins)) * 100))),
                    tp.timeline([
                        ("active", f"Earn {req_coins} Coins", f"Invite {needed} more friends (+1 Coin each)"),
                        ("pending", "Register Target Batch", "Lock in your favorite course"),
                        ("pending", "Share Voting Link", "Rally votes from study groups"),
                        ("pending", "Win Batch Free", "Top rank wins 100% FREE access!"),
                    ]),
                    tp.callout(f"Personal Invite Link:\n{ref_link}", title="Share & Earn Coins", kind="tip"),
                ],
                buttons_rows=[
                    tp.buttons(
                        tp.url_btn("🚀 Invite Friends (+1 Coin)", share_ref, style=tp.Style.SUCCESS),
                        tp.btn("🏆 View Leaderboard", "giveaway_leaderboard", style=tp.Style.PRIMARY),
                    ),
                    tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
                ],
            )
        else:
            return tp.card(
                title,
                subtitle="Eligible to Participate!",
                blocks=[
                    tp.kv_table(
                        {
                            "Contest Status": tp.badge("ELIGIBLE", "ok"),
                            "Your Balance": f"{user_coins} Coins",
                            "Entry Fee": f"{req_coins} Coins",
                            "Total Contestants": str(contestant_count),
                        },
                        code_values=True,
                    ),
                    tp.timeline([
                        ("done", "Coins Ready", f"{user_coins} Coins available"),
                        ("active", "Register Batch", f"Enter contest ({req_coins} Coins)"),
                        ("pending", "Share Voting Link", "Collect votes from friends"),
                        ("pending", "Win Free Batch", "Top candidate wins!"),
                    ]),
                ],
                buttons_rows=[
                    tp.buttons(
                        tp.btn(f"🎟️ Enter Contest ({req_coins} Coins)", "giveaway_enter_prompt", style=tp.Style.SUCCESS),
                        tp.btn("🏆 Live Leaderboard", "giveaway_leaderboard", style=tp.Style.PRIMARY),
                    ),
                    tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
                ],
            )


def build_giveaway_leaderboard_msg(page: int = 0, current_uid: int = None):
    """
    Builds the real-time Giveaway Hall of Fame & Leaderboard using TelePyro+ table().
    """
    participants = DB.get("GIVEAWAY_PARTICIPANTS", {})
    sorted_p = sorted(participants.items(), key=lambda x: x[1].get("votes", 0), reverse=True)
    total = len(sorted_p)

    if total == 0:
        return tp.card(
            "🏆 Giveaway Leaderboard",
            blocks=[tp.callout("Abhi tak kisi candidate ne register nahi kiya hai. Pehle register karein aur top rank payein!", kind="info")],
            buttons_rows=[
                tp.buttons(
                    tp.btn("🎁 Enter Giveaway", "menu_giveaway", style=tp.Style.SUCCESS),
                    tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                )
            ],
        )

    PER_PAGE = 8
    total_pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start_idx = page * PER_PAGE
    end_idx = min(start_idx + PER_PAGE, total)
    page_items = sorted_p[start_idx:end_idx]

    medals = ["🥇", "🥈", "🥉"]
    table_rows = [[
        tp.table_cell("Rank", is_header=True),
        tp.table_cell("Candidate", is_header=True),
        tp.table_cell("Batch", is_header=True),
        tp.table_cell("Votes", is_header=True, align="right"),
    ]]

    for rank, (cand_id, cand_data) in enumerate(page_items, start=start_idx + 1):
        badge = medals[rank - 1] if rank <= 3 else f"#{rank}"
        cname = str(cand_data.get("name", "Student"))[:16]
        cbatch = str(cand_data.get("batch", "Any Batch"))[:18]
        votes = cand_data.get("votes", 0)
        is_me = current_uid and str(cand_id) == str(current_uid)
        me_mark = " 📍" if is_me else ""
        table_rows.append([
            tp.table_cell(badge),
            tp.table_cell(f"{cname}{me_mark}"),
            tp.table_cell(cbatch),
            tp.table_cell(str(votes), align="right"),
        ])

    blocks = [
        tp.kv_table({"Total Contestants": str(total), "Page": f"{page + 1}/{total_pages}"}, code_values=True),
        tp.table(table_rows, bordered=True, striped=True, compact=True),
    ]

    if current_uid and str(current_uid) in participants:
        user_rank = 1
        for idx, (p_id, _) in enumerate(sorted_p, start=1):
            if str(p_id) == str(current_uid):
                user_rank = idx
                break
        my_votes = participants[str(current_uid)].get("votes", 0)
        blocks.append(tp.callout(f"Your Standing: Rank #{user_rank} ({my_votes} Votes)", kind="success"))

    btn_rows = []
    nav_btns = []
    if page > 0:
        nav_btns.append(tp.btn("⬅️ Prev", f"gw_lb_page_{page - 1}", style=tp.Style.DEFAULT))
    if page < total_pages - 1:
        nav_btns.append(tp.btn("Next ➡️", f"gw_lb_page_{page + 1}", style=tp.Style.PRIMARY))
    if nav_btns:
        btn_rows.append(tp.buttons(*nav_btns))
    btn_rows.append(
        tp.buttons(
            tp.btn("🎁 My Giveaway Status", "menu_giveaway", style=tp.Style.SUCCESS),
            tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
        )
    )
    return tp.card("🏆 Giveaway Live Leaderboard", blocks=blocks, buttons_rows=btn_rows)


async def cast_giveaway_vote(client: Client, voter_user, candidate_id: str):
    """
    Casts a vote for a candidate in the active giveaway.
    - Prevents voting for self.
    - Prevents duplicate voting by the same voter.
    - Updates candidate vote count and voter list.
    - Notifies the candidate in DM or support group topic.
    """
    participants = DB.get("GIVEAWAY_PARTICIPANTS", {})
    if str(candidate_id) not in participants:
        return False, "Candidate is not registered in the active giveaway."

    if str(voter_user.id) == str(candidate_id):
        return False, "❌ Aap khud ke liye vote nahi kar sakte!"

    votes_map = DB.setdefault("GIVEAWAY_VOTES", {})
    if str(voter_user.id) in votes_map:
        prev_cand = participants.get(votes_map[str(voter_user.id)], {}).get("name", "another student")
        return False, f"⚠️ Aap pehle hi candidate **{prev_cand}** ko vote kar chuke hain!\n*(Har student sirf 1 vote de sakta hai)*"

    votes_map[str(voter_user.id)] = str(candidate_id)
    participants[str(candidate_id)]["votes"] = participants[str(candidate_id)].get("votes", 0) + 1
    participants[str(candidate_id)].setdefault("voters", []).append(voter_user.id)
    await save_data_async()

    cand_name = participants[str(candidate_id)].get("name", "Candidate")
    cand_batch = participants[str(candidate_id)].get("batch", "Target Batch")
    cand_total = participants[str(candidate_id)]["votes"]

    try:
        await client.send_message(
            int(candidate_id),
            f"🎉 **NEW VOTE RECEIVED!**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 **{voter_user.first_name}** ne abhi aapke liye vote kiya hai!\n"
            f"🏆 Total Votes: `{cand_total}`\n"
            f"🎯 Target Batch: `{cand_batch}`\n\n"
            f"Keep sharing your link to maintain top rank! 🚀",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception:
        pass

    return True, f"✅ Aapka vote **{cand_name}** ({cand_batch}) ke liye count ho gaya!\n🏆 Current Votes: **{cand_total}**"


def build_admin_giveaway_panel_msg():
    """Builds Admin Giveaway Control panel."""
    cfg = DB.get("GIVEAWAY_CONFIG", {"active": True, "title": "🎉 Free Batch Mega Giveaway", "required_coins": 3})
    participants = DB.get("GIVEAWAY_PARTICIPANTS", {})
    votes = DB.get("GIVEAWAY_VOTES", {})
    is_active = cfg.get("active", True)
    
    sorted_p = sorted(participants.items(), key=lambda x: x[1].get("votes", 0), reverse=True)
    top_cand = sorted_p[0][1] if sorted_p else None

    return tp.message(
        tp.heading("🎁 Admin Giveaway Console"),
        tp.divider(),
        tp.marked(f" ⚙️ Status: {'🟢 ACTIVE' if is_active else '🔴 PAUSED'} | 🎟️ Req Coins: {cfg.get('required_coins', 3)} "),
        tp.table(
            rows=[
                [tp.table_cell("Total Contestants", is_header=True), tp.table_cell("Total Votes Cast", is_header=True), tp.table_cell("Current Leader", is_header=True)],
                [tp.table_cell(f"👥 {len(participants)}"), tp.table_cell(f"🗳️ {len(votes)}"), tp.table_cell(f"👑 {top_cand.get('name', 'None')[:14] if top_cand else 'None'} ({top_cand.get('votes', 0) if top_cand else 0})")]
            ],
            bordered=True, striped=True
        ),
        tp.divider(),
        tp.buttons(
            tp.btn("⏸️ Pause/Resume" if is_active else "▶️ Resume Giveaway", "gw_toggle_status", style=tp.Style.PRIMARY),
            tp.btn("👑 Declare Winner", "gw_declare_winner", style=tp.Style.SUCCESS)
        ),
        tp.buttons(
            tp.btn("🏆 View Full Leaderboard", "giveaway_leaderboard", style=tp.Style.PRIMARY),
            tp.btn("🗑️ Reset Contest", "gw_reset_confirm", style=tp.Style.DANGER)
        ),
        tp.buttons(tp.btn("🔙 Back to Database Panel", "dash_db", style=tp.Style.DANGER))
    )


async def cmd_giveaway(client: Client, message: Message):
    """Command /giveaway handler"""
    if not message.from_user:
        return
    bot_info = getattr(client, "me", None)
    bot_uname = bot_info.username if bot_info and bot_info.username else "H4R_Contact_bot"
    msg = build_giveaway_hub_msg(message.from_user.id, bot_uname)
    await tp.send(client, message.chat.id, msg)



