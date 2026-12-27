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
import random
import config
from config import *
import telepyro_plus as tp
import pyrogram
from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ChatAction, ChatMemberStatus, ChatType, ParseMode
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


class HumanForwardPacer:
    """
    Simulates human behavior for forwarding, copying, and caption editing.
    Prevents Telegram MTProto anti-spam bans and FloodWait by:
    1. Introducing Gaussian/randomized micro-delays between operations.
    2. Inserting realistic human pauses (burst breaks) every 10-18 messages.
    3. Simulating sporadic ChatActions (typing/uploading).
    4. Providing a safety buffer on FloodWait recovery.
    """
    def __init__(
        self,
        min_delay: float = None,
        max_delay: float = None,
        burst_min: int = None,
        burst_max: int = None
    ):
        self.min_delay = min_delay if min_delay is not None else getattr(config, "HUMAN_FORWARD_MIN_DELAY", 2.4)
        self.max_delay = max_delay if max_delay is not None else getattr(config, "HUMAN_FORWARD_MAX_DELAY", 4.8)
        self.burst_min = burst_min if burst_min is not None else getattr(config, "HUMAN_BURST_MIN", 10)
        self.burst_max = burst_max if burst_max is not None else getattr(config, "HUMAN_BURST_MAX", 18)
        self.msg_count_since_burst = 0
        self.total_processed = 0
        self.next_burst_threshold = random.randint(self.burst_min, self.burst_max)

    async def pace(self, client: Client = None, chat_id: int = None, is_media: bool = True):
        self.total_processed += 1
        self.msg_count_since_burst += 1

        # 1. Base human delay with random variance
        if is_media:
            delay = random.uniform(self.min_delay, self.max_delay)
        else:
            delay = random.uniform(max(1.8, self.min_delay * 0.75), self.max_delay * 0.85)

        # 2. Simulate ChatAction occasionally (every 3 to 6 messages)
        if client and chat_id and (self.total_processed % random.randint(3, 6) == 0):
            try:
                action = ChatAction.UPLOAD_DOCUMENT if is_media else ChatAction.TYPING
                await client.send_chat_action(chat_id, action)
            except Exception:
                pass

        await asyncio.sleep(delay)

        # 3. Check for human burst pause (e.g. user took a sip of water, scrolled feed)
        if self.msg_count_since_burst >= self.next_burst_threshold:
            self.msg_count_since_burst = 0
            self.next_burst_threshold = random.randint(self.burst_min, self.burst_max)
            
            # Every 50 total messages, take a milestone human break
            if self.total_processed % 50 < self.burst_max and self.total_processed >= 50:
                rest_pause = random.uniform(18.0, 32.0)
                logger.info(f"[HumanPacer] Milestone pause: {rest_pause:.1f}s after {self.total_processed} items")
            else:
                rest_pause = random.uniform(7.0, 14.0)
                logger.info(f"[HumanPacer] Burst human pause: {rest_pause:.1f}s")
            
            await asyncio.sleep(rest_pause)

    @staticmethod
    async def handle_flood_wait(fw_seconds: int, progress_msg: Message = None, task_name: str = "Forwarding"):
        safe_wait = int(fw_seconds) + random.randint(3, 7)
        logger.warning(f"[HumanPacer] FloodWait hit: {fw_seconds}s. Safe human backoff: {safe_wait}s.")
        if progress_msg and getattr(progress_msg, "_client", None) and getattr(progress_msg, "chat", None):
            try:
                flood_card = tp.alert_card(
                    f"Telegram Anti-Flood ({task_name})",
                    f"Telegram ne rate-limit ({fw_seconds}s) lagaya hai. Account ban se bachane ke liye bot {safe_wait}s cooldown me hai; uske baad auto-resume ho jayega.",
                    level="warn",
                    ends_at=timedelta(seconds=safe_wait),
                )
                await tp.safe_edit(progress_msg._client, progress_msg.chat.id, progress_msg.id, flood_card)
            except Exception:
                pass
        await asyncio.sleep(safe_wait)


