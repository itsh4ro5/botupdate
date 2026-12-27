# -*- coding: utf-8 -*-
import asyncio
from datetime import timedelta
import json
import logging
import os
import re
import secrets
import time
import httpx
import config
from config import DB, is_admin, is_owner, save_data_async
import telepyro_plus as tp
from pyrogram import Client, types as pyro_types
from pyrogram.types import CallbackQuery, Message

from .common import get_args, is_admin_msg, is_owner_msg, send_card_reply, send_rich_with_effect

logger = logging.getLogger(__name__)

# Active interactive AI Study Tutor sessions (user_id -> bool)
AI_TUTOR_ACTIVE: set[int] = set()

# Runtime PollView cache hydrated cleanly from DB["LIVE_POLLS"]
_POLL_VIEWS: dict[str, tp.PollView] = {}

_SAMPLE_AI_QUESTIONS = [
    ("🏛️ Article 315 & UPSC", "What is Article 315 of Indian Constitution?"),
    ("🧪 Plaster of Paris Formula", "Explain Plaster of Paris chemical name and formula"),
    ("🌊 Brahmaputra River Origin", "Where does Brahmaputra river originate and what is Siang?"),
    ("🚀 SSC / Railway Batches", "Which batches are available for SSC JE and Railways?"),
]


