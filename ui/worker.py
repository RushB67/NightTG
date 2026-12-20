"""Фоновый asyncio-поток для безопасной работы с Telegram и ИИ API из Tkinter."""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time
from typing import Any

import custom_dns
import night_tg

logger = logging.getLogger("night_tg")


class AsyncWorker:
    """Единый asyncio-цикл с блокировкой SQLite-файла night_session.session."""

    def __init__(self, ui_queue: queue.Queue[tuple[Any, ...]]) -> None:
        self.ui_queue = ui_queue
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_loop, name="NightTGAsync", daemon=True)
        self._session_lock = asyncio.Lock()
        self._stop_event: asyncio.Event | None = None
        self._bot_task: asyncio.Task[None] | None = None
        self._active_responder: night_tg.NightResponder | None = None
        self._active_tg: Any = None
        self._pending_futures: set[Any] = set()
        self._pending_lock = threading.Lock()
        self.is_running = False
        self.thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro: Any) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        with self._pending_lock:
            self._pending_futures.add(fut)

        def _release(f: Any) -> None:
            with self._pending_lock:
                self._pending_futures.discard(f)

        fut.add_done_callback(_release)
        return fut

    def _prompt_user(self, title: str, prompt: str, *, secret: bool = False) -> str:
        done = threading.Event()
        box: dict[str, Any] = {"value": None, "done": done}
        self.ui_queue.put(("prompt", title, prompt, secret, box))
        done.wait()
        value = box["value"]
        if value is None:
            raise RuntimeError("Вход отменён пользователем")
        return str(value).strip()

    def make_auth_callbacks(self) -> night_tg.AuthCallbacks:
        return night_tg.AuthCallbacks(
            phone=lambda: self._prompt_user("Вход в Telegram", "Введите номер телефона (например, +79991234567):"),
            code_callback=lambda: self._prompt_user("Код подтверждения", "Введите код, который пришёл в приложение Telegram:"),
            password=lambda: self._prompt_user("Облачный пароль (2FA)", "Введите облачный пароль Telegram:", secret=True),
        )

    def _load_optional_tg_creds(self) -> tuple[int, str]:
        vals = night_tg.read_env_values()
        raw_id = vals.get("TG_API_ID", "").strip()
        api_hash = vals.get("TG_API_HASH", "").strip()
        if not raw_id or not api_hash or raw_id == "12345678" or api_hash == "your_telegram_api_hash_here":
            raise RuntimeError(
                "Сначала заполните TG_API_ID и TG_API_HASH во вкладке «Настройки» и сохраните .env."
            )
        try:
            api_id = int(raw_id)
        except ValueError as exc:
            raise RuntimeError(f"TG_API_ID должен быть числом, получено: {raw_id!r}") from exc
        if api_id <= 0:
            raise RuntimeError("TG_API_ID должен быть положительным числом.")
        return api_id, api_hash

    def _read_schedule_values(self) -> dict[str, Any]:
        vals = night_tg.read_env_values()
        (ns_h, ns_m), (ne_h, ne_m), (ds_h, ds_m), (de_h, de_m) = night_tg.read_schedule_hm(vals)
        try:
            skip_ids, skip_usernames = night_tg.parse_skip_targets(vals.get("SKIP_IDS", ""))
        except ValueError as exc:
            logger.warning("Пропуск некорректного SKIP_IDS: %s", exc)
            skip_ids, skip_usernames = frozenset(), frozenset()
        raw_deb = vals.get("DEBOUNCE_SEC", "").strip()
        raw_grace = vals.get("OFFLINE_GRACE_SEC", "").strip()
        raw_max_rep = vals.get("MAX_REPLIES_PER_CHAT", "").strip()
        return {
            "start_h": ns_h,
            "start_m": ns_m,
            "end_h": ne_h,
            "end_m": ne_m,
            "day_start_h": ds_h,
            "day_start_m": ds_m,
            "day_end_h": de_h,
            "day_end_m": de_m,
            "debounce": int(raw_deb) if raw_deb != "" else night_tg.DEBOUNCE_SEC,
            "grace": int(raw_grace) if raw_grace != "" else night_tg.OFFLINE_GRACE_SEC,
            "max_replies": int(raw_max_rep) if raw_max_rep != "" else night_tg.MAX_REPLIES_PER_CHAT,
            "skip_ids": skip_ids,
            "skip_usernames": skip_usernames,
            "work_mode": night_tg.parse_work_mode(vals.get("WORK_MODE", night_tg.DEFAULT_WORK_MODE)),
        }

    def _build_temp_responder(self, tg: Any, sc: dict[str, Any], **extra: Any) -> night_tg.NightResponder:
        return night_tg.NightResponder(
            tg_client=tg,
            ai_client=extra.pop("ai_client", None),
            skip_ids=sc["skip_ids"],
            skip_usernames=sc["skip_usernames"],
            start_hour=sc["start_h"],
            end_hour=sc["end_h"],
            day_start_hour=sc["day_start_h"],
            day_end_hour=sc["day_end_h"],
            start_minute=sc["start_m"],
            end_minute=sc["end_m"],
            day_start_minute=sc["day_start_m"],
            day_end_minute=sc["day_end_m"],
            debounce_sec=sc["debounce"],
            offline_grace_sec=sc["grace"],
            max_replies_per_chat=sc["max_replies"],
            work_mode=extra.pop("work_mode", sc["work_mode"]),
            **extra,
        )

    async def _start_bot_coro(self) -> None:
        if self.is_running:
            return
        try:
            cfg = night_tg.load_config()
        except Exception as exc:
            self.ui_queue.put(("bot_state", "error", f"Ошибка конфигурации: {exc}"))
            return

        async with self._session_lock:
            self._stop_event = asyncio.Event()
            self.is_running = True
            self.ui_queue.put(("bot_state", "starting", "Подключение..."))

            def on_ready(responder: night_tg.NightResponder, tg_client: Any) -> None:
                self._active_responder = responder
                self._active_tg = tg_client
                self.ui_queue.put(("bot_state", "running", "Работает"))
                self.loop.create_task(self._push_live_snapshot())

            try:
                await night_tg.run_app(
                    config=cfg,
                    auth_callbacks=self.make_auth_callbacks(),
                    stop_event=self._stop_event,
                    on_ready=on_ready,
                    configure_logs=False,
                )
            except Exception as exc:
                logger.exception("Ошибка работы автоответчика: %s", exc)
                self.ui_queue.put(("bot_state", "error", str(exc)))
            finally:
                self._active_responder = None
                self._active_tg = None
                self._stop_event = None
                self.is_running = False
                self.ui_queue.put(("bot_state", "stopped", "Остановлен"))

    async def _push_live_snapshot(self) -> None:
        if self._active_responder is None:
            return
        try:
            snap = await self._active_responder.get_status_snapshot()
            self.ui_queue.put(("tg_snapshot", snap))
        except Exception as exc:
            logger.warning("Не удалось получить статус при старте: %s", exc)

    def start_bot(self) -> None:
        if not self.is_running:
            self._bot_task = self.submit(self._start_bot_coro())

    def stop_bot(self) -> None:
        if self._stop_event is not None:
            self.loop.call_soon_threadsafe(self._stop_event.set)

    async def _with_temp_tg(self, *, require_auth: bool = True, interactive_login: bool = False) -> Any:
        from telethon import TelegramClient

        api_id, api_hash = self._load_optional_tg_creds()
        tg = TelegramClient(str(night_tg.SESSION_PATH), api_id, api_hash)
        await tg.connect()
        try:
            if interactive_login:
                cb = self.make_auth_callbacks()
                await tg.start(phone=cb.phone, code_callback=cb.code_callback, password=cb.password)
            elif require_auth and not await tg.is_user_authorized():
                await tg.disconnect()
                raise RuntimeError(
                    "Сессия Telegram ещё не авторизована. Перейдите в «Настройки» → «Вход TG»."
                )
            return tg
        except Exception:
            if tg.is_connected():
                await tg.disconnect()
            raise

    async def login_telegram_coro(self) -> str:
        if self.is_running:
            raise RuntimeError("Сначала остановите автоответчик, затем выполните повторный вход.")
        async with self._session_lock:
            tg = await self._with_temp_tg(require_auth=False, interactive_login=True)
            try:
                responder = self._build_temp_responder(tg, self._read_schedule_values())
                snap = await responder.get_status_snapshot()
                if snap.get("status_kind") != "online":
                    await responder.set_offline()
                    snap = await responder.get_status_snapshot()
                self.ui_queue.put(("tg_snapshot", snap))
                return (
                    f"Вход выполнен: {snap['name']} {snap['username']} (ID: {snap['user_id']})\n"
                    f"Статус сети: {snap['status_label']}"
                )
            finally:
                if tg.is_connected():
                    await tg.disconnect()

    async def check_telegram_coro(self) -> dict[str, Any]:
        if self._active_responder is not None:
            snap = await self._active_responder.get_status_snapshot()
            self.ui_queue.put(("tg_snapshot", snap))
            return snap
        async with self._session_lock:
            tg = await self._with_temp_tg(require_auth=True)
            try:
                responder = self._build_temp_responder(tg, self._read_schedule_values())
                snap = await responder.get_status_snapshot()
                self.ui_queue.put(("tg_snapshot", snap))
                return snap
            finally:
                if tg.is_connected():
                    await tg.disconnect()

    async def check_ai_coro(self, override_values: dict[str, str] | None = None) -> str:
        vals = override_values if override_values is not None else night_tg.read_env_values()
        if "CUSTOM_DNS" in vals:
            custom_dns.apply_custom_dns(vals.get("CUSTOM_DNS", ""))
        client, provider, model = night_tg.build_ai_client_from_values(vals)
        t0 = time.perf_counter()

        def _call() -> str:
            if isinstance(client, night_tg.HttpAIClient):
                return client.generate(
                    "Ответь одним словом: ОК",
                    model=model,
                    system_prompt="Ответь одним словом.",
                    max_tokens=32,
                )
            interaction = client.interactions.create(model=model, input="Ответь одним словом: ОК", store=False)
            return (getattr(interaction, "output_text", None) or "").strip()

        reply = await asyncio.to_thread(_call)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return f"OK · {elapsed_ms} мс · {provider} / {model}\nОтвет: «{reply or '(пустой ответ)'}»"

    async def check_dns_coro(self, dns_spec: str, ai_provider: str = "gemini", ai_base_url: str = "") -> str:
        host = custom_dns.pick_test_host(ai_provider, ai_base_url)
        return await asyncio.to_thread(custom_dns.test_dns_spec, dns_spec, host)

    async def test_style_coro(self, sample_text: str, system_prompt: str) -> str:
        vals = night_tg.read_env_values()
        if vals.get("CUSTOM_DNS", "").strip():
            custom_dns.apply_custom_dns(vals["CUSTOM_DNS"])
        client, provider, model = night_tg.build_ai_client_from_values(vals)
        msg = (sample_text or "").strip() or "Привет, ты спишь?"
        prompt = night_tg.normalize_system_prompt(system_prompt)
        t0 = time.perf_counter()
        reply = await asyncio.to_thread(
            night_tg.generate_reply_sync, client, msg, model, night_tg.MAX_INPUT_CHARS, prompt
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return f"Модель: {provider} / {model} · {elapsed_ms} мс\nВходящее: «{msg}»\n\nОтвет:\n{reply}"

    def update_live_styles(
        self,
        *,
        night_prompt: str | None = None,
        day_prompt: str | None = None,
        work_mode: str | None = None,
        start_hour: int | None = None,
        end_hour: int | None = None,
        day_start_hour: int | None = None,
        day_end_hour: int | None = None,
        start_minute: int | None = None,
        end_minute: int | None = None,
        day_start_minute: int | None = None,
        day_end_minute: int | None = None,
        debounce_sec: int | None = None,
        offline_grace_sec: int | None = None,
        max_replies_per_chat: int | None = None,
        skip_ids: frozenset[int] | None = None,
        skip_usernames: frozenset[str] | None = None,
    ) -> bool:
        if self._active_responder is None:
            return False
        r = self._active_responder
        if night_prompt is not None:
            r.system_prompt = night_tg.normalize_system_prompt(night_prompt)
        if day_prompt is not None:
            r.day_system_prompt = night_tg.normalize_system_prompt(
                day_prompt, default=night_tg.DAY_SYSTEM_PROMPT
            )
        if work_mode is not None:
            r.work_mode = night_tg.parse_work_mode(work_mode)
        if start_hour is not None:
            r.start_hour = start_hour
        report_changed = False
        if end_hour is not None and end_hour != r.end_hour:
            r.end_hour = end_hour
            report_changed = True
        if day_start_hour is not None:
            r.day_start_hour = day_start_hour
        if day_end_hour is not None:
            r.day_end_hour = day_end_hour
        if start_minute is not None:
            r.start_minute = start_minute
        if end_minute is not None and end_minute != r.end_minute:
            r.end_minute = end_minute
            report_changed = True
        if day_start_minute is not None:
            r.day_start_minute = day_start_minute
        if day_end_minute is not None:
            r.day_end_minute = day_end_minute
        if debounce_sec is not None:
            r.debounce_sec = debounce_sec
        if offline_grace_sec is not None:
            r.offline_grace_sec = offline_grace_sec
        if max_replies_per_chat is not None:
            r.max_replies_per_chat = max(0, int(max_replies_per_chat))
        if skip_ids is not None:
            r.skip_ids = frozenset(skip_ids)
        if skip_usernames is not None:
            r.skip_usernames = frozenset(
                u.strip().lstrip("@").lower() for u in skip_usernames if u and u.strip()
            )
        if report_changed:
            r.reschedule_morning_report()
        return True

    async def list_private_dialogs_coro(self, limit: int = 200) -> list[dict[str, Any]]:
        if self._active_tg is not None:
            return await asyncio.wait_for(
                night_tg.list_private_dialogs(self._active_tg, limit=limit), timeout=25.0
            )
        async with self._session_lock:
            tg = await self._with_temp_tg(require_auth=True)
            try:
                return await asyncio.wait_for(
                    night_tg.list_private_dialogs(tg, limit=limit), timeout=25.0
                )
            finally:
                if tg.is_connected():
                    await tg.disconnect()

    @property
    def has_active_responder(self) -> bool:
        return self._active_responder is not None

    async def refresh_live_snapshot_coro(self) -> None:
        if self._active_responder is None:
            return
        try:
            snap = await self._active_responder.get_status_snapshot()
            self.ui_queue.put(("tg_snapshot", snap))
        except Exception as exc:
            logger.warning("Не удалось обновить статус TG: %s", exc)
        finally:
            self.ui_queue.put(("tg_poll_done",))

    async def send_test_report_coro(self) -> str:
        sc = self._read_schedule_values()
        done_night = night_tg.night_key(night_tg.default_now_local(), sc["start_h"], sc["start_m"])
        if self._active_responder is not None:
            snap = await self._active_responder.get_status_snapshot()
            report = self._active_responder.build_morning_report(done_night)
            await self._active_tg.send_message("me", f"[ТЕСТ]\n{report}")
            if snap.get("status_kind") != "online":
                await self._active_responder.set_offline()
            return "Тестовый отчёт отправлен в «Избранное» (без ИИ)."

        async with self._session_lock:
            tg = await self._with_temp_tg(require_auth=True)
            try:
                responder = self._build_temp_responder(tg, sc)
                snap = await responder.get_status_snapshot()
                report = responder.build_morning_report(done_night)
                await tg.send_message("me", f"[ТЕСТ]\n{report}")
                if snap.get("status_kind") != "online":
                    await responder.set_offline()
                return "Тестовый отчёт отправлен в «Избранное» (без ИИ)."
            finally:
                if tg.is_connected():
                    await tg.disconnect()

    async def dry_run_coro(
        self,
        text: str,
        sender_id: int | None,
        is_bot: bool,
        check_ai: bool,
        sender_username: str = "",
    ) -> dict[str, Any]:
        vals = night_tg.read_env_values()
        ai_client = None
        selected_model = vals.get("AI_MODEL", "").strip() or night_tg.DEFAULT_MODEL
        selected_prompt = night_tg.normalize_system_prompt(vals.get("AI_SYSTEM_PROMPT", ""))
        selected_work_mode = night_tg.parse_work_mode(vals.get("WORK_MODE", night_tg.DEFAULT_WORK_MODE))
        selected_day_prompt = night_tg.normalize_system_prompt(
            vals.get("AI_DAY_SYSTEM_PROMPT", ""), default=night_tg.DAY_SYSTEM_PROMPT
        )
        if check_ai:
            ai_client, _prov, selected_model = night_tg.build_ai_client_from_values(vals)

        if self._active_responder is not None:
            r = self._active_responder
            old = (r.ai, r.model, r.system_prompt, r.day_system_prompt, r.work_mode)
            r.day_system_prompt = selected_day_prompt
            r.work_mode = selected_work_mode
            if ai_client is not None:
                r.ai, r.model, r.system_prompt = ai_client, selected_model, selected_prompt
            try:
                return await r.dry_run_check(
                    text,
                    sender_id=sender_id,
                    sender_username=sender_username,
                    is_bot=is_bot,
                    check_ai=check_ai,
                )
            finally:
                r.ai, r.model, r.system_prompt, r.day_system_prompt, r.work_mode = old

        async with self._session_lock:
            tg = await self._with_temp_tg(require_auth=True)
            try:
                responder = self._build_temp_responder(
                    tg,
                    self._read_schedule_values(),
                    ai_client=ai_client,
                    model=selected_model,
                    system_prompt=selected_prompt,
                    day_system_prompt=selected_day_prompt,
                    work_mode=selected_work_mode,
                )
                me = await tg.get_me()
                responder.my_id = me.id
                return await responder.dry_run_check(
                    text,
                    sender_id=sender_id,
                    sender_username=sender_username,
                    is_bot=is_bot,
                    check_ai=check_ai,
                )
            finally:
                if tg.is_connected():
                    await tg.disconnect()

    def get_stats(self) -> dict[str, int]:
        if self._active_responder is not None:
            return dict(self._active_responder.stats)
        return {"ai_replies": 0, "media_replies": 0, "fallback_replies": 0, "skipped": 0, "logged_only": 0}

    def shutdown(self) -> None:
        async def _graceful() -> None:
            if self._stop_event is not None:
                self._stop_event.set()
            if self._bot_task is not None and not self._bot_task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(self._bot_task), timeout=1.5)
                except asyncio.TimeoutError:
                    logger.warning("Таймаут остановки фоновой задачи бота.")
                except asyncio.CancelledError:
                    return
            self.loop.stop()

        if self.loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(_graceful(), self.loop)
            try:
                fut.result(timeout=2.0)
            except Exception as exc:
                logger.warning("Принудительная остановка цикла asyncio: %s", exc)
                self.loop.call_soon_threadsafe(self.loop.stop)