async def cmd_userbotphone(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    uid = message.from_user.id
    if not API_ID or API_ID == 0:
        return await message.reply_text(
            "⚠️ **API_ID Missing!** Kripya Cloud Dashboard me API_ID theek karein.",
            parse_mode=ParseMode.MARKDOWN,
        )
    
    # FIX: Don't cut the first part if it's not a command
    text = message.text or ""
    raw_phone = text.split(" ", 1)[-1] if text.startswith("/") else text
    phone = raw_phone.replace(" ", "").replace("-", "").strip()
    if not phone.startswith("+"):
        if len(phone) == 10 and phone.isdigit():
            phone = f"+91{phone}"
        else:
            phone = f"+{phone}"
    
    msg = await message.reply_text("⏳ OTP request bhej raha hu, kripya wait karein...")
    temp_client = Client("temp_login", api_id=API_ID, api_hash=API_HASH, in_memory=True)
    await temp_client.connect()
    try:
        sent_code = await temp_client.send_code(phone)
        if not hasattr(client, "user_data_store"):
            client.user_data_store = {}
        client.user_data_store["login_client"] = temp_client
        client.user_data_store["login_phone"] = phone
        client.user_data_store["phone_code_hash"] = sent_code.phone_code_hash
        ADMIN_WIZARD[uid] = {"step": "call_cmd_userbototp"}

        code_type_str = str(getattr(sent_code, "type", "")).upper()
        if "APP" in code_type_str:
            dest_header = "📱 OTP Delivered: Telegram App Ke Andar"
            dest_detail = (
                "⚠️ **IMPORTANT (Kripya Dhyan Se Padhein):**\n"
                "Telegram ne aapke SIM card par normal SMS **NAHI** bheja hai!\n\n"
                "👉 Telegram login code aapke **Telegram App** ke chat list me sabse upar **'Telegram' (Official Service Notifications / 777000)** wali chat me bheja hai.\n\n"
                "Kripya apna Telegram app open karein, 'Telegram' chat me aaya hua 5-digit code yahan space lagakar bhejein."
            )
        elif "SMS" in code_type_str:
            dest_header = "📩 OTP Delivered: Mobile SMS Inbox"
            dest_detail = "Telegram ne aapke mobile number par SMS ke dwara code bhej diya hai. SMS inbox check karein."
        elif "CALL" in code_type_str:
            dest_header = "📞 OTP Delivery: Phone Call"
            dest_detail = "Telegram aapko phone call karke code batayega."
        else:
            dest_header = "🔔 OTP Request Sent"
            dest_detail = "Apna **Telegram App** (official 'Telegram' chat) aur **SMS Inbox** dono check karein."

        otp_card = tp.card(
            f"✅ {dest_header}",
            blocks=[
                tp.kv_table({"Phone Number": str(phone)}, code_values=True),
                tp.callout(dest_detail.replace("**", ""), kind="info"),
                tp.para(tp.bold("Format: "), "OTP space lagakar likhein (Example: ", tp.code("1 2 3 4 5"), ")"),
            ],
            buttons_rows=[
                tp.buttons(tp.btn("📩 Resend via SMS (SMS me mangwayein)", "userbot_resend_sms", style=tp.Style.PRIMARY)),
                tp.buttons(tp.btn("❌ Cancel Login", "userbot_details", style=tp.Style.DANGER)),
            ],
        )
        await tp.safe_edit(client, msg.chat.id, msg.id, otp_card)
    except Exception as e:
        await temp_client.disconnect()
        await msg.edit_text(f"❌ Error: `{e}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_userbototp(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    uid = message.from_user.id
    
    # FIX: Safely extract OTP without losing the first digit
    text = message.text or ""
    raw_otp = text.split(" ", 1)[-1] if text.startswith("/") else text
    otp = raw_otp.replace(" ", "").replace("-", "").strip()
    
    user_store = getattr(client, "user_data_store", {})
    phone = user_store.get("login_phone")
    phone_code_hash = user_store.get("phone_code_hash")
    temp_client = user_store.get("login_client")
    
    if not phone or not phone_code_hash or not temp_client:
        return await message.reply_text("⚠️ Session expire ho gaya. Kripya wapas login par click karein.")
    
    msg = await message.reply_text("⏳ OTP Verify kar raha hu...")
    try:
        await temp_client.sign_in(phone, phone_code_hash, otp)
        session_string = await temp_client.export_session_string()
        from config import DB, save_data_async # Ensure safe import
        DB["USERBOT_SESSION"] = session_string
        DB["USERBOT_PHONE"] = phone
        await save_data_async()
        await temp_client.disconnect()
        user_store.pop("login_client", None)
        user_store.pop("login_phone", None)
        user_store.pop("phone_code_hash", None)
        await msg.edit_text(
            "🎉 **LOGIN SUCCESSFUL!**\n\nBina 2FA ke Session Database me save ho gaya hai.",
            parse_mode=ParseMode.MARKDOWN,
        )
    except SessionPasswordNeeded:
        ADMIN_WIZARD[uid] = {"step": "call_cmd_userbotpass"}
        await msg.edit_text(
            "🔒 **2-Step Verification Detected!**\n\nIs account me 2FA on hai. Kripya apna **2FA Password** type karein:",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        await temp_client.disconnect()
        user_store.pop("login_client", None)
        await msg.edit_text(f"❌ OTP Error: `{e}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_userbotpass(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    uid = message.from_user.id
    
    # FIX: Don't lose the first word of the password if it has spaces
    text = message.text or ""
    password = text.split(" ", 1)[-1] if text.startswith("/") else text
    password = password.strip()
    
    user_store = getattr(client, "user_data_store", {})
    phone = user_store.get("login_phone")
    temp_client = user_store.get("login_client")
    
    if not phone or not temp_client:
        return await message.reply_text("⚠️ Session expire ho gaya. Kripya wapas login par click karein.")
    
    msg = await message.reply_text("⏳ Password check kar raha hu...")
    try:
        await temp_client.check_password(password)
        session_string = await temp_client.export_session_string()
        from config import DB, save_data_async
        DB["USERBOT_SESSION"] = session_string
        DB["USERBOT_PHONE"] = phone
        await save_data_async()
        await temp_client.disconnect()
        user_store.pop("login_client", None)
        user_store.pop("login_phone", None)
        await msg.edit_text(
            "🎉 **LOGIN SUCCESSFUL!**\n\n2FA Password verified. Session save ho gaya hai.",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        await temp_client.disconnect()
        user_store.pop("login_client", None)
        await msg.edit_text(f"❌ Password Error: `{e}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_userbotsession(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    if not API_ID or API_ID == 0:
        return await message.reply_text(
            "⚠️ **API_ID Missing!** Kripya Cloud Dashboard me API_ID theek karein.",
            parse_mode=ParseMode.MARKDOWN,
        )
    text = (message.text or "").strip()
    session_string = text.split(" ", 1)[-1] if text.startswith("/") else text
    session_string = session_string.strip()
    if not session_string or len(session_string) < 30:
        return await message.reply_text("❌ **Invalid Session String.** Kripya valid Pyrogram Session String bhejein.")
    
    msg = await message.reply_text("⏳ Session string verify kar raha hu...")
    temp_client = Client("verify_session", api_id=API_ID, api_hash=API_HASH, session_string=session_string, in_memory=True)
    try:
        await temp_client.start()
        me = await temp_client.get_me()
        phone = me.phone_number or "Hidden"
        await temp_client.stop()
        
        from config import DB, save_data_async
        DB["USERBOT_SESSION"] = session_string
        DB["USERBOT_PHONE"] = f"+{phone}" if not str(phone).startswith("+") else str(phone)
        await save_data_async()
        
        await msg.edit_text(
            f"🎉 **USERBOT LOGIN SUCCESSFUL!**\n\n"
            f"👤 **Account:** {me.first_name} (@{me.username or 'None'})\n"
            f"🆔 **User ID:** `{me.id}`\n"
            f"📞 **Phone:** `{DB['USERBOT_PHONE']}`\n\n"
            f"✅ Session Database me save ho gaya hai. Ab aap userbot mass cleanup features use kar sakte hain!",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception as e:
        await msg.edit_text(f"❌ **Invalid Session String:** `{e}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_del_msg(client: Client, message: Message):
    if not is_admin_msg(message):
        return

    # Mode 1: Reply to a specific message to delete it (and its bridged support topic message)
    if message.reply_to_message:
        key = (message.chat.id, message.reply_to_message.id)
        if key in MESSAGE_MAP:
            tc, tm = MESSAGE_MAP[key]
            try:
                await client.delete_messages(tc, tm)
                del MESSAGE_MAP[key]
                if (tc, tm) in MESSAGE_MAP:
                    del MESSAGE_MAP[(tc, tm)]
            except Exception:
                pass
        try:
            await client.delete_messages(message.chat.id, [message.reply_to_message.id, message.id])
        except Exception as e:
            logger.error(f"Delete failed: {e}")
            msg = await message.reply_text(f"  Delete failed: {e}")
            await schedule_delete(client, msg)
        return

    # Mode 2: Official Telegram Batch Delete /del <N> (up to 100 messages at once)
    args = get_args(message)
    if args and args[0].isdigit():
        count = min(int(args[0]), 100)
        msg_ids = [message.id]
        try:
            async for m in client.get_chat_history(message.chat.id, limit=count, offset_id=message.id):
                msg_ids.append(m.id)
            await client.delete_messages(message.chat.id, msg_ids)
        except Exception as e:
            logger.error(f"Bulk delete error: {e}")


async def cmd_superfwd_start(client: Client, message: Message):
    source_id = message.text.strip()
    uid = message.from_user.id
    ADMIN_WIZARD[uid] = {"step": "superfwd_target", "source": source_id}
    await message.reply_text(
        f"✅ Source ID `{source_id}` saved.\n\n"
        "**Step 2/7:** Kahan forward karna hai? Us **Target Group/Channel ID** ko bhejein (e.g. `-10087654321`):",
        parse_mode=ParseMode.MARKDOWN
    )


async def run_advanced_caption_changer(bot_client: Client, message: Message, channel_id_str: str, start_msg_id: int, end_msg_id: int, mode: str, data_text: str):
    uid = message.from_user.id
    if not hasattr(bot_client, "cancel_tasks"): bot_client.cancel_tasks = set()
    bot_client.cancel_tasks.discard(uid)
    
    cancel_row = tp.buttons(tp.btn("🛑 Cancel Task", f"cancel_task_{uid}", style=tp.Style.DANGER))

    try:
        channel_id = int(channel_id_str)
    except ValueError:
        return await message.reply_text("❌ Error: Channel ID number me nahi hai.")

    session_string = DB.get("USERBOT_SESSION")
    if not session_string or not API_ID:
        return await message.reply_text("❌ **Userbot Not Logged In!** Dashboard se login karein.", parse_mode=ParseMode.MARKDOWN)

    msg = await send_card_reply(
        bot_client,
        message,
        tp.card(
            "📝 Advanced Caption Changer",
            blocks=[tp.callout(f"Fetching messages super-fast from {start_msg_id} to {end_msg_id}...", kind="info")],
            buttons_rows=[cancel_row],
        ),
    )
    userbot = Client("advcap_bot", api_id=API_ID, api_hash=API_HASH, session_string=session_string, in_memory=True)
    
    try:
        await userbot.start()
        min_id = min(start_msg_id, end_msg_id)
        max_id = max(start_msg_id, end_msg_id)
        message_ids = list(range(min_id, max_id + 1))
        all_messages = []

        # Super-Fast Chunking (Avoids GetHistory FloodWait completely)
        for i in range(0, len(message_ids), 200):
            if uid in bot_client.cancel_tasks: break
            chunk = message_ids[i:i+200]
            try:
                msgs = await userbot.get_messages(channel_id, chunk)
                for m in msgs:
                    if m and not getattr(m, "empty", False):
                        all_messages.append(m)
                await asyncio.sleep(0.5)
            except Exception:
                pass
        
        if uid in bot_client.cancel_tasks:
            await userbot.stop()
            return await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("🛑 Task Cancelled!", blocks=[tp.callout("Stopped during message fetch.", kind="warn")]))

        total_msgs = len(all_messages)
        if total_msgs == 0:
            await userbot.stop()
            return await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("❌ Empty Range", blocks=[tp.callout(f"Range {min_id} - {max_id} me koi message nahi mila.", kind="danger")]))

        await tp.safe_edit(
            bot_client,
            msg.chat.id,
            msg.id,
            tp.card(
                "📝 Advanced Caption Changer",
                blocks=[
                    tp.kv_table({"Loaded Messages": str(total_msgs), "Speed Mode": "Human Safe Mode"}, code_values=True),
                    tp.meter("Progress", 0),
                ],
                buttons_rows=[cancel_row],
            ),
        )
        
        edited_count = 0
        checked_count = 0
        pacer = HumanForwardPacer(min_delay=2.0, max_delay=4.2, burst_min=12, burst_max=20)

        for m in all_messages:
            if uid in bot_client.cancel_tasks:
                await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("🛑 Task Stopped by User!", blocks=[tp.kv_table({"Edited Before Stop": str(edited_count)}, code_values=True)]))
                break

            checked_count += 1
            if m.caption or mode == "1":
                old_cap = m.caption or ""
                new_cap = old_cap
                
                if mode == "1":   # Full Replace
                    new_cap = data_text
                elif mode == "2": # Word Replace
                    if "|" in data_text:
                        old_word, new_word = data_text.split("|", 1)
                        new_cap = old_cap.replace(old_word.strip(), new_word.strip())
                elif mode == "3": # Remove Word
                    new_cap = old_cap.replace(data_text, "").strip()
                elif mode == "4": # Add Prefix
                    new_cap = f"{data_text}\n\n{old_cap}"
                elif mode == "5": # Add Suffix
                    new_cap = f"{old_cap}\n\n{data_text}"
                elif mode == "6": # Smart Auto Format
                    new_cap = smart_format_caption(old_cap)
                elif mode == "7": # Multi Replace & Delete
                    rules = data_text.split(",")
                    for rule in rules:
                        if "|" in rule:
                            old_w, new_w = rule.split("|", 1)
                            new_cap = new_cap.replace(old_w.strip(), new_w.strip())
                    new_cap = new_cap.strip()
                
                if new_cap != old_cap:
                    try:
                        await userbot.edit_message_caption(chat_id=channel_id, message_id=m.id, caption=new_cap)
                        edited_count += 1
                        await pacer.pace(client=userbot, chat_id=channel_id, is_media=True)
                    except FloodWait as fw:
                        await pacer.handle_flood_wait(fw.value, progress_msg=msg, task_name="Caption Changer")
                        try:
                            await userbot.edit_message_caption(chat_id=channel_id, message_id=m.id, caption=new_cap)
                            edited_count += 1
                            await pacer.pace(client=userbot, chat_id=channel_id, is_media=True)
                        except Exception:
                            pass
                    except Exception:
                        await asyncio.sleep(random.uniform(1.5, 3.0))
                        
            if checked_count % 30 == 0:
                try:
                    pct = min(100, int((checked_count / max(1, total_msgs)) * 100))
                    prog_card = tp.card(
                        "⏳ Advanced Changer Running...",
                        blocks=[
                            tp.kv_table(
                                {"Mode Selected": str(mode), "Scanned": f"{checked_count}/{total_msgs}", "Edited": str(edited_count)},
                                code_values=True,
                            ),
                            tp.meter("Completion", pct),
                        ],
                        buttons_rows=[cancel_row],
                    )
                    await tp.safe_edit(bot_client, msg.chat.id, msg.id, prog_card)
                except Exception:
                    pass

        await userbot.stop()
        if uid not in bot_client.cancel_tasks:
            done_card = tp.card(
                "🎯 Caption Changer Completed!",
                blocks=[
                    tp.kv_table(
                        {"Range": f"{min_id} to {max_id}", "Total Edited": str(edited_count), "Scanned": str(total_msgs)},
                        code_values=True,
                    ),
                    tp.callout(f"Total {edited_count} captions successfully update ho gaye hain!", kind="success"),
                ],
                buttons_rows=[tp.buttons(tp.btn("🔙 Back to Batches", "dash_batches", style=tp.Style.PRIMARY))],
            )
            await tp.safe_edit(bot_client, msg.chat.id, msg.id, done_card)
    except Exception as err:
        import traceback
        traceback.print_exc()
        await msg.edit_text(f"❌ **Userbot Error:** `{err}`")
        try: await userbot.stop()
        except: pass


async def cmd_advcap_start(client: Client, message: Message):
    channel_id = message.text.strip()
    uid = message.from_user.id
    ADMIN_WIZARD[uid] = {"step": "advcap_start_msg", "channel_id": channel_id}
    await message.reply_text(
        f"✅ Channel ID `{channel_id}` saved.\n\n"
        "**Step 2/5:** Ab batayein kahan se **START** karna hai?\n"
        "Pehli message ka **Message ID** bhejein (Jaise: `1005`):",
        parse_mode=ParseMode.MARKDOWN
    )


def smart_format_caption(text):
    if not text: return text
    import re
    
    # 1. Clean _enc and unwanted spaces
    text = text.replace("_enc", "").replace("  ", " ")
    
    # 2. Remove tags like @Team_JeeX
    text = re.sub(r"@[a-zA-Z0-9_]+", "", text)
    
    # 3. Remove Extracted By line completely
    text = re.sub(r"Extracted By\s*[➤:]\s*.*", "", text, flags=re.IGNORECASE)
    
    # 4. Smart Extraction & Reordering
    if ("File Title :" in text or "Video Title :" in text) and "Batch Name :" in text:
        lines = text.split('\n')
        data_map = {}
        
        for line in lines:
            l_str = line.strip()
            if not l_str: continue
            if l_str.startswith("["): data_map['id'] = l_str
            elif "Title :" in l_str: data_map['title'] = l_str
            elif l_str.startswith("Batch Name"): data_map['batch'] = l_str
            elif l_str.startswith("Topic Name"): data_map['topic'] = l_str
        
        # Extract Subject (Reasoning By Sandeep Sir -> Reasoning)
        subject = ""
        title_val = data_map.get('title', '')
        sub_match = re.search(r":\s*(.*?)\s+By\s+", title_val, re.IGNORECASE)
        if sub_match:
            subject = f"Subject : {sub_match.group(1).strip()}"
            
        if all(k in data_map for k in ['id', 'title', 'batch', 'topic']):
            new_cap = f"{data_map['id']}\n{data_map['title']}\n{data_map['topic']}\n"
            if subject:
                new_cap += f"{subject}\n"
            new_cap += f"{data_map['batch']}"
            return new_cap.strip()
            
    return text.strip()


async def run_super_forwarder(bot_client: Client, message: Message, source_str: str, dest_str: str, start_msg_id: int, end_msg_id: int, topic_kw: str, remove_words: str, replace_words: str):
    uid = message.from_user.id
    if not hasattr(bot_client, "cancel_tasks"): bot_client.cancel_tasks = set()
    bot_client.cancel_tasks.discard(uid)

    from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from pyrogram.errors import FloodWait
    import asyncio
    import re
    cancel_row = tp.buttons(tp.btn("🛑 Cancel Task", f"cancel_task_{uid}", style=tp.Style.DANGER))

    try:
        source_id = int(source_str)
        dest_id = int(dest_str)
    except ValueError:
        return await message.reply_text("❌ Error: IDs numbers me honi chahiye.")

    from config import DB, API_ID, API_HASH
    session_string = DB.get("USERBOT_SESSION")
    if not session_string or not API_ID:
        return await message.reply_text("❌ **Userbot Not Logged In!** Dashboard se login karein.")

    msg = await send_card_reply(
        bot_client,
        message,
        tp.card(
            "🚀 Super Forwarder",
            blocks=[tp.callout("Step 1: Checking Source & Destination Channel Access...", kind="info")],
            buttons_rows=[cancel_row],
        ),
    )

    from pyrogram import Client as PyroClient
    userbot = PyroClient("superfwd_bot", api_id=API_ID, api_hash=API_HASH, session_string=session_string, in_memory=True)
    
    try:
        await userbot.start()
        
        # STRICT CHANNEL ACCESS CHECK (Jisse pata chalega ki bot add hai ya nahi)
        try:
            await userbot.get_chat(source_id)
        except Exception as e:
            await userbot.stop()
            return await tp.safe_edit(
                bot_client,
                msg.chat.id,
                msg.id,
                tp.card(
                    "❌ Source Access Denied!",
                    blocks=[tp.callout(f"Userbot ko Source Channel ({source_id}) ka access nahi mil raha hai: {e}", kind="danger")],
                ),
            )

        await tp.safe_edit(
            bot_client,
            msg.chat.id,
            msg.id,
            tp.card(
                "🚀 Super Forwarder",
                blocks=[tp.callout("✅ Access Verified! Fetching messages super-fast...", kind="info")],
                buttons_rows=[cancel_row],
            ),
        )

        min_id = min(start_msg_id, end_msg_id)
        max_id = max(start_msg_id, end_msg_id)
        message_ids = list(range(min_id, max_id + 1))
        all_messages = []
        
        # Super-Fast Fetching with List Check
        for i in range(0, len(message_ids), 200):
            if uid in bot_client.cancel_tasks: break
            chunk = message_ids[i:i+200]
            try:
                msgs = await userbot.get_messages(source_id, chunk)
                if not isinstance(msgs, list): 
                    msgs = [msgs]
                for m in msgs:
                    if m and not getattr(m, "empty", False):
                        all_messages.append(m)
                await asyncio.sleep(0.5)
            except Exception as e:
                print(f"Fetch Error: {e}")

        if uid in bot_client.cancel_tasks:
            await userbot.stop()
            return await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("🛑 Task Cancelled!", blocks=[tp.callout("Task cancelled by user.", kind="warn")]))

        total_msgs = len(all_messages)
        if total_msgs == 0:
            await userbot.stop()
            return await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("❌ Empty Range", blocks=[tp.callout(f"ID {min_id} se {max_id} tak koi media nahi mila.", kind="danger")]))

        await tp.safe_edit(
            bot_client,
            msg.chat.id,
            msg.id,
            tp.card(
                "🚀 Super Forwarder Running",
                blocks=[
                    tp.kv_table({"Loaded Messages": str(total_msgs), "Step": "2/2 Modifying & Forwarding"}, code_values=True),
                    tp.meter("Progress", 0),
                ],
                buttons_rows=[cancel_row],
            ),
        )
        
        created_topics = {} 
        forwarded_count = 0
        checked_count = 0
        pacer = HumanForwardPacer(min_delay=2.5, max_delay=5.0, burst_min=10, burst_max=18)

        # /s ki jagah ab 0 (Zero) par skip hoga
        rem_list = [w.strip() for w in remove_words.split(",") if w.strip()] if remove_words != "0" else []
        rep_list = []
        if replace_words != "0":
            for r in replace_words.split(","):
                if "|" in r:
                    old_w, new_w = r.split("|", 1)
                    rep_list.append((old_w.strip(), new_w.strip()))

        for m in all_messages:
            if uid in bot_client.cancel_tasks:
                await tp.safe_edit(bot_client, msg.chat.id, msg.id, tp.card("🛑 Task Stopped by User!", blocks=[tp.kv_table({"Forwarded Before Stop": str(forwarded_count)}, code_values=True)]))
                break

            checked_count += 1
            if not (m.video or m.document):
                continue

            new_cap = m.caption or ""
            
            for w in rem_list:
                new_cap = new_cap.replace(w, "")
            
            for old_w, new_w in rep_list:
                new_cap = new_cap.replace(old_w, new_w)

            new_cap = new_cap.strip()
            topic_id = None
            
            # /s ki jagah ab 0 par skip hoga
            if topic_kw != "0":
                pattern = fr"{re.escape(topic_kw)}\s*:\s*(.*?)(?=\s+Batch:|\n|$)"
                t_match = re.search(pattern, new_cap, re.IGNORECASE)
                
                if t_match:
                    raw_topic_name = t_match.group(1).strip()
                    topic_key = raw_topic_name.lower() 
                    
                    if topic_key not in created_topics:
                        await asyncio.sleep(random.uniform(1.8, 3.5))
                        new_topic_id = await safe_create_forum_topic(bot_client, dest_id, raw_topic_name)
                        if not new_topic_id:
                            new_topic_id = await safe_create_forum_topic(userbot, dest_id, raw_topic_name)
                        if new_topic_id:
                            created_topics[topic_key] = new_topic_id
                            await asyncio.sleep(random.uniform(2.0, 3.5))
                    topic_id = created_topics.get(topic_key)
                
            try:
                await userbot.copy_message(
                    chat_id=dest_id, 
                    from_chat_id=source_id, 
                    message_id=m.id, 
                    message_thread_id=topic_id,
                    caption=new_cap
                )
                forwarded_count += 1
                await pacer.pace(client=userbot, chat_id=dest_id, is_media=True)
            except FloodWait as fw:
                await pacer.handle_flood_wait(fw.value, progress_msg=msg, task_name="Super Forwarder")
                try:
                    await userbot.copy_message(chat_id=dest_id, from_chat_id=source_id, message_id=m.id, message_thread_id=topic_id, caption=new_cap)
                    forwarded_count += 1
                    await pacer.pace(client=userbot, chat_id=dest_id, is_media=True)
                except Exception:
                    pass
            except Exception:
                await asyncio.sleep(random.uniform(1.5, 3.0))
            
            if checked_count % 30 == 0:
                try:
                    topics_made = len(created_topics) if topic_kw != "0" else 0
                    pct = min(100, int((checked_count / max(1, total_msgs)) * 100))
                    sf_card = tp.card(
                        "⏳ Super Forwarder Running...",
                        blocks=[
                            tp.kv_table(
                                {"Topics Created": str(topics_made), "Scanned": f"{checked_count}/{total_msgs}", "Forwarded": str(forwarded_count)},
                                code_values=True,
                            ),
                            tp.meter("Progress", pct),
                        ],
                        buttons_rows=[cancel_row],
                    )
                    await tp.safe_edit(bot_client, msg.chat.id, msg.id, sf_card)
                except Exception:
                    pass

        await userbot.stop()
        if uid not in bot_client.cancel_tasks:
            done_sf_card = tp.card(
                "🎯 Super Forwarder Completed!",
                blocks=[
                    tp.kv_table(
                        {"Topics Built": str(len(created_topics) if topic_kw != "0" else 0), "Total Forwarded": str(forwarded_count)},
                        code_values=True,
                    ),
                    tp.callout("All media & edited captions safely forwarded!", kind="success"),
                ],
                buttons_rows=[tp.buttons(tp.btn("🔙 Back to Batches", "dash_batches", style=tp.Style.PRIMARY))],
            )
            await tp.safe_edit(bot_client, msg.chat.id, msg.id, done_sf_card)
    except Exception as err:
        import traceback
        traceback.print_exc()
        await msg.edit_text(f"❌ **Userbot Error:** `{err}`")
        try: await userbot.stop()
        except: pass


async def run_topic_arrangement_engine(
    bot_client: Client,
    message: Message,
    source_str: str,
    dest_str: str,
    topic_tag: str = "Topic:",
    start_msg_id: int = 1,
    end_msg_id: int = 0,
    clean_caption: bool = False
):
    uid = message.from_user.id
    if not hasattr(bot_client, "cancel_tasks"):
        bot_client.cancel_tasks = set()
    bot_client.cancel_tasks.discard(uid)

    from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from pyrogram.errors import FloodWait
    from pyrogram import Client as PyroClient
    from config import DB, API_ID, API_HASH, safe_create_forum_topic
    import asyncio
    import re
    import time

    cancel_row = tp.buttons(tp.btn("🛑 Cancel Task", f"cancel_task_{uid}", style=tp.Style.DANGER))

    try:
        source_id = int(source_str)
        dest_id = int(dest_str)
    except ValueError:
        return await message.reply_text("❌ Error: IDs numeric honi chahiye (e.g. `-100...`).")

    session_string = DB.get("USERBOT_SESSION") or getattr(config, "SESSION_STRING", None)
    if not session_string or not API_ID:
        return await message.reply_text("❌ **Userbot Not Logged In!** Dashboard se pehle Userbot session connect karein.")

    progress_msg = await send_card_reply(
        bot_client,
        message,
        tp.card(
            "🗂️ Topic Arrangement Engine",
            blocks=[tp.callout("Step 1/3: Userbot Engine starting & verifying channel access...", kind="info")],
            buttons_rows=[cancel_row],
        ),
    )

    userbot = PyroClient(
        f"topicarr_{uid}_{int(time.time())}",
        api_id=API_ID,
        api_hash=API_HASH,
        session_string=session_string,
        in_memory=True
    )

    try:
        await userbot.start()

        # 1. Access Check for Source Channel
        try:
            source_chat = await userbot.get_chat(source_id)
            source_title = source_chat.title or str(source_id)
        except Exception as e:
            await userbot.stop()
            return await tp.safe_edit(
                bot_client,
                progress_msg.chat.id,
                progress_msg.id,
                tp.card(
                    "❌ Source Access Denied!",
                    blocks=[tp.callout(f"Userbot ko Source Channel ({source_id}) ka access nahi mila: {e}", kind="danger")],
                ),
            )

        # 2. Access Check for Destination Supergroup
        try:
            dest_chat = await userbot.get_chat(dest_id)
            dest_title = dest_chat.title or str(dest_id)
            if not getattr(dest_chat, "is_forum", False):
                await tp.safe_edit(
                    bot_client,
                    progress_msg.chat.id,
                    progress_msg.id,
                    tp.card("⚠️ Notice", blocks=[tp.callout(f"Destination Supergroup ({dest_title}) me Forum Topics mode ON nahi tha!", kind="warn")], buttons_rows=[cancel_row]),
                )
                await asyncio.sleep(2)
        except Exception as e:
            await userbot.stop()
            return await tp.safe_edit(
                bot_client,
                progress_msg.chat.id,
                progress_msg.id,
                tp.card(
                    "❌ Destination Access Denied!",
                    blocks=[tp.callout(f"Userbot/Bot ko Destination Supergroup ({dest_id}) ka access nahi mila: {e}", kind="danger")],
                ),
            )

        await tp.safe_edit(
            bot_client,
            progress_msg.chat.id,
            progress_msg.id,
            tp.card(
                "🗂️ Topic Arrangement Engine",
                blocks=[
                    tp.kv_table({"Source": str(source_title), "Destination": str(dest_title), "Status": tp.badge("STEP 2/3", "info")}),
                    tp.callout("Calculating message range & loading content...", kind="info"),
                ],
                buttons_rows=[cancel_row],
            ),
        )

        # 3. Determine message range
        if end_msg_id <= 0:
            async for last_m in userbot.get_chat_history(source_id, limit=1):
                end_msg_id = last_m.id
                break

        if end_msg_id <= 0:
            end_msg_id = 5000

        if start_msg_id <= 0:
            start_msg_id = 1

        min_id = min(start_msg_id, end_msg_id)
        max_id = max(start_msg_id, end_msg_id)
        message_ids = list(range(min_id, max_id + 1))

        all_messages = []
        for i in range(0, len(message_ids), 200):
            if uid in bot_client.cancel_tasks:
                break
            chunk = message_ids[i:i + 200]
            try:
                msgs = await userbot.get_messages(source_id, chunk)
                if not isinstance(msgs, list):
                    msgs = [msgs]
                for m in msgs:
                    if m and not getattr(m, "empty", False):
                        all_messages.append(m)
                await asyncio.sleep(0.3)
            except Exception as fe:
                logger.warning(f"Error fetching chunk: {fe}")

        if uid in bot_client.cancel_tasks:
            await userbot.stop()
            return await tp.safe_edit(bot_client, progress_msg.chat.id, progress_msg.id, tp.card("🛑 Cancelled!", blocks=[tp.callout("Topic Arrangement Task cancelled by user.", kind="warn")]))

        total_msgs = len(all_messages)
        if total_msgs == 0:
            await userbot.stop()
            return await tp.safe_edit(bot_client, progress_msg.chat.id, progress_msg.id, tp.card("❌ Empty Range", blocks=[tp.callout(f"ID {min_id} se {max_id} ke beech koi messages nahi mile.", kind="danger")]))

        await tp.safe_edit(
            bot_client,
            progress_msg.chat.id,
            progress_msg.id,
            tp.card(
                "🗂️ Topic Arrangement Engine",
                blocks=[
                    tp.kv_table({"Loaded Messages": str(total_msgs), "Step": "3/3 Sorting via User Session"}, code_values=True),
                    tp.meter("Progress", 0),
                ],
                buttons_rows=[cancel_row],
            ),
        )

        # 4. Process and sort messages into topics
        tag_clean = topic_tag.rstrip(":").strip() if topic_tag else "Topic"
        topic_pattern = rf"(?:^|\n)\s*{re.escape(tag_clean)}\s*[:\-]\s*(.*?)(?=\s+Batch:|\n|$)"

        created_topics = {}       # topic_key -> topic_id
        topic_counts = {}         # topic_key -> count
        forwarded_count = 0
        scanned_count = 0
        skipped_count = 0
        start_time = time.time()
        pacer = HumanForwardPacer(min_delay=2.5, max_delay=5.0, burst_min=10, burst_max=18)

        for m in all_messages:
            if uid in bot_client.cancel_tasks:
                await tp.safe_edit(bot_client, progress_msg.chat.id, progress_msg.id, tp.card("🛑 Task Stopped by User!", blocks=[tp.kv_table({"Forwarded Before Stop": str(forwarded_count)}, code_values=True)]))
                break

            scanned_count += 1
            cap = m.caption or m.text or ""

            # Only process media or documents or videos or audio or text
            if not (m.video or m.document or m.photo or m.audio or m.animation or m.text):
                continue

            is_media = bool(m.video or m.document or m.photo or m.audio or m.animation)

            # Match topic name from caption
            t_match = re.search(topic_pattern, cap, re.IGNORECASE)
            if t_match:
                raw_topic_name = t_match.group(1).strip()
            else:
                raw_topic_name = "📁 Miscellaneous / General"

            raw_topic_name = raw_topic_name[:120].strip()
            topic_key = raw_topic_name.lower()

            # Ensure topic exists in destination group
            if topic_key not in created_topics:
                await asyncio.sleep(random.uniform(1.8, 3.5))
                new_topic_id = await safe_create_forum_topic(userbot, dest_id, raw_topic_name)
                if not new_topic_id and bot_client:
                    new_topic_id = await safe_create_forum_topic(bot_client, dest_id, raw_topic_name)

                if new_topic_id:
                    created_topics[topic_key] = int(new_topic_id)
                    topic_counts[topic_key] = 0
                    try:
                        await userbot.send_message(
                            dest_id,
                            f"📁 **Topic:** `{raw_topic_name}`\n━━━━━━━━━━━━━━━━━━━━━━━━━\n📌 *All lectures, notes, and study material related to {raw_topic_name} are archived here.*",
                            message_thread_id=int(new_topic_id)
                        )
                    except Exception:
                        pass
                    await asyncio.sleep(random.uniform(2.0, 3.8))
                else:
                    logger.warning(f"Failed to create topic '{raw_topic_name}' in {dest_id}")

            topic_id = created_topics.get(topic_key)

            # Copy message using Userbot (without Forwarded From tag, preserving original caption & watermark)
            copy_success = False
            for attempt in range(3):
                try:
                    kwargs = {"message_thread_id": int(topic_id)} if topic_id else {}
                    if clean_caption and cap:
                        kwargs["caption"] = re.sub(r'(?i)(?:^|\n)\s*Extracted\s+By\s*[:➤\-]?\s*.*', '', cap).strip()

                    await userbot.copy_message(
                        chat_id=dest_id,
                        from_chat_id=source_id,
                        message_id=m.id,
                        **kwargs
                    )
                    forwarded_count += 1
                    topic_counts[topic_key] = topic_counts.get(topic_key, 0) + 1
                    copy_success = True
                    await pacer.pace(client=userbot, chat_id=dest_id, is_media=is_media)
                    break
                except FloodWait as fw:
                    await pacer.handle_flood_wait(fw.value, progress_msg=progress_msg, task_name="Topic Arrangement")
                except Exception as ce:
                    logger.warning(f"Error copying msg {m.id}: {ce}")
                    await asyncio.sleep(random.uniform(1.8, 3.2))

            if not copy_success:
                skipped_count += 1

            # Live progress update every 12 items
            if scanned_count % 12 == 0 or scanned_count == total_msgs:
                try:
                    elapsed = int(time.time() - start_time)
                    mins, secs = divmod(elapsed, 60)
                    time_str = f"{mins}m {secs}s" if mins else f"{secs}s"
                    pct = min(100, int((scanned_count / max(1, total_msgs)) * 100))

                    live_card = tp.card(
                        "⚡ Topic Arrangement In Progress",
                        subtitle="Human Safe Mode (Anti-Ban & Anti-Flood)",
                        blocks=[
                            tp.kv_table(
                                {
                                    "Active Topic": str(raw_topic_name)[:32],
                                    "Scanned": f"{scanned_count} / {total_msgs}",
                                    "Topics Created": str(len(created_topics)),
                                    "Files Forwarded": str(forwarded_count),
                                    "Skipped": str(skipped_count),
                                    "Elapsed": time_str,
                                },
                                code_values=True,
                            ),
                            tp.meter("Progress", pct),
                        ],
                        buttons_rows=[cancel_row],
                    )
                    await tp.safe_edit(bot_client, progress_msg.chat.id, progress_msg.id, live_card)
                except Exception:
                    pass

        await userbot.stop()

        if uid not in bot_client.cancel_tasks:
            top_rows = [(t_k.title()[:28], f"{cnt} files") for t_k, cnt in sorted(topic_counts.items(), key=lambda x: -x[1])[:8]]
            blocks = [
                tp.kv_table(
                    {
                        "Status": tp.badge("COMPLETED", "ok"),
                        "Source": str(source_title)[:28],
                        "Destination": str(dest_title)[:28],
                        "Topics Created": str(len(created_topics)),
                        "Files Forwarded": str(forwarded_count),
                        "Scanned": str(total_msgs),
                    },
                    code_values=True,
                ),
            ]
            if top_rows:
                blocks.append(tp.kv_table(top_rows, key_header="Top Topic", val_header="Files", code_values=True))
            done_arr_card = tp.card(
                "🎉 Topic Arrangement Completed!",
                blocks=blocks,
                buttons_rows=[tp.buttons(tp.btn("🔙 Back to Database Tools", "dash_db", style=tp.Style.PRIMARY))],
            )
            await tp.safe_edit(bot_client, progress_msg.chat.id, progress_msg.id, done_arr_card)
    except Exception as err:
        import traceback
        traceback.print_exc()
        try:
            await userbot.stop()
        except Exception:
            pass
        await progress_msg.edit_text(f"❌ **Topic Arranger Error:** `{err}`")


async def cmd_topicarrange(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    uid = message.from_user.id
    from config import DB, API_ID
    session_string = DB.get("USERBOT_SESSION") or getattr(config, "SESSION_STRING", None)
    if not session_string or not API_ID:
        return await message.reply_text("❌ **Userbot Not Logged In!** Dashboard ya Owner panel se pehle Userbot login karein.", parse_mode=ParseMode.MARKDOWN)

    ADMIN_WIZARD[uid] = {"step": "topicarr_source", "back_cb": "dash_db"}
    arr_start_card = tp.card(
        "🗂️ Topic Arrangement Tool Started!",
        blocks=[
            tp.callout(
                "Step 1/4: Kripya Source Channel ID bhejein jahan se files / content arrange karni hain (e.g. -1001234567890).",
                kind="info",
            )
        ],
        buttons_rows=[tp.buttons(tp.btn("❌ Cancel", "wiz_cancel", style=tp.Style.DANGER))],
    )
    await send_card_reply(client, message, arr_start_card)