def has_gemini_api_key() -> bool:
    key = (DB.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    return bool(key)


def _get_gemini_api_key() -> str:
    return (DB.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()


def _flatten_quiz_questions() -> list[dict]:
    tests = DB.get("MOCK_TESTS") or getattr(config, "DEFAULT_MOCK_TESTS", [])
    items: list[dict] = []
    for t in tests:
        t_title = t.get("title", "Mock Test")
        t_cat = t.get("category", "General")
        for q in t.get("questions", []):
            opts = q.get("options") or []
            if 2 <= len(opts) <= 8:
                items.append({
                    "test_title": t_title,
                    "category": t_cat,
                    "topic": q.get("topic", "General"),
                    "question": q.get("question", ""),
                    "options": list(opts),
                    "answer": int(q.get("answer", 0)),
                    "explanation": q.get("explanation", "Refer to course notes for complete derivation."),
                })
    return items


# =====================================================================
# 🤖 1. LIVE STREAMING AI STUDY TUTOR (DraftStream + thinking + Gemini/Local)
# =====================================================================

def build_ai_tutor_hub_card():
    engine_badge = (
        tp.badge("GEMINI STREAMING LIVE", "live")
        if has_gemini_api_key()
        else tp.badge("SMART SYLLABUS ENGINE", "info")
    )
    preset_btns = [
        tp.btn(label, f"ai_preset_{idx}", style=tp.Style.PRIMARY if idx == 0 else tp.Style.DEFAULT)
        for idx, (label, _) in enumerate(_SAMPLE_AI_QUESTIONS)
    ]
    return tp.card(
        "🤖 Live AI Study Tutor & Doubt Solver",
        subtitle="Real-time Streaming Concept Breakdown & Batch Finder",
        blocks=[
            tp.kv_table({"AI Engine": engine_badge, "Session Mode": tp.badge("INTERACTIVE ON", "ok")}),
            tp.callout(
                "Apna koi bhi study doubt, Constitutional Article, Science formula, exam strategy, ya "
                "batch inquiry direct chat me type karke bhejein — bot live stream karke jawab dega!",
                title="How to Use AI Mode",
                kind="tip",
            ),
            *tp.accordion(
                [
                    (
                        "✨ Sample Questions You Can Ask",
                        "• What is Article 315 of the Constitution?\n"
                        "• Explain Plaster of Paris formula\n"
                        "• Show SSC JE / Railway Foundation batches\n"
                        "• Latest 2026 Current Affairs or Govt Vacancies",
                    )
                ],
                open_first=False,
            ),
        ],
        buttons_rows=[
            *tp.button_grid(preset_btns, cols=2),
            tp.buttons(
                tp.btn("🧠 Launch Live Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS),
                tp.btn("🛑 Exit AI Mode", "ai_exit", style=tp.Style.DANGER),
            ),
        ],
        footer_text="Send any text doubt below or tap a quick topic above",
    )


def _build_local_tutor_answer(question: str) -> tuple[str, list[tuple[int, str, str]], str]:
    """Smart offline syllabus, QA, current-affairs, vacancies & batch matcher."""
    q_low = question.lower().strip()
    tokens = [w for w in re.findall(r"[a-z0-9]+", q_low) if len(w) >= 3]

    # 1. Search Quiz Knowledge Base
    best_q = None
    best_q_score = 0
    for q_item in _flatten_quiz_questions():
        hay = f"{q_item['topic']} {q_item['question']} {q_item['explanation']} {' '.join(q_item['options'])}".lower()
        score = sum(1 for tok in tokens if tok in hay)
        if score > best_q_score:
            best_q_score = score
            best_q = q_item

    # 2. Search Current Affairs & Vacancies
    ca_matches = []
    for ca in DB.get("CURRENT_AFFAIRS", getattr(config, "DEFAULT_CURRENT_AFFAIRS", [])):
        hay = f"{ca.get('topic', '')} {ca.get('title', '')} {ca.get('snippet', '')}".lower()
        if any(tok in hay for tok in tokens):
            ca_matches.append(ca)

    vac_matches = []
    for vac in DB.get("EXAM_VACANCIES", getattr(config, "DEFAULT_VACANCIES", [])):
        hay = f"{vac.get('org', '')} {vac.get('title', '')} {vac.get('eligibility', '')}".lower()
        if any(tok in hay for tok in tokens):
            vac_matches.append(vac)

    # 3. Search Matching Batches
    batch_matches: list[tuple[int, str, str]] = []
    for cid, cname in DB.get("ALL_CHATS", {}).items():
        if any(tok in str(cname).lower() for tok in tokens):
            btype = (
                "paid" if (cid in DB.get("PAID_CHANNELS", {}) or str(cid) in DB.get("PAID_CHANNELS", {}))
                else ("special" if (cid in DB.get("SPECIAL_CHANNELS", {}) or str(cid) in DB.get("SPECIAL_CHANNELS", {})) else "free")
            )
            try:
                batch_matches.append((int(cid), str(cname), btype))
            except Exception:
                pass

    lines: list[str] = []
    source_note = ""

    if best_q and best_q_score >= 2:
        ans_opt = best_q["options"][best_q["answer"]] if 0 <= best_q["answer"] < len(best_q["options"]) else ""
        lines.append(f"📚 Concept Match ({best_q['topic']})")
        lines.append(f"Question: {best_q['question']}")
        lines.append(f"✅ Key Fact / Answer: {ans_opt}")
        lines.append(f"💡 Explanation: {best_q['explanation']}")
        source_note = f"Mock Bank: {best_q['test_title']}"

    if ca_matches:
        lines.append("\n📰 Related Current Affairs:")
        for ca in ca_matches[:2]:
            lines.append(f"• [{ca.get('topic')}] {ca.get('title')}: {ca.get('snippet')}")
        source_note = source_note or "2026 Current Affairs Digest"

    if vac_matches:
        lines.append("\n📢 Matching Exam Vacancies:")
        for v in vac_matches[:2]:
            lines.append(f"• {v.get('org')} — {v.get('title')} (Posts: {v.get('total_posts')}, Last Date: {v.get('last_date')})")
        source_note = source_note or "2026 Recruitment Radar"

    if batch_matches:
        lines.append("\n📦 Recommended Batches on H4R:")
        for _, cname, btype in batch_matches[:3]:
            lines.append(f"• [{btype.upper()}] {cname}")

    if not lines:
        lines.extend([
            f"📌 Study Guidance for: \"{question[:120]}\"",
            "",
            "1️⃣ Concept Foundation: Topic ke core definitions aur standard textbook rules (NCERT / Laxmikanth / Standard Engg notes) pehle revise karein.",
            "2️⃣ Active Recall: Neeche '🧠 Launch Live Quiz' par click karke practice MCQs solve karein aur Daily Streak (+Coins) earn karein.",
            "3️⃣ Course Access: Agar aapko is subject ka dedicated batch chahiye toh search karein ya '🙋 Request Batch' submit karein.",
        ])
        if not has_gemini_api_key():
            source_note = "Local Smart Syllabus Engine (Owner can enable full LLM via /setgeminikey)"
    return "\n".join(lines).strip(), batch_matches[:3], source_note


async def _stream_gemini_sse(question: str):
    """Yield incremental text chunks from Gemini streaming endpoint if configured."""
    api_key = _get_gemini_api_key()
    if not api_key:
        return
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse&key={api_key}"
    payload = {
        "systemInstruction": {
            "parts": [
                {
                    "text": (
                        "You are H4R Study Hub's crisp Hinglish/English competitive exam tutor (UPSC, SSC, Railways, AE/JE). "
                        "Keep explanations clear, accurate, structured, and exam-focused under 2000 characters."
                    )
                }
            ]
        },
        "contents": [{"role": "user", "parts": [{"text": question}]}],
    }
    async with httpx.AsyncClient(timeout=35.0) as http:
        async with http.stream("POST", url, json=payload) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"Gemini HTTP {resp.status_code}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw_json = line[5:].strip()
                if not raw_json or raw_json == "[DONE]":
                    continue
                try:
                    data = json.loads(raw_json)
                    for cand in data.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            txt = part.get("text")
                            if txt:
                                yield txt
                except Exception:
                    continue


async def stream_ai_answer(client: Client, chat_id: int, question: str, *, thread_id: int | None = None):
    """Stream an AI Tutor answer live via TelePyro+ DraftStream with safe fallback."""
    question = question.strip()
    if not question:
        return

    full_answer = ""
    used_gemini = False
    batch_matches: list[tuple[int, str, str]] = []
    source_note = ""

    final_blocks: list = []

    async def _populate(streamer):
        nonlocal full_answer, used_gemini, batch_matches, source_note
        await streamer.think("🧠 Understanding your doubt & scanning syllabus knowledge base...")
        if has_gemini_api_key():
            try:
                buf = []
                async for chunk in _stream_gemini_sse(question):
                    buf.append(chunk)
                    await streamer.append(chunk)
                full_answer = "".join(buf).strip()
                if full_answer:
                    used_gemini = True
            except Exception as gem_err:
                logger.warning(f"Gemini stream fallback triggered: {gem_err}")

        if not full_answer:
            local_text, batch_matches, source_note = _build_local_tutor_answer(question)
            words = local_text.split(" ")
            step = max(4, len(words) // 10)
            for idx in range(0, len(words), step):
                part = " ".join(words[idx : idx + step]) + (" " if idx + step < len(words) else "")
                full_answer += part
                await streamer.append(part)
                await asyncio.sleep(0.05)
            full_answer = local_text

    # Use DraftStream (native animated streaming draft on bots)
    draft_succeeded = False
    final_sent_msg = None
    try:
        async with tp.stream(
            client,
            chat_id,
            message_thread_id=thread_id,
            keep_thinking="details",
            min_interval=0.28,
            auto_finalize=False,
        ) as s:
            await _populate(s)
            btn_rows = []
            for b_cid, b_name, b_type in batch_matches[:2]:
                btn_rows.append(tp.buttons(tp.btn(f"📦 {b_name[:28]} ({b_type.upper()})", f"binfo_{b_cid}", style=tp.Style.SUCCESS)))
            btn_rows.append(
                tp.buttons(
                    tp.btn("🤖 Ask Another Doubt", "ai_ask_more", style=tp.Style.PRIMARY),
                    tp.btn("🧠 Live Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS),
                )
            )
            btn_rows.append(
                tp.buttons(
                    tp.btn("🛑 Exit AI Mode", "ai_exit", style=tp.Style.DANGER),
                    tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DEFAULT),
                )
            )
            blocks = [
                tp.kv_table(
                    {
                        "Doubt": question[:64],
                        "Engine": tp.badge("GEMINI AI" if used_gemini else "SMART TUTOR", "live" if used_gemini else "info"),
                    }
                ),
                tp.para(full_answer[:3800]),
            ]
            if source_note:
                blocks.append(tp.callout(source_note, title="Reference", kind="info"))

            final_card = tp.card("🤖 AI Study Tutor Response", blocks=blocks, buttons_rows=btn_rows)
            final_sent_msg = await s.finalize(final_card)
            draft_succeeded = True
            return final_sent_msg
    except Exception as draft_err:
        logger.debug(f"DraftStream fallback for chat {chat_id}: {draft_err}")

    if not draft_succeeded:
        if not full_answer:
            full_answer, batch_matches, source_note = _build_local_tutor_answer(question)
        btn_rows = [
            tp.buttons(
                tp.btn("🤖 Ask Another Doubt", "ai_ask_more", style=tp.Style.PRIMARY),
                tp.btn("🧠 Live Quiz", "menu_quick_quiz", style=tp.Style.SUCCESS),
            ),
            tp.buttons(
                tp.btn("🛑 Exit AI Mode", "ai_exit", style=tp.Style.DANGER),
                tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DEFAULT),
            ),
        ]
        blocks = [tp.para(full_answer[:3800])]
        if source_note:
            blocks.append(tp.callout(source_note, kind="info"))
        send_kw = {"message_thread_id": int(thread_id)} if thread_id else {}
        return await tp.send(
            client,
            chat_id,
            tp.card("🤖 AI Study Tutor Response", blocks=blocks, buttons_rows=btn_rows),
            **send_kw,
        )


async def handle_ai_tutor_message(client: Client, message: Message) -> bool:
    if not message.from_user or message.from_user.id not in AI_TUTOR_ACTIVE:
        return False
    text = (message.text or message.caption or "").strip()
    if not text:
        return False
    if text.lower() in ("/exit", "exit", "stop", "cancel", "/cancel"):
        AI_TUTOR_ACTIVE.discard(message.from_user.id)
        await send_card_reply(
            client,
            message,
            tp.card(
                "🛑 AI Tutor Mode Exited",
                blocks=[tp.callout("Ab aapke messages wapas normal bot search/support me jayenge.", kind="info")],
                buttons_rows=[tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.PRIMARY))],
            ),
        )
        return True
    thread_id = getattr(message, "message_thread_id", None)
    await stream_ai_answer(client, message.chat.id, text, thread_id=thread_id)
    return True


async def cmd_ai(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    from .common import USER_FLOW_STATE
    USER_FLOW_STATE.pop(uid, None)
    AI_TUTOR_ACTIVE.add(uid)
    args = get_args(message)
    if args:
        question = " ".join(args).strip()
        thread_id = getattr(message, "message_thread_id", None)
        return await stream_ai_answer(client, message.chat.id, question, thread_id=thread_id)
    await send_card_reply(client, message, build_ai_tutor_hub_card())


async def cmd_set_gemini_key(client: Client, message: Message):
    if not is_owner_msg(message):
        return
    args = get_args(message)
    if not args:
        has_k = has_gemini_api_key()
        return await send_card_reply(
            client,
            message,
            tp.card(
                "🔑 Gemini AI Configuration",
                blocks=[
                    tp.kv_table(
                        {"Status": tp.badge("CONFIGURED", "live") if has_k else tp.badge("NOT SET", "warn")}
                    ),
                    tp.callout("Usage: /setgeminikey <GEMINI_API_KEY> (or 'clear' to remove)", kind="info"),
                ],
                buttons_rows=[tp.buttons(tp.btn("🔙 Owner Terminal", "dash_home", style=tp.Style.PRIMARY))],
            ),
        )
    val = args[0].strip()
    if val.lower() == "clear":
        DB["GEMINI_API_KEY"] = ""
        await save_data_async()
        return await send_card_reply(
            client,
            message,
            tp.card("🗑️ Gemini API Key Cleared", blocks=[tp.callout("AI Tutor ab Local Smart Syllabus Engine use karega.", kind="warn")]),
        )
    DB["GEMINI_API_KEY"] = val
    await save_data_async()
    masked = (val[:4] + "..." + val[-4:]) if len(val) > 10 else "****"
    await send_card_reply(
        client,
        message,
        tp.card(
            "✅ Gemini AI Live Enabled!",
            blocks=[
                tp.para(*tp.secret(masked, label="Saved Key")),
                tp.callout("/ai aur '🤖 AI Doubt Solver' me ab real-time Gemini streaming active ho gayi hai!", kind="success"),
            ],
            buttons_rows=[tp.buttons(tp.btn("🤖 Test AI Tutor Now", "menu_ai_tutor", style=tp.Style.SUCCESS))],
        ),
    )


# =====================================================================
# 📊 2. LIVE INTERACTIVE POLLS & QUIZ ARENA (tp.PollView)
# =====================================================================

def _get_or_create_poll_view(poll_id: str) -> tuple[tp.PollView | None, dict | None]:
    poll_rec = DB.get("LIVE_POLLS", {}).get(poll_id)
    if not poll_rec:
        return None, None
    pv = _POLL_VIEWS.get(poll_id)
    if pv is None:
        pv = tp.PollView(
            poll_rec["question"],
            poll_rec["options"],
            prefix=f"tpp:{poll_id}:",
            title=poll_rec.get("title", "📊 Live Poll"),
            multi_select=bool(poll_rec.get("multi_select", False)),
            allow_change=bool(poll_rec.get("allow_change", True)),
        )
        pv.closed = bool(poll_rec.get("closed", False))
        for voter_s, picks in poll_rec.get("votes", {}).items():
            try:
                pv._votes[int(voter_s)] = set(int(i) for i in picks)
            except Exception:
                pass
        _POLL_VIEWS[poll_id] = pv
    return pv, poll_rec


def create_live_poll_record(
    question: str,
    options: list[str],
    *,
    poll_id: str | None = None,
    title: str = "📊 Live Interactive Poll",
    creator_id: int = 0,
    multi_select: bool = False,
    allow_change: bool = True,
    quiz_answer: int | None = None,
    quiz_explanation: str | None = None,
    quiz_idx: int | None = None,
) -> tuple[str, tp.PollView]:
    pid = poll_id or f"p{secrets.token_hex(3)}"
    rec = {
        "title": title,
        "question": question,
        "options": list(options[:8]),
        "multi_select": multi_select,
        "allow_change": allow_change,
        "closed": False,
        "creator_id": creator_id,
        "votes": {},
        "quiz_answer": quiz_answer,
        "quiz_explanation": quiz_explanation,
        "quiz_idx": quiz_idx,
        "created_at": time.time(),
    }
    DB.setdefault("LIVE_POLLS", {})[pid] = rec
    _POLL_VIEWS.pop(pid, None)
    pv, _ = _get_or_create_poll_view(pid)
    assert pv is not None
    return pid, pv


def render_live_poll_card(poll_id: str, *, include_admin_actions: bool = False, show_explanation: bool = False):
    pv, rec = _get_or_create_poll_view(poll_id)
    if not pv or not rec:
        return None
    extra_rows: list[pyro_types.InputRichBlockButtons] = []
    if rec.get("quiz_answer") is not None:
        q_idx = int(rec.get("quiz_idx") or 0)
        total_qs = max(1, len(_flatten_quiz_questions()))
        next_idx = (q_idx + 1) % total_qs
        extra_rows.append(
            tp.buttons(
                tp.btn("💡 Answer & Solution", f"qquiz_exp_{q_idx}", style=tp.Style.PRIMARY),
                tp.btn("⏭️ Next Question", f"qquiz_next_{next_idx}", style=tp.Style.SUCCESS),
            )
        )
        extra_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))
    elif include_admin_actions:
        extra_rows.append(
            tp.buttons(
                tp.btn("📢 Broadcast Poll to All", f"poll_bc_{poll_id}", style=tp.Style.SUCCESS),
                tp.btn("🔓 Reopen Poll" if pv.closed else "🔒 Close Poll", f"poll_close_{poll_id}", style=tp.Style.PRIMARY),
            )
        )
        extra_rows.append(tp.buttons(tp.btn("🏠 Main Menu", "u_main", style=tp.Style.DANGER)))

    card_msg = pv.render(extra_rows=extra_rows)
    if show_explanation and rec.get("quiz_answer") is not None:
        ans_idx = int(rec["quiz_answer"])
        ans_label = rec["options"][ans_idx] if 0 <= ans_idx < len(rec["options"]) else "N/A"
        expl = rec.get("quiz_explanation") or "Concept explanation complete."
        existing_btns = [b for b in (card_msg.blocks or []) if isinstance(b, pyro_types.InputRichBlockButtons)]
        card_msg = tp.patch_message(
            card_msg,
            append=[
                tp.divider(),
                tp.callout(f"Correct Option: {ans_idx + 1}. {ans_label}\n\n{expl}", title="📖 Verified Explanation", kind="success"),
            ],
            replace_buttons=existing_btns,
        )
    return card_msg


