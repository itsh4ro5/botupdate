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

async def cmd_add_admin(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    args = get_args(message)
    if not args:
        return await message.reply_text("  Usage: /addadmin <user_id>")
    try:
        new_admin = int(args[0])
        if new_admin not in DB["ADMIN_IDS"]:
            DB["ADMIN_IDS"].append(new_admin)
            await save_data_async()
            await message.reply_text(f"  User `{new_admin}` is now Admin.", parse_mode=ParseMode.MARKDOWN)
        else:
            await message.reply_text("  User is already an Admin.")
    except Exception as e:
        await message.reply_text(f"  Error adding admin: {e}")


async def cmd_del_admin(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    args = get_args(message)
    if not args:
        return await message.reply_text("  Usage: /deladmin <user_id>")
    try:
        target = int(args[0])
        if target in DB["ADMIN_IDS"]:
            DB["ADMIN_IDS"].remove(target)
            await save_data_async()
            await message.reply_text(f"  User `{target}` removed from Admins.", parse_mode=ParseMode.MARKDOWN)
        else:
            await message.reply_text("  User is not an Admin.")
    except Exception as e:
        await message.reply_text(f"  Error removing admin: {e}")


async def _resolve_user_tokens(client: Client, raw_tokens: list[str]) -> tuple[list[int], list[str]]:
    resolved_ids, errors = [], []
    for tok in raw_tokens:
        for part in re.split(r"[,\s]+", tok.strip()):
            p = part.strip()
            if not p:
                continue
            if p.lstrip("-").isdigit():
                resolved_ids.append(int(p))
            else:
                try:
                    u = await client.get_users(p.lstrip("@"))
                    resolved_ids.append(int(u.id))
                except Exception as ex:
                    errors.append(f"`{p}` ({ex})")
    return list(dict.fromkeys(resolved_ids)), errors


async def cmd_add_tester(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    args = get_args(message)
    if not args:
        return await message.reply_text("🧪 **Usage:** `/addtester <user_id or @username>`", parse_mode=ParseMode.MARKDOWN)
    try:
        resolved_ids, errors = await _resolve_user_tokens(client, args)
        if not resolved_ids:
            return await message.reply_text(
                f"❌ Valid User ID ya @username nahi mila.\nErrors: {', '.join(errors) if errors else 'Invalid input'}",
                parse_mode=ParseMode.MARKDOWN
            )
        testers = DB.setdefault("TESTER_IDS", [])
        existing_strs = {str(x).strip() for x in testers}
        added, already = [], []
        for new_tester in resolved_ids:
            if str(new_tester) not in existing_strs:
                testers.append(new_tester)
                existing_strs.add(str(new_tester))
                added.append(f"`{new_tester}`")
            else:
                already.append(f"`{new_tester}`")
        if added:
            await save_data_async()
        blocks = []
        if added:
            blocks.append(tp.callout(f"Added Test User(s): {', '.join(added)} — Maintenance Mode me full Bot & WebApp access grant ho gayi!", kind="success"))
        if already:
            blocks.append(tp.callout(f"Already Test User(s): {', '.join(already)}", kind="info"))
        if errors:
            blocks.append(tp.callout(f"Could not resolve: {', '.join(errors)}", kind="warn"))
        tester_card = tp.card(
            "🧪 Test Users Updated",
            blocks=blocks or [tp.callout("Updated successfully.", kind="info")],
            buttons_rows=[tp.buttons(tp.btn("🧪 Open Test Users Panel", "sec_testers", style=tp.Style.PRIMARY))],
        )
        await send_card_reply(client, message, tester_card)
    except Exception as e:
        await message.reply_text(f"❌ Error adding tester: {e}")


async def cmd_del_tester(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    args = get_args(message)
    if not args:
        return await message.reply_text("🧪 **Usage:** `/deltester <user_id or @username>`", parse_mode=ParseMode.MARKDOWN)
    try:
        resolved_ids, errors = await _resolve_user_tokens(client, args)
        testers = DB.setdefault("TESTER_IDS", [])
        removed, missing = [], []
        for target in resolved_ids:
            matched = [x for x in testers if x == target or str(x).strip() == str(target)]
            if matched:
                for m in matched:
                    testers.remove(m)
                removed.append(f"`{target}`")
            else:
                missing.append(f"`{target}`")
        if removed:
            await save_data_async()
        blocks = []
        if removed:
            blocks.append(tp.callout(f"Removed Test User(s): {', '.join(removed)}", kind="danger"))
        if missing:
            blocks.append(tp.callout(f"Not in Testers list: {', '.join(missing)}", kind="info"))
        if errors:
            blocks.append(tp.callout(f"Could not resolve: {', '.join(errors)}", kind="warn"))
        del_card = tp.card(
            "🧪 Test Users Updated",
            blocks=blocks or [tp.callout("Koi valid input nahi mila.", kind="warn")],
            buttons_rows=[tp.buttons(tp.btn("🧪 Open Test Users Panel", "sec_testers", style=tp.Style.PRIMARY))],
        )
        await send_card_reply(client, message, del_card)
    except Exception as e:
        await message.reply_text(f"❌ Error removing tester: {e}")


async def cmd_testers(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    testers = DB.get("TESTER_IDS", [])
    user_db = DB.get("USER_DATA", {})
    if not testers:
        empty_card = tp.card(
            "🧪 Authorized Test Users",
            blocks=[
                tp.callout(
                    "Koi Test User configured nahi hai. `/addtester <user_id or @username>` use karein ya niche button dabayein.",
                    title="Empty Tester List",
                    kind="info",
                )
            ],
            buttons_rows=[tp.buttons(tp.btn("🧪 Manage Test Users", "sec_testers", style=tp.Style.PRIMARY))],
        )
        return await send_card_reply(client, message, empty_card)
    rows = []
    for uid in testers:
        u_rec = user_db.get(uid) or user_db.get(str(uid)) or {}
        u_name = u_rec.get("name") or "Authorized User"
        rows.append((str(uid), u_name))
    testers_card = tp.card(
        f"🧪 Authorized Test Users ({len(testers)})",
        blocks=[
            tp.kv_table(rows, key_header="User ID", val_header="Name", code_values=True),
            tp.callout(
                "Test Users have full unrestricted access to Bot & WebApp even when Maintenance Mode is ON.",
                kind="success",
            ),
        ],
        buttons_rows=[tp.buttons(tp.btn("🧪 Manage Test Users", "sec_testers", style=tp.Style.PRIMARY))],
    )
    await send_card_reply(client, message, testers_card)


async def cmd_deluser(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args or not args[0].strip().lstrip("-").isdigit():
        return await message.reply_text("❌ Error: Kripya valid numeric User ID bhejein.")

    target = int(args[0].strip())
    target_str = str(target)
    deleted = False

    # 1. Main USER_DATA delete
    if target in DB.get("USER_DATA", {}):
        del DB["USER_DATA"][target]
        deleted = True
    if target_str in DB.get("USER_DATA", {}):
        del DB["USER_DATA"][target_str]
        deleted = True

    # 2. Block List se delete
    if target in DB.get("BLOCKED_USERS", []):
        DB["BLOCKED_USERS"].remove(target)
        deleted = True
    if target_str in DB.get("BLOCKED_USERS", []):
        DB["BLOCKED_USERS"].remove(target_str)
        deleted = True

    # 3. Topics map delete
    if target in DB.get("USER_TOPICS", {}):
        del DB["USER_TOPICS"][target]
        deleted = True
    if target_str in DB.get("USER_TOPICS", {}):
        del DB["USER_TOPICS"][target_str]
        deleted = True

    # 4. Pending Requests & Active Links Delete
    if target_str in DB.get("PENDING_REQUESTS", {}):
        del DB["PENDING_REQUESTS"][target_str]
        deleted = True

    if deleted:
        await save_data_async()
        await message.reply_text(
            f"☢️ **HARD DELETE SUCCESSFUL!**\n\nUser `{target}` ka saara data bot ke database se poori tarah mita diya gaya hai.\nAb agar wo kisi ke refer link se dobara `/start` karega toh usko 100% fresh/new user mana jayega aur referrer ko coin milega.", 
            parse_mode=ParseMode.MARKDOWN
        )
    else:
        await message.reply_text(f"⚠️ User `{target}` database me pehle se exist nahi karta.")


async def cmd_sync(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    msg = await message.reply_text("  Background sync started manually.")
    asyncio.create_task(background_sync(client))
    await schedule_delete(client, msg)


async def cmd_joinall(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    session_string = DB.get("USERBOT_SESSION")
    if not session_string or not API_ID:
        return await message.reply_text(
            "⚠️ Error: Userbot not logged in. Owner dashboard se login karein."
        )
    msg = await message.reply_text("⏳ **Auto-joining Userbot & Promoting...**")
    userbot = Client(
        "temp_join_bot",
        api_id=API_ID,
        api_hash=API_HASH,
        session_string=session_string,
        in_memory=True,
    )
    try:
        await userbot.start()
        userbot_me = await userbot.get_me()
        userbot_id = userbot_me.id
    except Exception as e:
        return await msg.edit_text(f"❌ Userbot connection failed: {e}")

    all_chats = (
        ([MANDATORY_CHANNEL_ID] if MANDATORY_CHANNEL_ID else [])
        + list(DB.get("FREE_CHANNELS", {}).keys())
        + list(DB.get("PAID_CHANNELS", {}).keys())
        + list(DB.get("SPECIAL_CHANNELS", {}).keys())
    )
    success = failed = 0
    full_privs = pyrogram.types.ChatPrivileges(
        can_manage_chat=True,
        can_post_messages=True,
        can_edit_messages=True,
        can_delete_messages=True,
        can_invite_users=True,
        can_restrict_members=True,
        can_pin_messages=True,
        can_promote_members=False
    )

    try:
        for cid in all_chats:
            try:
                chat_id_int = int(cid)
                # 1. Check if userbot already in channel
                is_member = False
                try:
                    m = await client.get_chat_member(chat_id_int, userbot_id)
                    is_member = m.status not in [ChatMemberStatus.LEFT, ChatMemberStatus.BANNED]
                except Exception:
                    is_member = False

                if not is_member:
                    # Create 1-time direct join link from bot and join via userbot
                    try:
                        inv = await client.create_chat_invite_link(chat_id_int, creates_join_request=False, member_limit=1)
                        await userbot.join_chat(inv.invite_link)
                    except Exception as join_err:
                        logger.warning(f"Userbot join failed for {cid}: {join_err}")

                # 2. Promote userbot with privileges
                await client.promote_chat_member(
                    chat_id=chat_id_int,
                    user_id=userbot_id,
                    privileges=full_privs
                )
                success += 1
                await asyncio.sleep(0.5)
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)
            except Exception as e:
                logger.error(f"Failed to auto-join/promote in {cid}: {e}")
                failed += 1
    finally:
        try:
            await userbot.stop()
        except:
            pass

    await msg.edit_text(
        f"✅ **Auto-Join Process Complete!**\n━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✨ **Success:** `{success}`\n"
        f"⚠️ **Failed:** `{failed}`",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_lockpaid(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    DB["PAID_LOCKED"] = not DB.get("PAID_LOCKED", False)
    await save_data_async()
    await message.reply_text(
        "Paid Batches **LOCKED  **." if DB["PAID_LOCKED"] else "Paid Batches **UNLOCKED  **.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_backup(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    save_data_sync()
    if os.path.exists(DATA_FILE):
        await message.reply_document(document=DATA_FILE, caption="DB Backup")


async def cmd_all_users(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    report = (
        f"ALL USERS DUMP - {datetime.now()}\n"
        + "-" * 40
        + "\nID | Name | Username\n"
    )
    for uid, data in DB["USER_DATA"].items():
        report += f"{uid} | {data.get('name')} | @{data.get('username')}\n"
    f = io.BytesIO(report.encode("utf-8"))
    f.name = "all_users.txt"
    f.seek(0)
    await message.reply_document(document=f, caption="  All Users List")


async def cmd_ban(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args:
        return
    try:
        target = int(args[0])
    except ValueError:
        return
    if target not in DB["BLOCKED_USERS"] and target != OWNER_ID:
        await execute_universal_kick(target, client, permanent_ban=True)
        await message.reply_text(f"  User `{target}` BANNED.", parse_mode=ParseMode.MARKDOWN)


async def cmd_unban(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    target_id = args[0] if args else None
    if not target_id and message.text and len(message.text.split()) > 1:
        target_id = message.text.split()[1].strip()
    if not target_id:
        return await message.reply_text("  Error: Kripya ek User ID bhejein.")
    try:
        target = int(target_id)
    except (ValueError, TypeError):
        return await message.reply_text("  Error: Kripya ek valid Numeric User ID bhejein.")
    modified = False
    if target in DB.get("BLOCKED_USERS", []):
        DB["BLOCKED_USERS"].remove(target)
        modified = True
    if str(target) in DB.get("BLOCKED_USERS", []):
        DB["BLOCKED_USERS"].remove(str(target))
        modified = True
    user_key = target if target in DB["USER_DATA"] else (str(target) if str(target) in DB.get("USER_DATA", {}) else None)
    if user_key:
        DB["USER_DATA"][user_key]["tnc_accepted"] = False
        modified = True
    if modified:
        await save_data_async()
        db_msg = "  Database se unban kiya gaya aur Profile reset kar di gayi."
    else:
        db_msg = "  Database me pehle se unbanned tha."
    all_channels = list(
        set(
            list(DB.get("FREE_CHANNELS", {}).keys())
            + list(DB.get("PAID_CHANNELS", {}).keys())
            + list(DB.get("SPECIAL_CHANNELS", {}).keys())
            + ([MANDATORY_CHANNEL_ID] if MANDATORY_CHANNEL_ID else [])
        )
    )
    success_count = 0
    sem = asyncio.Semaphore(5)

    async def _unban_single(bid):
        nonlocal success_count
        async with sem:
            try:
                await client.unban_chat_member(int(bid), target)
                success_count += 1
            except Exception:
                pass

    if all_channels:
        await asyncio.gather(*[_unban_single(bid) for bid in all_channels], return_exceptions=True)

    await message.reply_text(
        f"  **User `{target}` Successfully Unbanned!**\n{db_msg}\n`{success_count}` channels/groups se unban request bheji gayi.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_reset_user(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args:
        return
    target_uid = int(args[0])
    user_key = target_uid if target_uid in DB["USER_DATA"] else str(target_uid)
    if user_key in DB["USER_DATA"]:
        DB["USER_DATA"][user_key]["demos"] = {}
        DB["USER_DATA"][user_key]["demo_history"] = []
        DB["USER_DATA"][user_key]["unlocked_batches"] = []
        if target_uid in DB["BLOCKED_USERS"]:
            DB["BLOCKED_USERS"].remove(target_uid)
        await save_data_async()
        await message.reply_text(f"  User `{target_uid}` reset.", parse_mode=ParseMode.MARKDOWN)


async def cmd_find_user(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args:
        return
    query = args[0].replace("@", "").lower()
    found = []
    for uid, data in DB["USER_DATA"].items():
        if query in data.get("username", "").lower():
            found.append(f"  `{uid}` | @{data.get('username', '')}")
    await message.reply_text(
        "  **Found:**\n\n" + "\n".join(found) if found else "  Not found.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_user_lookup(client: Client, message: Message):
    """🔍 Specific User Data — pura profile ek jagah: name, username, coins, joined channels, support topic link."""
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args or not args[0].strip().lstrip("-").isdigit():
        return await message.reply_text("Usage: Sirf User ID bhejein (e.g. `123456789`)")

    target = int(args[0].strip())
    user_key = target if target in DB["USER_DATA"] else str(target)

    if user_key not in DB["USER_DATA"]:
        return await message.reply_text(f"❌ User `{target}` database me nahi mila.", parse_mode=ParseMode.MARKDOWN)

    rec = DB["USER_DATA"][user_key]
    msg = await message.reply_text("🔍 Fetching user data...")

    # --- Sab channels ka membership PARALLEL check karo (fast, sequential nahi) ---
    all_chats = list(DB.get("ALL_CHATS", {}).items())

    async def _check(cid, cname):
        return cname, await get_membership_cached(client, cid, target)

    results = await asyncio.gather(*[_check(cid, cname) for cid, cname in all_chats], return_exceptions=True)

    joined_lines, not_joined_lines = [], []
    for r in results:
        if isinstance(r, Exception):
            continue
        cname, joined = r
        (joined_lines if joined else not_joined_lines).append(f"{'✅' if joined else '❌'} {cname}")
    channels_txt = "\n".join(joined_lines + not_joined_lines) or "_Koi batch configured nahi hai._"

    # --- Support topic ka direct link ---
    topic_id = DB.get("USER_TOPICS", {}).get(target) or DB.get("USER_TOPICS", {}).get(str(target))
    if topic_id and SUPPORT_GROUP_ID:
        group_id_str = str(SUPPORT_GROUP_ID).replace("-100", "")
        topic_link = f"https://t.me/c/{group_id_str}/{topic_id} | Bot Deep-Link: {get_topic_deeplink(topic_id)}"
    else:
        topic_link = "_No support topic yet._"

    name = rec.get("name") or "N/A"
    username = f"@{rec.get('username')}" if rec.get("username") else "N/A"
    coins = rec.get("referral_count", 0)
    total_inv = rec.get("total_invited", 0)
    tier = "👑 VIP" if rec.get("tier") == "vip" else "Normal"
    tnc = "✅ Yes" if rec.get("tnc_accepted") else "❌ No"

    file_txt = (
        f"USER DATA LOOKUP\n"
        f"========================================\n"
        f"User ID        : {target}\n"
        f"Name            : {name}\n"
        f"Username        : {username}\n"
        f"Tag             : {tier}\n"
        f"TnC Accepted    : {tnc}\n"
        f"Coins           : {coins}\n"
        f"Total Referred  : {total_inv}\n"
        f"Support Topic   : {topic_link}\n"
        f"========================================\n"
        f"Channel Membership:\n{channels_txt}\n"
        f"========================================\n"
        f"Generated: {datetime.now()}\n"
    )

    f = io.BytesIO(file_txt.encode("utf-8"))
    f.name = f"user_{target}_data.txt"
    f.seek(0)

    kb = tp.inline_markup([
        tp.inline_btn("🎁 Gift Coin to this User", callback_data=f"giftcoin_direct_{target}", style=tp.Style.SUCCESS),
        tp.inline_btn("👤 Open Student Profile", callback_data=f"t_open_prof_{target}", style=tp.Style.PRIMARY),
    ])
    doc_caption = tp.message(
        tp.heading(f"🔍 USER DATA — {target}", size=3),
        tp.para("📛 ", tp.bold(str(name)), " | ", tp.code(str(username))),
    )
    await msg.delete()
    await tp.send_document(
        client,
        message.chat.id,
        f,
        doc_caption,
        reply_markup=kb,
        message_thread_id=getattr(message, "message_thread_id", None),
        reply_parameters=pyrogram.types.ReplyParameters(message_id=message.id) if getattr(message, "id", None) else None,
    )


async def cmd_set_welcome(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if len(args) < 2:
        return
    DB.setdefault("CUSTOM_WELCOMES", {})[int(args[0])] = " ".join(args[1:])
    await save_data_async()
    await message.reply_text("  Welcome Set.")


async def cmd_set_testbot(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args:
        return
    DB["TEST_BOT_LINK"] = args[0]
    await save_data_async()
    await message.reply_text("  Test bot link updated.")


async def cmd_set_vip_materials(client: Client, message: Message):
    """Usage: /setvipmaterials <link> — VIP-only 'VIP Course Materials' button ka target set karta hai."""
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if not args:
        return await message.reply_text("Usage: /setvipmaterials <link>")
    DB["VIP_MATERIALS_LINK"] = args[0]
    await save_data_async()
    await message.reply_text("  👑 VIP Materials link updated.")


async def cmd_set_vip_sticker(client: Client, message: Message):
    """Reply to a sticker/animation with /setvipsticker — VIPs ko is par set treat milega har milestone/unlock par."""
    if not is_admin_msg(message):
        return
    if not message.reply_to_message or not (message.reply_to_message.sticker or message.reply_to_message.animation):
        return await message.reply_text("Kisi sticker ya GIF ko reply karke /setvipsticker bhejein.")
    file_id = (
        message.reply_to_message.sticker.file_id
        if message.reply_to_message.sticker
        else message.reply_to_message.animation.file_id
    )
    DB["VIP_STICKER_ID"] = file_id
    DB["VIP_STICKER_TYPE"] = "sticker" if message.reply_to_message.sticker else "animation"
    await save_data_async()
    await message.reply_text("  👑 VIP treat sticker/GIF set ho gaya.")


async def cmd_kick_user(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if len(args) < 2:
        return await message.reply_text("Usage: /kick <user_id> <batch_id>", parse_mode=ParseMode.MARKDOWN)
    try:
        uid, bid = int(args[0]), int(args[1])
    except ValueError:
        return await message.reply_text("❌ Error: Valid User ID aur Batch ID bhejein.", parse_mode=ParseMode.MARKDOWN)
    try:
        await client.ban_chat_member(bid, uid)
        await client.unban_chat_member(bid, uid)
        user_key = uid if uid in DB["USER_DATA"] else (str(uid) if str(uid) in DB["USER_DATA"] else None)
        if user_key and str(bid) in DB["USER_DATA"].get(user_key, {}).get("demos", {}):
            del DB["USER_DATA"][user_key]["demos"][str(bid)]
            await save_data_async()
        await message.reply_text(f"✅ User `{uid}` kicked from batch `{bid}`.", parse_mode=ParseMode.MARKDOWN)
    except Exception as e:
        await message.reply_text(f"❌ Kick failed: {e}")


async def cmd_stats(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    total_users = len(DB.get("USER_DATA", {}))
    free_cnt = len(DB.get("FREE_CHANNELS", {}))
    paid_cnt = len(DB.get("PAID_CHANNELS", {}))
    special_cnt = len(DB.get("SPECIAL_CHANNELS", {}))
    blocked_cnt = len(DB.get("BLOCKED_USERS", []))
    testers_cnt = len(DB.get("TESTER_IDS", []))

    stats_card = tp.card(
        "📊 System Telemetry & Live Statistics",
        subtitle="TelePyro+ Live Operations Summary",
        blocks=[
            tp.bento_grid(
                ("👥 Total Registered Students", str(total_users)),
                [
                    ("🆓 Free Batches", str(free_cnt)),
                    ("💎 Paid Batches", str(paid_cnt)),
                    ("✨ Special Batches", str(special_cnt)),
                    ("🚫 Blocked Users", str(blocked_cnt)),
                ],
                columns=2,
            ),
            tp.kv_table(
                {
                    "Storage": "MongoDB ☁️" if MONGO_URL else "Local JSON 💾",
                    "Maintenance Mode": tp.badge("ON", "danger") if DB.get("MAINTENANCE_MODE", False) else tp.badge("LIVE", "live"),
                    "New User Entry": tp.badge("LOCKED", "warn") if not DB.get("NEW_USERS_ALLOWED", True) else tp.badge("OPEN", "ok"),
                    "Free / Paid Lock": f"{'🔒' if DB.get('FREE_LOCKED') else '🔓'} / {'🔒' if DB.get('PAID_LOCKED') else '🔓'}",
                    "Test Bot / Testers": f"{'🔒' if DB.get('TEST_BOT_LOCKED') else '🔓'} ({testers_cnt} testers)",
                },
            ),
        ],
        buttons_rows=tp.button_grid(
            [
                tp.btn("⚙️ Owner Terminal", "dash_home", style=tp.Style.PRIMARY),
                tp.btn("🔒 Security & Locks", "dash_locks", style=tp.Style.SUCCESS),
            ],
            cols=2,
        ),
    )
    await send_card_reply(client, message, stats_card)


async def cmd_tempmsg(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    args = get_args(message)
    if len(args) < 2 or not args[0].isdigit():
        return await send_card_reply(
            client,
            message,
            tp.card(
                "⏱️ Self-Destruct Message Studio",
                blocks=[
                    tp.callout("Usage: /tempmsg <seconds> <message text>", kind="info"),
                    tp.para("Example: ", tp.code("/tempmsg 30 Flash notice disappears in 30 seconds!")),
                ],
            ),
        )
    secs = max(5, min(3600, int(args[0])))
    content = (message.text or "").split(None, 2)[2]
    thread_id = getattr(message, "message_thread_id", None)
    temp_card = tp.card(
        "⏱️ Flash / Self-Destruct Notice",
        blocks=[
            tp.callout(content, kind="warn"),
            tp.kv_table({"Auto-Deletes": tp.countdown(timedelta(seconds=secs)), "Duration": f"{secs}s"}),
        ],
    )
    expired_card = tp.card(
        "💨 Temporary Notice Expired",
        blocks=[tp.callout(f"This {secs}s temporary notice has expired.", kind="info")],
    )
    temp_kw = {"message_thread_id": int(thread_id)} if thread_id else {}
    await tp.send_temp(
        client,
        message.chat.id,
        temp_card,
        ttl=float(secs),
        on_expire="edit",
        expired_msg=expired_card,
        **temp_kw,
    )


async def cmd_cancel(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    if uid in BROADCAST_STATE:
        del BROADCAST_STATE[uid]
    if uid in ADMIN_WIZARD:
        del ADMIN_WIZARD[uid]
    await message.reply_text("  Cancelled")


async def cmd_lockdown(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    DB["NEW_USERS_ALLOWED"] = not DB.get("NEW_USERS_ALLOWED", True)
    await save_data_async()
    msg = await message.reply_text(
        "  **Lockdown Lifted!**" if DB["NEW_USERS_ALLOWED"] else "  **Lockdown Enabled!**",
        parse_mode=ParseMode.MARKDOWN,
    )
    await schedule_delete(client, msg)


async def cmd_lockfree(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    DB["FREE_LOCKED"] = not DB.get("FREE_LOCKED", False)
    await save_data_async()
    await message.reply_text(
        "Free Batches **LOCKED  **." if DB["FREE_LOCKED"] else "Free Batches **UNLOCKED  **.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_locktestbot(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    DB["TEST_BOT_LOCKED"] = not DB.get("TEST_BOT_LOCKED", False)
    await save_data_async()
    await message.reply_text(
        "Test Bot **LOCKED  **." if DB["TEST_BOT_LOCKED"] else "Test Bot **UNLOCKED  **.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_clear(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    session_string = DB.get("USERBOT_SESSION")
    if not session_string or not API_ID:
        return await message.reply_text(
            "  **Userbot Not Logged In!** Dashboard se login karein.",
            parse_mode=ParseMode.MARKDOWN,
        )
    msg = await message.reply_text("  **Super Exit /clear Start...**", parse_mode=ParseMode.MARKDOWN)
    userbot = Client(
        "clear_bot",
        api_id=API_ID,
        api_hash=API_HASH,
        session_string=session_string,
        in_memory=True,
    )
    try:
        await userbot.start()
        await msg.edit_text(
            "  **Userbot Syncing...**\nSaare chats ko memory me load kar raha hu...",
            parse_mode=ParseMode.MARKDOWN,
        )
        async for _ in userbot.get_dialogs():
            pass
        await msg.edit_text(
            "  **Super Exit /clear Start...**\nSync complete! Ab removing process chalu hai...",
            parse_mode=ParseMode.MARKDOWN,
        )
        all_channels = (
            list(DB.get("FREE_CHANNELS", {}).keys())
            + list(DB.get("PAID_CHANNELS", {}).keys())
            + list(DB.get("SPECIAL_CHANNELS", {}).keys())
        )
        removed_count = checked_users = safe_users = 0
        membership_memo = {}
        for bid in all_channels:
            try:
                async for member in userbot.get_chat_members(int(bid)):
                    uid = member.user.id
                    checked_users += 1
                    if uid != OWNER_ID and not member.user.is_bot:
                        if uid not in membership_memo:
                            try:
                                await userbot.get_chat_member(int(MANDATORY_CHANNEL_ID), uid)
                                membership_memo[uid] = True
                            except Exception:
                                membership_memo[uid] = False

                        is_in_main = membership_memo[uid]
                        if is_in_main:
                            safe_users += 1
                        else:
                            try:
                                await client.ban_chat_member(int(bid), uid)
                                await client.unban_chat_member(int(bid), uid)
                                removed_count += 1
                                await asyncio.sleep(1.0)
                            except Exception:
                                pass
                    await asyncio.sleep(0.05)
            except Exception:
                pass
        await userbot.stop()
        await msg.edit_text(
            f"  **/clear Process Pura Hua!**\n\nChecked: `{checked_users}`\nSafe: `{safe_users}`\nRemoved: `{removed_count}`",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        await msg.edit_text(f"  Error: `{e}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_maintenance(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    DB["MAINTENANCE_MODE"] = not DB.get("MAINTENANCE_MODE", False)
    await save_data_async()
    testers_count = len(DB.get("TESTER_IDS", []))
    is_on = DB["MAINTENANCE_MODE"]

    btns = [tp.btn("🔒 Security & Locks", "dash_locks", style=tp.Style.PRIMARY)]
    if is_owner_msg(message):
        btns.append(tp.btn(f"🧪 Test Users ({testers_count})", "sec_testers", style=tp.Style.SUCCESS))

    maint_card = tp.card(
        "🛠️ Maintenance Mode Control",
        blocks=[
            tp.callout(
                "Sabhi regular users ko har Button, Command & Text par 'Bot is under maintenance' alert milega. "
                "Owner, Admins aur Test Users bina rukawat testing kar sakte hain."
                if is_on
                else "Bot ab sabhi users ke liye wapas LIVE aur operational ho gaya hai!",
                title="Maintenance Mode ENABLED" if is_on else "Maintenance Mode DISABLED",
                kind="danger" if is_on else "success",
            ),
            tp.kv_table(
                {
                    "Current State": tp.badge("ON", "danger") if is_on else tp.badge("LIVE", "live"),
                    "Authorized Testers": f"{testers_count} user(s)",
                },
            ),
        ],
        buttons_rows=tp.button_grid(btns, cols=2),
    )
    msg = await send_card_reply(client, message, maint_card)
    await schedule_delete(client, msg, delay=180)


async def auto_backup_db(client: Client):
    if LOG_CHANNEL_ID and os.path.exists(DATA_FILE):
        try:
            await client.send_document(
                int(LOG_CHANNEL_ID), document=DATA_FILE, caption="  Auto Backup"
            )
        except Exception:
            pass


