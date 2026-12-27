"""Unit and serialization tests for TelePyro+ against Kurigram types."""
import asyncio
from datetime import datetime, timedelta

import pytest
from pyrogram import enums, errors, raw, types

import telepyro_plus as tp


class FakeUser:
    def __init__(self, is_bot: bool, user_id: int = 101):
        self.is_bot = is_bot
        self.id = user_id


class FakeChat:
    def __init__(self, chat_id: int = -1001234567890):
        self.id = chat_id


class FakeMessage:
    def __init__(self, client, chat_id: int = -1001234567890, msg_id: int = 77):
        self._client = client
        self.chat = FakeChat(chat_id)
        self.id = msg_id


class FakeClient:
    """Records every call instead of hitting the network."""

    def __init__(self, is_bot: bool):
        self.me = FakeUser(is_bot)
        self.calls = []
        self.raise_once = None
        self.next_id = 100

    async def send_rich_message(self, chat_id, **kw):
        self.calls.append(("rich", chat_id, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def send_rich_message_draft(self, chat_id, **kw):
        self.calls.append(("draft", chat_id, kw))
        return True

    async def send_message(self, chat_id, text, **kw):
        self.calls.append(("plain", chat_id, text, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def edit_message_text(self, chat_id, message_id, *args, **kw):
        if self.raise_once is not None:
            err = self.raise_once
            self.raise_once = None
            raise err
        self.calls.append(("edit", chat_id, message_id, args, kw))
        return "edited"

    async def edit_message_reply_markup(self, chat_id, message_id, **kw):
        if self.raise_once is not None:
            err = self.raise_once
            self.raise_once = None
            raise err
        self.calls.append(("edit_markup", chat_id, message_id, kw))
        return "markup_edited"

    async def send_photo(self, chat_id, photo, **kw):
        self.calls.append(("photo", chat_id, photo, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def send_document(self, chat_id, document, **kw):
        self.calls.append(("document", chat_id, document, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def send_video(self, chat_id, video, **kw):
        self.calls.append(("video", chat_id, video, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def copy_message(self, chat_id, from_chat_id, message_id, **kw):
        self.calls.append(("copy", chat_id, from_chat_id, message_id, kw))
        self.next_id += 1
        return FakeMessage(self, chat_id if isinstance(chat_id, int) else -100, self.next_id)

    async def resolve_peer(self, peer_id):
        uid = int(peer_id) if isinstance(peer_id, int) or str(peer_id).lstrip("-").isdigit() else 42
        return raw.types.InputPeerUser(user_id=uid, access_hash=0)

    async def delete_messages(self, chat_id, message_ids):
        self.calls.append(("delete", chat_id, message_ids))
        return True


def run(coro):
    return asyncio.run(coro)


# ── builders & serialization ────────────────────────────────────────
def test_text_formatting_builders_return_correct_types():
    assert isinstance(tp.bold("x"), types.RichTextBold)
    assert isinstance(tp.italic("x"), types.RichTextItalic)
    assert isinstance(tp.link("x", "https://example.com"), types.RichTextUrl)
    assert isinstance(tp.code("x"), types.RichTextCode)
    assert isinstance(tp.ton_address("EQD...", "EQD..."), types.RichTextTonAddress)
    assert isinstance(tp.date_time("soon", timedelta(minutes=5), fmt="r"), types.RichTextDateTime)


def test_para_accepts_single_and_multiple_parts():
    single = tp.para("just text")
    assert single.text == "just text"

    multi = tp.para("Hello ", tp.bold("World"), "!")
    assert isinstance(multi.text, list)
    assert len(multi.text) == 3


def test_button_styles_and_kurigram_write_serialization():
    url_button = tp.url_btn("Docs", "https://example.com")
    assert url_button.style == tp.Style.DEFAULT

    cb_link = tp.link_btn("Inline Action", "act_1")
    assert cb_link.style == tp.Style.LINK

    card = tp.message(
        tp.heading("Title", size=3),
        tp.ordered_list("First", "Second", style="a"),
        tp.buttons(url_button, cb_link, tp.btn("Go", "go", style=tp.Style.PRIMARY), align="center"),
    )
    bot = FakeClient(is_bot=True)

    async def serialize():
        return await card.write(client=bot, chat_id=123)

    raw_msg = run(serialize())
    assert len(raw_msg.blocks) == 3


def test_html_and_markdown_message_accept_named_media():
    media = [tp.named_media("pic", tp.photo_media("photo.jpg"))]
    h = tp.html_message('<a href="tg://photo?id=pic">pic</a>', media=media)
    m = tp.markdown_message("[pic](tg://photo?id=pic)", media=media)
    assert h.media == media
    assert m.media == media


def test_heading_size_bounds_and_ordered_list_validation():
    with pytest.raises(ValueError):
        tp.heading("bad", size=7)
    with pytest.raises(ValueError):
        tp.ordered_list("a", style="invalid")


def test_buttons_row_enforces_1_to_8():
    row = tp.buttons(tp.btn("A", "a"), tp.url_btn("B", "https://example.com"))
    assert isinstance(row, types.InputRichBlockButtons)
    assert len(row.buttons) == 2

    row_from_list = tp.buttons([tp.btn("A", "a"), tp.btn("B", "b")])
    assert len(row_from_list.buttons) == 2

    with pytest.raises(ValueError):
        tp.buttons()
    with pytest.raises(ValueError):
        tp.buttons(*[tp.btn(str(i), str(i)) for i in range(9)])
    with pytest.raises(ValueError):
        tp.buttons(tp.btn("A", "a"), align="middle")


def test_message_and_text_shortcut():
    card = tp.message(tp.para("hi"), tp.divider())
    assert isinstance(card, types.InputRichMessage)
    assert len(card.blocks) == 2

    quick_msg = tp.text("hello there")
    assert isinstance(quick_msg, types.InputRichMessage)
    assert quick_msg.blocks[0].text == "hello there"


def test_inline_rich_article_wraps_input_rich_message_content():
    res = tp.inline_rich_article("Card", tp.text("hello"), description="desc")
    assert isinstance(res, types.InlineQueryResultArticle)
    assert isinstance(res.input_message_content, types.InputRichMessageContent)


# ── validation ──────────────────────────────────────────────────────
def test_validate_catches_telegram_constraints():
    valid = tp.message(tp.para("ok"), tp.buttons(tp.btn("Yes", "yes", style=tp.Style.SUCCESS)))
    assert tp.validate(valid) is valid

    bad_cb = tp.message(tp.buttons(tp.btn("Too long", "x" * 65)))
    with pytest.raises(tp.RichValidationError):
        tp.validate(bad_cb)

    bad_link = tp.message(tp.buttons(tp.url_btn("Site", "https://example.com", style=tp.Style.LINK)))
    assert any("Style.LINK" in err for err in tp.check(bad_link))

    bad_map = tp.message(tp.map_block(10.0, 20.0, zoom=30, width=9000, height=2000))
    errs = tp.check(bad_map)
    assert len(errs) >= 2

    draft_only = tp.message(tp.thinking("reasoning..."))
    with pytest.raises(tp.RichValidationError):
        tp.validate(draft_only)
    assert tp.validate(draft_only, for_draft=True) is draft_only


# ── plain-text & entity-native fallback rendering ───────────────────
def test_flatten_message_renders_formatting_and_structure():
    card = tp.message(
        tp.para("Hello ", tp.bold("World")),
        tp.divider(),
        tp.ordered_list("One", "Two", style="a"),
        tp.para(tp.code("x = 1")),
    )
    flat = tp.flatten_message(card)
    assert "**World**" in flat
    assert "a. One" in flat
    assert "b. Two" in flat
    assert "`x = 1`" in flat


def test_flatten_to_entities_handles_utf16_and_extracts_buttons():
    card = tp.message(
        tp.para("🧪 ", tp.bold("Test"), " ", tp.link("Docs", "https://example.com")),
        tp.buttons(tp.link_btn("Tap", "tap_1")),
    )
    res = tp.flatten_to_entities(card)
    assert res.text == "🧪 Test Docs"
    # "🧪 " is 2 UTF-16 code units + 1 space = offset 3
    assert res.entities[0].type == enums.MessageEntityType.BOLD
    assert res.entities[0].offset == 3
    assert res.entities[0].length == 4
    assert res.entities[1].type == enums.MessageEntityType.TEXT_LINK
    assert res.entities[1].url == "https://example.com"
    assert isinstance(res.reply_markup, types.InlineKeyboardMarkup)
    # Style.LINK maps cleanly to Style.DEFAULT on classic InlineKeyboardButton
    assert res.reply_markup.inline_keyboard[0][0].style == enums.ButtonStyle.DEFAULT


def test_html_message_fallback_preserves_block_breaks():
    msg = tp.html_message("<h1>Title</h1><p>Body</p>")
    assert tp.flatten_message(msg) == "Title\nBody"


# ── send / edit / stream safety wrappers ────────────────────────────
def test_send_uses_rich_message_for_bot_client():
    bot = FakeClient(is_bot=True)
    run(tp.send(bot, "-1001234567890", tp.text("hi"), message_thread_id=55))
    kind, chat_id, kw = bot.calls[-1]
    assert kind == "rich"
    assert chat_id == -1001234567890
    assert isinstance(chat_id, int)
    assert kw["message_thread_id"] == 55


def test_send_degrades_to_plain_text_and_entities_for_user_client():
    user = FakeClient(is_bot=False)
    run(tp.send(user, "123456789", tp.message(tp.para("hi ", tp.bold("there")))))
    kind, chat_id, text, kw = user.calls[-1]
    assert kind == "plain"
    assert chat_id == 123456789
    assert isinstance(chat_id, int)
    assert text == "hi there"
    assert kw["entities"][0].type == enums.MessageEntityType.BOLD


def test_username_chat_id_passes_through_untouched():
    bot = FakeClient(is_bot=True)
    run(tp.send(bot, "@somechannel", tp.text("hi")))
    _, chat_id, _ = bot.calls[-1]
    assert chat_id == "@somechannel"


def test_quick_and_quick_edit_shortcuts():
    user = FakeClient(is_bot=False)
    run(tp.quick(user, "999", "hi"))
    assert user.calls[-1][:3] == ("plain", 999, "hi")

    bot = FakeClient(is_bot=True)
    run(tp.quick_edit(bot, "-100555", 42, "edited"))
    kind, chat_id, message_id, _, kw = bot.calls[-1]
    assert (kind, chat_id, message_id) == ("edit", -100555, 42)
    assert isinstance(kw["rich_message"], types.InputRichMessage)


def test_safe_edit_suppresses_not_modified():
    bot = FakeClient(is_bot=True)
    bot.raise_once = errors.MessageNotModified()
    res = run(tp.safe_edit(bot, 123, 42, tp.text("same")))
    assert res is None


def test_stream_bot_draft_and_finalize():
    bot = FakeClient(is_bot=True)

    async def go():
        async with tp.stream(bot, "12345", min_interval=0.0, can_stop=True) as s:
            await s.think("analyzing...")
            await s.append("Hello ")
            await s.append("world!")

    run(go())
    kinds = [c[0] for c in bot.calls]
    assert kinds[:-1] == ["draft", "draft", "draft"]
    assert kinds[-1] == "rich"
    assert bot.calls[0][1] == 12345
    # Finalized send_rich_message omits InputRichBlockThinking (draft-only in Telegram)
    final_blocks = bot.calls[-1][2]["rich_message"].blocks
    assert not any(isinstance(b, types.InputRichBlockThinking) for b in final_blocks)


def test_stream_can_keep_thinking_as_details_in_final_message():
    bot = FakeClient(is_bot=True)

    async def go():
        async with tp.stream(bot, 12345, min_interval=0.0, keep_thinking="details") as s:
            await s.think("step 1")
            await s.set_text("Done")

    run(go())
    final_blocks = bot.calls[-1][2]["rich_message"].blocks
    assert isinstance(final_blocks[0], types.InputRichBlockDetails)


# ── UI components ───────────────────────────────────────────────────
def test_callback_store_owner_check_and_lookup():
    store = tp.CallbackStore(prefix="t:", default_ttl=60)
    token = store.put("del", {"id": 99}, owner_id=555)
    assert len(token.encode("utf-8")) <= 64
    assert store.resolve(token, user_id=555).data == {"id": 99}
    with pytest.raises(PermissionError):
        store.resolve(token, user_id=999)


def test_paginator_and_progress_card_and_preview():
    pager = tp.Paginator(
        items=[(f"User {i}", str(i)) for i in range(1, 8)],
        per_page=3,
        title="Users",
        headers=["Name", "ID"],
    )
    assert pager.total_pages == 3
    assert pager.parse_page("page:2") == 2
    page1 = pager.render(1)
    assert "USERS" in tp.preview(page1)

    card = tp.ProgressCard("Deploying", steps=["Build", "Push"], min_interval=0.0)
    bot = FakeClient(is_bot=True)
    run(card.start(bot, 123))
    run(card.update(50, "Halfway", completed_steps=1, force=True))
    run(card.finish())
    assert bot.calls[-1][0] == "edit"


def test_from_rich_message_roundtrip():
    incoming = types.RichMessage(
        blocks=[
            types.RichBlockSectionHeading(text="Header", size=2),
            types.RichBlockParagraph(text="Body"),
            types.RichBlockButtons(buttons=[tp.btn("OK", "ok", style=tp.Style.SUCCESS)]),
        ],
        is_rtl=False,
    )
    editable = tp.from_rich_message(incoming)
    assert isinstance(editable, types.InputRichMessage)
    assert len(editable.blocks) == 3
    assert isinstance(editable.blocks[0], types.InputRichBlockSectionHeading)
    assert isinstance(editable.blocks[2], types.InputRichBlockButtons)


def test_premium_components_build_validate_and_serialize():
    tabs = tp.tab_bar([tp.TabItem("a", "Overview"), ("b", "Stats")], active_id="a")
    assert len(tabs.buttons) == 2
    assert tabs.buttons[0].style == tp.Style.PRIMARY
    assert "• Overview •" in tabs.buttons[0].text

    toggles = tp.toggle_rows(
        [tp.ToggleOption("flag1", "Alerts", icon="🔔"), ("flag2", "Lock")],
        {"flag1": True, "flag2": False},
        columns=2,
    )
    assert len(toggles) == 1
    assert toggles[0].buttons[0].style == tp.Style.SUCCESS
    assert toggles[0].buttons[1].style == tp.Style.DANGER

    c = tp.card(
        "Dashboard",
        subtitle="Live view",
        blocks=[
            tp.callout("Everything healthy", title="Status", kind="success"),
            tp.kv_table({"Uptime": "99.9%", "Mode": "Pro"}, key_header="Key", val_header="Value", code_values=True),
            *tp.accordion([("Q1", "Answer 1"), ("Q2", [tp.para("Answer 2")])], open_first=True),
        ],
        buttons_rows=[tabs, *toggles],
        footer_text="v1.1",
    )
    tp.validate(c)
    bot = FakeClient(is_bot=True)

    async def serialize():
        return await c.write(client=bot, chat_id=123)

    raw_card = run(serialize())
    assert len(raw_card.blocks) >= 6

    conf = tp.confirm_card("Reset?", "Confirm reset", confirm_data="yes", warning="Cannot undo")
    tp.validate(conf)
    assert isinstance(conf, types.InputRichMessage)


def test_formatting_typography_and_exclusive_layouts():
    assert tp.small_caps("Panel") == "ᴘᴀɴᴇʟ"
    assert isinstance(tp.mention_id("Alex", 42), types.RichTextUrl)
    assert tp.mention_id("Alex", 42).url == "tg://user?id=42"
    assert tp.msg_link("Msg", -100123456, 9).url == "https://t.me/c/123456/9"
    assert tp.msg_link("Chan", "@demo", 5).url == "https://t.me/demo/5"

    card = tp.card(
        "Typography",
        blocks=[
            tp.breadcrumbs("Home", "Settings", "Security"),
            tp.para(*tp.badge("LIVE", "live"), " ", *tp.price(199, 499)),
            tp.para(*tp.kbd("Ctrl", "K"), " ", *tp.secret("token", label="Key")),
            tp.para(*tp.rating(4.5), " ", *tp.countdown(timedelta(minutes=10))),
            tp.meter("CPU", 60),
            tp.timeline([("done", "Step 1", "Ok"), ("active", "Step 2", "Running")]),
            tp.tree({"src": ["a.py", "b.py"]}, root="pkg/"),
            tp.diff_block("a = 1", "a = 2"),
            tp.bento_grid(hero=("Engine", "v1.1"), tiles=[("A", "1"), ("B", "2"), ("C", "3")]),
            tp.comparison_table(["Feature", "Normal", "Rich"], [["Tables", "No", "Yes"]]),
        ],
    )
    tp.validate(card)
    bot = FakeClient(is_bot=True)

    async def serialize():
        return await card.write(client=bot, chat_id=123)

    raw_card = run(serialize())
    assert len(raw_card.blocks) >= 10

    assert run(tp.get_effects(bot)) == []


def test_broadcast_cards_effects_and_delivery_engine():
    cards = [
        tp.promo_card(
            "Flash Sale",
            "50% off today",
            new_price=99,
            old_price=199,
            ends_at=timedelta(hours=2),
            coupon="SAVE50",
            cta_buttons=[tp.url_btn("Buy", "https://example.com")],
        ),
        tp.release_card(
            "v1.1.0",
            "New features",
            changes=[("Highlights", "Added broadcast engine")],
            before="old",
            after="new",
        ),
        tp.alert_card(
            "Maintenance",
            "Upgrading nodes",
            eta_steps=[("done", "Step 1", "Ready"), ("active", "Step 2", "Running")],
            ends_at=timedelta(minutes=30),
        ),
        tp.digest_card(
            "Weekly Digest",
            [("Item 1", "Details here")],
            summary_stats={"Sent": "100%"},
        ),
    ]
    bot = FakeClient(is_bot=True)

    async def serialize_all():
        for c in cards:
            tp.validate(c)
            raw_c = await c.write(client=bot, chat_id=123)
            assert len(raw_c.blocks) >= 2

    run(serialize_all())

    class EffectClient(FakeClient):
        def __init__(self):
            super().__init__(is_bot=True)
            self.behaviors = {}

        async def get_available_effects(self):
            return [
                types.AvailableEffect(id=1, emoji="🔥", effect_sticker_id=10, is_premium=True),
                types.AvailableEffect(id=2, emoji="🎉", effect_sticker_id=11, is_premium=False),
            ]

        async def send_rich_message(self, chat_id, **kw):
            behavior = self.behaviors.get(chat_id)
            if callable(behavior):
                behavior(chat_id, kw)
            return await super().send_rich_message(chat_id, **kw)

    ec = EffectClient()
    picked = run(tp.pick_effect(ec, "🎉"))
    assert picked is not None and picked.id == 2
    assert run(tp.pick_effect(ec, "🔥")).id == 2  # skips premium when free exists

    flood_once = {"done": False}

    def raise_flood(cid, kw):
        if not flood_once["done"]:
            flood_once["done"] = True
            raise errors.FloodWait(0)

    def raise_effect_bad(cid, kw):
        if kw.get("effect_id") is not None:
            raise errors.EffectChatInvalid()

    def raise_blocked(cid, kw):
        raise errors.UserIsBlocked()

    def raise_deactivated(cid, kw):
        raise errors.InputUserDeactivated()

    def raise_invalid(cid, kw):
        raise errors.PeerIdInvalid()

    def raise_other(cid, kw):
        raise RuntimeError("boom")

    ec.behaviors = {
        1: raise_flood,
        -100999: raise_effect_bad,
        2: raise_blocked,
        3: raise_deactivated,
        4: raise_invalid,
        5: raise_other,
    }

    report = run(
        tp.broadcast(
            ec,
            ["1", "-100999", 2, 3, 4, 5],
            lambda cid: tp.text(f"Hi {cid}"),
            rate_limit=0,
            effect_id=2,
            admin_chat_id=999,
            progress_interval=0.0,
        )
    )
    assert report.sent == [1, -100999]
    assert report.blocked == [2]
    assert report.deactivated == [3]
    assert report.invalid == [4]
    assert 5 in report.failed
    assert report.dead_ids == [2, 3, 4]
    summary = report.to_card()
    tp.validate(summary)
    assert "Broadcast Report" in tp.preview(summary).replace("BROADCAST REPORT", "Broadcast Report")

    cancel_ev = asyncio.Event()
    cancel_ev.set()
    cancelled_report = run(tp.broadcast(ec, [1, 2], tp.text("x"), rate_limit=0, cancel_event=cancel_ev))
    assert cancelled_report.cancelled is True
    assert cancelled_report.processed == 0

    dry_report = run(tp.broadcast(ec, ["10", "20"], tp.text("Dry"), dry_run=True))
    assert dry_report.dry_run is True
    assert dry_report.sent == [10, 20]
    assert "chat_id,status,error" in dry_report.to_csv()
    assert dry_report.to_dict()["dry_run"] is True
    assert '"dry_run": true' in dry_report.to_json()
    doc = dry_report.to_document("rep.csv")
    assert isinstance(doc, types.InputMediaDocument)
    assert doc.media.name == "rep.csv"


def test_templates_to_dict_and_render_template():
    spec = {
        "title": "Welcome {{user}}",
        "blocks": [
            {"type": "callout", "kind": "tip", "title": "Plan", "body": [{"type": "bold", "text": "{{plan}}"}]},
            {"type": "kv_table", "items": {"User": "{{user}}", "Tier": "{{plan}}"}, "code_values": True},
        ],
        "buttons": [[{"text": "OK", "callback_data": "ok:{{plan}}", "style": "success"}]],
        "footer": "v1.1",
    }
    msg = tp.render_template(spec, {"user": "Dev", "plan": "Pro"})
    tp.validate(msg)
    d = tp.to_dict(msg)
    rebuilt = tp.from_dict(d)
    tp.validate(rebuilt)
    assert "WELCOME DEV" in tp.preview(rebuilt)


def test_sqlite_callback_store_and_router(tmp_path):
    db_file = tmp_path / "callbacks.db"
    store1 = tp.CallbackStore(prefix="rt:", default_ttl=60, db_path=db_file)
    token = store1.put("greet", {"name": "Sam"}, owner_id=777)

    # Reload in a brand-new store instance (simulates bot restart)
    store2 = tp.CallbackStore(prefix="rt:", default_ttl=60, db_path=db_file)
    loaded = store2.resolve(token, user_id=777)
    assert loaded is not None and loaded.data == {"name": "Sam"}

    router = tp.Router(store=store2)
    seen = []

    @router.action("greet", owner_only=True, auto_answer=True)
    async def on_greet(ctx: tp.CallbackContext):
        seen.append((ctx.user_id, ctx.data["name"]))

    class FakeCQ:
        def __init__(self, data, user_id):
            self.data = data
            self.from_user = FakeUser(False, user_id=user_id)
            self.message = FakeMessage(FakeClient(True), 123, 55)
            self.answers = []

        async def answer(self, text=None, show_alert=False):
            self.answers.append((text, show_alert))

    bot = FakeClient(is_bot=True)
    bad_cq = FakeCQ(token, user_id=999)
    assert run(router.dispatch(bot, bad_cq)) is False
    assert bad_cq.answers[-1][1] is True  # show_alert=True on wrong owner

    good_cq = FakeCQ(token, user_id=777)
    assert run(router.dispatch(bot, good_cq)) is True
    assert seen == [(777, "Sam")]


def test_poll_view_and_send_temp():
    poll = tp.PollView("Best feature?", ["Broadcasts", "Tables", "Streaming"])
    poll.vote(1, 0)
    poll.vote(2, 0)
    poll.vote(3, 1)
    assert poll.total_voters == 3
    assert poll.parse_option("poll:2") == 2
    card = poll.render()
    tp.validate(card)
    assert "67%" in tp.preview(card)

    bot = FakeClient(is_bot=True)

    async def run_temp():
        h1 = await tp.send_temp(bot, 123, tp.text("OTP"), ttl=0.01)
        await h1.wait()
        h2 = await tp.send_temp(bot, 123, tp.text("Bye"), ttl=0.01, on_expire="delete")
        await h2.wait()

    run(run_temp())
    kinds = [c[0] for c in bot.calls]
    assert "edit" in kinds
    assert "delete" in kinds


def test_to_html_patch_message_and_extended_validation():
    msg = tp.card(
        "Export <Demo>",
        blocks=[
            tp.para(tp.marked("Hi"), " ", tp.math_inline("x^2")),
            tp.ordered_list("One", "Two", style="a"),
            tp.details("More", tp.para("Inside")),
            tp.table([[tp.table_cell("K", is_header=True), tp.table_cell("V")]]),
        ],
        buttons_rows=[tp.buttons(tp.btn("OK", "ok", style=tp.Style.SUCCESS), align="center")],
    )
    html_out = tp.to_html(msg)
    assert "<h2>Export &lt;Demo&gt;</h2>" in html_out
    assert "<mark>Hi</mark>" in html_out
    assert "<tg-math>x^2</tg-math>" in html_out
    assert "<ol>" in html_out
    assert "<details><summary>More</summary>" in html_out
    assert '<tg-button-row align="center">' in html_out

    patched = tp.patch_message(
        msg,
        prepend=[tp.para("Top")],
        replace_buttons=[tp.buttons(tp.btn("New", "new"))],
        footer_text="Updated",
    )
    tp.validate(patched)
    assert patched.blocks[0].text == "Top"
    assert isinstance(patched.blocks[-1], types.InputRichBlockFooter)

    assert any("custom_emoji_id" in e for e in tp.check(tp.message(tp.para(tp.custom_emoji("abc", "🔥")))))
    assert any("url must start" in e for e in tp.check(tp.message(tp.buttons(tp.url_btn("Bad", "ftp://x")))))
    assert any("table" in e for e in tp.check(tp.message(tp.table([]))))
    assert any("32768" in e for e in tp.check(tp.text("a" * (tp.MAX_RICH_MESSAGE_CHARS + 1))))


def test_templates_extended_roundtrip_and_split_fallback():
    original = tp.message(
        tp.ordered_list("Step A", "Step B", style="I", start=2),
        tp.para(
            tp.custom_emoji("5368324170671202286", "🔥"),
            " ",
            tp.date_time("now", datetime(2026, 12, 27, 12, 0), fmt="wDt"),
        ),
        tp.map_block(28.6, 77.2, zoom=12, width=400, height=200),
        tp.buttons(tp.webapp_btn("Mini App", "https://example.com/app")),
    )
    d = tp.to_dict(original)
    rebuilt = tp.from_dict(d)
    tp.validate(rebuilt)
    assert isinstance(rebuilt.blocks[0], types.InputRichBlockList)
    assert rebuilt.blocks[0].items[0].type == "I"
    assert rebuilt.blocks[0].items[0].value == 2
    assert isinstance(rebuilt.blocks[2], types.InputRichBlockMap)
    assert rebuilt.blocks[3].buttons[0].web_app.url == "https://example.com/app"

    user = FakeClient(is_bot=False)
    long_msg = tp.message(
        tp.para(("Word " * 900).strip()),
        tp.buttons(tp.btn("Done", "done")),
    )
    run(tp.send(user, 12345, long_msg, split_on_fallback=True))
    plain_calls = [c for c in user.calls if c[0] == "plain"]
    assert len(plain_calls) >= 2
    assert plain_calls[0][3].get("reply_markup") is None
    assert isinstance(plain_calls[-1][3].get("reply_markup"), types.InlineKeyboardMarkup)


def test_button_sanitization_grid_and_message_guards():
    # Bug 7 / Problem C: button labels strip bold/italic/code while preserving custom_emoji & date_time
    emoji_node = tp.custom_emoji("5368324170671202286", "🔥")
    dt_node = tp.date_time(tp.bold("Soon"), timedelta(minutes=5), fmt="r")
    clean_btn = tp.btn(["Hot ", tp.bold([tp.italic("Deal"), " "]), emoji_node], "deal")
    assert clean_btn.text == ["Hot Deal ", emoji_node]

    dt_btn = tp.url_btn(dt_node, "https://example.com")
    assert isinstance(dt_btn.text, types.RichTextDateTime)
    assert dt_btn.text.text == "Soon"

    # Manual invalid RichMessageButton still caught by tp.check()
    manual_bad = types.InputRichMessage(
        blocks=[tp.buttons(types.RichMessageButton(text=tp.bold("Bad"), callback_data="x"))]
    )
    assert any("only allows plain text" in e for e in tp.check(manual_bad))
    assert any("cannot be empty" in e for e in tp.check(types.InputRichMessage(blocks=[tp.buttons(types.RichMessageButton(text="", callback_data="x"))])))

    # button_grid auto-chunks and supports patterns
    btns = [tp.btn(f"Item {i}", f"item_{i}") for i in range(1, 10)]
    grid = tp.button_grid(btns, cols=3, align="center")
    assert [len(r.buttons) for r in grid] == [3, 3, 3]
    assert grid[0].align == "center"
    assert tp.button_grid([]) == []

    pgrid = tp.button_grid(btns[:5], pattern=(1, 2))
    assert [len(r.buttons) for r in pgrid] == [1, 2, 2]
    with pytest.raises(ValueError):
        tp.button_grid(btns, cols=9)

    # Bug 1: tp.message(*blocks) safely unwraps nested block messages, wraps bare text, flattens grids, and rejects HTML/buttons
    combined = tp.message(
        tp.text("Top"),
        "Middle string",
        tp.bold("Bold auto-para"),
        tp.button_grid(btns[:3], cols=2),
    )
    tp.validate(combined)
    assert len(combined.blocks) == 5
    bot = FakeClient(is_bot=True)

    async def serialize_combined():
        return await combined.write(client=bot, chat_id=123)

    raw_msg = run(serialize_combined())
    assert len(raw_msg.blocks) == 5
    assert tp._sanitize_button_text(tp.bold("Alias")) == "Alias"
    assert len(tp.buttons_grid(btns[:4], cols=2)) == 2

    with pytest.raises(TypeError):
        tp.message(tp.html_message("<b>x</b>"))
    with pytest.raises(TypeError):
        tp.message(tp.btn("Click", "c"))
    with pytest.raises(TypeError):
        tp.message(tp.list_item("One"))
    with pytest.raises(TypeError):
        tp.message(tp.inline_btn("Profile", user_id=42))

    # check() catches raw nested InputRichMessage if tp.message() was bypassed
    assert any("expected InputRichBlock" in e for e in tp.check(types.InputRichMessage(blocks=[tp.text("x")])))


def test_native_inline_reply_builders_and_converters():
    bot = FakeClient(is_bot=True)
    profile = tp.user_profile_btn("👤 Student", 123456, style=tp.Style.PRIMARY)
    pay = tp.pay_btn("⭐ Pay", style=tp.Style.LINK)  # LINK safely converts -> DEFAULT
    game = tp.game_btn("🎮 Play", icon_custom_emoji_id="5368324170671202286")
    pw_cb = tp.inline_btn(
        [tp.custom_emoji("5368324170671202286", "🔐"), " Confirm"],
        "confirm_2fa",
        requires_password=True,
        style=tp.Style.DANGER,
    )
    copy_b = tp.inline_btn("Copy", copy_text="SECRET", style=tp.Style.SUCCESS)

    assert pay.style == tp.Style.DEFAULT
    assert pw_cb.requires_password is True
    assert pw_cb.icon_custom_emoji_id == "5368324170671202286"
    assert isinstance(copy_b.copy_text, types.CopyTextButton)

    kb = tp.inline_markup(
        [profile, pay],
        tp.buttons(tp.link_btn("Rich Link", "r1"), tp.url_btn("Docs", "https://example.com")),
        [game, pw_cb, copy_b],
    )
    assert isinstance(kb, types.InlineKeyboardMarkup)
    assert kb.inline_keyboard[1][0].style == tp.Style.DEFAULT

    async def serialize_kb():
        return [await btn.write(bot) for row in kb.inline_keyboard for btn in row]

    serialized = run(serialize_kb())
    assert isinstance(serialized[0], raw.types.KeyboardInlineButton)
    assert serialized[0].style.bg_primary is True
    assert serialized[1].style is None  # Style.DEFAULT
    assert serialized[4].style.icon == 5368324170671202286

    # RichMessage with no buttons -> to_inline_keyboard returns None
    assert tp.to_inline_keyboard(tp.text("plain")) is None

    # Reply keyboard with style + Style.LINK protection
    rk = tp.reply_keyboard(
        tp.reply_btn("📍 Share Location", request_location=True, style=tp.Style.PRIMARY),
        tp.reply_btn("📞 Share Phone", request_contact=True, style=tp.Style.LINK),
        cols=2,
    )
    assert isinstance(rk, types.ReplyKeyboardMarkup)
    assert rk.keyboard[0][1].style == tp.Style.DEFAULT
    raw_kb_btn = rk.keyboard[0][0].write()
    assert raw_kb_btn.style.bg_primary is True


def test_delivery_schedule_edit_markup_and_media_wrappers():
    bot = FakeClient(is_bot=True)
    user = FakeClient(is_bot=False)

    rich_card = tp.message(
        tp.para("Promo ", tp.bold("Banner")),
        tp.buttons(tp.link_btn("Open", "open_1"), tp.btn("Buy", "buy", style=tp.Style.SUCCESS)),
    )

    # send() with schedule_date routes via send_message (since send_rich_message lacks schedule_date)
    run(tp.send(bot, "-100123", rich_card, schedule_date=timedelta(minutes=5), message_thread_id=12))
    kind, cid, txt, kw = bot.calls[-1]
    assert (kind, cid) == ("plain", -100123)
    assert txt == "Promo Banner"
    assert kw["schedule_date"] == timedelta(minutes=5)
    assert kw["message_thread_id"] == 12
    assert isinstance(kw["reply_markup"], types.InlineKeyboardMarkup)

    # edit() accepts schedule_date + tp.buttons(...) reply_markup
    run(tp.edit(bot, 123, 50, rich_card, schedule_date=timedelta(minutes=3), reply_markup=tp.buttons(tp.link_btn("R", "r"))))
    ekind, ecid, emid, _, ekw = bot.calls[-1]
    assert (ekind, ecid, emid) == ("edit", 123, 50)
    assert ekw["schedule_date"] == timedelta(minutes=3)
    assert isinstance(ekw["reply_markup"], types.InlineKeyboardMarkup)

    # edit_markup() handles Style.LINK -> DEFAULT, None clearing, and MessageNotModified suppression
    run(tp.edit_markup(bot, "-100999", 77, tp.buttons(tp.link_btn("Tap", "tap"))))
    mkind, mcid, mmid, mkw = bot.calls[-1]
    assert (mkind, mcid, mmid) == ("edit_markup", -100999, 77)
    assert mkw["reply_markup"].inline_keyboard[0][0].style == tp.Style.DEFAULT

    run(tp.edit_markup(bot, 123, 77, None))
    assert bot.calls[-1][3]["reply_markup"] is None

    bot.raise_once = errors.MessageNotModified()
    assert run(tp.edit_markup(bot, 123, 77, None)) is None

    # to_caption enforces 1024-char limit + UTF-16 entities + InlineKeyboardMarkup
    cap_res = tp.to_caption(tp.message(tp.para(tp.bold("X" * 1100)), tp.buttons(tp.btn("Go", "go"))))
    assert len(cap_res.text) <= 1024
    assert cap_res.entities[0].length <= 1024
    assert isinstance(cap_res.reply_markup, types.InlineKeyboardMarkup)

    # send_photo / send_document / send_video compile rich card on bots & strip markup on userbots
    run(tp.send_photo(bot, "-100555", "pic.jpg", rich_card, has_spoiler=True))
    pkind, pcid, pmedia, pkw = bot.calls[-1]
    assert (pkind, pcid, pmedia) == ("photo", -100555, "pic.jpg")
    assert pkw["caption"] == "Promo Banner"
    assert pkw["caption_entities"][0].type == enums.MessageEntityType.BOLD
    assert pkw["has_spoiler"] is True
    assert pkw["reply_markup"].inline_keyboard[0][0].style == tp.Style.DEFAULT

    run(tp.send_document(user, "999", "doc.pdf", rich_card))
    dkind, dcid, _, dkw = user.calls[-1]
    assert (dkind, dcid) == ("document", 999)
    assert "[Open] | [Buy]" in dkw["caption"]
    assert "reply_markup" not in dkw

    run(tp.send_video(bot, 123, "vid.mp4", "Plain cap", reply_markup=[tp.user_profile_btn("User", 777)]))
    vkind, vcid, vfile, vkw = bot.calls[-1]
    assert (vkind, vcid, vfile) == ("video", 123, "vid.mp4")
    assert vkw["caption"] == "Plain cap"
    assert vkw["reply_markup"].inline_keyboard[0][0].user_id == 777

    # copy_message preserves original reply_markup when omitted, clears on None, and attaches custom rich buttons
    run(tp.copy_message(bot, "-100222", "-100111", 5))
    assert "reply_markup" not in bot.calls[-1][4]
    run(tp.copy_message(bot, "-100222", "-100111", 5, reply_markup=None))
    assert bot.calls[-1][4]["reply_markup"] is None
    run(tp.copy_message(bot, "-100222", "-100111", 5, reply_markup=tp.buttons(tp.btn("OK", "ok", style=tp.Style.PRIMARY))))
    assert isinstance(bot.calls[-1][4]["reply_markup"], types.InlineKeyboardMarkup)