def build_quiz_poll_card(q_idx: int = 0, *, show_explanation: bool = False):
    questions = _flatten_quiz_questions()
    if not questions:
        return tp.card("🧠 Live Practice Quiz", blocks=[tp.callout("Abhi koi quiz questions available nahi hain.", kind="warn")])
    idx = q_idx % len(questions)
    q_data = questions[idx]
    pid = f"qz{idx}"
    if pid not in DB.get("LIVE_POLLS", {}):
        create_live_poll_record(
            q_data["question"],
            q_data["options"],
            poll_id=pid,
            title=f"🧠 Live Quiz #{idx + 1}/{len(questions)} • {q_data['topic']}",
            allow_change=True,
            quiz_answer=q_data["answer"],
            quiz_explanation=q_data["explanation"],
            quiz_idx=idx,
        )
    return render_live_poll_card(pid, show_explanation=show_explanation)


async def cmd_quickquiz(client: Client, message: Message):
    if not message.from_user:
        return
    card = build_quiz_poll_card(0, show_explanation=False)
    await send_card_reply(client, message, card)


async def cmd_createpoll(client: Client, message: Message):
    if not is_admin_msg(message):
        return
    raw = (message.text or "").split(" ", 1)
    body = raw[1].strip() if len(raw) > 1 else ""
    parts = [p.strip() for p in body.split("|") if p.strip()]
    if len(parts) < 3:
        return await send_card_reply(
            client,
            message,
            tp.card(
                "📊 Create Live Interactive Poll",
                blocks=[
                    tp.callout(
                        "Format: /createpoll Question | Option 1 | Option 2 | Option 3 (max 8 options)",
                        kind="info",
                    ),
                    tp.para("Example: ", tp.code("/createpoll Which subject next? | Polity | Science | Current Affairs")),
                ],
            ),
        )
    question = parts[0]
    options = parts[1:9]
    pid, _ = create_live_poll_record(
        question,
        options,
        title="📊 Live Community Poll",
        creator_id=message.from_user.id if message.from_user else 0,
    )
    await save_data_async()
    poll_card = render_live_poll_card(pid, include_admin_actions=True)
    await send_card_reply(client, message, poll_card)


