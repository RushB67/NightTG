"""Автотесты ночного Telegram-автоответчика (только моки, без сети и ключей)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import custom_dns
import night_tg


@dataclass
class FakeOnline:
    expires: datetime | None = None


@dataclass
class FakeOffline:
    was_online: datetime


@dataclass
class FakeRecently:
    pass


@dataclass
class FakeUpdateStatusRequest:
    offline: bool


@dataclass
class FakeSender:
    id: int
    first_name: str = "User"
    last_name: str = ""
    username: str | None = None
    bot: bool = False


class FakeEvent:
    def __init__(
        self,
        sender: FakeSender | None,
        raw_text: str = "Привет",
        *,
        is_private: bool = True,
        is_group: bool = False,
        is_channel: bool = False,
        out: bool = False,
    ) -> None:
        self._sender = sender
        self.raw_text = raw_text
        self.is_private = is_private
        self.is_group = is_group
        self.is_channel = is_channel
        self.out = out
        self.mark_read_called = False

    async def get_sender(self) -> FakeSender | None:
        return self._sender

    async def mark_read(self) -> None:
        self.mark_read_called = True
        raise AssertionError("mark_read не должен вызываться")


class FakeTelegramClient:
    def __init__(self, my_id: int = 1, status: object = None) -> None:
        self.me = SimpleNamespace(id=my_id, first_name="Owner", status=status)
        self.sent_messages: list[tuple[object, str]] = []
        self.requests: list[object] = []
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def get_me(self) -> SimpleNamespace:
        return self.me

    async def send_message(self, target: object, text: str) -> None:
        self.sent_messages.append((target, text))

    async def send_read_acknowledge(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("send_read_acknowledge не должен вызываться")

    async def __call__(self, request: object) -> bool:
        self.requests.append(request)
        return True


class FakeInteractionsAPI:
    def __init__(self, response_text: str = "Не в сети, отвечу утром.", error: Exception | None = None) -> None:
        self.response_text = response_text
        self.error = error
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(output_text=self.response_text)


class FakeGeminiClient:
    def __init__(self, response_text: str = "Не в сети, отвечу утром.", error: Exception | None = None) -> None:
        self.interactions = FakeInteractionsAPI(response_text=response_text, error=error)


def _local_dt(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    tz = timezone(timedelta(hours=3))
    return datetime(year, month, day, hour, minute, tzinfo=tz)


class NightResponderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.log_path = Path(self.tmpdir.name) / "night_log.jsonl"
        self.now_local = _local_dt(2026, 12, 16, 23, 30)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.sleep_calls: list[float] = []

        old_offline = FakeOffline(was_online=self.now_utc - timedelta(seconds=600))
        self.tg = FakeTelegramClient(my_id=100, status=old_offline)
        self.ai = FakeGeminiClient()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _make_responder(
        self,
        *,
        skip_ids: frozenset[int] = frozenset(),
        ai: FakeGeminiClient | None = None,
        sleep_fn=None,
    ) -> night_tg.NightResponder:
        async def fake_sleep(seconds: float) -> None:
            self.sleep_calls.append(seconds)
            await asyncio.sleep(0)

        responder = night_tg.NightResponder(
            tg_client=self.tg,
            ai_client=ai or self.ai,
            skip_ids=skip_ids,
            log_path=self.log_path,
            now_local_fn=lambda: self.now_local,
            now_utc_fn=lambda: self.now_utc,
            sleep_fn=sleep_fn or fake_sleep,
            status_online_cls=FakeOnline,
            status_offline_cls=FakeOffline,
            update_status_cls=FakeUpdateStatusRequest,
        )
        responder.my_id = self.tg.me.id
        return responder

    async def _flush_timers(self, responder: night_tg.NightResponder) -> None:
        tasks = list(responder.timers.values())
        if tasks:
            await asyncio.gather(*tasks)

    async def test_night_window_and_midnight_wrap(self) -> None:
        self.assertFalse(night_tg.is_night(_local_dt(2026, 12, 16, 21, 59)))
        self.assertTrue(night_tg.is_night(_local_dt(2026, 12, 16, 22, 0)))
        self.assertTrue(night_tg.is_night(_local_dt(2026, 12, 16, 23, 59)))
        self.assertTrue(night_tg.is_night(_local_dt(2026, 12, 17, 0, 0)))
        self.assertTrue(night_tg.is_night(_local_dt(2026, 12, 17, 5, 59)))
        self.assertFalse(night_tg.is_night(_local_dt(2026, 12, 17, 6, 0)))
        self.assertFalse(night_tg.is_night(_local_dt(2026, 12, 17, 14, 0)))

        self.assertEqual(
            night_tg.night_key(_local_dt(2026, 12, 16, 23, 15)),
            night_tg.night_key(_local_dt(2026, 12, 17, 2, 40)),
        )

        # Вне окна (день выключен через day_start == day_end): 0 вызовов LLM и 0 отправленных сообщений
        self.now_local = _local_dt(2026, 12, 17, 12, 0)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(hours=2))
        responder = self._make_responder()
        responder.day_start_hour = 6
        responder.day_end_hour = 6
        await responder.on_message(FakeEvent(FakeSender(201, "Анна"), "Привет"))
        await self._flush_timers(responder)

        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

    async def test_online_grace_period_and_offline_reset(self) -> None:
        responder = self._make_responder()

        # При старте статус сбрасывается в offline=True
        await responder.start()
        self.assertEqual(self.tg.requests, [FakeUpdateStatusRequest(offline=True)])
        self.tg.requests.clear()

        sender = FakeSender(202, "Иван", username="ivan")

        # 1. Владелец онлайн -> пропуск, 0 вызовов LLM
        self.tg.me.status = FakeOnline()
        await responder.on_message(FakeEvent(sender, "Ты тут?"))
        await self._flush_timers(responder)
        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

        # 2. Недавно вышел (120с < OFFLINE_GRACE_SEC=180) -> пропуск, 0 вызовов LLM
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(seconds=120))
        await responder.on_message(FakeEvent(sender, "Точно спишь?"))
        await self._flush_timers(responder)
        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

        # 3. Скрытый статус -> безопасный пропуск, 0 вызовов LLM
        self.tg.me.status = FakeRecently()
        await responder.on_message(FakeEvent(sender, "Ау"))
        await self._flush_timers(responder)
        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

        # 4. Офлайн ровно 180с -> отправка ответа и сброс в offline=True
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(seconds=180))
        await responder.on_message(FakeEvent(sender, "Доброй ночи"))
        await self._flush_timers(responder)
        self.assertEqual(len(self.ai.interactions.calls), 1)
        self.assertEqual(len(self.tg.sent_messages), 1)
        self.assertEqual(self.tg.sent_messages[0][0], 202)
        self.assertEqual(self.tg.requests, [FakeUpdateStatusRequest(offline=True)])

    async def test_filters_skip_bots_groups_channels_self_skip_ids_and_no_mark_read(self) -> None:
        responder = self._make_responder(skip_ids=frozenset({555}))

        events = [
            FakeEvent(FakeSender(301, "Bot", bot=True), "ping"),
            FakeEvent(FakeSender(302, "GroupUser"), "msg", is_private=False, is_group=True),
            FakeEvent(FakeSender(303, "Channel"), "post", is_private=False, is_channel=True),
            FakeEvent(FakeSender(100, "Owner"), "self"),
            FakeEvent(FakeSender(304, "Out"), "out", out=True),
            FakeEvent(FakeSender(555, "Boss"), "urgent"),
        ]
        for ev in events:
            await responder.on_message(ev)
        await self._flush_timers(responder)

        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])
        for ev in events:
            self.assertFalse(ev.mark_read_called)

        # Нормальное сообщение тоже не должно вызывать mark_read
        valid_ev = FakeEvent(FakeSender(305, "Олег"), "Привет!")
        await responder.on_message(valid_ev)
        await self._flush_timers(responder)
        self.assertFalse(valid_ev.mark_read_called)
        self.assertEqual(len(self.tg.sent_messages), 1)

    async def test_debounce_truncation_once_per_night_and_media(self) -> None:
        gate = asyncio.Event()
        recorded_delays: list[float] = []

        async def controllable_sleep(seconds: float) -> None:
            recorded_delays.append(seconds)
            await gate.wait()

        responder = self._make_responder(sleep_fn=controllable_sleep)
        alice = FakeSender(401, "Алиса", username="alice")

        # 3 сообщения подряд должны склеиться в 1 вызов LLM с задержкой 25с и обрезкой до 500
        await responder.on_message(FakeEvent(alice, "Привет"))
        await asyncio.sleep(0)
        await responder.on_message(FakeEvent(alice, "Ты спишь?"))
        await asyncio.sleep(0)
        await responder.on_message(FakeEvent(alice, "A" * 800))
        await asyncio.sleep(0)

        self.assertIn(25, recorded_delays)
        gate.set()
        await self._flush_timers(responder)

        self.assertEqual(len(self.ai.interactions.calls), 1)
        call = self.ai.interactions.calls[0]
        self.assertEqual(call["model"], "gemini-3.5-flash-lite")
        self.assertFalse(call["store"])
        self.assertIn("system_instruction", call)
        self.assertEqual(len(str(call["input"])), 500)
        self.assertTrue(str(call["input"]).startswith("Привет / Ты спишь? / A"))
        self.assertEqual(len(self.tg.sent_messages), 1)

        # Повторное сообщение после полуночи той же ночью -> 0 вызовов LLM, 0 вторых ответов
        self.now_local = _local_dt(2026, 12, 17, 1, 15)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(minutes=30))
        await responder.on_message(FakeEvent(alice, "Ещё вопрос"))
        await self._flush_timers(responder)

        self.assertEqual(len(self.ai.interactions.calls), 1)
        self.assertEqual(len(self.tg.sent_messages), 1)

        # Медиа/голосовое от нового отправителя -> 0 вызовов LLM, отправляется шаблон MEDIA_REPLY
        bob = FakeSender(402, "Боб")
        await responder.on_message(FakeEvent(bob, ""))
        await self._flush_timers(responder)

        self.assertEqual(len(self.ai.interactions.calls), 1)
        self.assertEqual(len(self.tg.sent_messages), 2)
        self.assertEqual(self.tg.sent_messages[1], (402, night_tg.MEDIA_REPLY))

    async def test_fallback_on_429_and_generic_error(self) -> None:
        # Ошибка 429
        ai_429 = FakeGeminiClient(error=RuntimeError("429 RESOURCE_EXHAUSTED"))
        responder = self._make_responder(ai=ai_429)
        await responder.on_message(FakeEvent(FakeSender(601, "Максим"), "Помоги"))
        await self._flush_timers(responder)
        self.assertEqual(self.tg.sent_messages[-1], (601, night_tg.FALLBACK_REPLY))

        # Любая другая ошибка API
        ai_err = FakeGeminiClient(error=TimeoutError("network timeout"))
        responder2 = self._make_responder(ai=ai_err)
        await responder2.on_message(FakeEvent(FakeSender(602, "Нина"), "Есть минутка?"))
        await self._flush_timers(responder2)
        self.assertEqual(self.tg.sent_messages[-1], (602, night_tg.FALLBACK_REPLY))

    async def test_logging_and_morning_report_zero_llm(self) -> None:
        responder = self._make_responder()

        # Сообщения вечером и после полуночи одной ночи
        await responder.on_message(FakeEvent(FakeSender(701, "Катя", username="katya"), "Привет!"))
        await self._flush_timers(responder)

        self.now_local = _local_dt(2026, 12, 17, 2, 10)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(hours=3))
        await responder.on_message(FakeEvent(FakeSender(702, "Денис"), ""))
        await self._flush_timers(responder)

        # Повторное сообщение от Кати (логируется без автоответа)
        await responder.on_message(FakeEvent(FakeSender(701, "Катя", username="katya"), "До утра"))
        await self._flush_timers(responder)

        # Проверяем содержимое night_log.jsonl
        rows = [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["night"], "2026-12-16")
        self.assertEqual(rows[1]["night"], "2026-12-16")
        self.assertEqual(rows[2]["replied"], None)

        # Сбрасываем счётчик LLM перед утренним отчётом -> должно быть ровно 0 вызовов
        self.ai.interactions.calls.clear()
        self.tg.sent_messages.clear()
        self.tg.requests.clear()

        self.now_local = _local_dt(2026, 12, 17, 5, 59)
        await responder.morning_report_loop(max_iterations=1)

        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(len(self.tg.sent_messages), 1)
        target, report = self.tg.sent_messages[0]
        self.assertEqual(target, "me")
        self.assertIn("2026-12-16", report)
        self.assertIn("Катя @katya", report)
        self.assertIn("Денис", report)
        self.assertIn("ответил ИИ", report)
        self.assertIn("шаблон (медиа)", report)
        self.assertIn("без автоответа", report)
        self.assertEqual(self.tg.requests, [FakeUpdateStatusRequest(offline=True)])

    async def test_restore_replied_state_prevents_double_reply_after_restart(self) -> None:
        responder1 = self._make_responder()
        await responder1.on_message(FakeEvent(FakeSender(801, "Сергей"), "Привет"))
        await self._flush_timers(responder1)
        self.assertEqual(len(self.ai.interactions.calls), 1)

        # Имитируем перезапуск скрипта в ту же ночь
        responder2 = self._make_responder()
        responder2.restore_replied_state(night_tg.night_key(self.now_local))
        await responder2.on_message(FakeEvent(FakeSender(801, "Сергей"), "Ещё раз"))
        await self._flush_timers(responder2)
        self.assertEqual(len(self.ai.interactions.calls), 1)
        self.assertEqual(len(self.tg.sent_messages), 1)

    def test_parse_skip_targets_basic(self) -> None:
        self.assertEqual(night_tg.parse_skip_targets(""), (frozenset(), frozenset()))
        ids, unames = night_tg.parse_skip_targets(" 111, 222 , ")
        self.assertEqual((ids, unames), (frozenset({111, 222}), frozenset()))
        with self.assertRaises(ValueError):
            night_tg.parse_skip_targets("111,not_an_id")

    def test_load_config_validates_env(self) -> None:
        env_file = Path(self.tmpdir.name) / ".env"
        env_file.write_text(
            "TG_API_ID=99887766\n"
            "TG_API_HASH=abc123hash\n"
            "GEMINI_API_KEY=AIzaFakeKey\n"
            "SKIP_IDS=10, 20\n",
            encoding="utf-8",
        )
        fake_dotenv = SimpleNamespace(load_dotenv=lambda dotenv_path=None, override=False: None)
        with patch.dict("sys.modules", {"dotenv": fake_dotenv}):
            with patch.dict(
                "os.environ",
                {
                    "TG_API_ID": "99887766",
                    "TG_API_HASH": "abc123hash",
                    "GEMINI_API_KEY": "AIzaFakeKey",
                    "SKIP_IDS": "10, 20",
                },
                clear=False,
            ):
                cfg = night_tg.load_config(env_file)
        self.assertEqual(cfg.tg_api_id, 99887766)
        self.assertEqual(cfg.tg_api_hash, "abc123hash")
        self.assertEqual(cfg.ai_api_key, "AIzaFakeKey")
        self.assertEqual(cfg.skip_ids, frozenset({10, 20}))
        self.assertEqual(cfg.start_hour, 22)
        self.assertEqual(cfg.end_hour, 6)

    def test_get_app_dir_and_env_roundtrip(self) -> None:
        fake_exe = Path(self.tmpdir.name) / "NightTG.exe"
        with patch.object(night_tg.sys, "frozen", True, create=True), patch.object(
            night_tg.sys, "executable", str(fake_exe)
        ):
            self.assertEqual(night_tg.get_app_dir(), fake_exe.resolve().parent)

        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "11223344",
                "TG_API_HASH": "hash_val",
                "GEMINI_API_KEY": "gem_val",
                "SKIP_IDS": "7,8",
                "START_HOUR": "23",
                "END_HOUR": "7",
                "DEBOUNCE_SEC": "30",
                "OFFLINE_GRACE_SEC": "240",
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertEqual(loaded["TG_API_ID"], "11223344")
        self.assertEqual(loaded["START_TIME"], "23:00")
        self.assertEqual(loaded["END_TIME"], "07:00")
        self.assertEqual(loaded["DEBOUNCE_SEC"], "30")
        self.assertEqual(loaded["OFFLINE_GRACE_SEC"], "240")

    async def test_status_snapshot_and_dry_run(self) -> None:
        responder = self._make_responder(skip_ids=frozenset({555}))

        # Онлайн
        self.tg.me.status = FakeOnline()
        snap_on = await responder.get_status_snapshot()
        self.assertEqual(snap_on["status_kind"], "online")
        self.assertFalse(snap_on["offline_eligible"])
        dr_on = await responder.dry_run_check("Привет", sender_id=999)
        self.assertFalse(dr_on["would_reply"])
        self.assertFalse(dr_on["llm_called"])

        # Скрытый статус
        self.tg.me.status = FakeRecently()
        snap_hid = await responder.get_status_snapshot()
        self.assertEqual(snap_hid["status_kind"], "hidden")
        self.assertFalse(snap_hid["offline_eligible"])

        # Офлайн >= 180с
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(seconds=300))
        snap_off = await responder.get_status_snapshot()
        self.assertEqual(snap_off["status_kind"], "offline")
        self.assertTrue(snap_off["offline_eligible"])

        # SKIP_IDS, бот, медиа, текст без ИИ, текст с ИИ
        self.assertFalse((await responder.dry_run_check("Hi", sender_id=555))["would_reply"])
        self.assertFalse((await responder.dry_run_check("Hi", is_bot=True))["would_reply"])

        dr_media = await responder.dry_run_check("   ", sender_id=999)
        self.assertTrue(dr_media["would_reply"])
        self.assertFalse(dr_media["llm_called"])
        self.assertEqual(dr_media["reply_preview"], night_tg.MEDIA_REPLY)

        dr_no_llm = await responder.dry_run_check("Ты спишь?", sender_id=999, check_ai=False)
        self.assertTrue(dr_no_llm["would_reply"])
        self.assertFalse(dr_no_llm["llm_called"])

        dr_llm = await responder.dry_run_check("Ты спишь?", sender_id=999, check_ai=True)
        self.assertTrue(dr_llm["would_reply"])
        self.assertTrue(dr_llm["llm_called"])
        self.assertEqual(dr_llm["reply_preview"], "Не в сети, отвечу утром. (ai generated)")

        # Сухой тест ничего не отправляет и ничего не пишет в night_log.jsonl
        self.assertEqual(self.tg.sent_messages, [])
        self.assertFalse(self.log_path.exists())

    def test_http_ai_client_openai_compatible_and_ollama(self) -> None:
        calls: list[dict[str, object]] = []

        class FakeResp:
            status_code = 200
            text = ""

            def json(self) -> dict[str, object]:
                return {"choices": [{"message": {"content": "Сплю, отвечу утром."}}]}

        class FakeSession:
            def post(self, url: str, headers: dict[str, str], json: dict[str, object], timeout: float) -> FakeResp:
                calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
                return FakeResp()

        # Облачный OpenAI-совместимый API (OpenRouter / Groq / DeepSeek / OpenAI)
        client = night_tg.HttpAIClient(
            provider="openai_compatible",
            api_key="sk-test",
            base_url="https://openrouter.ai/api/v1/",
            session=FakeSession(),
        )
        reply = night_tg.generate_reply_sync(client, "X" * 700, model="meta-llama/llama-3.3-70b-instruct:free")
        self.assertEqual(reply, "Сплю, отвечу утром. (ai generated)")
        self.assertEqual(calls[0]["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(calls[0]["headers"]["Authorization"], "Bearer sk-test")
        self.assertEqual(len(calls[0]["json"]["messages"][1]["content"]), 500)

        # Локальная Ollama без ключа
        ollama = night_tg.HttpAIClient(
            provider="openai_compatible",
            api_key="",
            base_url="http://localhost:11434/v1",
            session=FakeSession(),
        )
        _ = ollama.generate("Привет", model="llama3.2")
        self.assertNotIn("Authorization", calls[1]["headers"])

    def test_http_ai_client_anthropic_and_http_error_fallback(self) -> None:
        calls: list[dict[str, object]] = []

        class OkResp:
            status_code = 200
            text = ""

            def json(self) -> dict[str, object]:
                return {"content": [{"type": "text", "text": "Не в сети, "}, {"type": "text", "text": "напишу утром."}]}

        class OkSession:
            def post(self, url: str, headers: dict[str, str], json: dict[str, object], timeout: float) -> OkResp:
                calls.append({"url": url, "headers": headers, "json": json})
                return OkResp()

        claude = night_tg.HttpAIClient(
            provider="anthropic",
            api_key="sk-ant-test",
            base_url="https://api.anthropic.com/v1",
            session=OkSession(),
        )
        reply = night_tg.generate_reply_sync(claude, "Привет", model="claude-haiku-4-5")
        self.assertEqual(reply, "Не в сети, напишу утром. (ai generated)")
        self.assertEqual(calls[0]["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(calls[0]["headers"]["x-api-key"], "sk-ant-test")

        class ErrResp:
            status_code = 429
            text = "rate limit exceeded"

            def json(self) -> dict[str, object]:
                return {}

        class ErrSession:
            def post(self, url: str, **kwargs: object) -> ErrResp:
                return ErrResp()

        bad = night_tg.HttpAIClient(
            provider="openai_compatible",
            api_key="sk-bad",
            base_url="https://api.openai.com/v1",
            session=ErrSession(),
        )
        with self.assertRaises(RuntimeError) as ctx:
            bad.generate("Привет", model="gpt-4o-mini")
        self.assertIn("HTTP 429", str(ctx.exception))

    def test_validate_and_load_multi_provider_env(self) -> None:
        # Локальная Ollama работает без ключа
        prov, key, mdl, url = night_tg._validate_ai_fields(
            "openai_compatible", "", "llama3.2", "http://localhost:11434/v1/"
        )
        self.assertEqual((prov, key, mdl, url), ("openai_compatible", "", "llama3.2", "http://localhost:11434/v1"))

        # Облачный openai_compatible без URL или без ключа -> ошибка
        with self.assertRaises(RuntimeError):
            night_tg._validate_ai_fields("openai_compatible", "sk-x", "gpt-4o-mini", "")
        with self.assertRaises(RuntimeError):
            night_tg._validate_ai_fields("openai_compatible", "", "gpt-4o-mini", "https://api.openai.com/v1")
        with self.assertRaises(RuntimeError):
            night_tg._validate_ai_fields("unknown_provider", "k", "m", "")

        # Сохранение/чтение round-trip с OpenRouter
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "555555",
                "TG_API_HASH": "hash",
                "AI_PROVIDER": "openai_compatible",
                "AI_API_KEY": "sk-or-123",
                "AI_MODEL": "meta-llama/llama-3.3-70b-instruct:free",
                "AI_BASE_URL": "https://openrouter.ai/api/v1",
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertEqual(loaded["AI_PROVIDER"], "openai_compatible")
        self.assertEqual(loaded["AI_API_KEY"], "sk-or-123")
        self.assertEqual(loaded["AI_MODEL"], "meta-llama/llama-3.3-70b-instruct:free")
        self.assertEqual(loaded["AI_BASE_URL"], "https://openrouter.ai/api/v1")
        # Не смешивает и не записывает устаревший GEMINI_API_KEY при другом провайдере
        self.assertNotIn("GEMINI_API_KEY", loaded)

    async def test_responder_falls_back_on_http_429(self) -> None:
        class ErrResp:
            status_code = 429
            text = "too many requests"

        class ErrSession:
            def post(self, url: str, **kwargs: object) -> ErrResp:
                return ErrResp()

        bad_http = night_tg.HttpAIClient(
            provider="openai_compatible",
            api_key="sk-test",
            base_url="https://api.groq.com/openai/v1",
            session=ErrSession(),
        )
        responder = self._make_responder(ai=bad_http)
        await responder.on_message(FakeEvent(FakeSender(901, "Дима"), "Привет"))
        await self._flush_timers(responder)
        self.assertEqual(self.tg.sent_messages[-1], (901, night_tg.FALLBACK_REPLY))

    def test_custom_dns_parse_wire_and_apply(self) -> None:
        self.assertEqual(custom_dns.parse_dns_spec(""), ("none", "", 0))
        self.assertEqual(custom_dns.parse_dns_spec("1.1.1.1"), ("ip", "1.1.1.1", 53))
        self.assertEqual(custom_dns.parse_dns_spec("8.8.8.8:5353"), ("ip", "8.8.8.8", 5353))
        self.assertEqual(custom_dns.parse_dns_spec("[::1]:53"), ("ip", "::1", 53))
        self.assertEqual(
            custom_dns.parse_dns_spec("https://dns.google/dns-query"),
            ("doh", "https://dns.google/dns-query", 0),
        )
        for bad in ("not-an-ip", "1.1.1.1:99999", "http://"):
            with self.assertRaises(ValueError):
                custom_dns.parse_dns_spec(bad)

        # Сборка и разбор RFC 1035 ответа (с указателем сжатия 0xC00C)
        import socket as _sock
        import struct as _struct

        tid, query = custom_dns.build_dns_query("example.com", custom_dns.QTYPE_A, txid=0x1234)
        self.assertEqual(tid, 0x1234)
        question_section = query[12:]
        header = _struct.pack("!HHHHHH", tid, 0x8180, 1, 1, 0, 0)
        answer = b"\xc0\x0c" + _struct.pack("!HHIH", custom_dns.QTYPE_A, 1, 120, 4) + _sock.inet_aton("93.184.216.34")
        ips, ttl = custom_dns.parse_dns_response(header + question_section + answer, expected_txid=tid)
        self.assertEqual(ips, ["93.184.216.34"])
        self.assertEqual(ttl, 120)

        # NXDOMAIN
        nx_hdr = _struct.pack("!HHHHHH", tid, 0x8183, 1, 0, 0, 0)
        nx_ips, _ = custom_dns.parse_dns_response(nx_hdr + question_section, expected_txid=tid)
        self.assertEqual(nx_ips, [])

        # Несовпадение txid
        with self.assertRaises(RuntimeError):
            custom_dns.parse_dns_response(header + question_section + answer, expected_txid=0x9999)

        # Активация и откат getaddrinfo
        orig = _sock.getaddrinfo
        try:
            self.assertEqual(custom_dns.apply_custom_dns("1.1.1.1"), "1.1.1.1")
            self.assertIsNot(_sock.getaddrinfo, orig)
            self.assertEqual(custom_dns.get_active_dns(), "1.1.1.1")
            # IP-литералы и localhost не идут в кастомный DNS
            self.assertTrue(custom_dns._should_bypass("127.0.0.1"))
            self.assertTrue(custom_dns._should_bypass("localhost"))
            self.assertFalse(custom_dns._should_bypass("generativelanguage.googleapis.com"))
        finally:
            self.assertEqual(custom_dns.apply_custom_dns(""), "")
            self.assertIs(_sock.getaddrinfo, orig)

        # Выбор тестового хоста
        self.assertEqual(
            custom_dns.pick_test_host("openai_compatible", "https://openrouter.ai/api/v1"),
            "openrouter.ai",
        )
        self.assertEqual(custom_dns.pick_test_host("anthropic", ""), "api.anthropic.com")
        self.assertEqual(
            custom_dns.pick_test_host("gemini", ""),
            "generativelanguage.googleapis.com",
        )

        # Сохранение/чтение CUSTOM_DNS
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "123",
                "TG_API_HASH": "h",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "k",
                "CUSTOM_DNS": "https://cloudflare-dns.com/dns-query",
            },
            env_path=env_file,
        )
        self.assertEqual(
            night_tg.read_env_values(env_file)["CUSTOM_DNS"],
            "https://cloudflare-dns.com/dns-query",
        )

    async def test_custom_system_prompt_roundtrip_and_propagation(self) -> None:
        custom = "Мой хозяин сейчас спит.\nОтвечай как верный слуга."
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "123",
                "TG_API_HASH": "h",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "k",
                "AI_SYSTEM_PROMPT": custom,
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertEqual(loaded["AI_SYSTEM_PROMPT"], custom)

        # Обрезка слишком длинного промпта до MAX_SYSTEM_PROMPT_CHARS
        huge = "П" * (night_tg.MAX_SYSTEM_PROMPT_CHARS + 200)
        self.assertEqual(len(night_tg.normalize_system_prompt(huge)), night_tg.MAX_SYSTEM_PROMPT_CHARS)
        self.assertEqual(night_tg.normalize_system_prompt("   "), night_tg.SYSTEM_PROMPT)

        # Передача кастомного стиля в LLM
        self.assertEqual(
            list(night_tg.NIGHT_STYLE_PRESETS.keys()),
            ["Стандартный", "Верный слуга", "Деловой", "Дружеский"],
        )
        self.assertEqual(
            list(night_tg.DAY_STYLE_PRESETS.keys()),
            ["Стандартный", "Верный слуга", "Деловой", "Дружеский"],
        )
        responder = self._make_responder()
        responder.system_prompt = night_tg.NIGHT_STYLE_PRESETS["Верный слуга"]
        await responder.on_message(FakeEvent(FakeSender(950, "Олег"), "Ты спишь?"))
        await self._flush_timers(responder)
        self.assertEqual(
            self.ai.interactions.calls[-1]["system_instruction"],
            night_tg.NIGHT_STYLE_PRESETS["Верный слуга"],
        )

    def test_ai_badge_and_custom_styles_crud(self) -> None:
        self.assertEqual(
            night_tg.append_ai_badge("Привет!"),
            "Привет! (ai generated)",
        )
        # Не дублирует, если уже есть (в любом регистре)
        self.assertEqual(
            night_tg.append_ai_badge("Привет! (AI Generated)"),
            "Привет! (AI Generated)",
        )
        self.assertEqual(night_tg.append_ai_badge("   "), "")

        styles_file = Path(self.tmpdir.name) / "custom_styles.json"
        self.assertEqual(night_tg.load_custom_styles(styles_file), {})

        # Нельзя перезаписать встроенный пресет
        with self.assertRaises(ValueError):
            night_tg.save_custom_style("Стандартный", "тест", styles_path=styles_file)

        # Создание, перезапись, чтение и удаление
        saved = night_tg.save_custom_style("Пират", "Отвечай как пират: йо-хо-хо!", styles_path=styles_file)
        self.assertIn("Пират", saved)
        self.assertEqual(night_tg.load_custom_styles(styles_file)["Пират"], "Отвечай как пират: йо-хо-хо!")

        updated = night_tg.save_custom_style("Пират", "Аррр, капитан спит!", styles_path=styles_file)
        self.assertEqual(updated["Пират"], "Аррр, капитан спит!")

        after_del = night_tg.delete_custom_style("Пират", styles_path=styles_file)
        self.assertEqual(after_del, {})
        self.assertEqual(night_tg.load_custom_styles(styles_file), {})

    async def test_day_mode_busy_replies_and_separate_daily_limit(self) -> None:
        # Включаем дневной режим с отдельным промптом
        self.now_local = _local_dt(2026, 12, 20, 2, 0)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(minutes=30))

        responder = self._make_responder()
        responder.system_prompt = "НОЧНОЙ_СТИЛЬ"
        responder.day_system_prompt = "ДНЕВНОЙ_СТИЛЬ_ЗАНЯТ"

        sender = FakeSender(990, "Макс", username="max")
        # 1. Ночью (02:00) -> используется ночной стиль
        await responder.on_message(FakeEvent(sender, "Ты спишь?"))
        await self._flush_timers(responder)
        self.assertEqual(self.ai.interactions.calls[-1]["system_instruction"], "НОЧНОЙ_СТИЛЬ")
        self.assertEqual(len(self.tg.sent_messages), 1)

        # 2. Днём (14:00), но владелец ОНЛАЙН -> пропуск, 0 вызовов LLM
        self.now_local = _local_dt(2026, 12, 20, 14, 0)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOnline()
        await responder.on_message(FakeEvent(sender, "Ты тут?"))
        await self._flush_timers(responder)
        self.assertEqual(len(self.ai.interactions.calls), 1)

        # 3. Днём (14:00), владелец ОФЛАЙН -> 1 дневной ответ с ДНЕВНОЙ_СТИЛЬ_ЗАНЯТ
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(minutes=15))
        await responder.on_message(FakeEvent(sender, "Созвонимся?"))
        await self._flush_timers(responder)
        self.assertEqual(len(self.ai.interactions.calls), 2)
        self.assertEqual(self.ai.interactions.calls[-1]["system_instruction"], "ДНЕВНОЙ_СТИЛЬ_ЗАНЯТ")
        self.assertEqual(len(self.tg.sent_messages), 2)

        # 4. Повторное сообщение днём от того же отправителя -> 0 лишних вызовов LLM
        await responder.on_message(FakeEvent(sender, "Ау"))
        await self._flush_timers(responder)
        self.assertEqual(len(self.ai.interactions.calls), 2)
        self.assertEqual(len(self.tg.sent_messages), 2)

        # 5. Медиа днём -> DAY_MEDIA_REPLY за 0 токенов
        await responder.on_message(FakeEvent(FakeSender(991, "Катя"), ""))
        await self._flush_timers(responder)
        self.assertEqual(len(self.ai.interactions.calls), 2)
        self.assertEqual(self.tg.sent_messages[-1], (991, night_tg.DAY_MEDIA_REPLY))

        # 6. Ошибка ИИ днём -> DAY_FALLBACK_REPLY
        ai_err = FakeGeminiClient(error=RuntimeError("429 limit"))
        day_err_resp = self._make_responder(ai=ai_err)
        await day_err_resp.on_message(FakeEvent(FakeSender(992, "Лиза"), "Привет"))
        await self._flush_timers(day_err_resp)
        self.assertEqual(self.tg.sent_messages[-1], (992, night_tg.DAY_FALLBACK_REPLY))

        # 7. Утренний отчёт содержит только ночные записи (2026-12-19), не дневные (day-2026-12-20)
        report = responder.build_morning_report("2026-12-19")
        self.assertIn("Макс @max", report)
        self.assertNotIn("Катя", report)

        # 8. Dry run днём при включённом дневном режиме
        dr = await responder.dry_run_check("Привет", sender_id=999, check_ai=False)
        self.assertTrue(dr["would_reply"])
        self.assertIn("дневной", dr["reason"])

        # 9. Round-trip AI_DAY_SYSTEM_PROMPT в .env (без устаревшего DAY_ENABLED)
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "123",
                "TG_API_HASH": "h",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "k",
                "AI_DAY_SYSTEM_PROMPT": "Сейчас на парах.\nОтвечу позже.",
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertNotIn("DAY_ENABLED", loaded)
        self.assertEqual(loaded["AI_DAY_SYSTEM_PROMPT"], "Сейчас на парах.\nОтвечу позже.")

    async def test_work_mode_override_and_schedule_gaps(self) -> None:
        # 24/24 без пауз
        c24, txt24 = night_tg.describe_schedule_gaps_hm((22, 0), (6, 0), (6, 0), (22, 0))
        self.assertEqual(c24, 1440)
        self.assertIn("24/24", txt24)

        # Пропуски 07:00-09:00 и 21:00-23:00
        c20, txt20 = night_tg.describe_schedule_gaps_hm((23, 0), (7, 0), (9, 0), (21, 0))
        self.assertEqual(c20, 1200)
        self.assertIn("07:00–09:00", txt20)
        self.assertIn("21:00–23:00", txt20)

        # В режиме auto внутри пропуска (08:00 и 21:30) -> 0 вызовов LLM и 0 сообщений
        r = self._make_responder()
        r.work_mode = "auto"
        r.start_hour, r.end_hour = 23, 7
        r.day_start_hour, r.day_end_hour = 9, 21
        r.system_prompt = "НОЧЬ"
        r.day_system_prompt = "ДЕНЬ"

        for hr, mn in ((8, 0), (21, 30)):
            self.now_local = _local_dt(2026, 12, 20, hr, mn)
            self.now_utc = self.now_local.astimezone(timezone.utc)
            self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(hours=1))
            await r.on_message(FakeEvent(FakeSender(995, "Пауза"), "Привет"))
            await self._flush_timers(r)

        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

        # Принудительный режим "day" даже ночью (02:00) -> использует дневной стиль
        self.now_local = _local_dt(2026, 12, 20, 2, 0)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(hours=1))
        r.work_mode = "day"
        await r.on_message(FakeEvent(FakeSender(996, "Иван"), "Не спишь?"))
        await self._flush_timers(r)
        self.assertEqual(self.ai.interactions.calls[-1]["system_instruction"], "ДЕНЬ")

        # Принудительный режим "night" даже днём (14:00) -> использует ночной стиль
        self.now_local = _local_dt(2026, 12, 20, 14, 0)
        self.now_utc = self.now_local.astimezone(timezone.utc)
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(hours=1))
        r.work_mode = "night"
        await r.on_message(FakeEvent(FakeSender(997, "Анна"), "Созвон?"))
        await self._flush_timers(r)
        self.assertEqual(self.ai.interactions.calls[-1]["system_instruction"], "НОЧЬ")

        # Round-trip WORK_MODE, DAY_START_HOUR, DAY_END_HOUR
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "123",
                "TG_API_HASH": "h",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "k",
                "WORK_MODE": "day",
                "START_HOUR": "23",
                "END_HOUR": "7",
                "DAY_START_HOUR": "9",
                "DAY_END_HOUR": "21",
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertEqual(loaded["WORK_MODE"], "day")
        self.assertEqual(loaded["DAY_START_TIME"], "09:00")
        self.assertEqual(loaded["DAY_END_TIME"], "21:00")

    async def test_minute_precision_schedule_and_env_roundtrip(self) -> None:
        # 1. Парсер времени ЧЧ:ММ и обратная совместимость с целым часом
        self.assertEqual(night_tg.parse_time_hm("22:30"), (22, 30))
        self.assertEqual(night_tg.parse_time_hm("6:05"), (6, 5))
        self.assertEqual(night_tg.parse_time_hm("06:5"), (6, 5))
        self.assertEqual(night_tg.parse_time_hm("22"), (22, 0))
        for bad in ("", "25:00", "12:60", "22:", ":30", "1:2:3", "abc"):
            with self.assertRaises(ValueError):
                night_tg.parse_time_hm(bad)

        # 2. Покрытие в минутах (включая 24/24, 0/24 и дробные паузы)
        c_full, txt_full = night_tg.describe_schedule_gaps_hm((22, 30), (6, 15), (6, 15), (22, 30))
        self.assertEqual(c_full, 1440)
        self.assertIn("24/24", txt_full)

        c_zero, txt_zero = night_tg.describe_schedule_gaps_hm((10, 0), (10, 0), (12, 30), (12, 30))
        self.assertEqual(c_zero, 0)
        self.assertIn("0/24", txt_zero)

        c_gap, txt_gap = night_tg.describe_schedule_gaps_hm((22, 30), (6, 15), (7, 0), (21, 45))
        # Паузы: 06:15–07:00 (45м) и 21:45–22:30 (45м) => 90м паузы => 1350м = 22ч 30м
        self.assertEqual(c_gap, 1350)
        self.assertIn("22ч 30м / 24ч", txt_gap)
        self.assertIn("06:15–07:00", txt_gap)
        self.assertIn("21:45–22:30", txt_gap)

        # 3. Точные границы переключения периодов и night_key в минутах
        r = self._make_responder()
        r.work_mode = "auto"
        r.start_hour, r.start_minute = 22, 30
        r.end_hour, r.end_minute = 6, 15
        r.day_start_hour, r.day_start_minute = 7, 0
        r.day_end_hour, r.day_end_minute = 21, 45

        cases = [
            (2026, 12, 20, 22, 29, None, ""),
            (2026, 12, 20, 22, 30, "night", "2026-12-20"),
            (2026, 12, 21, 6, 14, "night", "2026-12-20"),
            (2026, 12, 21, 6, 15, None, ""),
            (2026, 12, 21, 6, 59, None, ""),
            (2026, 12, 21, 7, 0, "day", "day-2026-12-21"),
            (2026, 12, 21, 21, 44, "day", "day-2026-12-21"),
            (2026, 12, 21, 21, 45, None, ""),
        ]
        for y, mo, d, h, mi, exp_period, exp_key in cases:
            dt = _local_dt(y, mo, d, h, mi)
            self.assertEqual(r.active_period_and_key(dt), (exp_period, exp_key))

        # 4. Утренний отчёт ждёт до end_hour:end_minute:05 (06:15:05)
        delay, done_night = r.seconds_until_next_report(_local_dt(2026, 12, 21, 6, 0))
        self.assertEqual(delay, 15 * 60 + 5)
        self.assertEqual(done_night, "2026-12-20")

        # 5. Round-trip START_TIME..DAY_END_TIME + fallback со старого .env (*_HOUR)
        env_file = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "123",
                "TG_API_HASH": "h",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "k",
                "START_TIME": "22:30",
                "END_TIME": "6:5",
                "DAY_START_TIME": "07:15",
                "DAY_END_TIME": "21:45",
            },
            env_path=env_file,
        )
        loaded = night_tg.read_env_values(env_file)
        self.assertEqual(loaded["START_TIME"], "22:30")
        self.assertEqual(loaded["END_TIME"], "06:05")
        self.assertEqual(loaded["DAY_START_TIME"], "07:15")
        self.assertEqual(loaded["DAY_END_TIME"], "21:45")
        self.assertNotIn("START_HOUR", loaded)
        self.assertNotIn("END_HOUR", loaded)

        legacy_env = Path(self.tmpdir.name) / "legacy.env"
        legacy_env.write_text("START_HOUR=23\nEND_HOUR=7\nDAY_START_HOUR=8\nDAY_END_HOUR=20\n", encoding="utf-8")
        legacy_vals = night_tg.read_env_values(legacy_env)
        self.assertEqual(legacy_vals["START_TIME"], "23:00")
        self.assertEqual(legacy_vals["END_TIME"], "07:00")
        self.assertEqual(legacy_vals["DAY_START_TIME"], "08:00")
        self.assertEqual(legacy_vals["DAY_END_TIME"], "20:00")

    async def test_start_and_report_preserve_online_status(self) -> None:
        # Если владелец уже онлайн в Telegram — ни start(), ни утренний отчёт не должны сбрасывать его в offline
        self.tg.me.status = FakeOnline()
        r = self._make_responder()
        await r.start()
        self.assertEqual(self.tg.requests, [])
        snap = await r.get_status_snapshot()
        self.assertEqual(snap["status_kind"], "online")
        await r.send_morning_report("2026-12-16")
        self.assertEqual(self.tg.requests, [])

        # Если владелец офлайн — start() и отчёт по-прежнему удерживают offline=True
        self.tg.me.status = FakeOffline(was_online=self.now_utc - timedelta(seconds=600))
        await r.start()
        self.assertEqual(self.tg.requests, [FakeUpdateStatusRequest(offline=True)])
        self.tg.requests.clear()
        await r.send_morning_report("2026-12-17")
        self.assertEqual(self.tg.requests, [FakeUpdateStatusRequest(offline=True)])

    async def test_skip_usernames_hot_reload_and_dialog_list(self) -> None:
        # 1. Парсер: ID + @username + t.me/ссылки + нормализация регистра
        ids, unames = night_tg.parse_skip_targets("111, @Ivan_Work; t.me/Alice, https://t.me/bob_42?start=1")
        self.assertEqual(ids, frozenset({111}))
        self.assertEqual(unames, frozenset({"ivan_work", "alice", "bob_42"}))
        self.assertEqual(night_tg.format_skip_entries(ids, unames), "111, @alice, @bob_42, @ivan_work")
        for bad in ("not_an_id", "@ab", "@bad name", "https://example.com/user"):
            with self.assertRaises(ValueError):
                night_tg.parse_skip_targets(bad)

        # 2. Фильтрация и hot-reload по @username в on_message и dry_run_check
        r = self._make_responder()
        r.skip_usernames = frozenset({"ivan_work"})
        await r.on_message(FakeEvent(FakeSender(777, "Иван", username="Ivan_Work"), "Привет"))
        await self._flush_timers(r)
        self.assertEqual(self.ai.interactions.calls, [])
        self.assertEqual(self.tg.sent_messages, [])

        dry = await r.dry_run_check("Тест", sender_username="@ivan_work")
        self.assertFalse(dry["would_reply"])
        self.assertIn("@ivan_work", dry["reason"])

        # После снятия исключения на лету -> отвечает
        r.skip_usernames = frozenset()
        dry_ok = await r.dry_run_check("Тест", sender_username="@ivan_work")
        self.assertTrue(dry_ok["would_reply"])

        # 3. list_private_dialogs фильтрует группы, ботов, себя и дубликаты
        class _FakeDialog:
            def __init__(self, is_user: bool, entity) -> None:
                self.is_user = is_user
                self.entity = entity

        class _FakeEntity:
            def __init__(self, uid: int, first: str, username: str = "", bot: bool = False, is_self: bool = False) -> None:
                self.id = uid
                self.first_name = first
                self.last_name = ""
                self.username = username
                self.bot = bot
                self.is_self = is_self

        class _DlgClient:
            async def iter_dialogs(self, limit: int = 200):
                for d in (
                    _FakeDialog(True, _FakeEntity(2, "Борис", "boris")),
                    _FakeDialog(True, _FakeEntity(1, "Анна", "Anna")),
                    _FakeDialog(True, _FakeEntity(1, "Анна", "Anna")),
                    _FakeDialog(True, _FakeEntity(3, "Бот", "mybot", bot=True)),
                    _FakeDialog(True, _FakeEntity(4, "Я", "me", is_self=True)),
                    _FakeDialog(False, _FakeEntity(5, "Группа", "grp")),
                ):
                    yield d

        got = await night_tg.list_private_dialogs(_DlgClient())
        self.assertEqual(
            got,
            [
                {"id": 1, "name": "Анна", "username": "anna"},
                {"id": 2, "name": "Борис", "username": "boris"},
            ],
        )

    def test_read_and_clear_history_log(self) -> None:
        log_file = Path(self.tmpdir.name) / "hist.jsonl"
        self.assertEqual(night_tg.read_all_log_entries(log_file), [])
        log_file.write_text(
            '{"night":"2026-12-20","period":"night","time":"23:10","name":"Аня","text":"Спишь?","replied":"Да (ai generated)","reply_kind":"ai"}\n'
            'BROKEN_JSON\n'
            '{"night":"day-2026-12-21","period":"day","time":"12:00","name":"Макс","text":"Привет","replied":"Занят (ai generated)","reply_kind":"ai"}\n',
            encoding="utf-8",
        )
        rows = night_tg.read_all_log_entries(log_file)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Макс")
        self.assertEqual(rows[1]["name"], "Аня")
        night_tg.clear_log_entries(log_file)
        self.assertEqual(night_tg.read_all_log_entries(log_file), [])

    def test_refusal_replaced_in_character_for_butler(self) -> None:
        refusal_ai = FakeGeminiClient(
            response_text="Извините, я не могу на это ответить. Я передам, что вы написали, когда он освободится."
        )
        day_reply = night_tg.generate_reply_sync(
            refusal_ai,
            "...",
            system_prompt=night_tg.DAY_STYLE_PRESETS["Верный слуга"],
        )
        self.assertIn("величество", day_reply.lower())
        self.assertIn("(ai generated)", day_reply)
        self.assertNotIn("не могу на это ответить", day_reply.lower())

        night_reply = night_tg.generate_reply_sync(
            refusal_ai,
            "...",
            system_prompt=night_tg.NIGHT_STYLE_PRESETS["Верный слуга"],
        )
        self.assertIn("спит", night_reply.lower())
        self.assertIn("(ai generated)", night_reply)

    async def test_owner_manual_reply_resets_limit_without_bot_self_reset(self) -> None:
        r = self._make_responder()
        r.work_mode = "day"
        peer = FakeSender(444, "Алексей", username="alex")

        # Подменяем send_message так, чтобы он возвращал объект с id=9001
        sent_ids: list[int] = []
        orig_send = self.tg.send_message

        async def _send_with_id(target, text):
            await orig_send(target, text)
            mid = 9001 + len(sent_ids)
            sent_ids.append(mid)
            return SimpleNamespace(id=mid)

        self.tg.send_message = _send_with_id  # type: ignore[assignment]

        # 1. Входящее -> бот ответил 1 раз (msg_id=9001)
        await r.on_message(FakeEvent(peer, "Привет"))
        await self._flush_timers(r)
        self.assertEqual(len(self.tg.sent_messages), 1)

        # 2. Исходящее эхо самого бота (msg_id=9001) -> лимит НЕ сбрасывается
        bot_echo = FakeEvent(FakeSender(100, "Owner"), "auto", out=True)
        bot_echo.chat_id = 444
        bot_echo.id = 9001
        await r.on_message(bot_echo)
        await r.on_message(FakeEvent(peer, "Ау?"))
        await self._flush_timers(r)
        self.assertEqual(len(self.tg.sent_messages), 1)

        # 3. Владелец лично ответил в чат 444 (msg_id=9999) -> лимит сброшен
        owner_msg = FakeEvent(FakeSender(100, "Owner"), "Щас отвечу", out=True)
        owner_msg.chat_id = 444
        owner_msg.id = 9999
        await r.on_message(owner_msg)

        # 4. Проверяем восстановление после перезапуска (должно учитывать owner_reset)
        r_restarted = self._make_responder()
        r_restarted.work_mode = "day"
        r_restarted.restore_replied_state(night_tg.day_key(self.now_local))
        self.assertNotIn((night_tg.day_key(self.now_local), 444), r_restarted.replied_tonight)

        # 5. Человек снова пишет, владелец ушёл из сети -> бот снова отвечает 1 раз
        await r.on_message(FakeEvent(peer, "Ок, жду"))
        await self._flush_timers(r)
        self.assertEqual(len(self.tg.sent_messages), 2)

        # 6. owner_reset не засоряет историю и отчёт
        hist = night_tg.read_all_log_entries(self.log_path)
        self.assertTrue(all(row.get("type") != "owner_reset" for row in hist))
        rep = r.build_morning_report(night_tg.day_key(self.now_local))
        self.assertNotIn("owner_reset", rep)

    async def test_morning_report_reschedules_immediately(self) -> None:
        self.now_local = _local_dt(2026, 12, 20, 5, 0)
        seen_delays: list[float] = []
        entered_first = asyncio.Event()

        async def _blocking_sleep(delay: float) -> None:
            seen_delays.append(delay)
            if len(seen_delays) == 1:
                entered_first.set()
                await asyncio.sleep(60)
            await asyncio.sleep(0)

        r = self._make_responder(sleep_fn=_blocking_sleep)
        r.end_hour, r.end_minute = 6, 0
        task = asyncio.create_task(r.morning_report_loop(max_iterations=1))
        await entered_first.wait()
        # Меняем END_TIME на 07:30 на лету и будим цикл
        r.end_hour, r.end_minute = 7, 30
        r.reschedule_morning_report()
        await asyncio.wait_for(task, timeout=2.0)

        self.assertEqual(seen_delays[0], 3605.0)       # 05:00 -> 06:00:05
        self.assertEqual(seen_delays[1], 2 * 3600 + 30 * 60 + 5)  # 05:00 -> 07:30:05
        self.assertEqual(len(self.tg.sent_messages), 1)

    def test_log_pruning_and_rotating_logger(self) -> None:
        import logging
        from logging.handlers import RotatingFileHandler

        log_app = Path(self.tmpdir.name) / "app.log"
        night_tg.configure_logging(log_app)
        root_handlers = logging.getLogger().handlers
        self.assertTrue(any(isinstance(h, RotatingFileHandler) for h in root_handlers))
        for h in list(root_handlers):
            if isinstance(h, RotatingFileHandler):
                h.close()
                root_handlers.remove(h)

        hist = Path(self.tmpdir.name) / "hist.jsonl"
        r = self._make_responder()
        r.log_path = hist
        with patch.object(night_tg, "MAX_LOG_FILE_BYTES", 200), patch.object(night_tg, "MAX_LOG_KEEP_LINES", 3):
            for i in range(10):
                r.log_entry({"night": "2026-12-20", "i": i, "text": "x" * 40})
        lines = hist.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('"i": 9', lines[-1])

    def test_autostart_helper_safe_temp_path(self) -> None:
        from ui import autostart

        fake_lnk = Path(self.tmpdir.name) / "NightTG.lnk"
        self.assertFalse(autostart.is_autostart_enabled(fake_lnk))
        fake_lnk.write_bytes(b"stub")
        self.assertTrue(autostart.is_autostart_enabled(fake_lnk))
        self.assertFalse(autostart.set_autostart_enabled(False, fake_lnk))
        self.assertFalse(fake_lnk.exists())

    async def test_max_replies_per_chat_env_limits_and_restore(self) -> None:
        env_path = Path(self.tmpdir.name) / ".env"
        night_tg.save_env_file(
            {
                "TG_API_ID": "99999",
                "TG_API_HASH": "abc123",
                "AI_PROVIDER": "gemini",
                "AI_API_KEY": "real_key",
                "MAX_REPLIES_PER_CHAT": "3",
            },
            env_path,
        )
        loaded = night_tg.read_env_values(env_path)
        self.assertEqual(loaded["MAX_REPLIES_PER_CHAT"], "3")
        cfg = night_tg.load_config(env_path)
        self.assertEqual(cfg.max_replies_per_chat, 3)

        r = self._make_responder()
        r.max_replies_per_chat = 2
        r.work_mode = "day"
        peer = FakeSender(555, "Мария", username="masha")

        await r.on_message(FakeEvent(peer, "Привет 1"))
        await self._flush_timers(r)
        await r.on_message(FakeEvent(peer, "А что делаешь?"))
        await self._flush_timers(r)
        await r.on_message(FakeEvent(peer, "Ало 3"))
        await self._flush_timers(r)
        self.assertEqual(len(self.tg.sent_messages), 2)

        dry = await r.dry_run_check("Ало 4", sender_id=555)
        self.assertFalse(dry["would_reply"])
        self.assertIn("2/2", dry["reason"])

        r_restarted = self._make_responder()
        r_restarted.max_replies_per_chat = 2
        r_restarted.work_mode = "day"
        pk = night_tg.day_key(self.now_local)
        r_restarted.restore_replied_state(pk)
        self.assertEqual(r_restarted.reply_counts[(pk, 555)], 2)
        self.assertEqual(len(r_restarted.chat_history[(pk, 555)]), 2)

        r_restarted.reset_reply_limit_for_peer(555, log_reset=False)
        self.assertNotIn((pk, 555), r_restarted.reply_counts)
        self.assertNotIn((pk, 555), r_restarted.chat_history)

        r_unlim = self._make_responder()
        r_unlim.max_replies_per_chat = 0
        r_unlim.work_mode = "day"
        for i in range(4):
            await r_unlim.on_message(FakeEvent(peer, f"msg {i}"))
            await self._flush_timers(r_unlim)
        self.assertEqual(len(self.tg.sent_messages), 6)

    async def test_chat_context_sent_and_anti_repeat_across_providers(self) -> None:
        self.assertEqual(night_tg.strip_ai_badge("Ответ (AI GENERATED)"), "Ответ")
        self.assertEqual(night_tg.strip_ai_badge("Обычный текст"), "Обычный текст")

        # 1. NightResponder передаёт прошлый ответ в ИИ и сбрасывает контекст после личного ответа
        seen_calls: list[dict] = []

        class RecordingGemini:
            def __init__(self) -> None:
                self.interactions = self

            def create(self, **kwargs):
                seen_calls.append(kwargs)
                return SimpleNamespace(output_text=f"Ответ #{len(seen_calls)}")

        r = self._make_responder()
        r.ai = RecordingGemini()
        r.max_replies_per_chat = 3
        r.work_mode = "night"
        peer = FakeSender(777, "Иван", username="ivan")
        await r.on_message(FakeEvent(peer, "Привет, ты спишь?"))
        await self._flush_timers(r)
        await r.on_message(FakeEvent(peer, "А когда ответишь?"))
        await self._flush_timers(r)

        self.assertEqual(len(seen_calls), 2)
        self.assertEqual(seen_calls[0]["input"], "Привет, ты спишь?")
        self.assertNotIn("НЕ повторяй", seen_calls[0]["system_instruction"])
        self.assertIn("НЕ повторяй", seen_calls[1]["system_instruction"])
        self.assertIn("Привет, ты спишь?", seen_calls[1]["input"])
        self.assertIn("Ответ #1", seen_calls[1]["input"])
        self.assertNotIn("(ai generated)", seen_calls[1]["input"])
        self.assertIn("А когда ответишь?", seen_calls[1]["input"])

        # 2. OpenAI-compatible и Anthropic получают настоящую multi-turn историю
        captured_http: list[tuple[str, dict]] = []

        class FakeSession:
            def post(self, url, headers, json, timeout):
                captured_http.append((url, json))
                if "/chat/completions" in url:
                    return SimpleNamespace(
                        status_code=200,
                        text="",
                        json=lambda: {"choices": [{"message": {"content": "Новое сообщение"}}]},
                    )
                return SimpleNamespace(
                    status_code=200,
                    text="",
                    json=lambda: {"content": [{"type": "text", "text": "Клод ответил иначе"}]},
                )

        oai = night_tg.HttpAIClient("openai_compatible", "k", "https://api.example.com/v1", session=FakeSession())
        oai_reply = night_tg.generate_reply_sync(
            oai,
            "А во сколько?",
            model="gpt-4o-mini",
            history=[("Привет", "Сейчас сплю (ai generated)")],
        )
        self.assertEqual(oai_reply, "Новое сообщение (ai generated)")
        oai_msgs = captured_http[0][1]["messages"]
        self.assertEqual([m["role"] for m in oai_msgs], ["system", "user", "assistant", "user"])
        self.assertEqual(oai_msgs[2]["content"], "Сейчас сплю")
        self.assertIn("НЕ повторяй", oai_msgs[0]["content"])

        ant = night_tg.HttpAIClient("anthropic", "k", "https://api.anthropic.com", session=FakeSession())
        ant_reply = night_tg.generate_reply_sync(
            ant,
            "А срочно?",
            model="claude-haiku-4-5",
            history=[("Привет", "Занят днём (ai generated)")],
        )
        self.assertEqual(ant_reply, "Клод ответил иначе (ai generated)")
        ant_msgs = captured_http[1][1]["messages"]
        self.assertEqual([m["role"] for m in ant_msgs], ["user", "assistant", "user"])
        self.assertEqual(ant_msgs[1]["content"], "Занят днём")
        self.assertIn("НЕ повторяй", captured_http[1][1]["system"])


if __name__ == "__main__":
    unittest.main()
