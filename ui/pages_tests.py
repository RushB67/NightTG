"""Вкладка «Ручные тесты»."""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import night_tg
from ui.theme import FONT_MONO, FONT_UI, PALETTE, make_card


class TestsPageMixin:
    """Быстрые проверки Telegram, ИИ API, DNS, отчёта и сухой симулятор фильтров."""

    def _build_tests_page(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(
            page, text="Ручные тесты", font=(FONT_UI, 22, "bold"), text_color=PALETTE["text"], anchor="w"
        ).grid(row=0, column=0, sticky="w", pady=(0, 14))

        quick = ctk.CTkFrame(page, fg_color="transparent")
        quick.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        quick.grid_columnconfigure((0, 1, 2), weight=1, uniform="q")

        def build_check_card(
            col: int,
            title: str,
            subtitle: str,
            badge: str,
            badge_bg: str,
            badge_fg: str,
            btn_text: str,
            btn_fg: str,
            btn_hover: str,
            cmd: Any,
        ) -> None:
            px = (0, 6) if col == 0 else ((6, 0) if col == 2 else 6)
            card = make_card(quick)
            card.grid(row=0, column=col, sticky="nsew", padx=px)
            ctk.CTkLabel(
                card,
                text=f"  {badge}  ",
                font=(FONT_UI, 10, "bold"),
                fg_color=badge_bg,
                text_color=badge_fg,
                corner_radius=6,
                height=20,
            ).pack(anchor="w", padx=14, pady=(14, 6))
            ctk.CTkLabel(
                card, text=title, font=(FONT_UI, 14, "bold"), text_color=PALETTE["text"]
            ).pack(anchor="w", padx=14)
            ctk.CTkLabel(
                card,
                text=subtitle,
                font=(FONT_UI, 11),
                text_color=PALETTE["text_muted"],
                wraplength=200,
                justify="left",
            ).pack(anchor="w", padx=14, pady=(2, 12))
            ctk.CTkButton(
                card,
                text=btn_text,
                height=34,
                corner_radius=10,
                fg_color=btn_fg,
                hover_color=btn_hover,
                text_color="#FFFFFF",
                font=(FONT_UI, 12, "bold"),
                command=cmd,
            ).pack(fill=tk.X, padx=14, pady=(0, 14))

        build_check_card(
            0, "Telegram и статус", "Проверит подключение, ID и статус (online / offline / скрыт).",
            "без ИИ", PALETTE["success_soft"], PALETTE["success_text"],
            "Проверить Telegram", PALETTE["accent"], PALETTE["accent_hover"], self._on_check_tg,
        )
        build_check_card(
            1, "ИИ API (нейросеть)", "Проверит ключ, URL и скорость ответа выбранной модели.",
            "1 запрос", PALETTE["violet_soft"], "#C4B5FD",
            "Тест ИИ API", PALETTE["violet"], PALETTE["violet_hover"], self._on_check_ai,
        )
        build_check_card(
            2, "Отчёт в Избранное", "Отправит тестовую сводку ночи в твой чат «Избранное» (me).",
            "без ИИ", PALETTE["accent_soft"], PALETTE["accent"],
            "Отправить тест-отчёт", PALETTE["card_alt"], PALETTE["border_strong"], self._on_test_report,
        )

        sim = make_card(page)
        sim.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        sim.grid_columnconfigure(0, weight=3)
        sim.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            sim,
            text="Сухой тест фильтра  ·  сообщение НЕ отправляется",
            font=(FONT_UI, 13, "bold"),
            text_color=PALETTE["text"],
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 8))

        self.dry_text_var = tk.StringVar(value="Привет, ты спишь?")
        self.dry_sender_var = tk.StringVar(value="")

        ctk.CTkLabel(
            sim, text="Текст сообщения (пусто = медиа/голосовое)", font=(FONT_UI, 11), text_color=PALETTE["text_muted"]
        ).grid(row=1, column=0, sticky="w", padx=(16, 8))
        ctk.CTkLabel(
            sim, text="Sender ID или @username (SKIP_IDS)", font=(FONT_UI, 11), text_color=PALETTE["text_muted"]
        ).grid(row=1, column=1, sticky="w", padx=(8, 16))

        ctk.CTkEntry(
            sim,
            textvariable=self.dry_text_var,
            height=36,
            corner_radius=10,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12),
        ).grid(row=2, column=0, sticky="ew", padx=(16, 8), pady=(4, 10))
        ctk.CTkEntry(
            sim,
            textvariable=self.dry_sender_var,
            height=36,
            corner_radius=10,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            placeholder_text="напр. 123456 или @ivan",
            font=(FONT_UI, 12),
        ).grid(row=2, column=1, sticky="ew", padx=(8, 16), pady=(4, 10))

        toggles = ctk.CTkFrame(sim, fg_color="transparent")
        toggles.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 14))
        self.dry_bot_var = tk.BooleanVar(value=False)
        self.dry_ai_var = tk.BooleanVar(value=False)
        ctk.CTkSwitch(
            toggles, text="Имитировать бота", variable=self.dry_bot_var,
            progress_color=PALETTE["accent"], font=(FONT_UI, 12), text_color=PALETTE["text_muted"],
        ).pack(side=tk.LEFT, padx=(0, 18))
        ctk.CTkSwitch(
            toggles, text="Реальный ответ ИИ (1 запрос)", variable=self.dry_ai_var,
            progress_color=PALETTE["violet"], font=(FONT_UI, 12), text_color=PALETTE["text_muted"],
        ).pack(side=tk.LEFT)
        ctk.CTkButton(
            toggles,
            text="▶  Проверить фильтр",
            height=34,
            corner_radius=10,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 12, "bold"),
            command=self._on_dry_run,
        ).pack(side=tk.RIGHT)

        out_card = make_card(page)
        out_card.grid(row=3, column=0, sticky="nsew")
        out_card.grid_rowconfigure(1, weight=1)
        out_card.grid_columnconfigure(0, weight=1)

        oh = ctk.CTkFrame(out_card, fg_color="transparent")
        oh.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        ctk.CTkLabel(
            oh, text="Результат проверки", font=(FONT_UI, 13, "bold"), text_color=PALETTE["text"]
        ).pack(side=tk.LEFT)
        self.verdict_badge = ctk.CTkLabel(
            oh,
            text="  ГОТОВО  ",
            font=(FONT_UI, 10, "bold"),
            fg_color=PALETTE["card_alt"],
            text_color=PALETTE["text_muted"],
            corner_radius=6,
            height=22,
        )
        self.verdict_badge.pack(side=tk.RIGHT)

        self.test_result_box = ctk.CTkTextbox(
            out_card,
            height=185,
            fg_color=PALETTE["terminal"],
            text_color=PALETTE["text"],
            font=(FONT_MONO, 11),
            corner_radius=10,
            border_width=1,
            border_color="#1B2436",
            wrap="word",
            state="disabled",
        )
        self.test_result_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._set_test_result("Нажми любую кнопку проверки выше — здесь появится подробный отчёт.", "idle")
        return page

    def _set_test_result(self, text: str, kind: str = "idle") -> None:
        styles = {
            "idle": ("  ГОТОВО  ", PALETTE["card_alt"], PALETTE["text_muted"]),
            "busy": ("  ПРОВЕРЯЮ...  ", PALETTE["accent_soft"], PALETTE["accent"]),
            "ok": ("  УСПЕШНО  ", PALETTE["success_soft"], PALETTE["success_text"]),
            "warn": ("  ПРОПУСТИТ  ", PALETTE["warning_soft"], PALETTE["warning_text"]),
            "err": ("  ОШИБКА  ", PALETTE["danger_soft"], PALETTE["danger_text"]),
        }
        label, bg, fg = styles.get(kind, styles["idle"])
        self.verdict_badge.configure(text=label, fg_color=bg, text_color=fg)
        self.test_result_box.configure(state="normal")
        self.test_result_box.delete("1.0", "end")
        self.test_result_box.insert("1.0", text)
        self.test_result_box.configure(state="disabled")

    def _run_async_action(self, coro: Any, *, title: str, format_fn: Any = str, kind_fn: Any = None) -> None:
        self._show_page("tests")
        self._set_test_result(f"{title}: выполняется...", "busy")
        future = self.worker.submit(coro)

        def _done(fut: Any) -> None:
            try:
                res = fut.result()
                kind = kind_fn(res) if kind_fn is not None else "ok"
                msg = f"{title}\n{'─' * 46}\n{format_fn(res)}"
            except Exception as exc:
                kind = "err"
                msg = f"{title} — ошибка\n{'─' * 46}\n{exc}"
            self.ui_queue.put(("test_result", msg, kind))

        future.add_done_callback(_done)

    def _on_login_tg(self) -> None:
        self._run_async_action(self.worker.login_telegram_coro(), title="Вход в Telegram")

    def _on_check_tg_toast(self) -> None:
        future = self.worker.submit(self.worker.check_telegram_coro())

        def _done(fut: Any) -> None:
            try:
                snap = fut.result()
                self.ui_queue.put(("log", f"Проверка TG OK: {snap['name']} — {snap['status_label']}", logging.INFO))
            except Exception as exc:
                self.ui_queue.put(("log", f"Ошибка проверки TG: {exc}", logging.ERROR))

        future.add_done_callback(_done)

    def _on_check_tg(self) -> None:
        def _fmt(snap: dict[str, Any]) -> str:
            who = f"{snap['name']} {snap['username']}".strip()
            period = snap.get("active_period")
            if period == "night":
                win = "ночной режим (активен)"
            elif period == "day":
                win = "дневной режим «занят» (активен)"
            else:
                win = "выключен (вне расписания)"
            return (
                f"Подключение:       OK\n"
                f"Аккаунт:           {who} (ID: {snap['user_id']})\n"
                f"Статус Telegram:   {snap['status_raw']}\n"
                f"Вердикт статуса:   {snap['status_label']}\n"
                f"Режим сейчас ({snap['local_time']}): {win}"
            )

        self._run_async_action(
            self.worker.check_telegram_coro(),
            title="Проверка Telegram и статуса",
            format_fn=_fmt,
            kind_fn=lambda s: "ok" if s["offline_eligible"] else "warn",
        )

    def _on_check_ai(self, *, use_form: bool = False) -> None:
        override = {k: v.get().strip() for k, v in self.env_vars.items()} if use_form else None
        self._run_async_action(self.worker.check_ai_coro(override), title="Тест ИИ API")

    def _on_check_dns(self) -> None:
        self._run_async_action(
            self.worker.check_dns_coro(
                self.env_vars["CUSTOM_DNS"].get().strip(),
                self.env_vars["AI_PROVIDER"].get().strip(),
                self.env_vars["AI_BASE_URL"].get().strip(),
            ),
            title="Тест DNS",
        )

    def _on_test_report(self) -> None:
        self._run_async_action(self.worker.send_test_report_coro(), title="Тестовый отчёт в Избранное")

    def _on_dry_run(self) -> None:
        raw_sid = self.dry_sender_var.get().strip()
        sender_id: int | None = None
        sender_username = ""
        if raw_sid:
            try:
                ids, unames = night_tg.parse_skip_targets(raw_sid)
                if ids:
                    sender_id = next(iter(ids))
                if unames:
                    sender_username = next(iter(unames))
            except ValueError:
                messagebox.showerror("Ошибка", "Укажите числовой ID или @username (например, @ivan).", parent=self.root)
                return

        def _fmt(res: dict[str, Any]) -> str:
            verdict = "ОТВЕТИТ" if res["would_reply"] else "ПРОПУСТИТ"
            llm = "да (1 запрос)" if res["llm_called"] else "нет (без ИИ)"
            lines = [
                f"Вердикт:          {verdict}",
                f"Причина:          {res['reason']}",
                f"Вызов ИИ API:     {llm}",
            ]
            if res.get("reply_preview") is not None:
                lines.append(f"\nПредпросмотр ответа:\n{res['reply_preview']}")
            return "\n".join(lines)

        self._run_async_action(
            self.worker.dry_run_coro(
                text=self.dry_text_var.get(),
                sender_id=sender_id,
                sender_username=sender_username,
                is_bot=self.dry_bot_var.get(),
                check_ai=self.dry_ai_var.get(),
            ),
            title="Сухой тест фильтра",
            format_fn=_fmt,
            kind_fn=lambda r: "ok" if r["would_reply"] else "warn",
        )
