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
    MessageNotModified,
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
    build_batch_request_detail_card,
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
from .economy import *
from .admin import *
from .batches import *
from .userbot import *
from .broadcast import *
from .wizards import *
from .menus import *
from .support import *

async def general_callback(client: Client, q: CallbackQuery):
    import config
    uid = q.from_user.id
    data = q.data
    if q.message:
        q.message.from_user = q.from_user
    if uid in DB.get("BLOCKED_USERS", []) or str(uid) in DB.get("BLOCKED_USERS", []):
        return await q.answer("🚫 You are blocked by the admin.", show_alert=True)
    try:
        # Strict Global Maintenance Mode Gate (Native Modal Pop-Up on ANY button press)
        if config.is_maintenance_active() and not config.can_bypass_maintenance(uid):
            USER_FLOW_STATE.pop(uid, None)
            ADMIN_WIZARD.pop(uid, None)
            BROADCAST_STATE.pop(uid, None)
            return await q.answer(MAINTENANCE_POPUP_TEXT, show_alert=True)

        if data == "maint_status_check":
            await q.answer("✅ Bot is now ONLINE! Opening Main Menu...", show_alert=False)
            return await start_from_cb(client, q)

        if data.startswith("wiz_") or data.startswith("wcat_"):
            return await wizard_callback(client, q)
        if data.startswith("bc_") or data.startswith("post_ttl_"):
            return await broadcast_callback(client, q)
        if data == "role_selector":
            if not is_admin(uid):
                return await q.answer("  Access Denied!", show_alert=True)
            await q.answer()
            return await show_role_selector_cb(client, q)
        if data == "goto_owner_panel":
            return await goto_owner_panel_cb(client, q)
        if data == "goto_admin_panel":
            return await goto_admin_panel_cb(client, q)
        if data == "goto_user_panel":
            return await goto_user_panel_cb(client, q)
        if data == "dash_home":
            if uid in ADMIN_WIZARD:
                del ADMIN_WIZARD[uid]
            await q.answer()
            await start_from_cb(client, q)
            
        elif data == "dash_locks":
            await q.answer()
            msg = build_security_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data.startswith("toggle_"):
            if not is_admin(uid):
                return await q.answer("❌ Access Denied!", show_alert=True)
            key = data.split("_")[1].upper()
            if key == "LOCKDOWN":
                DB["NEW_USERS_ALLOWED"] = not DB.get("NEW_USERS_ALLOWED", True)
            elif key == "MAINTENANCE":
                DB["MAINTENANCE_MODE"] = not DB.get("MAINTENANCE_MODE", False)
            elif key == "FREE":
                DB["FREE_LOCKED"] = not DB.get("FREE_LOCKED", False)
            elif key == "PAID":
                DB["PAID_LOCKED"] = not DB.get("PAID_LOCKED", False)
            elif key == "TESTBOT":
                DB["TEST_BOT_LOCKED"] = not DB.get("TEST_BOT_LOCKED", False)
            await save_data_async()
            if key == "MAINTENANCE":
                t_count = len(DB.get("TESTER_IDS", []))
                if DB["MAINTENANCE_MODE"]:
                    await q.answer(f"🛠️ Maintenance Mode ON! Normal users blocked (Test Users: {t_count}).", show_alert=True)
                else:
                    await q.answer("🟢 Maintenance Mode OFF! Bot sabhi users ke liye LIVE ho gaya.", show_alert=True)
            else:
                await q.answer()
            msg = build_security_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "dash_db":
            await q.answer()
            msg = build_database_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "start_topic_arranger":
            await q.answer()
            if not is_admin(uid):
                return await q.answer("❌ Only Admins can use this tool.", show_alert=True)
            session_string = DB.get("USERBOT_SESSION") or getattr(config, "SESSION_STRING", None)
            if not session_string or not getattr(config, "API_ID", None):
                return await q.answer("❌ Userbot Not Logged In! Pehle Owner Panel se Userbot login karein.", show_alert=True)
            
            ADMIN_WIZARD[uid] = {
                "step": "topicarr_source",
                "back_cb": "dash_db"
            }
            msg = tp.message(
                tp.heading("🗂️ Topic Arrangement Tool"),
                tp.divider(),
                tp.expandable_quote([
                    tp.bold("📌 Tool Overview:\n\n"),
                    "Yeh tool Source Channel ke sabhi contents ko unke caption me diye gaye Topic name ke hisab se Destination Supergroup me naye Topics banakar auto-sort karega.\n\n",
                    "• ", tp.bold("Forward Tag:"), " Completely Removed (Direct Copy) ❌\n",
                    "• ", tp.bold("Engine:"), " User Session Account (Not Bot) ✅\n",
                    "• ", tp.bold("Auto Topic Creator:"), " Har unique topic ka dedicated forum topic banega ✅\n",
                    "• ", tp.bold("Original Caption:"), " Watermark aur caption 100% intact rahega ✅"
                ]),
                tp.divider(),
                tp.para("👉 ", tp.bold("Step 1/4:"), " Kripya ", tp.bold("Source Channel ID"), " bhejein (jahan se files leni hain):"),
                tp.expandable_quote([
                    tp.bold("📌 Example:\n"),
                    tp.code("-1002345678901"), "\n\n",
                    tp.italic("Bot aur Userbot dono is channel me member/admin hone chahiye.")
                ]),
                tp.divider(),
                tp.buttons(tp.btn("❌ Cancel", "wiz_cancel", style=tp.Style.DANGER))
            )
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data in ["dash_testers", "sec_testers"]:
            if not is_owner(uid):
                return await q.answer("❌ Only Owner can manage testers.", show_alert=True)
            await q.answer()
            back_target = "dash_locks" if data == "sec_testers" else "dash_db"
            msg = build_testers_panel_msg(back_cb=back_target)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data in ["dash_batches", "adash_batches"]:
            await q.answer()
            back_cb = "goto_admin_panel" if data.startswith("adash_") else "dash_home"
            msg = build_batches_panel_msg(back_cb=back_cb)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "dash_staff":
            await q.answer()
            msg = build_staff_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data in ["dash_comms", "adash_comms"]:
            await q.answer()
            back_cb = "goto_admin_panel" if data.startswith("adash_") else "dash_home"
            msg = build_comms_panel_msg(back_cb=back_cb)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "userbot_details":
            await q.answer()
            if uid != OWNER_ID and str(uid) != str(OWNER_ID):
                return await q.answer("⚠️ Access Denied! Owner only.", show_alert=True)
            session = DB.get("USERBOT_SESSION")
            phone = DB.get("USERBOT_PHONE", "Not Found")
            msg = build_userbot_panel_msg(session, phone)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "userbot_logout":
            if uid != OWNER_ID and str(uid) != str(OWNER_ID):
                return
            DB["USERBOT_SESSION"] = None
            DB["USERBOT_PHONE"] = None
            await save_data_async()
            if os.path.exists("temp_owner.session"):
                os.remove("temp_owner.session")
            await q.answer("✅ Session Deleted Successfully!", show_alert=True)
            logout_msg = tp.message(
                tp.heading("🤖 USERBOT CONTROL PANEL"),
                tp.para("⚠️ ", tp.bold("Userbot is now LOGGED OUT.")),
                tp.divider(),
                tp.expandable_quote("Userbot session successfully terminate ho gaya hai."),
                tp.buttons(
                    tp.btn("🔑 Login (Phone + OTP)", "input_userbotphone", style=tp.Style.SUCCESS),
                    tp.btn("📝 Paste Session String", "input_userbotsession", style=tp.Style.DEFAULT),
                    tp.btn("🔙 Back to Terminal", "dash_home", style=tp.Style.DANGER)
                )
            )
            await tp.edit(client, q.message.chat.id, q.message.id, logout_msg)
        elif data == "userbot_resend_sms":
            if uid != OWNER_ID and str(uid) != str(OWNER_ID):
                return await q.answer("❌ Owner only.", show_alert=True)
            user_store = getattr(client, "user_data_store", {})
            phone = user_store.get("login_phone")
            phone_code_hash = user_store.get("phone_code_hash")
            temp_client = user_store.get("login_client")
            if not phone or not phone_code_hash or not temp_client:
                return await q.answer("⚠️ Login session expire ho gaya. Wapas login start karein.", show_alert=True)
            try:
                new_sent = await temp_client.resend_code(phone, phone_code_hash)
                user_store["phone_code_hash"] = new_sent.phone_code_hash
                await q.answer("📩 Telegram ko SMS bhejne ki request bhej di gayi hai! SMS check karein.", show_alert=True)
            except FloodWait as fw:
                await q.answer(f"⏳ Telegram rate limit: Kripya {fw.value}s wait karein.", show_alert=True)
            except Exception as ex:
                await q.answer(f"⚠️ Resend failed: {ex}", show_alert=True)
        elif data.startswith("input_"):
            await q.answer()
            cmd_name = data.split("_")[1]
            ADMIN_WIZARD[uid] = {"step": f"call_cmd_{cmd_name}"}
            prompts = {
                "addadmin": "Send User ID to make Admin:",
                "deladmin": "Send User ID to remove from Admin:",
                "addtester": "🧪 Send User ID or @username (multiple ke liye comma/space lagayein) to add as Test User (Maintenance Mode Bypass):",
                "deltester": "🧪 Send User ID or @username to remove from Test Users:",
                "ban": "Send User ID to Ban:",
                "unban": "Send User ID to Unban:",
                "kick": "Send User ID and Batch ID\nFormat: `uid bid`",
                "find": "Send Username to find:",
                "resetuser": "Send User ID to reset:",
                "demo": "Send Link and Time:\nFormat: `link 10h`",
                "perm": "Send Link to approve:",
                "extend": "Send User ID, Batch ID, Hours:\nFormat: `uid bid 24`",
                "gendemo": "Send User ID and Batch ID to generate a 3-hour Demo link:\nFormat: `uid bid`",
                "settestbot": "Send new Test Bot link:",
                "setwelcome": "Send Batch ID and Welcome Msg:\nFormat: `bid message`",
                "delbatch": "Send Type and ID:\nFormat: `free 123` or `paid 123` or `special 123`",
                "addcat": "Send Name for new Category:",
                "setcat": "Send Batch ID(s) (comma ya space lagakar):\nFormat: `-100x, -100y`",
                "emptybatch": "  **DHYAN DEIN!**\nSend Batch ID jisko poora khali (empty) karna hai:\nFormat: `-100123456789`",
                "advcap": "📝 **Advanced Caption Changer (Step 1/5)**\n\nUs **Channel ID** ko bhejein jiske captions edit karne hain (e.g. `-10012345678`):",
                "cleanbatch": "🛡️ **Clean Unverified Users (Anti-Leech)**\n\nUs **Batch/Channel ID** ko bhejein jise clean karna hai (e.g. `-100123456789`).\n\n*Note: Ye un sabhi users ko nikal dega jo Mandatory Channel me nahi hain ya jinhone bot start nahi kiya hai.*",
                "storebatch": "🗄️ **Store Batch Data**\n\nJis channel ka purana data (Videos/PDFs) Firebase me index karna hai, uska Chat ID bhejein:\nFormat: `-100123456789`",
                "updatepost": "📢 **Post Batch Update**\n\nJis purane batch ka update post channel me bhejna hai, uska **Batch ID** bhejein (e.g. `-100123456789`):",
                "superfwd": "🚀 **Super Forwarder (Step 1/7)**\n\nUs **Source Channel ID** ko bhejein jahan se files (content) uthani hain (e.g. `-10012345678`):",
                "userbotphone": "  **Apna Phone Number bhejein**\nCountry code ke sath (Jaise: `+919876543210`):",
                "userbototp": "  **OTP Bhejein**\n  *OTP spaces me bhejein!* Jaise: `1 2 3 4 5`:",
                "userbotpass": "  **2FA Password bhejein:**",
                "userbotsession": "📝 **PASTE PYROGRAM SESSION STRING**\n\nApna Pyrogram Session String yahan paste karein:\n*(Example: `BQG...`)*\n\n*(Agar aapke paas session string nahi hai toh aap 'Login via Phone & OTP' use karein)*",
                "userlookup": "🔍 **Specific User Data**\n\nUser ka User ID bhejein:",
                "deluser": "☢️ **HARD DELETE USER**\n\nJis user ka data database se **poori tarah mitana hai**, uska **User ID** bhejein.\n*(Warning: Ye action undo nahi hoga)*:",
                "genvoucher": "🎟️ **GENERATE REDEEM CODE / VOUCHER**\n\nFormat: `<CODE> <COINS> <MAX_USES>`\n(Example: `DIWALI5 5 100` ya `GIFT10 10 50`):",
                "setreqnote": "📝 **SET BATCH REQUEST CUSTOM NOTE**\n\nNaya note message bhejein jo users ko batch demand karte waqt show hoga:\n(Example: `Admin abhi busy hain, kripya thoda dhairya rakhein...`):",
                "setprice": "💰 **SET PAID BATCH PRICE**\n\nFormat: `<BATCH_ID> <PRICE>`\n(Example: `-100123456789 ₹499`):",
            }
            await q.edit_message_text(
                f"  **INPUT REQUIRED FOR: {cmd_name.upper()}**\n\n{prompts.get(cmd_name, 'Send input:')}",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("❌ Cancel Input", callback_data="dash_home")
                ]]),
                parse_mode=ParseMode.MARKDOWN,
            )

        # =====================================================================
        # 🎁 GIFT COIN (Owner/Admin tool — 2-step wizard: ask UID, then amount)
        # =====================================================================
        elif data == "giftcoin_start":
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            await q.answer()
            ADMIN_WIZARD[uid] = {"step": "giftcoin_uid"}
            await q.edit_message_text(
                "🎁 **Gift Coin**\n\nJis user ko coins gift karne hain, uska User ID bhejein:",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="dash_home")]]),
                parse_mode=ParseMode.MARKDOWN,
            )

        elif data.startswith("giftcoin_direct_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            target = int(data.replace("giftcoin_direct_", ""))
            target_key = target if target in DB["USER_DATA"] else str(target)
            if target_key not in DB["USER_DATA"]:
                return await q.answer("❌ User database me nahi mila.", show_alert=True)
            await q.answer()
            ADMIN_WIZARD[uid] = {"step": "giftcoin_amount", "target": target}
            await q.message.reply_text(
                f"🎁 User `{target}` ko kitne Coins gift karne hain? (Number bhejein, e.g. `5`)",
                parse_mode=ParseMode.MARKDOWN,
            )

        elif data.startswith("t_user_txt_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            target = int(data.replace("t_user_txt_", ""))
            await q.answer("📄 Generating full details .txt file...", show_alert=False)
            try:
                from config import generate_user_txt_file
                f = await generate_user_txt_file(client, target)
                topic_id = getattr(q.message, "message_thread_id", None) or getattr(q.message, "reply_to_top_message_id", None)
                user_key = target if target in DB.get("USER_DATA", {}) else str(target)
                u_name = DB.get("USER_DATA", {}).get(user_key, {}).get("name") or f"Student {target}"
                safe_name = str(u_name).replace("[", "").replace("]", "").strip()
                if not safe_name or safe_name in [".", "..", "-", "_"] or len(safe_name) < 2:
                    safe_name = f"Student {target}"
                await client.send_document(
                    chat_id=q.message.chat.id,
                    document=f,
                    caption=f"📄 **FULL AUDIT FILE FOR STUDENT:** [{safe_name}](tg://user?id={target}) (`{target}`)",
                    message_thread_id=topic_id,
                    parse_mode=ParseMode.MARKDOWN
                )
            except Exception as err:
                await q.message.reply_text(f"❌ Error generating audit file: `{err}`")

        elif data.startswith("t_block_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            target = int(data.replace("t_block_", ""))
            if target not in DB.get("BLOCKED_USERS", []):
                DB.setdefault("BLOCKED_USERS", []).append(target)
                await save_data_async()
            await q.answer(f"🚫 User {target} blocked!", show_alert=True)
            try:
                from config import send_topic_info_card
                await send_topic_info_card(client, q.message.chat.id, target, edit_message=q.message)
            except Exception:
                pass

        elif data.startswith("t_unblock_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            target = int(data.replace("t_unblock_", ""))
            blocked = DB.get("BLOCKED_USERS", [])
            if target in blocked:
                blocked.remove(target)
            if str(target) in blocked:
                blocked.remove(str(target))
            await save_data_async()
            await q.answer(f"🟢 User {target} unblocked!", show_alert=True)
            try:
                from config import send_topic_info_card
                await send_topic_info_card(client, q.message.chat.id, target, edit_message=q.message)
            except Exception:
                pass

        elif data.startswith("t_open_prof_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            target = int(data.replace("t_open_prof_", ""))
            await q.answer("🔍 Fetching user profile diagnostics...", show_alert=False)
            topic_id = getattr(q.message, "message_thread_id", None) or getattr(q.message, "reply_to_top_message_id", None)
            try:
                import html as _html
                tg_u = await client.get_users(target)
                tg_chat = None
                try:
                    tg_chat = await client.get_chat(target)
                except Exception:
                    pass
                full_name = f"{tg_u.first_name or ''} {tg_u.last_name or ''}".strip() or f"Student {target}"
                bio = getattr(tg_chat, "bio", None) or "No Bio / Hidden"
                status = str(getattr(tg_u, "status", "Unknown")).split(".")[-1]
                dc_id = getattr(tg_u, "dc_id", None) or "Unknown"
                is_prem = "✅ Yes" if getattr(tg_u, "is_premium", False) else "No"
                is_scam = "🚨 YES" if getattr(tg_u, "is_scam", False) or getattr(tg_u, "is_fake", False) else "🟢 Clean"
                is_del = "⚠️ DELETED" if getattr(tg_u, "is_deleted", False) else "Active"
                info_msg = (
                    f"🕵️ <b>LIVE PROFILE DIAGNOSTICS (Privacy Fallback)</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"⚠️ <i>Is user ne Telegram Privacy (Forwarded Messages = Nobody) enable ki hai, isliye direct profile button restricted hai.</i>\n\n"
                    f'👤 <b>Name:</b> <a href="tg://user?id={target}">{_html.escape(full_name)}</a>\n'
                    f"🆔 <b>User ID:</b> <code>{target}</code>\n"
                    f"📱 <b>DC ID:</b> <code>DC{dc_id}</code>  |  ⭐ <b>Premium:</b> {is_prem}\n"
                    f"🕒 <b>Last Seen:</b> <code>{_html.escape(status)}</code>\n"
                    f"🛡️ <b>Trust Flag:</b> {is_scam} ({is_del})\n"
                    f"📝 <b>Bio:</b> <i>{_html.escape(str(bio)[:200])}</i>\n\n"
                    f'👉 <a href="tg://user?id={target}">Open Mention</a>  |  '
                    f'<a href="tg://openmessage?user_id={target}">💬 Try Direct Chat</a>'
                )
                await client.send_message(
                    q.message.chat.id,
                    info_msg,
                    message_thread_id=topic_id,
                    parse_mode=ParseMode.HTML,
                )
            except Exception as ex:
                await q.message.reply_text(f"❌ Profile fetch error: `{ex}`")
        elif data == "dash_stats":
            await q.answer("Generating Stats...")
            await cmd_stats(client, q.message)
        elif data == "adash_users":
            await q.answer()
            msg = build_admin_users_panel_msg(back_cb="goto_admin_panel")
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "adash_approvals":
            await q.answer()
            msg = build_admin_approvals_panel_msg(back_cb="goto_admin_panel")
            await tp.edit(client, q.message.chat.id, q.message.id, msg)
        elif data == "act_vouchers":
            await q.answer()
            await cmd_list_vouchers(client, q.message)
        elif data == "dash_commands":
            await q.answer()
            msg = build_commands_manual_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        # =====================================================================
        # 📥 RESTORE OLD BATCHES WIZARD & GUIDE
        # =====================================================================
        elif data == "act_restorebatches":
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            await q.answer()
            info_text = (
                "📥 **RESTORE OLD BATCHES FROM BACKUP**\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                "Aap apne purane erased batches ko Userbot ke zariye bot me auto-add aur admin promote kar sakte hain.\n\n"
                "📌 **Step-by-Step Guide:**\n"
                "1️⃣ Apna saved MongoDB/JSON backup file chat me **Document (📎 File)** ke taur par send karein.\n"
                "2️⃣ File ke caption me `/restorebatches` likhein aur send karein.\n"
                "3️⃣ Bot automatic backup file download karke restore engine start kar dega!\n\n"
                "🛡️ **Safety Guarantee:**\n"
                "• Jo batches aapne abhi manually upload ya update kiye hain, wo **100% waise hi surakshit rahenge** (overwrite nahi honge).\n"
                "• Sirf missing batches Userbot ke through channels me join honge, bot ko add & all permissions ke sath promote karenge, aur unki original categories restore ho jayengi!"
            )
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back to Database Tools", callback_data="dash_db")]])
            await q.edit_message_text(info_text, reply_markup=kb, parse_mode=ParseMode.MARKDOWN)

        # =====================================================================
        # 📋 BATCH REQUESTS DEMANDS & CHECKLIST TRACKER (Bot API 10.4 Console)
        # =====================================================================
        elif data in ["view_batch_requests", "act_requestbatches", "requestbatches"]:
            if not is_admin(uid):
                return await send_ephemeral_reply(q.id, "❌ Sirf admins ke liye.", chat_id=q.message.chat.id)
            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})
            if not reqs:
                await send_ephemeral_reply(q.id, "📭 Abhi tak koi batch requests nahi aayi hain.", chat_id=q.message.chat.id)
                msg = build_batch_requests_msg(page=0)
                return await tp.edit(client, q.message.chat.id, q.message.id, msg)

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=0)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                msg = build_batch_requests_msg(page=0)
                await tp.edit(client, q.message.chat.id, q.message.id, msg)

        # =====================================================================
        # 📋 BATCH REQUESTS ADVANCED MANAGEMENT SUITE (TABS, DETAIL, ACTIONS)
        # =====================================================================
        elif data.startswith("breq_tab_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            new_tab = parts[2]
            new_page = int(parts[3]) if len(parts) > 3 else 0

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=new_page, tab=new_tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            await q.answer()
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_p_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            page = int(parts[2])
            tab = parts[3] if len(parts) > 3 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=page, tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            await q.answer()
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_view_"):
            # Drill-down: View dedicated batch request details & actions
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            item_global_idx = int(parts[2])
            page = int(parts[3])
            tab = parts[4] if len(parts) > 4 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if item_global_idx < 0 or item_global_idx >= len(filtered):
                return await q.answer("❌ Invalid request index.", show_alert=True)

            bname, _ = filtered[item_global_idx]
            card = build_batch_request_detail_card(bname, item_idx=item_global_idx, page=page, tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            await q.answer()
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_det_toggle_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            idx_or_enc = parts[3]
            page = int(parts[4])
            tab = parts[5] if len(parts) > 5 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bn, u = item
                status = statuses.get(bn, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(u), bn.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if idx_or_enc.isdigit():
                item_idx = int(idx_or_enc)
                if 0 <= item_idx < len(filtered):
                    bname = filtered[item_idx][0]
                else:
                    return await q.answer("❌ Request list updated. Kripya refresh karein.", show_alert=True)
            else:
                bname = urllib.parse.unquote(idx_or_enc)
                item_idx = 0

            uids = reqs.get(bname, [])
            current_status = statuses.get(bname, "pending")
            if current_status == "done":
                statuses[bname] = "pending"
                await save_data_async()
                await q.answer(f"⏳ Marked '{bname[:30]}' as Pending (☐)")
            else:
                statuses[bname] = "done"
                await save_data_async()

                # Notify students
                notified_count = 0
                for target_uid in uids:
                    try:
                        notify_kb = InlineKeyboardMarkup([
                            [InlineKeyboardButton("📚 Open Batches Catalog", callback_data="all_batches_0")],
                            [InlineKeyboardButton("🏠 Main Menu", callback_data="u_main")]
                        ])
                        await client.send_message(
                            int(target_uid),
                            f"🎉 **Great News! Aapka Requested Batch Live Ho Chuka Hai!**\n"
                            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                            f"📦 **Batch Name:** `{bname}`\n\n"
                            f"Aapne is batch ke liye demand request submit ki thi. Admin ne ise bot me successfully live kar diya hai!\n\n"
                            f"Abhi access karke apni preparation continue karein! 🚀",
                            reply_markup=notify_kb,
                            parse_mode=ParseMode.MARKDOWN
                        )
                        notified_count += 1
                    except Exception as err:
                        logger.warning(f"Could not notify user {target_uid}: {err}")

                await q.answer(f"✅ Live marked & {notified_count} student(s) notified!", show_alert=True)

            card = build_batch_request_detail_card(bname, item_idx=item_idx, page=page, tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_det_del_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            idx_or_enc = parts[3]
            page = int(parts[4])
            tab = parts[5] if len(parts) > 5 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bn, u = item
                status = statuses.get(bn, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(u), bn.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if idx_or_enc.isdigit():
                item_idx = int(idx_or_enc)
                if 0 <= item_idx < len(filtered):
                    bname = filtered[item_idx][0]
                else:
                    return await q.answer("❌ Request list updated. Kripya refresh karein.", show_alert=True)
            else:
                bname = urllib.parse.unquote(idx_or_enc)
                item_idx = 0

            if bname in reqs:
                del reqs[bname]
            if bname in statuses:
                del statuses[bname]
            await save_data_async()

            await q.answer(f"🗑️ Request '{bname[:30]}' deleted!", show_alert=True)

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=page, tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_det_link_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            idx_or_enc = parts[3]
            page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
            tab = parts[5] if len(parts) > 5 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bn, u = item
                status = statuses.get(bn, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(u), bn.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if idx_or_enc.isdigit():
                item_idx = int(idx_or_enc)
                if 0 <= item_idx < len(filtered):
                    bname = filtered[item_idx][0]
                else:
                    return await q.answer("❌ Request list updated. Kripya refresh karein.", show_alert=True)
            else:
                bname = urllib.parse.unquote(idx_or_enc)

            USER_FLOW_STATE[uid] = {"action": "wait_breq_link", "bname": bname, "page": page, "tab": tab}
            await q.answer()
            cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data=f"breq_p_{page}_{tab}")]])
            await q.message.reply_text(
                f"🔗 **LINK BATCH TO CHANNEL**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 **Request:** `{bname}`\n\n"
                f"Kripya bot ke us **Channel ka Numeric ID** bhejein (jaise `-100...`) ya Exact Channel Name jisme yeh batch upload hai.\n\n"
                f"Jaise hi aap ID bhejenge, students ko direct batch join button ke saath notification chala jayega!",
                reply_markup=cancel_kb,
                parse_mode=ParseMode.MARKDOWN
            )

        elif data.startswith("breq_det_msg_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            idx_or_enc = parts[3]
            page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
            tab = parts[5] if len(parts) > 5 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bn, u = item
                status = statuses.get(bn, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(u), bn.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if idx_or_enc.isdigit():
                item_idx = int(idx_or_enc)
                if 0 <= item_idx < len(filtered):
                    bname = filtered[item_idx][0]
                else:
                    return await q.answer("❌ Request list updated. Kripya refresh karein.", show_alert=True)
            else:
                bname = urllib.parse.unquote(idx_or_enc)

            uids = DB.get("BATCH_REQUESTS", {}).get(bname, [])
            USER_FLOW_STATE[uid] = {"action": "wait_breq_broadcast", "bname": bname, "page": page, "tab": tab}
            await q.answer()
            cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data=f"breq_p_{page}_{tab}")]])
            await q.message.reply_text(
                f"📢 **BROADCAST TO REQUESTERS**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 **Batch:** `{bname}`\n"
                f"👥 **Recipients:** `{len(uids)} Students`\n\n"
                f"Kripya apna text/update message bhejein jo aap in sabhi students ko bhejna chahte hain.\n"
                f"*(Cancel karne ke liye /cancel likhein)*",
                reply_markup=cancel_kb,
                parse_mode=ParseMode.MARKDOWN
            )

        elif data == "breq_search_prompt":
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            USER_FLOW_STATE[uid] = "wait_search_breq"
            await q.answer()
            cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back to Requests", callback_data="breq_p_0_pending")]])
            await q.message.reply_text(
                "🔍 **SEARCH BATCH DEMANDS**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "Kripya koi bhi **Keyword** (e.g. `ALP`, `Science`, `GATE`, `Drishti`) ya **Student ID** type karke bhejein:\n\n"
                "*(Cancel karne ke liye /cancel likhein)*",
                reply_markup=cancel_kb,
                parse_mode=ParseMode.MARKDOWN
            )

        elif data.startswith("breq_delm_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            page = int(parts[2])
            tab = parts[3] if len(parts) > 3 else "pending"
            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=page, mode="delete", tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            await q.answer()
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data.startswith("breq_del_"):
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            parts = data.split("_")
            item_global_idx = int(parts[2])
            page = int(parts[3])
            tab = parts[4] if len(parts) > 4 else "pending"

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            if tab == "pending":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") != "done"]
            elif tab == "done":
                filtered = [it for it in sorted_items if statuses.get(it[0], "pending") == "done"]
            else:
                filtered = sorted_items

            if item_global_idx >= 0 and item_global_idx < len(filtered):
                bname, _ = filtered[item_global_idx]
                if bname in reqs:
                    del reqs[bname]
                if bname in statuses:
                    del statuses[bname]
                await save_data_async()
                await q.answer(f"🗑️ Deleted: {bname[:25]}", show_alert=True)

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=page, mode="delete", tab=tab)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data == "breq_clean_done":
            if not is_admin(uid):
                return await q.answer("❌ Sirf admins ke liye.", show_alert=True)

            reqs = DB.get("BATCH_REQUESTS", {})
            statuses = DB.setdefault("BATCH_REQUEST_STATUS", {})

            done_keys = [k for k, v in statuses.items() if v == "done"]
            cleaned_count = 0
            for k in done_keys:
                if k in reqs:
                    del reqs[k]
                    cleaned_count += 1
                if k in statuses:
                    del statuses[k]

            await save_data_async()
            await q.answer(f"🧹 {cleaned_count} uploaded batch requests clean kar diye gaye!", show_alert=True)

            def _sort_key(item):
                bname, uids = item
                status = statuses.get(bname, "pending")
                status_rank = 0 if status != "done" else 1
                return (status_rank, -len(uids), bname.lower())

            sorted_items = sorted(reqs.items(), key=_sort_key)
            card = build_demands_console_card(sorted_items, page=0, mode="normal", tab="pending")
            pyro_kb = to_pyrogram_markup(card["reply_markup"])
            try:
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception:
                pass

        elif data == "act_adminlist":
            await q.answer("Fetching Admin List...")
            
            # Security check: Sirf owner ye list dekh sakta hai
            if uid != OWNER_ID and str(uid) != str(OWNER_ID):
                return await q.answer("⚠️ Access Denied! Owner Only.", show_alert=True)
                
            admin_ids = DB.get("ADMIN_IDS", [])
            lines = []
            if not admin_ids:
                lines.append("Koi admin assign nahi kiya gaya hai.")
            else:
                for aid in admin_ids:
                    user_key = aid if aid in DB.get("USER_DATA", {}) else (str(aid) if str(aid) in DB.get("USER_DATA", {}) else None)
                    user_info = DB.get("USER_DATA", {}).get(user_key, {}) if user_key else {}
                    name = user_info.get("name", "Unknown User")
                    username = user_info.get("username", "N/A")
                    role = "👑 Owner" if str(aid) == str(OWNER_ID) else "🧑‍💼 Admin"
                    lines.append(f"• {role}: {name} (ID: `{aid}`) @{username}")
            
            admin_msg = tp.message(
                tp.heading("📋 Bot Admins List"),
                tp.divider(),
                tp.expandable_quote("\n".join(lines)),
                tp.buttons(tp.btn("🔙 Back to Staff Menu", "dash_staff", style=tp.Style.DANGER))
            )
            await tp.edit(client, q.message.chat.id, q.message.id, admin_msg)
        elif data == "act_backup":
            await q.answer("Sending...")
            await cmd_backup(client, q.message)
        elif data == "act_sync":
            await q.answer("Sync Started!")
            await cmd_sync(client, q.message)
        elif data == "act_allusers":
            await q.answer("Generating...")
            await cmd_all_users(client, q.message)
        elif data == "act_batchstats":
            await q.answer("Calculating...")
            await cmd_batch_stats(client, q.message)
        elif data == "act_addbatch":
            await q.answer()
            back_cb = "dash_home" if is_owner(q.from_user.id) else "goto_admin_panel"
            await cmd_addbatch_start(client, q.message, user_id=q.from_user.id, callback_query=q, back_cb=back_cb)
        elif data == "act_delcat":
            await q.answer()
            await cmd_delcat(client, q.message)
        elif data == "act_broadcast":
            await q.answer()
            await cmd_broadcast_start(client, q.message)
        elif data == "act_post":
            await q.answer()
            await cmd_post_start(client, q.message)

        # --- TERMS AND CONDITIONS & REFERRAL PROCESSOR ---
        elif data == "accept_tnc":
            await q.answer()
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            DB.setdefault("USER_DATA", {}).setdefault(user_key, {})["tnc_accepted"] = True
            await save_data_async()

            # Process pending referral if referee accepts TnC
            if "pending_referral" in DB["USER_DATA"][user_key]:
                referrer_id = DB["USER_DATA"][user_key].pop("pending_referral")
                await save_data_async()
                await process_successful_referral(client, uid, referrer_id)

            if "pending_vote" in DB["USER_DATA"][user_key]:
                cand_id = DB["USER_DATA"][user_key].pop("pending_vote")
                await save_data_async()
                from .economy import cast_giveaway_vote
                await cast_giveaway_vote(client, q.from_user, cand_id)

            if "pending_demand" in DB["USER_DATA"][user_key]:
                d_idx = DB["USER_DATA"][user_key].pop("pending_demand")
                await save_data_async()
                bname = DB.get("DEMAND_SLUGS", {}).get(str(d_idx))
                if bname:
                    from .batches import cast_batch_demand_vote
                    await cast_batch_demand_vote(client, uid, bname)

            await show_user_menu_cb(client, q)

        elif data == "u_main":
            await q.answer()
            await show_user_menu_cb(client, q)

        # =====================================================================
        # 🎁 DAILY STREAK CLAIM SYSTEM (In-Chat Live Streak & Wallet)
        # =====================================================================
        elif data in ("claim_daily_streak", "wallet_claim_streak"):
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            user_info = DB["USER_DATA"].setdefault(user_key, {})
            now_dt = datetime.now()
            today_str = now_dt.strftime("%Y-%m-%d")
            yesterday_str = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
            last_claim = user_info.get("last_streak_date")

            if last_claim == today_str:
                return await q.answer("⏳ Aapne aaj ka streak reward pehle hi claim kar liya hai! Agla reward kal milega.", show_alert=True)

            await q.answer("🎉 Badhai ho! Daily Streak Claimed!", show_alert=False)
            streak = user_info.get("streak", 0)
            if last_claim == yesterday_str:
                streak = (streak % 7) + 1
            else:
                streak = 1

            reward_coins = 0.25 if streak in [1, 2] else (0.50 if streak in [3, 4, 5, 6] else 1.0)
            user_info["streak"] = streak
            user_info["last_streak_date"] = today_str
            user_info["referral_count"] = round(user_info.get("referral_count", 0) + reward_coins, 2)
            await save_data_async()

            if q.message:
                await safe_reaction(client, q.message.chat.id, q.message.id, "🎉")

            streak_boxes = []
            for day in range(1, 8):
                if day < streak:
                    streak_boxes.append(f"D{day}: ✅")
                elif day == streak:
                    streak_boxes.append(f"D{day}: 🔥")
                else:
                    streak_boxes.append(f"D{day}: ⚪")

            bar_display = " | ".join(streak_boxes)
            streak_card = tp.card(
                "🔥 Daily Streak Claimed!",
                subtitle=f"Day {streak} of 7 • Streak Active",
                blocks=[
                    tp.kv_table(
                        {
                            "Current Streak": f"{streak} Days",
                            "Reward Added": f"+{reward_coins} Coins",
                            "Total Balance": f"{user_info['referral_count']} Coins",
                            "7-Day Tracker": bar_display,
                        },
                        code_values=True,
                    ),
                    tp.meter("Weekly Bonus", int((streak / 7) * 100)),
                    tp.callout("Roz bot open karke claim karein! Day 7 par milega Mega Bonus!", kind="tip"),
                ],
                buttons_rows=[
                    tp.buttons(
                        tp.btn("💳 View Student Wallet", "my_info", style=tp.Style.PRIMARY),
                        tp.btn("🏆 View Leaderboard", "show_leaderboard", style=tp.Style.SUCCESS),
                    ),
                    tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
                ],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, streak_card)

        # =====================================================================
        # 🏆 LIVE REFERRAL LEADERBOARD & PAGINATION
        # =====================================================================
        elif data == "show_leaderboard":
            await q.answer()
            widget = build_leaderboard_widget(uid, page=0)
            pm = to_pyrogram_markup(widget.get("reply_markup"))
            try:
                await q.edit_message_text(widget["text"], reply_markup=pm, parse_mode=ParseMode.HTML)
            except MessageNotModified:
                pass
            return

        elif data.startswith("lb_page_"):
            try:
                page_idx = int(data.split("_")[2])
            except Exception:
                page_idx = 0
            widget = build_leaderboard_widget(uid, page=page_idx)
            pm = to_pyrogram_markup(widget.get("reply_markup"))
            try:
                await q.edit_message_text(widget["text"], reply_markup=pm, parse_mode=ParseMode.HTML)
                await q.answer()
            except MessageNotModified:
                await q.answer("✅ Updated to current live rankings!", show_alert=False)
            except Exception as e:
                logger.error(f"Error updating leaderboard: {e}")
                await q.answer()
            return

        elif data == "view_giveaways_ticker":
            vouchers = DB.get("VOUCHERS", {})
            if not vouchers:
                return await send_ephemeral_reply(q.id, "📭 Abhi koi active giveaway nahi hai. Jaldi hi naye giveaway aayenge!", chat_id=q.message.chat.id)

            active_v_lines = []
            for code, v_data in list(vouchers.items())[-8:]:
                max_u = v_data.get("max_uses", 1)
                used_c = len(v_data.get("used_by", []))
                rem = max(0, max_u - used_c)
                pts = v_data.get("points", 0)
                status_icon = "🔥" if rem > 0 else "❌"
                active_v_lines.append(f"{status_icon} <code>{code}</code>: <b>+{pts} Coins</b> ({rem}/{max_u} slots left)")

            summary = "🎁 <b>LIVE GIVEAWAYS & PROMO TICKER</b>\n━━━━━━━━━━━━━━━━━━━━━━━━━\n" + "\n".join(active_v_lines) + "\n\n<i>Promo codes claim karne ke liye 'Redeem Code' use karein!</i>"
            await send_ephemeral_reply(q.id, summary, chat_id=q.message.chat.id)

        # =====================================================================
        # 🙋 REQUEST A BATCH
        # =====================================================================
        elif data == "req_batch_btn":
            await q.answer()
            USER_FLOW_STATE[uid] = "wait_batch_req"
            req_card = tp.card(
                "🙋 Request a New Batch / Course",
                blocks=[
                    tp.para("Aapko kaun sa batch chahiye? Kripya uska poora naam type karke chat me bhejein."),
                    tp.callout(
                        "Examples: 'PW Yakeen NEET 2026', 'Khan Sir UPSC Foundation', 'Civil Booster'\n"
                        "Admin aapki demand review karke batch bot me add karenge!",
                        kind="tip",
                    ),
                ],
                buttons_rows=[tp.buttons(tp.btn("❌ Cancel", "cancel_user_flow", style=tp.Style.DANGER))],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, req_card)

        # =====================================================================
        # 🎟️ REDEEM PROMO VOUCHER
        # =====================================================================
        elif data == "redeem_voucher_btn":
            await q.answer()
            USER_FLOW_STATE[uid] = "wait_voucher_code"
            v_card = tp.card(
                "🎟️ Redeem Promo Voucher",
                blocks=[
                    tp.para("Agar aapke paas koi Promo Code ya Gift Coupon hai, toh use yahan type karke message bhejein."),
                    tp.callout("Check our Updates Channel for surprise promo code drops!", kind="info"),
                ],
                buttons_rows=[tp.buttons(tp.btn("❌ Cancel", "cancel_user_flow", style=tp.Style.DANGER))],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, v_card)

        elif data == "cancel_user_flow":
            await q.answer("Cancelled")
            USER_FLOW_STATE.pop(uid, None)
            await show_user_menu_cb(client, q)

        # =====================================================================
        # 🎁 1-CLICK GIVEAWAY CLAIMS & TICKER (Bot API 10.4)
        # =====================================================================
        elif data.startswith("claim_voucher_"):
            code = data.replace("claim_voucher_", "").strip().upper()
            vouchers = DB.get("VOUCHERS", {})
            if code not in vouchers:
                return await send_ephemeral_reply(q.id, "❌ Yeh voucher expire ho chuka hai ya exist nahi karta.", chat_id=q.message.chat.id)

            v_data = vouchers[code]
            used_by = v_data.setdefault("used_by", [])
            max_uses = v_data.get("max_uses", 1)
            pts = v_data.get("points", 0)

            if uid in used_by or str(uid) in used_by:
                return await send_ephemeral_reply(q.id, f"⚠️ Aapne voucher '{code}' pehle hi claim kar liya hai!", chat_id=q.message.chat.id)

            if len(used_by) >= max_uses:
                return await send_ephemeral_reply(q.id, f"⌛ Giveaway is full! All {max_uses} slots are already claimed.", chat_id=q.message.chat.id)

            used_by.append(uid)
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            user_info = DB["USER_DATA"].setdefault(user_key, {})
            user_info["referral_count"] = round(user_info.get("referral_count", 0) + pts, 2)
            await save_data_async()

            await send_ephemeral_reply(q.id, f"🎉 Mubarak ho! +{pts} Coins successfully aapke wallet me add ho gaye! 💎", chat_id=q.message.chat.id)

            # Live update card counter
            try:
                card = build_giveaway_claim_card(code, pts, max_uses, len(used_by))
                pyro_kb = to_pyrogram_markup(card["reply_markup"])
                await q.edit_message_text(card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
            except Exception as e:
                logger.debug(f"Live update card error: {e}")

        elif data.startswith("claimers_voucher_"):
            code = data.replace("claimers_voucher_", "").strip().upper()
            vouchers = DB.get("VOUCHERS", {})
            if code not in vouchers:
                return await send_ephemeral_reply(q.id, "❌ Voucher nahi mila.", chat_id=q.message.chat.id)
            v_data = vouchers[code]
            used_by = v_data.get("used_by", [])
            max_uses = v_data.get("max_uses", 1)
            pts = v_data.get("points", 0)

            if not used_by:
                return await send_ephemeral_reply(q.id, f"🎟️ <b>VOUCHER:</b> <code>{code}</code>\nAbhi tak kisi ne claim nahi kiya hai! (0/{max_uses} slots claimed)", chat_id=q.message.chat.id)

            claimer_lines = []
            for idx, c_uid in enumerate(used_by[:15], 1):
                u_info = DB.get("USER_DATA", {}).get(c_uid) or DB.get("USER_DATA", {}).get(str(c_uid), {})
                uname = u_info.get("name") or f"User {c_uid}"
                claimer_lines.append(f"{idx}. {uname} (+{pts} Coins)")

            summary = f"👥 <b>GIVEAWAY CLAIMERS LIST ({code})</b>\nClaimed: <b>{len(used_by)}/{max_uses}</b>\n\n" + "\n".join(claimer_lines)
            if len(used_by) > 15:
                summary += f"\n<i>...and {len(used_by) - 15} more students</i>"
            await send_ephemeral_reply(q.id, summary, chat_id=q.message.chat.id)

        elif data.startswith("copy_voucher_"):
            code = data.replace("copy_voucher_", "").strip().upper()
            await send_ephemeral_reply(q.id, f"🎟️ <b>Voucher Code:</b> <code>{code}</code>\nTap the code above to copy it!", chat_id=q.message.chat.id)

        elif data.startswith("bc_giveaway_"):
            if not is_admin(uid):
                return await send_ephemeral_reply(q.id, "❌ Sirf admins ke liye.", chat_id=q.message.chat.id)
            code = data.replace("bc_giveaway_", "").strip().upper()
            vouchers = DB.get("VOUCHERS", {})
            if code not in vouchers:
                return await send_ephemeral_reply(q.id, "❌ Voucher nahi mila.", chat_id=q.message.chat.id)
            v_data = vouchers[code]
            pts = v_data.get("points", 0)
            max_uses = v_data.get("max_uses", 1)
            used_count = len(v_data.get("used_by", []))

            await send_ephemeral_reply(q.id, f"🚀 Broadcasting Giveaway '{code}' to all active users...", chat_id=q.message.chat.id)
            
            card = build_giveaway_claim_card(code, pts, max_uses, used_count)
            pyro_kb = to_pyrogram_markup(card["reply_markup"])

            targets = list(DB.get("USER_DATA", {}).keys())
            sent_count = 0
            for t_uid in targets:
                try:
                    await client.send_message(int(t_uid), card["text"], reply_markup=pyro_kb, parse_mode=ParseMode.HTML)
                    sent_count += 1
                    await asyncio.sleep(0.04)
                except FloodWait as fw:
                    await asyncio.sleep(fw.value + 1)
                except Exception:
                    pass

            await send_ephemeral_reply(q.id, f"✅ Giveaway '{code}' successfully broadcasted to {sent_count} users! 🎉", chat_id=q.message.chat.id)

        # =====================================================================
        # 🔗 SHARE SPECIFIC BATCH & DEEP-LINK REDIRECT LOGIC
        # =====================================================================
        elif data.startswith("open_batch_"):
            cid = int(data.split("_")[2])
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            
            # Remove pending batch state so they don't get stuck in a loop
            if "pending_batch" in DB["USER_DATA"].get(user_key, {}):
                del DB["USER_DATA"][user_key]["pending_batch"]
                await save_data_async()
                
            # Smart Redirect to the correct batch panel
            if cid in DB.get("FREE_CHANNELS", {}) or str(cid) in DB.get("FREE_CHANNELS", {}):
                q.data = f"get_f_{cid}"
                return await general_callback(client, q)
            elif cid in DB.get("PAID_CHANNELS", {}) or str(cid) in DB.get("PAID_CHANNELS", {}):
                q.data = f"view_p_{cid}"
                return await general_callback(client, q)
            else:
                q.data = f"view_s_{cid}"
                return await general_callback(client, q)
                
        elif data == "clear_pending_batch":
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            if "pending_batch" in DB["USER_DATA"].get(user_key, {}):
                del DB["USER_DATA"][user_key]["pending_batch"]
                await save_data_async()
            await q.answer()
            await show_user_menu_cb(client, q)

        elif data.startswith("share_btn_"):
            await q.answer()
            cid = data.split("_")[2]
            bname = DB.get("ALL_CHATS", {}).get(int(cid)) or DB.get("ALL_CHATS", {}).get(cid) or f"Batch {cid}"
            
            import urllib.parse
            import config
            bot_username = getattr(config, 'BOT_USERNAME', 'H4R_Contact_bot')
            batch_link = f"https://t.me/{bot_username}?start=batch_{cid}_{uid}"
            
            share_msg = f"🔥 Join **{bname}** on Telegram!\nAccess complete lectures, PDFs, and premium notes here:\n{batch_link}"
            tg_url = f"https://t.me/share/url?url={urllib.parse.quote(batch_link)}&text={urllib.parse.quote(share_msg)}"
            wa_url = f"https://api.whatsapp.com/send?text={urllib.parse.quote(share_msg)}"

            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("✈️ Send to Telegram", url=tg_url)],
                [InlineKeyboardButton("💬 Send to WhatsApp", url=wa_url)],
                [InlineKeyboardButton("🔙 Back to Main Menu", callback_data="u_main")]
            ])

            try:
                await q.edit_message_text(
                    f"🎯 **Share Link Ready for:**\n`{bname}`\n\n"
                    f"🔗 **Your Direct Share Link:**\n`{batch_link}`\n\n"
                    "💡 *Jab aapka dost is link par click karke bot start karega aur mandatory rules follow karega, toh usse direct yahi batch dikhega aur aapko +1 Referral Coin milega!*",
                    reply_markup=kb,
                    parse_mode=ParseMode.MARKDOWN,
                    disable_web_page_preview=True
                )
            except Exception:
                await client.send_message(uid, f"🎯 **Share Link Ready!**\n\n🔗 `{batch_link}`", reply_markup=kb)

        # --- MY INFO / LIVE STUDENT WALLET VIEW ---
        elif data == "my_info":
            await q.answer()
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            u_data = DB["USER_DATA"].get(user_key, {})
            from .economy import build_student_wallet_card
            wallet_card = build_student_wallet_card(uid, q.from_user, u_data)
            try:
                await tp.edit(client, q.message.chat.id, q.message.id, wallet_card)
            except MessageNotModified:
                pass
            return

        elif data.startswith("wallet_refresh_"):
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            u_data = DB["USER_DATA"].get(user_key, {})
            from .economy import build_student_wallet_card
            wallet_card = build_student_wallet_card(uid, q.from_user, u_data)
            try:
                await tp.edit(client, q.message.chat.id, q.message.id, wallet_card)
                await q.answer("🔄 Live Wallet Refreshed!", show_alert=False)
            except MessageNotModified:
                await q.answer("✅ Wallet is already up-to-date!", show_alert=False)
            except Exception as e:
                logger.error(f"Error refreshing wallet: {e}")
                await q.answer()
            return

        # --- LIVE BATCH INSPECTOR WIDGET ---
        elif data.startswith("batch_inspect_"):
            try:
                cid = int(data.split("_")[2])
            except Exception:
                return await q.answer("❌ Invalid batch ID.", show_alert=True)
            cid_str = str(cid)
            has_access = (
                cid_str in DB.get("FREE_CHANNELS", {})
                or cid in DB.get("FREE_CHANNELS", {})
                or str(uid) in [str(x) for x in DB.get("PAID_USERS", {}).get(cid_str, [])]
                or int(uid) in DB.get("ADMINS", [])
            )
            widget = build_batch_details_widget(cid, uid, user_has_access=has_access)
            pm = to_pyrogram_markup(widget.get("reply_markup"))
            try:
                await q.edit_message_text(widget["text"], reply_markup=pm, parse_mode=ParseMode.HTML)
                await q.answer()
            except MessageNotModified:
                await q.answer("✅ Batch details up-to-date!", show_alert=False)
            except Exception as e:
                logger.error(f"Error inspecting batch: {e}")
                await q.answer()
            return

        # --- DEMO REQUEST FOR PAID BATCH ---
        elif data.startswith("req_demo_"):
            try:
                cid = int(data.split("_")[2])
            except Exception:
                cid = data.split("_")[2]
            bname = DB.get("ALL_CHATS", {}).get(cid) or DB.get("PAID_CHANNELS", {}).get(cid) or f"Batch {cid}"
            await q.answer("🎁 Demo Request Sent to Support Team!", show_alert=True)
            topic_id = await get_or_create_topic(q.from_user, client)
            if topic_id:
                try:
                    await client.send_message(
                        SUPPORT_GROUP_ID,
                        f"🎁 <b>DEMO / PREVIEW REQUEST</b>\n"
                        f"👤 Student: <code>{q.from_user.id}</code> (@{q.from_user.username or 'NoUser'})\n"
                        f"📦 Batch: <b>{bname}</b> (<code>{cid}</code>)\n"
                        f"<i>Student requested demo/sample lectures for this batch.</i>",
                        reply_to_message_id=topic_id,
                        parse_mode=ParseMode.HTML
                    )
                except Exception as e:
                    logger.error(f"Error sending demo request to topic: {e}")
            return

        # --- HOME MENU: REFER & EARN LAYOUT ---
        elif data == "menu_refer":
            try:
                await q.answer()
                import urllib.parse
                import config
                bot_username = getattr(config, 'BOT_USERNAME', 'H4R_Contact_bot')
                ref_link = f"https://t.me/{bot_username}?start={uid}"

                share_text = "Join me on H4R — the smartest way to crack your exam!"
                tg_share_url = f"https://t.me/share/url?url={urllib.parse.quote(ref_link)}&text={urllib.parse.quote(share_text)}"
                wa_share_url = f"https://api.whatsapp.com/send?text={urllib.parse.quote(ref_link + ' ' + share_text)}"

                user_key = uid if uid in DB["USER_DATA"] else str(uid)
                u_data = DB["USER_DATA"].get(user_key, {})
                pts = u_data.get("referral_count", 0)
                total_inv = u_data.get("total_invited", 0)
                is_vip = u_data.get("tier") == "vip"

                vip_pct = min(100, int((total_inv / 25) * 100))

                refer_blocks = [
                    tp.kv_table(
                        {
                            "Your Tier": tp.badge("VIP REFERRER", "pro") if is_vip else tp.badge("STANDARD", "info"),
                            "Total Referred": f"{total_inv} Users",
                            "Wallet Balance": f"{pts} Coins",
                            "VIP Progress": f"{total_inv} / 25 Refers",
                        },
                        code_values=True,
                    ),
                    tp.meter("VIP Goal", vip_pct),
                    tp.callout(
                        "Har 5 refers par +1 EXTRA Coin bonus! 25 refers par automatic VIP Elite badge unlock hota hai!",
                        title="Milestone Rewards",
                        kind="tip",
                    ),
                    *tp.accordion(
                        [
                            (
                                "🔗 Personal Referral Invite Link",
                                f"{ref_link}\n\nNiche 1-Tap Copy button ya Telegram/WhatsApp share button use karein!",
                            )
                        ],
                        open_first=True,
                    ),
                ]
                refer_msg = tp.card(
                    "🎁 Refer & Earn Rewards",
                    blocks=refer_blocks,
                    buttons_rows=[
                        tp.buttons(tp.copy_btn("📋 1-Tap Copy Invite Link", ref_link, style=tp.Style.PRIMARY)),
                        tp.buttons(
                            tp.url_btn("✈️ Share on Telegram", tg_share_url, style=tp.Style.SUCCESS),
                            tp.url_btn("💬 Share on WhatsApp", wa_share_url, style=tp.Style.SUCCESS),
                        ),
                        tp.buttons(
                            tp.btn("🏆 Top 10 Leaderboard", "show_leaderboard", style=tp.Style.PRIMARY),
                            tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                        ),
                    ],
                )
                await tp.safe_edit(client, q.message.chat.id, q.message.id, refer_msg)
            except Exception as e:
                if "MESSAGE_NOT_MODIFIED" in str(e):
                    return
                logger.error(f"Refer & Earn Error: {e}")
                await q.answer("⚠️ Menu load hone me error aayi. Kripya wapas try karein.", show_alert=True)

        # =====================================================================
        # 🎁 GIVEAWAY & BATCH DEMANDS VIRAL SUITE CALLBACKS
        # =====================================================================
        elif data == "menu_giveaway":
            await q.answer()
            from .economy import build_giveaway_hub_msg
            bot_info = getattr(client, "me", None)
            bot_uname = bot_info.username if bot_info and bot_info.username else "H4R_Contact_bot"
            msg = build_giveaway_hub_msg(uid, bot_uname)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "giveaway_enter_prompt":
            await q.answer()
            user_key = str(uid) if str(uid) in DB.get("USER_DATA", {}) else uid
            user_coins = DB.get("USER_DATA", {}).get(user_key, {}).get("referral_count", 0)
            req_coins = DB.get("GIVEAWAY_CONFIG", {}).get("required_coins", 3)
            if user_coins < req_coins:
                return await q.answer(f"❌ Kam se kam {req_coins} Coins chahiye! Pehle refer karein.", show_alert=True)
            
            USER_FLOW_STATE[uid] = "wait_giveaway_batch"
            prompt_msg = tp.message(
                tp.heading("🎟️ Giveaway Entry Registration"),
                tp.divider(),
                tp.para("👉 ", tp.bold("Aapko Giveaway jeetne par konsa Batch chahiye?")),
                tp.expandable_quote([
                    tp.bold("📌 Example:\n"),
                    tp.code("SSC JE 2026 Foundation Batch C - Civil"), "\n\n",
                    tp.italic("Apne manpasand batch ka naam likh kar chat me bhejein.\n3 Coins aapki entry fee ke roop me use honge aur aapka Candidate Profile create ho jayega!")
                ]),
                tp.divider(),
                tp.buttons(tp.btn("❌ Cancel Entry", "menu_giveaway", style=tp.Style.DANGER))
            )
            await tp.edit(client, q.message.chat.id, q.message.id, prompt_msg)

        elif data == "giveaway_leaderboard" or data.startswith("gw_lb_page_"):
            await q.answer()
            from .economy import build_giveaway_leaderboard_msg
            page = 0
            if data.startswith("gw_lb_page_"):
                try:
                    page = int(data.split("_")[-1])
                except Exception:
                    page = 0
            msg = build_giveaway_leaderboard_msg(page=page, current_uid=uid)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "menu_batch_demands" or data.startswith("demands_page_"):
            await q.answer()
            from .batches import build_student_batch_demands_msg
            page = 0
            if data.startswith("demands_page_"):
                try:
                    page = int(data.split("_")[-1])
                except Exception:
                    page = 0
            bot_info = getattr(client, "me", None)
            bot_uname = bot_info.username if bot_info and bot_info.username else "H4R_Contact_bot"
            msg = build_student_batch_demands_msg(uid, bot_uname, page=page)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data.startswith("votedmd_"):
            d_idx = data.split("_")[1]
            bname = DB.get("DEMAND_SLUGS", {}).get(str(d_idx))
            if not bname:
                return await q.answer("❌ Batch demand not found.", show_alert=True)
            from .batches import cast_batch_demand_vote, build_student_batch_demands_msg
            ok, text = await cast_batch_demand_vote(client, uid, bname)
            await q.answer(text, show_alert=True)
            bot_info = getattr(client, "me", None)
            bot_uname = bot_info.username if bot_info and bot_info.username else "H4R_Contact_bot"
            msg = build_student_batch_demands_msg(uid, bot_uname, page=0)
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "dash_giveaway":
            await q.answer()
            if not is_admin(uid):
                return await q.answer("❌ Sirf Admins ke liye.", show_alert=True)
            from .economy import build_admin_giveaway_panel_msg
            msg = build_admin_giveaway_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "gw_toggle_status":
            await q.answer()
            if not is_admin(uid):
                return await q.answer("❌ Sirf Admins ke liye.", show_alert=True)
            cfg = DB.setdefault("GIVEAWAY_CONFIG", {"active": True, "title": "🎉 Free Batch Mega Giveaway", "required_coins": 3})
            cfg["active"] = not cfg.get("active", True)
            await save_data_async()
            await q.answer(f"✅ Giveaway is now {'ACTIVE' if cfg['active'] else 'PAUSED'}!", show_alert=True)
            from .economy import build_admin_giveaway_panel_msg
            msg = build_admin_giveaway_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "gw_declare_winner":
            await q.answer()
            if not is_admin(uid):
                return await q.answer("❌ Sirf Admins ke liye.", show_alert=True)
            participants = DB.get("GIVEAWAY_PARTICIPANTS", {})
            if not participants:
                return await q.answer("❌ Abhi tak koi contestants nahi hain!", show_alert=True)
            sorted_p = sorted(participants.items(), key=lambda x: x[1].get("votes", 0), reverse=True)
            winner_id, winner_data = sorted_p[0]
            w_name = winner_data.get("name", "Student")
            w_batch = winner_data.get("batch", "Target Batch")
            w_votes = winner_data.get("votes", 0)

            try:
                await client.send_message(
                    int(winner_id),
                    f"🏆 **CONGRATULATIONS! YOU WON THE FREE BATCH GIVEAWAY!**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"Aapne sabse zyada **{w_votes} Votes** jeetkar Free Batch Contest jeet liya hai! 🎉\n"
                    f"🎯 **Your Batch:** `{w_batch}`\n\n"
                    f"Admin aapke topic me free batch access turant approve kar rahe hain! 🚀",
                    parse_mode=ParseMode.MARKDOWN
                )
            except Exception:
                pass

            await q.answer(f"👑 Winner Declared:\n{w_name} ({w_votes} Votes)\nBatch: {w_batch}", show_alert=True)
            from .economy import build_admin_giveaway_panel_msg
            msg = build_admin_giveaway_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        elif data == "gw_reset_confirm":
            await q.answer()
            if not is_admin(uid):
                return await q.answer("❌ Sirf Admins ke liye.", show_alert=True)
            DB["GIVEAWAY_PARTICIPANTS"] = {}
            DB["GIVEAWAY_VOTES"] = {}
            await save_data_async()
            await q.answer("🗑️ Giveaway contestants and votes reset successfully!", show_alert=True)
            from .economy import build_admin_giveaway_panel_msg
            msg = build_admin_giveaway_panel_msg()
            await tp.edit(client, q.message.chat.id, q.message.id, msg)

        # --- HOME MENU: VACANCIES & RECRUITMENT RADAR ---
        elif data == "menu_vacancies":
            try:
                await q.answer()
                url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
                vac_app_url = f"{url}?uid={uid}&tab=vacancies"
                vacs = DB.get("EXAM_VACANCIES", config.DEFAULT_VACANCIES)

                blocks = [
                    tp.callout("Live recruitment radar for competitive aspirants:", title="2026 Exam Vacancies", kind="info")
                ]
                vac_rows = []
                apply_btns = []
                for idx, v in enumerate(vacs[:4], 1):
                    vac_rows.append((
                        f"{idx}. {v.get('org')}",
                        f"{v.get('title')} • Posts: {v.get('total_posts')} • Last: {v.get('last_date')}",
                    ))
                    if v.get("apply_link"):
                        apply_btns.append(tp.url_btn(f"🚀 Apply: {v.get('org')}", v.get("apply_link"), style=tp.Style.SUCCESS))
                if vac_rows:
                    blocks.append(tp.kv_table(vac_rows, key_header="Org", val_header="Details"))

                btn_rows = list(tp.button_grid(apply_btns, cols=2)) if apply_btns else []
                btn_rows.append(tp.buttons(tp.webapp_btn("📱 Open Full Vacancy Radar (Mini App)", vac_app_url, style=tp.Style.PRIMARY)))
                btn_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))

                vac_card = tp.card("📢 2026 Active Govt Exam Vacancies", blocks=blocks, buttons_rows=btn_rows)
                await tp.safe_edit(client, q.message.chat.id, q.message.id, vac_card)
            except Exception as e_vac:
                if "MESSAGE_NOT_MODIFIED" not in str(e_vac):
                    logger.error(f"Menu Vacancies Error: {e_vac}")
                    await q.answer("⚠️ Could not load vacancies.", show_alert=True)

        # --- HOME MENU: EXAM PRACTICE QUIZZES ---
        elif data == "menu_quizzes":
            try:
                await q.answer()
                url = getattr(config, "WEB_APP_URL", "") or "https://itsh4r01-user-manager.hf.space"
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
                        tp.callout("Score >= 3 in daily challenge to claim +1.0 Study Coins!", kind="success"),
                    ],
                    buttons_rows=[
                        tp.buttons(tp.webapp_btn("🧠 Launch Multi-Subject Quiz Arena", quiz_app_url, style=tp.Style.PRIMARY)),
                        tp.buttons(
                            tp.btn("🏆 Top Leaderboard", "show_leaderboard", style=tp.Style.SUCCESS),
                            tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                        ),
                    ],
                )
                await tp.safe_edit(client, q.message.chat.id, q.message.id, quiz_card)
            except Exception as e_quiz:
                if "MESSAGE_NOT_MODIFIED" not in str(e_quiz):
                    logger.error(f"Menu Quizzes Error: {e_quiz}")
                    await q.answer("⚠️ Could not load quiz arena.", show_alert=True)

        # =====================================================================
        # 💎 VIP-ONLY: EXCLUSIVE COURSE MATERIALS
        # =====================================================================
        elif data == "vip_materials":
            await q.answer()
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            if DB["USER_DATA"].get(user_key, {}).get("tier") != "vip":
                return await q.answer("👑 Yeh sirf VIP Referrers ke liye hai!", show_alert=True)

            materials_link = DB.get("VIP_MATERIALS_LINK")
            btn_list = []
            if materials_link:
                btn_list.append(tp.url_btn("📂 Open Materials", materials_link, style=tp.Style.SUCCESS))
                vip_callout = tp.callout("Yeh exclusive section sirf Elite VIP Referrers ke liye hai. Niche button se access karein.", kind="success")
            else:
                vip_callout = tp.callout("Admin abhi materials link update kar rahe hain. Jald hi yahan se access milega!", kind="info")
            btn_list.append(tp.btn("🔙 Back", "u_main", style=tp.Style.DANGER))

            vip_card = tp.card("💎 VIP Course Materials", blocks=[vip_callout], buttons_rows=tp.button_grid(btn_list, cols=1))
            await tp.safe_edit(client, q.message.chat.id, q.message.id, vip_card)

        # =====================================================================
        # 🎁 VIP-ONLY: CLAIM MONTHLY BONUS
        # =====================================================================
        elif data == "vip_monthly_bonus":
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            if DB["USER_DATA"].get(user_key, {}).get("tier") != "vip":
                return await q.answer("👑 Yeh sirf VIP Referrers ke liye hai!", show_alert=True)

            last_claim = DB["USER_DATA"][user_key].get("last_monthly_bonus", 0)
            elapsed = time.time() - last_claim
            THIRTY_DAYS = 30 * 24 * 60 * 60

            if elapsed < THIRTY_DAYS:
                days_left = int((THIRTY_DAYS - elapsed) // 86400) + 1
                return await q.answer(f"⏳ Agla bonus {days_left} din me claim kar sakte hain!", show_alert=True)

            DB["USER_DATA"][user_key]["referral_count"] = DB["USER_DATA"][user_key].get("referral_count", 0) + 2
            DB["USER_DATA"][user_key]["last_monthly_bonus"] = time.time()
            await save_data_async()

            await q.answer("🎉 +2 Coins Claimed!", show_alert=True)
            bonus_card = tp.card(
                "🎉 MONTHLY BONUS CLAIMED!",
                blocks=[
                    tp.callout("💎 +2 Coins aapke wallet me add ho gaye hain, sirf VIP hone ke naate!", kind="success"),
                    tp.kv_table({"New Balance": f"{DB['USER_DATA'][user_key]['referral_count']} Coins", "Tier": tp.badge("VIP ELITE", "pro")}, code_values=True),
                ],
                buttons_rows=[tp.buttons(tp.btn("🔙 Main Menu", "u_main", style=tp.Style.DANGER))],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, bonus_card)
            await send_vip_treat(client, uid)

        # --- MANDATORY CHANNEL VERIFICATION & REFERRAL PROCESSOR ---
        elif data == "verify":
            # Belt-and-braces: cache turant clear karo taaki neeche wala check hamesha
            # live Telegram status dekhe, kabhi stale cached result nahi.
            invalidate_membership_cache(uid, MANDATORY_CHANNEL_ID)
            if await check_membership_pyro(uid, client):
                await q.answer("  Verification Successful!", show_alert=True)
                user_key = uid if uid in DB["USER_DATA"] else str(uid)
                if not DB["USER_DATA"].get(user_key, {}).get("tnc_accepted", False):
                    await show_tnc_menu_cb(client, q)
                else:
                    if "pending_referral" in DB["USER_DATA"][user_key]:
                        referrer_id = DB["USER_DATA"][user_key].pop("pending_referral")
                        await save_data_async()
                        await process_successful_referral(client, uid, referrer_id)
                    if "pending_vote" in DB["USER_DATA"][user_key]:
                        cand_id = DB["USER_DATA"][user_key].pop("pending_vote")
                        await save_data_async()
                        from .economy import cast_giveaway_vote
                        await cast_giveaway_vote(client, q.from_user, cand_id)
                    if "pending_demand" in DB["USER_DATA"][user_key]:
                        d_idx = DB["USER_DATA"][user_key].pop("pending_demand")
                        await save_data_async()
                        bname = DB.get("DEMAND_SLUGS", {}).get(str(d_idx))
                        if bname:
                            from .batches import cast_batch_demand_vote
                            await cast_batch_demand_vote(client, uid, bname)
                    await start_from_cb(client, q)
            else:
                await q.answer(
                    "❌ Not joined yet! Tap 📢 Join Channel, join, then tap ✅ I've Joined again.\n"
                    "❌ Abhi tak join nahi kiya! 📢 Join Channel par tap karein, join karein, phir ✅ I've Joined dobara tap karein.",
                    show_alert=True,
                )

        elif data == "test_bot":
            if DB.get("TEST_BOT_LOCKED", False):
                return await q.answer("  Locked by Admin.", show_alert=True)
            if not await check_membership_pyro(uid, client):
                return await q.answer("  Join Main Channel First!", show_alert=True)
            if not DB.get("TEST_BOT_LINK"):
                return await q.answer("  Test Bot is not setup by Admin yet!", show_alert=True)
            await q.answer("Verifying & Generating Link...")
            tb_card = tp.card(
                "🤖 Test Bot Access Verification",
                blocks=[
                    tp.callout("You are verified! Tap below to open the Test Series Portal.", kind="success"),
                    tp.kv_table({"Status": tp.badge("VERIFIED", "ok"), "Expires In": tp.countdown(timedelta(seconds=60))}),
                ],
                buttons_rows=[tp.buttons(tp.url_btn("🤖 Open Test Bot", DB.get("TEST_BOT_LINK"), style=tp.Style.PRIMARY))],
            )
            try:
                sent_msg = await tp.send(client, uid, tb_card)
                await schedule_delete(client, sent_msg, delay=60)
            except Exception:
                pass

        # --- MY BATCHES LISTING ---
        elif data.startswith("my_batches_"):
            await q.answer()
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            if not DB["USER_DATA"].get(user_key, {}).get("tnc_accepted", False):
                return await show_tnc_menu_cb(client, q)

            await q.edit_message_text(
                "  **Aapke batches fetch kiye ja rahe hain... Please wait.**",
                parse_mode=ParseMode.MARKDOWN,
            )

            page = int(data.split("_")[-1])
            all_batches = {}
            for col in ["SPECIAL_CHANNELS", "PAID_CHANNELS", "FREE_CHANNELS"]:
                for c_k, c_v in DB.get(col, {}).items():
                    try:
                        n_k = int(str(c_k).strip())
                    except Exception:
                        n_k = c_k
                    if n_k not in all_batches:
                        all_batches[n_k] = c_v
            u_data = DB["USER_DATA"].get(user_key, {})
            unlocked_ref_batches = u_data.get("unlocked_batches", [])
            perm_batches = u_data.get("permanent_batches", [])
            demos_batches = list(u_data.get("demos", {}).keys())
            free_joined = u_data.get("free_batches_joined", [])
            combined_unlocked = set(
                [int(x) for x in unlocked_ref_batches if str(x).lstrip('-').isdigit()] +
                [int(x) for x in perm_batches if str(x).lstrip('-').isdigit()] +
                [int(x) for x in demos_batches if str(x).lstrip('-').isdigit()]
            )

            # Prioritize candidate batches to check: unlocked/demos/free_joined + free channels
            candidate_cids = set(combined_unlocked)
            for f_cid in free_joined:
                try: candidate_cids.add(int(str(f_cid).strip()))
                except: pass
            for f_cid in DB.get("FREE_CHANNELS", {}).keys():
                try: candidate_cids.add(int(str(f_cid).strip()))
                except: pass

            batches_to_check = {cid: all_batches[cid] for cid in candidate_cids if cid in all_batches}
            sem = asyncio.Semaphore(5)

            async def check_member(cid, name):
                async with sem:
                    try:
                        cid_int = int(cid)
                    except Exception:
                        cid_int = None
                    is_unlocked = cid_int in combined_unlocked or str(cid) in [str(x) for x in combined_unlocked]
                    try:
                        m = await client.get_chat_member(int(cid), uid)
                        if m.status in [
                            ChatMemberStatus.MEMBER,
                            ChatMemberStatus.ADMINISTRATOR,
                            ChatMemberStatus.OWNER,
                            ChatMemberStatus.RESTRICTED,
                        ]:
                            return (cid, name, "Joined")
                    except Exception:
                        pass

                    if is_unlocked:
                        return (cid, name, "Unlocked")

                    return None

            results = await asyncio.gather(*[check_member(cid, name) for cid, name in batches_to_check.items()])
            joined_batches = [r for r in results if r is not None]

            if not joined_batches:
                empty_card = tp.card(
                    "📚 My Batches",
                    blocks=[tp.callout("Aap abhi kisi bhi batch me join nahi hain.", kind="warn")],
                    buttons_rows=[
                        tp.buttons(
                            tp.btn("🌐 Browse All Batches", "all_batches_0", style=tp.Style.PRIMARY),
                            tp.btn("🔙 Back to Menu", "u_main", style=tp.Style.DANGER),
                        )
                    ],
                )
                return await tp.safe_edit(client, q.message.chat.id, q.message.id, empty_card)

            MAX_PER_PAGE = 8
            total_batches = len(joined_batches)
            start_idx = page * MAX_PER_PAGE
            end_idx = start_idx + MAX_PER_PAGE

            batch_rows = []
            for cid, name, status_type in joined_batches[start_idx:end_idx]:
                clean_id = str(cid).replace('-100', '')
                if status_type == "Unlocked":
                    button_text = f"✨ {name} [UNLOCKED]"
                    bstyle = tp.Style.SUCCESS
                else:
                    button_text = f"⚡ {name}"
                    bstyle = tp.Style.PRIMARY
                batch_rows.append(tp.buttons(tp.url_btn(button_text, f"https://t.me/c/{clean_id}/1", style=bstyle)))

            nav = []
            if page > 0:
                nav.append(tp.btn("🔙 Previous Page", f"my_batches_{page-1}", style=tp.Style.DEFAULT))
            if end_idx < total_batches:
                nav.append(tp.btn("Next Page ➡️", f"my_batches_{page+1}", style=tp.Style.PRIMARY))
            if nav:
                batch_rows.append(tp.buttons(*nav))
            batch_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))

            myb_card = tp.card(
                f"📚 My Batches (Page {page+1})",
                blocks=[
                    tp.kv_table({"Showing": f"{len(joined_batches[start_idx:end_idx])} of {total_batches} joined/unlocked batches"}, code_values=True),
                    tp.callout("Niche kisi bhi batch par click karke direct access karein.", kind="info"),
                ],
                buttons_rows=batch_rows,
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, myb_card)

        elif data.startswith("all_batches_"):
            await q.answer()
            categories = DB.get("CATEGORIES", DEFAULT_CATEGORIES)
            cat_btns = [tp.btn(f"📁 {cat}", f"showcat_{i}", style=tp.Style.PRIMARY if i == 0 else tp.Style.DEFAULT) for i, cat in enumerate(categories)]

            msg = tp.card(
                "📂 All Batches Catalog",
                blocks=[tp.callout("Apni exam preparation ke liye niche se Category chunein:", kind="info")],
                buttons_rows=[
                    *tp.button_grid(cat_btns, cols=2),
                    tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)),
                ],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, msg)

        # --- CATEGORY DETAILS WITH SPECIAL BATCHES BUTTON ---
        elif data.startswith("showcat_"):
            await q.answer()
            cat_idx = int(data.split("_")[1])
            cat_name = DB.get("CATEGORIES", DEFAULT_CATEGORIES)[cat_idx]

            msg = tp.card(
                f"📁 {cat_name}",
                subtitle="Choose your preferred batch access tier",
                blocks=[
                    tp.comparison_table(
                        ["Tier", "Cost", "Access"],
                        [
                            ["🆓 Free", "₹0 (3 Free / 1 Coin All)", "Auto-Approve"],
                            ["💰 Paid", "Batch Fee", "Full Course + DPPs"],
                            ["✨ Special", "Study Coins", "Referral Rewards"],
                        ],
                    ),
                ],
                buttons_rows=[
                    tp.buttons(tp.btn("🆓 Free Batches", f"listcat_{cat_idx}_free_0", style=tp.Style.SUCCESS)),
                    tp.buttons(tp.btn("💰 Paid Batches", f"listcat_{cat_idx}_paid_0", style=tp.Style.PRIMARY)),
                    tp.buttons(tp.btn("✨ Special Batches", f"listcat_{cat_idx}_special_0", style=tp.Style.SUCCESS)),
                    tp.buttons(tp.btn("🎁 Refer & Earn", "menu_refer", style=tp.Style.SUCCESS)),
                    tp.buttons(
                        tp.btn("🔙 Back to Categories", "all_batches_0", style=tp.Style.DANGER),
                        tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                    ),
                ],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, msg)

        elif data.startswith("setextcat_"):
            await q.answer()
            cat_idx = int(data.split("_")[1])
            selected_cat = DB.get("CATEGORIES", DEFAULT_CATEGORIES)[cat_idx]
            user_store = getattr(client, "user_data_store", {})
            ids = user_store.get("setcat_ids", [])
            if not ids:
                await q.edit_message_text(
                    "  Session expired ya IDs nahi mili. Kripya wapas /start karke try karein."
                )
                return
            for cid in ids:
                DB.setdefault("BATCH_CATEGORIES", {})[str(cid)] = selected_cat
            await save_data_async()
            user_store.pop("setcat_ids", None)
            await q.edit_message_text(
                f"  **Success!**\n\nTotal `{len(ids)}` batches ko successfully **{selected_cat}** category me shift kar diya gaya hai!",
                parse_mode=ParseMode.MARKDOWN,
            )

        # --- BATCH LISTING (FREE, PAID, SPECIAL) ---
        elif data.startswith("listcat_"):
            parts = data.split("_")
            cat_idx, b_type, page = int(parts[1]), parts[2], int(parts[3])

            if b_type == "free" and DB.get("FREE_LOCKED", False):
                return await q.answer("Sorry, but at this moment the free batch is locked. When it will unlock I will inform you.", show_alert=True)
            if b_type == "paid" and DB.get("PAID_LOCKED", False):
                return await q.answer("Sorry, but at this moment the paid batch is locked. When it will unlock I will inform you.", show_alert=True)
            await q.answer()

            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            if not DB["USER_DATA"].get(user_key, {}).get("tnc_accepted", False):
                return await show_tnc_menu_cb(client, q)

            cat_name = DB.get("CATEGORIES", DEFAULT_CATEGORIES)[cat_idx]
            if b_type == "free":
                source_dict = DB.get("FREE_CHANNELS", {})
                prefix, btn_style = "⚡", tp.Style.SUCCESS
            elif b_type == "paid":
                source_dict = DB.get("PAID_CHANNELS", {})
                prefix, btn_style = "👑", tp.Style.DEFAULT
            else:
                source_dict = DB.get("SPECIAL_CHANNELS", {})
                prefix, btn_style = "✨", tp.Style.SUCCESS

            filtered_batches = []
            seen_cids = set()
            for cid, name in source_dict.items():
                try:
                    norm_cid = int(str(cid).strip())
                except Exception:
                    norm_cid = cid
                if norm_cid in seen_cids:
                    continue
                seen_cids.add(norm_cid)
                if DB.get("BATCH_CATEGORIES", {}).get(str(norm_cid), "Other Batches") == cat_name:
                    filtered_batches.append((norm_cid, name))

            if not filtered_batches:
                empty_msg = tp.card(
                    f"📂 {cat_name} ({b_type.title()})",
                    blocks=[tp.callout(f"Is category ({cat_name}) me abhi koi {b_type.title()} Batch nahi hai.", kind="warn")],
                    buttons_rows=[
                        tp.buttons(
                            tp.btn("🔙 Back", f"showcat_{cat_idx}", style=tp.Style.DANGER),
                            tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER),
                        )
                    ],
                )
                return await tp.safe_edit(client, q.message.chat.id, q.message.id, empty_msg)

            MAX_PER_PAGE = 10
            total = len(filtered_batches)
            start_idx = page * MAX_PER_PAGE
            end_idx = start_idx + MAX_PER_PAGE

            batch_rows = []
            page_items = filtered_batches[start_idx:end_idx]

            # Single column grid: Har batch apni separate row me
            for cid, name in page_items:
                if b_type == "free":
                    cb_data = f"get_f_{cid}"
                elif b_type == "paid":
                    cb_data = f"view_p_{cid}"
                else:
                    cb_data = f"view_s_{cid}"
                batch_rows.append(tp.buttons(tp.btn(f"{prefix} {name}", cb_data, style=btn_style)))

            nav_btns = []
            if page > 0:
                nav_btns.append(tp.btn("🔙 Previous Page", f"listcat_{cat_idx}_{b_type}_{page-1}", style=tp.Style.DEFAULT))
            if end_idx < total:
                nav_btns.append(tp.btn("Next Page ➡️", f"listcat_{cat_idx}_{b_type}_{page+1}", style=tp.Style.PRIMARY))
            if nav_btns:
                batch_rows.append(tp.buttons(*nav_btns))

            batch_rows.append(tp.buttons(
                tp.btn("📂 Category Menu", f"showcat_{cat_idx}", style=tp.Style.DANGER),
                tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)
            ))

            list_msg = tp.card(
                f"📂 {cat_name} ({b_type.title()})",
                blocks=[tp.callout("Niche diye gaye kisi bhi batch par click karein:", kind="info")],
                buttons_rows=batch_rows,
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, list_msg)

        elif data.startswith("delcat_"):
            await q.answer()
            cat_idx = int(data.split("_")[1])
            categories = DB.get("CATEGORIES", DEFAULT_CATEGORIES)
            if cat_idx >= len(categories):
                return await q.answer("Invalid category", show_alert=True)
            deleted_cat = categories[cat_idx]
            if deleted_cat == "Other Batches":
                return await q.answer("  'Other Batches' ko delete nahi kiya ja sakta!", show_alert=True)
            DB["CATEGORIES"].remove(deleted_cat)
            shifted_count = 0
            if "BATCH_CATEGORIES" in DB:
                for cid, cat in DB["BATCH_CATEGORIES"].items():
                    if cat == deleted_cat:
                        DB["BATCH_CATEGORIES"][cid] = "Other Batches"
                        shifted_count += 1
            await save_data_async()
            await q.edit_message_text(
                f"  Category **{deleted_cat}** delete kar di gayi hai.\n\n Uske **{shifted_count} batches** automatically 'Other Batches' me shift ho gaye hain.",
                parse_mode=ParseMode.MARKDOWN,
            )

        elif data == "cancel_delcat":
            await q.answer()
            await q.edit_message_text("  Category deletion cancelled.")

        # NAYA CANCEL TASK HANDLER
        elif data.startswith("cancel_task_"):
            target_uid = int(data.split("_")[2])
            if not hasattr(client, "cancel_tasks"):
                client.cancel_tasks = set()
            client.cancel_tasks.add(target_uid)
            await q.answer("🛑 Cancelling Task... (Process ruk raha hai)", show_alert=True)
            try:
                await q.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass

        elif data.startswith("get_f_") or data.startswith("gen_link_"):
            cid = int(data.split("_")[2])
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            user_rec = DB["USER_DATA"].setdefault(user_key, {})
            joined_free = user_rec.setdefault("free_batches_joined", [])
            FREE_LIMIT = 3

            already_used_slot = cid in joined_free or str(cid) in joined_free
            needs_unlock = (
                not is_vip_user(uid)
                and not user_rec.get("free_unlocked", False)
                and not already_used_slot
                and len(joined_free) >= FREE_LIMIT
            )

            if needs_unlock:
                pts = user_rec.get("referral_count", 0)
                await q.answer()
                if pts >= 1:
                    lock_card = tp.card(
                        "🔒 Free Batches Locked",
                        blocks=[
                            tp.callout(
                                f"Aapne apni {FREE_LIMIT} free batches use kar li hain. "
                                f"Aapke paas {pts} Coins hain — 1 Coin use karke saari Free Batches hamesha ke liye unlock karein!",
                                kind="info",
                            ),
                            tp.kv_table({"Wallet Balance": f"{pts} Coins", "One-Time Unlock": "1 Coin"}, code_values=True),
                        ],
                        buttons_rows=[
                            tp.buttons(tp.btn("🔓 Unlock All Free Batches (1 Coin)", "unlock_all_free", style=tp.Style.SUCCESS)),
                            tp.buttons(tp.btn("🔙 Back", "u_main", style=tp.Style.DANGER)),
                        ],
                    )
                    return await tp.safe_edit(client, q.message.chat.id, q.message.id, lock_card)
                else:
                    lock_card = tp.card(
                        "🔒 Free Batches Locked",
                        blocks=[
                            tp.callout(
                                f"Aapne apni {FREE_LIMIT} free batches use kar li hain. Aage ke liye 1 Coin chahiye. "
                                "Apne dosto ko refer karke coins earn karein!",
                                kind="warn",
                            ),
                        ],
                        buttons_rows=[
                            tp.buttons(tp.btn("🎁 Get Refer Link", "menu_refer", style=tp.Style.SUCCESS)),
                            tp.buttons(tp.btn("🔙 Back", "u_main", style=tp.Style.DANGER)),
                        ],
                    )
                    return await tp.safe_edit(client, q.message.chat.id, q.message.id, lock_card)

            if await is_already_in_channel_pyro(client, cid, uid):
                return await q.answer("  Already Joined!", show_alert=True)
            cooldown_left = get_cooldown_remaining(uid)
            if cooldown_left > 0:
                return await q.answer("  Please wait 15 minutes before requesting another link.", show_alert=True)
            if has_active_request(uid, cid):
                return await q.answer("  You already have an active request/link for this batch!", show_alert=True)

            try:
                bname = DB["ALL_CHATS"].get(cid, f"Batch {cid}")
                l = await client.create_chat_invite_link(
                    cid,
                    creates_join_request=True,
                    name=f"Free-{uid}",
                    expire_date=datetime.now() + timedelta(seconds=60),
                )
                register_link_request(uid, cid)

                # Sirf pehli baar is batch ke liye slot count hota hai (free_unlocked hone ke baad tracking ki zaroorat nahi)
                if not user_rec.get("free_unlocked", False) and not already_used_slot:
                    joined_free.append(cid)
                    await save_data_async()

                link_card = tp.card(
                    "🚀 Link Generated!",
                    blocks=[
                        tp.callout("Join request will be auto-approved upon click!", kind="success"),
                        tp.kv_table(
                            {
                                "Batch": str(bname),
                                "Status": tp.badge("AUTO-APPROVED", "ok"),
                                "Expires In": tp.countdown(timedelta(seconds=60)),
                            },
                        ),
                    ],
                    buttons_rows=[
                        tp.buttons(tp.url_btn("🚀 Join Batch", l.invite_link, style=tp.Style.SUCCESS)),
                        tp.buttons(tp.btn("🔗 Share Batch with Friends", f"share_btn_{cid}", style=tp.Style.PRIMARY)),
                    ],
                )
                sent_msg = await tp.send(client, uid, link_card)
                await schedule_delete(client, sent_msg, delay=60)
                await q.answer("Sent to DM")
            except Exception as e:
                await q.answer(f"Bot Error: {e}", show_alert=True)

        # =====================================================================
        # 🔓 UNLOCK ALL FREE BATCHES (ONE-TIME, DEDUCT 1 COIN — from batch 4 onward)
        # =====================================================================
        elif data == "unlock_all_free":
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            pts = DB["USER_DATA"].get(user_key, {}).get("referral_count", 0)

            if DB["USER_DATA"].get(user_key, {}).get("free_unlocked", False):
                await q.answer()
                already_card = tp.card(
                    "✅ Already Unlocked!",
                    blocks=[tp.callout("Free Batches pehle se unlocked hain!", kind="success")],
                    buttons_rows=[tp.buttons(tp.btn("🔙 Main Menu", "u_main", style=tp.Style.DANGER))],
                )
                return await tp.safe_edit(client, q.message.chat.id, q.message.id, already_card)

            if pts < 1:
                return await q.answer("❌ Aapke paas enough coins nahi hain!", show_alert=True)

            DB["USER_DATA"][user_key]["referral_count"] -= 1
            DB["USER_DATA"][user_key]["free_unlocked"] = True
            await save_data_async()

            await q.answer("🎉 Free Batches Unlocked!", show_alert=True)
            unlocked_card = tp.card(
                "🎉 Free Batches Unlocked!",
                blocks=[tp.callout("Ab aap kisi bhi Free Batch par click karke turant join kar sakte hain — dobara coin nahi lagega.", kind="success")],
                buttons_rows=[
                    tp.buttons(
                        tp.btn("🌐 All Batches", "all_batches_0", style=tp.Style.PRIMARY),
                        tp.btn("🔙 Main Menu", "u_main", style=tp.Style.DANGER),
                    )
                ],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, unlocked_card)

        elif data.startswith("view_p_"):
            cid = int(data.split("_")[2])
            if DB.get("PAID_LOCKED", False):
                return await q.answer("Sorry, but at this moment the paid batch is locked. When it will unlock I will inform you.", show_alert=True)
            await q.answer()
            bname = DB.get("ALL_CHATS", {}).get(cid) or DB.get("PAID_CHANNELS", {}).get(cid) or f"Paid Batch {cid}"
            bcat = DB.get("BATCH_CATEGORIES", {}).get(str(cid), "Premium Batches")
            price = DB.get("BATCH_PRICES", {}).get(str(cid), "Affordable / Contact Admin")

            paid_card = tp.card(
                "👑 PREMIUM / PAID BATCH",
                blocks=[
                    tp.kv_table(
                        {
                            "Batch Name": str(bname),
                            "Category": str(bcat),
                            "Fee / Price": str(price),
                            "Tier": tp.badge("PREMIUM", "pro"),
                        },
                    ),
                    tp.callout(
                        "Is batch me high quality lectures, structured DPPs aur complete study notes shamil hain. "
                        "Access lene ke liye 'Request Access / Buy' button dabayein!",
                        kind="info",
                    ),
                ],
                buttons_rows=[
                    tp.buttons(tp.btn("🔑 Request Access / Buy", f"req_access_{cid}", style=tp.Style.SUCCESS)),
                    tp.buttons(
                        tp.btn("🔗 Share Batch", f"share_btn_{cid}", style=tp.Style.PRIMARY),
                        tp.btn("🔙 Back", "u_main", style=tp.Style.DANGER),
                    ),
                ],
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, paid_card)

        # =====================================================================
        # 🌟 VIEW SPECIAL BATCH DETAILS & UNLOCK LOGIC
        # =====================================================================
        elif data.startswith("view_s_"):
            cid = int(data.split("_")[2])
            await q.answer()
            bname = DB.get("ALL_CHATS", {}).get(cid) or DB.get("SPECIAL_CHANNELS", {}).get(cid) or f"Special Batch {cid}"
            cost = DB.get("BATCH_COINS", {}).get(str(cid), 1)
            
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            unlocked_list = DB["USER_DATA"].get(user_key, {}).get("unlocked_batches", [])
            is_unlocked = cid in unlocked_list or str(cid) in unlocked_list
            pts = DB["USER_DATA"].get(user_key, {}).get("referral_count", 0)
            coin_word = "Coin" if cost == 1 else "Coins"

            btn_rows = []
            if is_unlocked:
                clean_id = str(cid).replace('-100', '')
                btn_rows.append(tp.buttons(tp.url_btn("🚀 Join Special Batch", f"https://t.me/c/{clean_id}/1", style=tp.Style.SUCCESS)))
                status_badge = tp.badge("UNLOCKED", "ok")
                desc_kind = "success"
                desc = "Aapne is batch ko successfully unlock kar liya hai."
            elif pts >= cost:
                btn_rows.append(tp.buttons(tp.btn(f"🔓 Unlock Batch ({cost} {coin_word})", f"unlock_s_{cid}", style=tp.Style.SUCCESS)))
                status_badge = tp.badge("READY TO UNLOCK", "info")
                desc_kind = "info"
                desc = f"Aapke paas {pts} Coins hain. Aap {cost} {coin_word} use karke is batch ko unlock kar sakte hain."
            else:
                btn_rows.append(tp.buttons(tp.btn("🎁 Get Refer Link", "menu_refer", style=tp.Style.SUCCESS)))
                status_badge = tp.badge("LOCKED", "warn")
                desc_kind = "warn"
                desc = f"Is batch ko unlock karne ke liye aapko {cost} {coin_word} chahiye (abhi {pts} Coins hain). Dosto ko refer karke coins earn karein!"

            btn_rows.append(
                tp.buttons(
                    tp.btn("🔗 Share Batch", f"share_btn_{cid}", style=tp.Style.PRIMARY),
                    tp.btn("🔙 Back", "u_main", style=tp.Style.DANGER),
                )
            )
            sp_card = tp.card(
                f"✨ SPECIAL BATCH",
                subtitle=str(bname),
                blocks=[
                    tp.kv_table({"Status": status_badge, "Unlock Cost": f"{cost} {coin_word}", "Your Coins": str(pts)}),
                    tp.callout(desc, kind=desc_kind),
                ],
                buttons_rows=btn_rows,
            )
            await tp.safe_edit(client, q.message.chat.id, q.message.id, sp_card)

        # =====================================================================
        # 🔓 UNLOCK SPECIAL BATCH (DEDUCT PER-BATCH COIN COST)
        # =====================================================================
        elif data.startswith("unlock_s_"):
            cid = int(data.split("_")[2])
            user_key = uid if uid in DB["USER_DATA"] else str(uid)
            cost = DB.get("BATCH_COINS", {}).get(str(cid), 1)
            pts = DB["USER_DATA"].get(user_key, {}).get("referral_count", 0)

            if pts < cost:
                return await q.answer("❌ Aapke paas enough coins nahi hain!", show_alert=True)

            # Deduct the batch's coin cost and add to unlocked list
            DB["USER_DATA"][user_key]["referral_count"] -= cost
            DB["USER_DATA"][user_key].setdefault("unlocked_batches", []).append(cid)
            await save_data_async()
            
            bname = DB.get("ALL_CHATS", {}).get(cid) or DB.get("SPECIAL_CHANNELS", {}).get(cid) or f"Special Batch {cid}"
            coin_word = "Coin" if cost == 1 else "Coins"

            try:
                # Generate unique 1-time invite link
                l = await client.create_chat_invite_link(
                    chat_id=cid,
                    creates_join_request=False,
                    name=f"Unlocked-{uid}",
                    member_limit=1
                )
                done_card = tp.card(
                    "🎉 SPECIAL BATCH UNLOCKED!",
                    subtitle=str(bname),
                    blocks=[
                        tp.callout(f"Aapne {cost} {coin_word} use karke yeh batch unlock kar liya hai. Niche button par click karke direct join karein!", kind="success"),
                        tp.kv_table({"Remaining Coins": str(DB['USER_DATA'][user_key]['referral_count'])}, code_values=True),
                    ],
                    buttons_rows=[
                        tp.buttons(tp.url_btn("🚀 Join Special Batch", l.invite_link, style=tp.Style.SUCCESS)),
                        tp.buttons(tp.btn("🔙 Main Menu", "u_main", style=tp.Style.DANGER)),
                    ],
                )
                await tp.safe_edit(client, q.message.chat.id, q.message.id, done_card)
                if DB["USER_DATA"].get(user_key, {}).get("tier") == "vip":
                    await send_vip_treat(client, uid)
            except Exception as e:
                logger.error(f"Unlock Special Batch Error: {e}")
                clean_id = str(cid).replace('-100', '')
                fb_card = tp.card(
                    "🎉 SPECIAL BATCH UNLOCKED!",
                    subtitle=str(bname),
                    blocks=[tp.callout(f"Aapne {cost} {coin_word} use karke yeh batch successfully unlock kar liya hai.", kind="success")],
                    buttons_rows=[
                        tp.buttons(tp.url_btn("🚀 Open Special Batch", f"https://t.me/c/{clean_id}/1", style=tp.Style.SUCCESS)),
                        tp.buttons(tp.btn("🔙 Main Menu", "u_main", style=tp.Style.DANGER)),
                    ],
                )
                await tp.safe_edit(client, q.message.chat.id, q.message.id, fb_card)

        elif data.startswith("req_access_"):
            cid = int(data.split("_")[2])
            if DB.get("PAID_LOCKED", False):
                return await q.answer("Sorry, but at this moment the paid batch is locked. When it will unlock I will inform you.", show_alert=True)
            if not await check_membership_pyro(uid, client):
                return await q.answer("  Join Main First!", show_alert=True)
            if await is_already_in_channel_pyro(client, cid, uid):
                return await q.answer("  Already joined!", show_alert=True)
            cooldown_left = get_cooldown_remaining(uid)
            if cooldown_left > 0:
                return await q.answer("  Please wait 15 minutes before requesting another link.", show_alert=True)
            if has_active_request(uid, cid):
                return await q.answer("  You already have an active request/link for this batch!", show_alert=True)
            await q.answer("  Generating Link...")

            try:
                bname = DB["ALL_CHATS"].get(cid, f"Batch {cid}")
                l = await client.create_chat_invite_link(
                    cid,
                    creates_join_request=True,
                    name=f"Req-{uid}",
                    expire_date=datetime.now() + timedelta(hours=24),
                )
                DB.setdefault("LINK_MAP", {})[l.invite_link] = {"u": uid, "b": cid, "ts": time.time()}
                register_link_request(uid, cid)
                await save_data_async()

                topic_id = await get_or_create_topic(q.from_user, client)
                if topic_id:
                    import html as _html
                    safe_req_name = _html.escape(q.from_user.first_name or "User")
                    safe_bname = _html.escape(str(bname))
                    user_link = f'<a href="tg://user?id={q.from_user.id}">{safe_req_name}</a>'
                    notification_text = (
                        f"📩 <b>NEW REQUEST</b>\n"
                        f"👤 User: {user_link}\n"
                        f"📦 Batch: <b>{safe_bname}</b>\n"
                        f"🔗 Link: {l.invite_link}\n\n"
                        f"⚡ <b>Action:</b>\n"
                        f"/demo {l.invite_link}\n"
                        f"/per {l.invite_link}"
                    )
                    try:
                        await client.send_message(
                            int(SUPPORT_GROUP_ID),
                            notification_text,
                            message_thread_id=topic_id,
                            parse_mode=ParseMode.HTML,
                        )
                    except TypeError:
                        await client.send_message(
                            int(SUPPORT_GROUP_ID),
                            notification_text,
                            reply_to_message_id=topic_id,
                            parse_mode=ParseMode.HTML,
                        )
                    except Exception as e:
                        logger.error(f"Admin notification failed: {e}")

                req_card = tp.card(
                    "📨 Access Request Created!",
                    blocks=[
                        tp.kv_table(
                            {
                                "Batch": str(bname),
                                "Status": tp.badge("PENDING APPROVAL", "pending"),
                                "Expires In": tp.countdown(timedelta(hours=24)),
                            },
                        ),
                        tp.callout(
                            "Niche diye gaye button par click karke channel join request submit karein. "
                            "Admin ke approve karte hi aap channel me add ho jayenge!",
                            kind="info",
                        ),
                    ],
                    buttons_rows=[tp.buttons(tp.url_btn("🔑 Send Join Request", l.invite_link, style=tp.Style.PRIMARY))],
                )
                user_msg_obj = await tp.send(client, uid, req_card)
                await schedule_delete(client, user_msg_obj, delay=1800)
            except Exception as e:
                await client.send_message(uid, f"  Error: {e}")
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" in str(e):
            return
        logger.error(f"Callback Error: {e}")