# =====================================================================
# ⏱️ 3. EPHEMERAL / AUTO-EXPIRE MESSAGE COMMAND (tp.send_temp)
# =====================================================================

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
                    tp.para("Example: ", tp.code("/tempmsg 30 Flash Quiz starts in 30 seconds!")),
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


# =====================================================================
# CALLBACK ROUTER FOR AI STUDIO & LIVE POLLS
# =====================================================================

async def handle_ai_studio_callback(client: Client, q: CallbackQuery) -> bool:
    uid = q.from_user.id
    data = q.data or ""

    if data == "menu_ai_tutor" or data == "ai_ask_more":
        await q.answer()
        from .common import USER_FLOW_STATE
        USER_FLOW_STATE.pop(uid, None)
        AI_TUTOR_ACTIVE.add(uid)
        await tp.safe_edit(client, q.message.chat.id, q.message.id, build_ai_tutor_hub_card())
        return True

    if data.startswith("ai_preset_"):
        try:
            idx = int(data.split("_")[-1])
            _, preset_q = _SAMPLE_AI_QUESTIONS[idx]
        except Exception:
            return False
        from .common import USER_FLOW_STATE
        USER_FLOW_STATE.pop(uid, None)
        AI_TUTOR_ACTIVE.add(uid)
        await q.answer("🤖 AI Streaming Answer...")
        thread_id = getattr(q.message, "message_thread_id", None)
        await stream_ai_answer(client, q.message.chat.id, preset_q, thread_id=thread_id)
        return True

    if data == "ai_exit":
        AI_TUTOR_ACTIVE.discard(uid)
        await q.answer("🛑 AI Mode Exited")
        from .menus import show_user_menu_cb
        await show_user_menu_cb(client, q)
        return True

    if data == "menu_quick_quiz":
        await q.answer()
        card = build_quiz_poll_card(0, show_explanation=False)
        await tp.safe_edit(client, q.message.chat.id, q.message.id, card)
        return True

    if data.startswith("qquiz_next_"):
        idx = int(data.split("_")[-1]) if data.split("_")[-1].isdigit() else 0
        await q.answer()
        card = build_quiz_poll_card(idx, show_explanation=False)
        await tp.safe_edit(client, q.message.chat.id, q.message.id, card)
        return True

    if data.startswith("qquiz_exp_"):
        idx = int(data.split("_")[-1]) if data.split("_")[-1].isdigit() else 0
        await q.answer("📖 Solution revealed!")
        card = build_quiz_poll_card(idx, show_explanation=True)
        await tp.safe_edit(client, q.message.chat.id, q.message.id, card)
        return True

    if data.startswith("tpp:"):
        parts = data.split(":")
        if len(parts) != 3:
            return False
        pid, opt_raw = parts[1], parts[2]
        pv, rec = _get_or_create_poll_view(pid)
        if not pv or not rec:
            await q.answer("❌ Yeh poll expire ho chuka hai.", show_alert=True)
            return True
        if not opt_raw.isdigit():
            return False
        opt_idx = int(opt_raw)
        toast = pv.vote(uid, opt_idx)
        rec.setdefault("votes", {})[str(uid)] = sorted(pv._votes.get(uid, set()))
        asyncio.create_task(save_data_async())

        if rec.get("quiz_answer") is not None:
            is_right = opt_idx == int(rec["quiz_answer"])
            toast = f"✅ Correct Answer! ({pv.options[opt_idx]})" if is_right else "❌ Incorrect! Tap 💡 Answer & Solution below."
        await q.answer(toast[:190], show_alert=False)

        updated = render_live_poll_card(
            pid,
            include_admin_actions=is_admin(uid) and rec.get("quiz_answer") is None,
            show_explanation=False,
        )
        if updated:
            await tp.safe_edit(client, q.message.chat.id, q.message.id, updated)
        return True

    if data.startswith("poll_close_"):
        if not is_admin(uid):
            await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            return True
        pid = data.replace("poll_close_", "", 1)
        pv, rec = _get_or_create_poll_view(pid)
        if not pv or not rec:
            await q.answer("❌ Poll not found.", show_alert=True)
            return True
        pv.closed = not pv.closed
        rec["closed"] = pv.closed
        await save_data_async()
        await q.answer("🔒 Poll Closed!" if pv.closed else "🔓 Poll Reopened!", show_alert=True)
        updated = render_live_poll_card(pid, include_admin_actions=True)
        if updated:
            await tp.safe_edit(client, q.message.chat.id, q.message.id, updated)
        return True

    if data.startswith("poll_bc_"):
        if not is_admin(uid):
            await q.answer("❌ Sirf admins ke liye.", show_alert=True)
            return True
        pid = data.replace("poll_bc_", "", 1)
        poll_card = render_live_poll_card(pid, include_admin_actions=False)
        if not poll_card:
            await q.answer("❌ Poll not found.", show_alert=True)
            return True
        targets = [int(u) for u in DB.get("USER_DATA", {}).keys() if str(u).lstrip("-").isdigit()]
        await q.answer(f"🚀 Broadcasting Poll to {len(targets)} users...", show_alert=True)
        report = await tp.broadcast(
            client,
            targets,
            poll_card,
            rate_limit=25.0,
            admin_chat_id=q.message.chat.id,
        )
        await send_rich_with_effect(client, q.message.chat.id, report.to_card(title="📊 Live Poll Broadcast Report"))
        return True

    return False
