import os
import time
import asyncio
import traceback
import importlib
from pyrogram import StopPropagation

# --- START BUTTON COLOR PATCH ---
import pyrogram.types
from pyrogram.enums import ButtonStyle, ChatType, ChatMemberStatus, ParseMode
import richpyro as rp
from pyrogram.parser.markdown import Markdown
from pyrogram.parser.html import HTML
from pyrogram.parser import utils as _parser_utils
from pyrogram.raw.types import (
    MessageEntityBold, MessageEntityItalic, MessageEntityTextUrl, 
    MessageEntityCode, MessageEntityPre, MessageEntitySpoiler, MessageEntityStrike,
    MessageEntityUnderline, MessageEntityCustomEmoji,
    MessageEntityMention, MessageEntityMentionName, InputMessageEntityMentionName
)

def _patch_rich_text_classes():
    for name in dir(pyrogram.types):
        if name.startswith("RichText") or name.startswith("InputRich"):
            cls = getattr(pyrogram.types, name)
            if hasattr(cls, "write") and callable(getattr(cls, "write")):
                orig_fn = cls.write
                def _wrap(fn):
                    async def _safe_write(self, *args, **kwargs):
                        try:
                            return await fn(self, *args, **kwargs)
                        except TypeError as te:
                            if "unexpected keyword argument" in str(te):
                                cleaned = {k: v for k, v in kwargs.items() if k in ["client", "chat_id"]}
                                return await fn(self, *args, **cleaned)
                            raise
                    return _safe_write
                cls.write = _wrap(orig_fn)

    try:
        from pyrogram.types.input_content.input_rich_message import InputRichMessage
        if hasattr(InputRichMessage, "write") and callable(getattr(InputRichMessage, "write")):
            orig_irm_write = InputRichMessage.write
            async def _safe_irm_write(self, *args, **kwargs):
                try:
                    return await orig_irm_write(self, *args, **kwargs)
                except TypeError as te:
                    if "unexpected keyword argument" in str(te):
                        cleaned = {k: v for k, v in kwargs.items() if k in ["client", "chat_id"]}
                        return await orig_irm_write(self, *args, **cleaned)
                    raise
            InputRichMessage.write = _safe_irm_write
    except Exception:
        pass

_patch_rich_text_classes()

def _entities_to_rich(text, entities):
    """Convert Pyrogram parsed entities (UTF-16 offsets) cleanly into nested richpyro RichText nodes."""
    if not text:
        return [""]
    if not entities:
        return [text]

    u16_text = _parser_utils.add_surrogates(text)
    sorted_ents = sorted(entities, key=lambda e: (e.offset, -e.length))

    def _un(s):
        return _parser_utils.remove_surrogates(s) if s else ""

    def _wrap_entity(ent, inner_parts, raw_span_text):
        inner = inner_parts[0] if len(inner_parts) == 1 else inner_parts
        if isinstance(ent, MessageEntityBold):
            return rp.bold(inner)
        if isinstance(ent, MessageEntityItalic):
            return rp.italic(inner)
        if isinstance(ent, MessageEntityCode):
            return rp.code(raw_span_text)
        if isinstance(ent, MessageEntityPre):
            return rp.code(raw_span_text)
        if isinstance(ent, MessageEntityTextUrl):
            return rp.link(inner, ent.url)
        if isinstance(ent, (InputMessageEntityMentionName, MessageEntityMentionName)):
            raw_uid = getattr(ent, "user_id", None)
            uid_val = raw_uid if isinstance(raw_uid, int) else getattr(raw_uid, "user_id", None)
            if uid_val:
                return rp.user_mention(inner, pyrogram.types.User(id=int(uid_val)))
            return inner
        if isinstance(ent, MessageEntityMention):
            uname = raw_span_text.lstrip("@").strip()
            return rp.mention(inner, uname) if uname else inner
        if isinstance(ent, MessageEntitySpoiler):
            return rp.spoiler(inner)
        if isinstance(ent, MessageEntityStrike):
            return rp.strike(inner)
        if isinstance(ent, MessageEntityUnderline):
            return rp.underline(inner)
        if isinstance(ent, MessageEntityCustomEmoji):
            doc_id = getattr(ent, "document_id", None)
            if doc_id:
                return rp.custom_emoji(str(doc_id), raw_span_text)
            return inner
        return inner

    def _build_range(start, end, ent_list):
        nodes = []
        cursor = start
        i = 0
        while i < len(ent_list):
            ent = ent_list[i]
            e_start = max(ent.offset, start)
            e_end = min(ent.offset + ent.length, end)
            if e_end <= cursor or e_start >= end:
                i += 1
                continue
            if e_start > cursor:
                nodes.append(_un(u16_text[cursor:e_start]))

            # Collect strictly nested child entities within [e_start, e_end)
            children = []
            j = i + 1
            while j < len(ent_list) and ent_list[j].offset < e_end:
                if ent_list[j].offset >= e_start and (ent_list[j].offset + ent_list[j].length) <= e_end:
                    children.append(ent_list[j])
                j += 1

            raw_span_text = _un(u16_text[e_start:e_end])
            if children:
                inner_parts = _build_range(e_start, e_end, children)
            else:
                inner_parts = [raw_span_text]

            wrapped = _wrap_entity(ent, inner_parts, raw_span_text)
            if isinstance(wrapped, list):
                nodes.extend(wrapped)
            else:
                nodes.append(wrapped)

            cursor = e_end
            i = j

        if cursor < end:
            nodes.append(_un(u16_text[cursor:end]))
        return [n for n in nodes if n != ""]

    res = _build_range(0, len(u16_text), sorted_ents)
    return res if res else [text]

_old_send = pyrogram.Client.send_message
_old_edit = pyrogram.Client.edit_message_text
_old_reply = pyrogram.types.Message.reply_text

async def _patched_send(client, chat_id, text=None, parse_mode=None, reply_markup=None, **kwargs):
    # Convert deprecated reply_to_message_id to modern reply_parameters
    if "reply_to_message_id" in kwargs and kwargs["reply_to_message_id"] and "reply_parameters" not in kwargs:
        try:
            kwargs["reply_parameters"] = pyrogram.types.ReplyParameters(message_id=int(kwargs.pop("reply_to_message_id")))
        except Exception:
            pass

    if "rich_message" in kwargs:
        return await _old_send(client, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)

    # In private user chats (chat_id > 0), always use native send_message so text & buttons render immediately on Telegram
    try:
        if int(chat_id) > 0:
            return await _old_send(client, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
    except Exception:
        pass

    # If any button is a Telegram WebApp button, preserve native Pyrogram markup
    if reply_markup and hasattr(reply_markup, "inline_keyboard") and reply_markup.inline_keyboard:
        if any(getattr(b, "web_app", None) is not None for row in reply_markup.inline_keyboard for b in row):
            return await _old_send(client, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)

    if reply_markup and hasattr(reply_markup, "inline_keyboard") and reply_markup.inline_keyboard:
        try:
            rp_rows = []
            for row in reply_markup.inline_keyboard:
                r_btns = []
                for b in row:
                    t_lower = b.text.lower()
                    if any(x in t_lower for x in ["delete", "cancel", "remove", "ban", "❌", "🗑", "🛑", "🚫", "hard delete", "empty batch", "close"]):
                        style = rp.Style.DANGER
                    elif any(x in t_lower for x in ["confirm", "yes", "save", "add", "✅", "➕", "success", "join", "free", "paid", "special", "🎁", "🚀", "i read & accept", "generate link"]):
                        style = rp.Style.SUCCESS
                    else:
                        style = rp.Style.DEFAULT
                    
                    if getattr(b, "url", None):
                        r_btns.append(rp.url_btn(b.text, b.url, style=style))
                    elif getattr(b, "callback_data", None):
                        r_btns.append(rp.btn(b.text, b.callback_data, style=style))
                    elif getattr(b, "switch_inline_query", None) is not None:
                        r_btns.append(rp.switch_inline_btn(b.text, b.switch_inline_query, style=style))
                    else:
                        r_btns.append(rp.btn(b.text, "noop", style=style))
                if r_btns:
                    rp_rows.append(rp.buttons(*r_btns))
            
            if parse_mode in [ParseMode.HTML, "html", "HTML"]:
                is_html = True
            elif parse_mode in [ParseMode.MARKDOWN, "markdown", "md", "MARKDOWN", "MD"]:
                is_html = False
            else:
                is_html = any(t in str(text or "") for t in ["<b>", "<i>", "<code>", "<u>", "<pre>", "<a ", "</a>", "</span>", "<blockquote"])
            try:
                parser = HTML(client) if is_html else Markdown(client)
                res = await parser.parse(str(text or ""))
                rich_texts = _entities_to_rich(res['message'], res.get('entities') or [])
                msg = rp.message(rp.para(*rich_texts), *rp_rows)
            except Exception:
                msg = rp.message(rp.para(str(text or "")), *rp_rows)
            
            safe_kwargs = {k:v for k,v in kwargs.items() if k in ['disable_notification', 'protect_content', 'message_thread_id']}
            if 'reply_parameters' in kwargs and kwargs['reply_parameters']:
                safe_kwargs['reply_parameters'] = kwargs['reply_parameters']
            elif 'reply_to_message_id' in kwargs and kwargs['reply_to_message_id']:
                try:
                    safe_kwargs['reply_parameters'] = pyrogram.types.ReplyParameters(message_id=int(kwargs['reply_to_message_id']))
                except Exception:
                    pass
            return await client.send_rich_message(chat_id, rich_message=msg, **safe_kwargs)
        except Exception:
            return await _old_send(client, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
    return await _old_send(client, chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)

async def _patched_edit(client, chat_id, message_id, text=None, parse_mode=None, reply_markup=None, **kwargs):
    if "rich_message" in kwargs:
        try:
            return await _old_edit(client, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
        except Exception as e:
            if "MESSAGE_NOT_MODIFIED" in str(e) or e.__class__.__name__ == "MessageNotModified":
                return True
            raise

    # In private user chats (chat_id > 0), if it's standard text/markup, use native edit_message_text
    try:
        if int(chat_id) > 0:
            return await _old_edit(client, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
    except Exception:
        pass

    if reply_markup and hasattr(reply_markup, "inline_keyboard") and reply_markup.inline_keyboard:
        if any(getattr(b, "web_app", None) is not None for row in reply_markup.inline_keyboard for b in row):
            try:
                return await _old_edit(client, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
            except Exception as e:
                if "MESSAGE_NOT_MODIFIED" in str(e) or e.__class__.__name__ == "MessageNotModified":
                    return True
                raise
        try:
            rp_rows = []
            for row in reply_markup.inline_keyboard:
                r_btns = []
                for b in row:
                    t_lower = b.text.lower()
                    if any(x in t_lower for x in ["delete", "cancel", "remove", "ban", "❌", "🗑", "🛑", "🚫", "hard delete", "empty batch", "close"]):
                        style = rp.Style.DANGER
                    elif any(x in t_lower for x in ["confirm", "yes", "save", "add", "✅", "➕", "success", "join", "free", "paid", "special", "🎁", "🚀", "i read & accept", "generate link"]):
                        style = rp.Style.SUCCESS
                    else:
                        style = rp.Style.DEFAULT
                    
                    if getattr(b, "url", None):
                        r_btns.append(rp.url_btn(b.text, b.url, style=style))
                    elif getattr(b, "callback_data", None):
                        r_btns.append(rp.btn(b.text, b.callback_data, style=style))
                    elif getattr(b, "switch_inline_query", None) is not None:
                        r_btns.append(rp.switch_inline_btn(b.text, b.switch_inline_query, style=style))
                    else:
                        r_btns.append(rp.btn(b.text, "noop", style=style))
                if r_btns:
                    rp_rows.append(rp.buttons(*r_btns))
            
            if parse_mode in [ParseMode.HTML, "html", "HTML"]:
                is_html = True
            elif parse_mode in [ParseMode.MARKDOWN, "markdown", "md", "MARKDOWN", "MD"]:
                is_html = False
            else:
                is_html = any(t in str(text or "") for t in ["<b>", "<i>", "<code>", "<u>", "<pre>", "<a ", "</a>", "</span>", "<blockquote"])
            try:
                parser = HTML(client) if is_html else Markdown(client)
                res = await parser.parse(str(text or ""))
                rich_texts = _entities_to_rich(res['message'], res.get('entities') or [])
                msg = rp.message(rp.para(*rich_texts), *rp_rows)
            except Exception:
                msg = rp.message(rp.para(str(text or "")), *rp_rows)
            
            return await rp.edit(client, chat_id, message_id, msg)
        except Exception as e:
            if "MESSAGE_NOT_MODIFIED" in str(e) or e.__class__.__name__ == "MessageNotModified":
                return True
            try:
                return await _old_edit(client, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
            except Exception as e2:
                if "MESSAGE_NOT_MODIFIED" in str(e2) or e2.__class__.__name__ == "MessageNotModified":
                    return True
                raise
    try:
        return await _old_edit(client, chat_id, message_id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" in str(e) or e.__class__.__name__ == "MessageNotModified":
            return True
        raise

async def _patched_reply(self, text, parse_mode=None, reply_markup=None, **kwargs):
    kwargs.pop("reply_to_message_id", None)
    if "reply_parameters" not in kwargs:
        try:
            kwargs["reply_parameters"] = pyrogram.types.ReplyParameters(message_id=self.id)
        except Exception:
            kwargs["reply_to_message_id"] = self.id
    return await _patched_send(self._client, self.chat.id, text, parse_mode, reply_markup, **kwargs)

pyrogram.Client.send_message = _patched_send
pyrogram.Client.edit_message_text = _patched_edit
pyrogram.types.Message.reply_text = _patched_reply
pyrogram.types.Message.reply = _patched_reply

async def _patched_cb_edit(self, text, parse_mode=None, reply_markup=None, **kwargs):
    return await _patched_edit(self._client, self.message.chat.id, self.message.id, text, parse_mode=parse_mode, reply_markup=reply_markup, **kwargs)

pyrogram.types.CallbackQuery.edit_message_text = _patched_cb_edit
# --- END BUTTON COLOR PATCH ---

print("🟢 BOOT[1/5]: Pyrogram MTProto Engine Starting...", flush=True)

def _safe_port(default=7860):
    raw = (os.environ.get("PORT", "") or "").strip()
    return int(raw) if raw.isdigit() else default

PORT = _safe_port()

# Light imports for Health Check Web Server (Hugging Face requirement)
from hypercorn.asyncio import serve
from hypercorn.config import Config as HyperConfig

print("🟢 BOOT[2/5]: Health-check server libs loaded.", flush=True)

def _load_web_app():
    try:
        from app import app as web_app
        print("🟢 BOOT[3/5]: Health-check app loaded.", flush=True)
        return web_app
    except Exception:
        print("❌ App import failed — Serving fallback health-check.", flush=True)
        traceback.print_exc()
        from quart import Quart
        fb = Quart(__name__)
        @fb.route("/")
        @fb.route("/health")
        async def _root():
            return {"status": "healthy", "service": "Telegram Bot Fallback"}, 200
        return fb

WEB_APP = _load_web_app()

async def _run_pyrogram_engine():
    """Pyrogram MTProto Sockets Worker Engine (Zero Proxy Required)"""
    print("🟡 BOT: Loading Config & Handlers...", flush=True)

    try:
        import config
        import handlers as H
    except Exception:
        print("❌ BOT IMPORT FAILED. Dashboard stays up (Space = Running). Traceback:", flush=True)
        traceback.print_exc()
        return

    from pyrogram import Client, filters
    from pyrogram.types import Message, CallbackQuery
    from pyrogram.errors import FloodWait

    # 🔥 Reaction sync: stock PyPI "pyrogram" (2.0.106, its latest official
    # release) has NO bot-message-reaction support anywhere in its schema —
    # UpdateBotMessageReaction simply doesn't exist in it, so hooking it was
    # dead code that always silently disabled itself. Kurigram (a maintained,
    # drop-in-compatible fork — same `import pyrogram`, same API surface)
    # ships real bot-reaction updates plus a clean on_message_reaction()
    # decorator, so we use that when available and disable cleanly (with an
    # actionable message) when the installed build doesn't have it.

    async def _start_with_floodwait_guard(client):
        """
        Repeatedly attempts client.start(), automatically sleeping through
        any FloodWait Telegram throws — there is no way around a FloodWait,
        the only valid move is to wait it out. FloodWait retries are NOT
        counted against the outer reconnect-attempt budget, since it isn't
        a connection failure. Any other exception is re-raised so the outer
        loop in _run_pyrogram_engine can handle it as a normal socket error.
        """
        import config
        while True:
            try:
                await client.start()
                return
            except FloodWait as e:
                wait_time = int(getattr(e, "value", getattr(e, "x", 30)))
                config.FLOOD_WAIT_UNTIL = time.time() + wait_time
                resume_at = time.strftime('%H:%M:%S', time.localtime(config.FLOOD_WAIT_UNTIL))
                print(f"🐢 FloodWait from Telegram! Sleeping {wait_time}s (resuming ~{resume_at})...", flush=True)
                await asyncio.sleep(wait_time + 2)
                config.FLOOD_WAIT_UNTIL = 0
                print("🟢 FloodWait cooldown complete — retrying connection...", flush=True)
                continue

    API_ID = getattr(config, "API_ID", 0)
    API_HASH = (getattr(config, "API_HASH", "") or "").strip().strip("'\"")
    BOT_TOKEN = (getattr(config, "TELEGRAM_BOT_TOKEN", "") or "").strip().strip("'\"")
    OWNER_ID = getattr(config, "OWNER_ID", 0)

    try:
        API_ID = int(str(API_ID).strip().strip("'\""))
    except Exception:
        API_ID = 0

    if not BOT_TOKEN or not API_ID or not API_HASH:
        print("❌ TELEGRAM_BOT_TOKEN, API_ID ya API_HASH missing hai! HF Secrets check karein.", flush=True)
        return

    # Clean up any stale session files on disk
    for s_file in ["kamal_master_bot.session", "kamal_master_bot.session-journal"]:
        if os.path.exists(s_file):
            try:
                os.remove(s_file)
                print(f"🧹 Removed stale session file: {s_file}", flush=True)
            except Exception:
                pass

    # Pre-flight Telegram Bot API verification
    import httpx
    print("🔍 Pre-flight check: Verifying TELEGRAM_BOT_TOKEN with Telegram HTTP API...", flush=True)
    try:
        async with httpx.AsyncClient(timeout=10.0) as http_client:
            res = await http_client.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getMe")
            if res.status_code == 200 and res.json().get("ok"):
                bot_meta = res.json().get("result", {})
                b_name = bot_meta.get("username", "Unknown")
                b_id = bot_meta.get("id", "Unknown")
                print(f"✅ Bot Token verified successfully with Telegram! @{b_name} (ID: {b_id})", flush=True)
            elif res.status_code in [401, 404]:
                print(
                    "\n" + "=" * 65 + "\n"
                    "❌ FATAL ERROR: TELEGRAM_BOT_TOKEN IS INVALID OR REVOKED!\n"
                    f"Telegram HTTP API response: {res.text}\n\n"
                    "👉 KAISE SAHI KAREIN:\n"
                    "1. Telegram par @BotFather ko message karein.\n"
                    "2. /mybots command bhejein -> Apna bot select karein -> 'API Token' click karein.\n"
                    "3. Agar token expire/revoke ho gaya hai, toh 'Revoke current token' karke naya token lein.\n"
                    "4. Naya token copy karke Hugging Face Space Settings -> Variables and secrets -> TELEGRAM_BOT_TOKEN me paste karein.\n"
                    "=" * 65 + "\n",
                    flush=True
                )
            else:
                print(f"⚠️ Telegram Bot API returned status {res.status_code}: {res.text}", flush=True)
    except Exception as e_pre:
        print(f"ℹ️ Pre-flight check notice: {e_pre}", flush=True)

    app = Client(
        "kamal_master_bot",
        api_id=int(API_ID),
        api_hash=str(API_HASH),
        bot_token=str(BOT_TOKEN),
        in_memory=True,
        workers=50      
    )
    config.bot_app = app

    # =====================================================================
    # 1. COMMAND HANDLERS REGISTRATION
    # =====================================================================
    @app.on_message(filters.command("start") & filters.private)
    async def _on_start(client: Client, message: Message):
        await H.cmd_start(client, message)

    @app.on_message(filters.command("ping"))
    async def _on_ping(client: Client, message: Message):
        t = time.time()
        m = await message.reply_text("🏓 **Pinging MTProto Sockets...**")
        await m.edit_text(f"🏓 **Pong!**\n⚡ **Speed:** `{round((time.time() - t) * 1000)}ms`\n🛡️ **Protocol:** `Pyrogram MTProto`")

    @app.on_message(filters.command("id") & filters.private)
    async def _on_id(client: Client, message: Message):
        await H.cmd_id(client, message)

    @app.on_message(filters.channel & filters.regex(r"^/id(@\w+)?$"))
    async def _on_channel_id(client: Client, message: Message):
        await H.cmd_id(client, message)

    # Saare 40+ Admin, Owner aur General Commands Mapping
    all_commands = {
        "myinfo": H.cmd_myinfo, "addadmin": H.cmd_add_admin, "deladmin": H.cmd_del_admin,
        "addtester": H.cmd_add_tester, "deltester": H.cmd_del_tester, "testers": H.cmd_testers,
        "backup": H.cmd_backup, "allusers": H.cmd_all_users, "ban": H.cmd_ban,
        "unban": H.cmd_unban, "resetuser": H.cmd_reset_user, "find": H.cmd_find_user,
        "extend": H.cmd_extend_demo, "kick": H.cmd_kick_user, "batchstats": H.cmd_batch_stats,
        "gendemo": H.cmd_gendemo, "setwelcome": H.cmd_set_welcome, "settestbot": H.cmd_set_testbot,
        "locktestbot": H.cmd_locktestbot, "lockdown": H.cmd_lockdown, "lockfree": H.cmd_lockfree,
        "lockpaid": H.cmd_lockpaid, "sync": H.cmd_sync, "joinall": H.cmd_joinall,
        "demo": H.cmd_approve_demo, "per": H.cmd_approve_perm, "perm": H.cmd_approve_perm,
        "stats": H.cmd_stats, "user": H.cmd_user_details, "batches": H.cmd_batches,
        "addbatch": H.cmd_addbatch_start, "delbatch": H.cmd_delbatch, "broadcast": H.cmd_broadcast_start,
        "post": H.cmd_post_start, "cancel": H.cmd_cancel, "addcat": H.cmd_addcat,
        "setcat": H.cmd_setcategory, "delcat": H.cmd_delcat, "clear": H.cmd_clear,
        "maintenance": H.cmd_maintenance, "emptybatch": H.cmd_emptybatch,
        "userbotphone": H.cmd_userbotphone, "userbototp": H.cmd_userbototp,
        "userbotpass": H.cmd_userbotpass, "del": H.cmd_del_msg,
        "storebatch": H.cmd_storebatch,
        "setvipmaterials": H.cmd_set_vip_materials, "setvipsticker": H.cmd_set_vip_sticker,
        "genvoucher": H.cmd_genvoucher, "batchrequests": H.cmd_batchrequests, "requestbatches": H.cmd_batchrequests, "vouchers": H.cmd_list_vouchers,
        "setprice": H.cmd_set_batch_price, "setrequestnote": H.cmd_set_request_note,
        "webapp": H.cmd_webapp, "app": H.cmd_webapp, "portal": H.cmd_webapp, "study": H.cmd_study,
        "vacancies": H.cmd_vacancies, "jobs": H.cmd_vacancies, "alerts": H.cmd_vacancies,
        "quiz": H.cmd_quiz, "quizzes": H.cmd_quiz,
        "currentaffairs": H.cmd_currentaffairs, "news": H.cmd_currentaffairs,
        "setupannouncements": H.cmd_setup_announcements, "syncannouncements": H.cmd_setup_announcements,
        "grouptopics": H.cmd_setup_announcements, "announcementstopics": H.cmd_setup_announcements,
        "addgroup": H.cmd_add_group, "addsupergroup": H.cmd_add_group, "trackgroup": H.cmd_add_group,
        "delgroup": H.cmd_del_group, "delsupergroup": H.cmd_del_group, "groups": H.cmd_del_group, "supergroups": H.cmd_del_group,
        "topicarrange": H.cmd_topicarrange, "topicarranger": H.cmd_topicarrange,
        "giveaway": H.cmd_giveaway, "demands": H.cmd_demands, "batchdemands": H.cmd_demands,
        "help": H.cmd_start, "menu": H.cmd_start,
    }

    @app.on_message(filters.command(list(all_commands.keys())))
    async def _on_all_cmds(client: Client, message: Message):
        if message.chat and message.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
            config.DB.setdefault("SUPERGROUPS", {})[str(message.chat.id)] = message.chat.title or str(message.chat.id)

        if not message.command: return
        cmd_name = message.command[0].lower()

        # In Support Group, ONLY student topic ticket commands (/demo, /per, etc.) route to main_message_handler
        is_support = bool(message.chat and str(message.chat.id) == str(getattr(config, "SUPPORT_GROUP_ID", 0)))
        if is_support and cmd_name in ["demo", "per", "perm"]:
            return await H.main_message_handler(client, message)

        if cmd_name in all_commands:
            try:
                await all_commands[cmd_name](client, message)
            except Exception as e:
                print(f"⚠️ Error executing command /{cmd_name}: {e}", flush=True)
                traceback.print_exc()
                try:
                    await message.reply_text(f"⚠️ **Error executing `/{cmd_name}`:** `{e}`")
                except Exception:
                    pass

    @app.on_message(filters.command(["info", "file", "txt", "status", "userinfo"]))
    async def _on_topic_profile_cmds(client: Client, message: Message):
        if message.chat and str(message.chat.id) == str(getattr(config, "SUPPORT_GROUP_ID", 0)):
            return await H.main_message_handler(client, message)
        # In private chat, /info shows student myinfo
        await H.cmd_myinfo(client, message)

    # =====================================================================
    # 2. CALLBACK QUERY HANDLER (Buttons)
    # =====================================================================
    @app.on_callback_query()
    async def _on_callback(client: Client, query: CallbackQuery):
        await H.general_callback(client, query)

    # =====================================================================
    # 3. CHAT JOIN REQUEST & MEMBER UPDATES (Auto-Kick & Approvals)
    # =====================================================================
    @app.on_chat_join_request()
    async def _on_join_req(client: Client, request):
        await H.handle_join_request(client, request)

    @app.on_chat_member_updated()
    async def _on_member_update(client: Client, update):
        await H.on_chat_member_update(client, update)
        if hasattr(H, "track_chats"):
            await H.track_chats(client, update)

    # group=-100 lagane se ye bot ka sabse pehla action ban jayega
    @app.on_message(
        filters.new_chat_members | filters.left_chat_member | filters.new_chat_title | filters.all,
        group=-100,
    )
    async def _on_service_msg(client: Client, message: Message):
        if message.chat and message.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
            config.DB.setdefault("SUPERGROUPS", {})[str(message.chat.id)] = message.chat.title or str(message.chat.id)
        is_service = False

        # 1. Explicit join/leave/title-change filters (covers "joined",
        #    "left", "joined via invite link", and title-change service
        #    messages instantly)
        if message.new_chat_members or message.left_chat_member or message.new_chat_title:
            is_service = True
        # 2. Any other classic service messages (pinned, photo change, etc.)
        elif getattr(message, "service", None):
            is_service = True
            
        # 2. Naye Telegram Updates (Jinko Pyrogram nahi samajhta, wo empty aate hain)
        else:
            has_content = any([
                message.text, message.media, message.caption, 
                message.location, message.contact, message.poll, 
                message.sticker, message.game, message.dice
            ])
            # Agar message mein koi text/media nahi hai, matlab wo system message hai
            if not has_content:
                is_service = True

        if is_service:
            if hasattr(H, "delete_service_messages"):
                await H.delete_service_messages(client, message)
            # Aage ke handlers ko is message ko process karne se rok do
            raise StopPropagation

    # =====================================================================
    # 4. LIVE MESSAGE SYNCING (Edit, Delete)
    # =====================================================================
    @app.on_edited_message(filters.all)
    async def _on_edit(client: Client, message: Message):
        if hasattr(H, "handle_edit"):
            await H.handle_edit(client, message)

    @app.on_deleted_messages()
    async def _on_delete(client: Client, messages):
        if hasattr(H, "handle_delete"):
            await H.handle_delete(client, messages)

    # =====================================================================
    # 4b. LIVE REACTION SYNCING (2-way: user DM <-> support topic)
    # =====================================================================
    if hasattr(app, "on_message_reaction"):
        @app.on_message_reaction()
        async def _on_reaction(client: Client, update):
            if hasattr(H, "handle_reaction"):
                try:
                    await H.handle_reaction(client, update)
                except Exception:
                    print("⚠️ Reaction sync error:", flush=True)
                    traceback.print_exc()
        print("🟢 Reaction sync ENABLED (on_message_reaction).", flush=True)
    else:
        print(
            "⚠️ Reaction sync DISABLED — this installed 'pyrogram' build has no "
            "bot-reaction support (stock PyPI pyrogram never gained it, in any "
            "version). Run `pip uninstall pyrogram -y && pip install kurigram` "
            "(same import name — drop-in, no code changes needed) to enable 2-way "
            "reaction syncing. Everything else (2-way text routing, edits, "
            "deletes) is unaffected.",
            flush=True,
        )

    # =====================================================================
    # 5. REGULAR MESSAGES & SUPPORT TICKETS (🔥 YAHAN SOLVE HUA AAPKA BUG 🔥)
    # Ye handler normal text/photo/video ko Support Group me forward karega
    # =====================================================================
    @app.on_message(filters.all & ~filters.command(list(all_commands.keys()) + ["start", "ping", "id", "info", "file", "txt", "status", "userinfo", "help", "menu"]))
    async def _on_regular_msg(client: Client, message: Message):
        if message.chat and message.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP]:
            config.DB.setdefault("SUPERGROUPS", {})[str(message.chat.id)] = message.chat.title or str(message.chat.id)
        is_support = bool(message.chat and str(message.chat.id) == str(getattr(config, "SUPPORT_GROUP_ID", 0)))
        if not is_support:
            if message.text and message.text.startswith("/"):
                return await message.reply_text("❓ **Unknown Command.**\nMain Menu kholne ke liye /start dabayein.", parse_mode=ParseMode.MARKDOWN)
            if message.caption and message.caption.startswith("/"): return
        await H.main_message_handler(client, message)

    # --- STARTING THE MTPROTO CONNECTION ---
    # --- STARTING THE MTPROTO CONNECTION ---
    attempt = 1
    max_attempts = 10
    initial_dc = getattr(config, "TELEGRAM_DC_ID", 5) or 5
    dc_candidates = [initial_dc] + [dc for dc in [5, 4, 2, 1] if dc != initial_dc]

    while attempt <= max_attempts:
        current_dc = dc_candidates[(attempt - 1) % len(dc_candidates)]
        app._target_dc_id = current_dc

        if attempt > 1:
            try:
                await app.storage.open()
                await app.storage.auth_key(None)
                await app.storage.dc_id(current_dc)
                await app.storage.close()
            except Exception:
                pass

        try:
            print(f"  BOT: Connecting via Pyrogram MTProto Sockets [DC{current_dc}] (Attempt {attempt}/{max_attempts})...", flush=True)
            await _start_with_floodwait_guard(app)
            me = await app.get_me()
            import config
            config.BOT_USERNAME = me.username # <--- ADD THIS LINE
            print(f"  BOT LIVE! Authorized successfully on DC{current_dc} as @{me.username} (ID: {me.id})!", flush=True)
                         
            #   NATIVE MTPROTO PEER CACHE WARM-UP (no HTTP hacks)
            # NOTE: get_dialogs() is a USER-ACCOUNT-ONLY method   Telegram
            # rejects it for bots with BOT_METHOD_INVALID (bots have no
            # "dialog list" concept), so it's deliberately not used here.
            # get_chat() on the numeric ID is the correct bot-compatible
            # primitive: since this bot is already a member/admin of the
            # Support Group, Telegram resolves it correctly via
            # channels.GetChannels even with no prior local peer knowledge
            #   the only thing that was ever blocking this was pyrogram's
            # own MIN_CHANNEL_ID bound rejecting the ID locally before the
            # request could even be sent (see the patch in config.py).
            print("  Warming up Support Group peer cache via native get_chat()...", flush=True)
            try:
                import config
                supp_id = getattr(config, "SUPPORT_GROUP_ID", 0)
                if supp_id:
                    for peer_attempt in range(1, 4):
                        try:
                            await app.get_chat(int(supp_id))
                            print("  Support Group peer cached successfully!", flush=True)
                            break
                        except Exception as peer_err:
                            print(f"  Support Group peer cache attempt {peer_attempt}/3 failed: {peer_err}", flush=True)
                            if peer_attempt < 3:
                                await asyncio.sleep(2)
            except Exception as diag_err:
                print(f"  Peer warm-up warning: {diag_err}", flush=True)
                             
            break
        except FloodWait as e:
            # Belt-and-suspenders: covers FloodWait raised anywhere else in
            # this try block (e.g. get_me(), get_dialogs(), get_chat()),
            # not just from client.start() itself.
            import config
            wait_time = int(getattr(e, "value", getattr(e, "x", 30)))
            config.FLOOD_WAIT_UNTIL = time.time() + wait_time
            print(f"  FloodWait caught during startup sequence! Sleeping {wait_time}s...", flush=True)
            await asyncio.sleep(wait_time + 2)
            config.FLOOD_WAIT_UNTIL = 0
            # Doesn't count against the attempt budget   retry immediately.
            continue
        except Exception as e:
            err_str = str(e)
            print(f"  Socket Connect Error (Attempt {attempt}/{max_attempts}): {type(e).__name__}: {e}", flush=True)
            if "RPC_CALL_FAIL" in err_str or "500" in err_str:
                print("  💡 Telegram MTProto server returned 500 RPC_CALL_FAIL. Waiting for server recovery...", flush=True)
            if attempt == max_attempts:
                print(
                    "\n" + "=" * 65 + "\n"
                    "❌ FATAL: Could not connect to Telegram servers after 10 attempts.\n\n"
                    "👉 REASON & FIX GUIDE:\n"
                    "1. TELEGRAM_BOT_TOKEN: @BotFather par check karein ki token revoke toh nahi hua.\n"
                    "2. API_ID & API_HASH: https://my.telegram.org par confirm karein ki API ID / Hash valid hain.\n"
                    "3. SERVER OUTAGE: Agar Telegram DC2 par maintenance chal rahi hai, toh 5-10 minute wait karein.\n"
                    "=" * 65 + "\n",
                    flush=True
                )
                return
            sleep_time = min(attempt * 4, 30)
            print(f"  Sleeping {sleep_time}s before attempt {attempt + 1}...", flush=True)
            await asyncio.sleep(sleep_time)
            attempt += 1

    print("🟢 BOT: OPERATIONAL — MTProto Socket Listening...", flush=True)

    try:
        if OWNER_ID:
            await app.send_message(
                int(OWNER_ID), 
                "🟢 **BOT IS LIVE ON HUGGING FACE (PYROGRAM MODE)!**\n\n"
                "⚡ **Status:** `Running Smoothly without Proxy`\n"
                "🛡️ **Engine:** `All Handlers & Web Dashboard 100% Fixed`\n"
                "💡 *Send /ping to test speed!*"
            )
    except Exception as e:
        print(f"⚠️ Owner alert failed: {e}", flush=True)

    # Background Tasks Scheduler
    async def run_jobs():
        sync_counter = 0
        backup_counter = 0
        while True:
            try:
                await asyncio.sleep(60)
                if hasattr(H, "check_demos"):
                    await H.check_demos(app)
                # Run background_sync every 30 minutes (30 * 60s) to keep CPU & network load minimal
                # Real-time events (leaves/blocks) are already captured instantly by Telegram event handlers
                sync_counter += 1
                if sync_counter >= 30:
                    sync_counter = 0
                    if hasattr(H, "background_sync"):
                        await H.background_sync(app)

                # Automated database backup every 60 minutes
                backup_counter += 1
                if backup_counter >= 60:
                    backup_counter = 0
                    if hasattr(H, "auto_backup_db"):
                        await H.auto_backup_db(app)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Job Error: {e}", flush=True)
                     
    bg_task = asyncio.create_task(run_jobs())

    # Keep alive loop
    try:
        while True:
            await asyncio.sleep(15)
    finally:
        bg_task.cancel()
        try:
            await app.stop()
        except Exception:
            pass
        print("  BOT: Socket disconnected.", flush=True)
async def _bot_supervisor():
    while True:
        try:
            await _run_pyrogram_engine()
        except Exception:
            print("❌ Bot engine crashed; Rebuilding in 15s. Traceback:", flush=True)
            traceback.print_exc()
        await asyncio.sleep(15)

async def main():
    cfg = HyperConfig()
    cfg.bind = [f"0.0.0.0:{PORT}"]
    cfg.accesslog = "-"
    print(f"🟢 BOOT[4/5]: Opening web port 0.0.0.0:{PORT} (Hugging Face Health Check)...", flush=True)

    # Start Dashboard first
    web_task = asyncio.create_task(serve(WEB_APP, cfg))
    await asyncio.sleep(1) 

    async def _late_start():
        try:
            import config
            await asyncio.to_thread(config.load_data)
            print("🟢 BOOT[5/5]: Database matrices loaded.", flush=True)
        except Exception:
            print("⚠️ load_data failed; Continuing. Traceback:", flush=True)
            traceback.print_exc()
        asyncio.create_task(_bot_supervisor())

    asyncio.create_task(_late_start())
    await web_task

if __name__ == "__main__":
    import nest_asyncio
    nest_asyncio.apply() 
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 Safely shutting down terminal cores.", flush=True)
    except Exception as e:
        print("=========================================================", flush=True)
        print("🚨 FATAL CRASH DETECTED! PREVENTING CONTAINER EXIT...", flush=True)
        print("=========================================================", flush=True)
        traceback.print_exc()
        print("\n⏳ Diagnostic Mode: Container sleeping for 10 minutes...", flush=True)
        time.sleep(600)
