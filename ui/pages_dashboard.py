"""Вкладка «Панель управления»."""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Any

import customtkinter as ctk

import night_tg
from ui.theme import FONT_MONO, FONT_UI, PALETTE, make_card


class DashboardPageMixin:
    """Управление запуском, переключение режима, карточки статуса и журнал событий."""

    def _build_dashboard_page(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        header = ctk.CTkFrame(page, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        left_h = ctk.CTkFrame(header, fg_color="transparent")
        left_h.pack(side=tk.LEFT)
        ctk.CTkLabel(
            left_h, text="Панель управления", font=(FONT_UI, 22, "bold"), text_color=PALETTE["text"]
        ).pack(anchor="w")
        self.window_badge = ctk.CTkLabel(
            left_h,
            text="  🌙 Проверка расписания...  ",
            font=(FONT_UI, 11, "bold"),
            text_color="#C4B5FD",
            fg_color=PALETTE["violet_soft"],
            corner_radius=8,
            height=24,
        )
        self.window_badge.pack(anchor="w", pady=(4, 0))

        cta = ctk.CTkFrame(header, fg_color="transparent")
        cta.pack(side=tk.RIGHT, anchor="s")
        ctk.CTkButton(
            cta,
            text="↻  Проверить TG",
            height=38,
            corner_radius=11,
            fg_color=PALETTE["card"],
            hover_color=PALETTE["card_alt"],
            border_width=1,
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12, "bold"),
            command=self._on_check_tg_toast,
        ).pack(side=tk.LEFT, padx=(0, 8))
        self.btn_toggle_bot = ctk.CTkButton(
            cta,
            text="▶  Запустить",
            height=38,
            width=142,
            corner_radius=11,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 13, "bold"),
            command=self._on_toggle_bot,
        )
        self.btn_toggle_bot.pack(side=tk.LEFT)

        bento = ctk.CTkFrame(page, fg_color="transparent")
        bento.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        bento.grid_columnconfigure((0, 1, 2), weight=1, uniform="bento")

        c_tg = make_card(bento)
        c_tg.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(
            c_tg, text="TELEGRAM АККАУНТ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"]
        ).pack(anchor="w", padx=16, pady=(12, 2))
        self.card_tg_state = ctk.CTkLabel(
            c_tg, text="Не проверен", font=(FONT_UI, 16, "bold"), text_color=PALETTE["text"]
        )
        self.card_tg_state.pack(anchor="w", padx=16)
        self.card_tg_sub = ctk.CTkLabel(
            c_tg,
            text="Нажми «Проверить TG»",
            font=(FONT_UI, 11),
            text_color=PALETTE["text_muted"],
            wraplength=200,
            justify="left",
        )
        self.card_tg_sub.pack(anchor="w", padx=16, pady=(2, 12))

        c_win = make_card(bento)
        c_win.grid(row=0, column=1, sticky="nsew", padx=6)
        ctk.CTkLabel(
            c_win, text="РЕЖИМ РАБОТЫ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"]
        ).pack(anchor="w", padx=16, pady=(10, 4))
        self.work_mode_btn = ctk.CTkSegmentedButton(
            c_win,
            values=["Авто", "День", "Ночь"],
            command=self._on_work_mode_changed,
            selected_color=PALETTE["accent"],
            selected_hover_color=PALETTE["accent_hover"],
            unselected_color=PALETTE["input"],
            unselected_hover_color=PALETTE["card_alt"],
            fg_color=PALETTE["input"],
            font=(FONT_UI, 11, "bold"),
            height=28,
        )
        self.work_mode_btn.set("Авто")
        self.work_mode_btn.pack(fill=tk.X, padx=14, pady=(0, 4))
        self.card_win_sub = ctk.CTkLabel(
            c_win,
            text="По расписанию · 22:00–06:00",
            font=(FONT_UI, 10),
            text_color=PALETTE["text_muted"],
        )
        self.card_win_sub.pack(anchor="w", padx=16, pady=(0, 10))

        c_net = make_card(bento)
        c_net.grid(row=0, column=2, sticky="nsew", padx=(6, 0))
        q_hdr = ctk.CTkFrame(c_net, fg_color="transparent")
        q_hdr.pack(fill=tk.X, padx=(16, 10), pady=(10, 2))
        ctk.CTkLabel(
            q_hdr, text="СТАТУС СЕТИ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"]
        ).pack(side=tk.LEFT)
        ctk.CTkButton(
            q_hdr,
            text="↻",
            width=26,
            height=22,
            corner_radius=7,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12, "bold"),
            command=self._on_check_tg_toast,
        ).pack(side=tk.RIGHT)
        self.card_net_state = ctk.CTkLabel(
            c_net, text="Неизвестен", font=(FONT_UI, 16, "bold"), text_color=PALETTE["text"]
        )
        self.card_net_state.pack(anchor="w", padx=16)
        self.card_net_sub = ctk.CTkLabel(
            c_net, text="Нажми ↻ для проверки", font=(FONT_UI, 11), text_color=PALETTE["text_muted"]
        )
        self.card_net_sub.pack(anchor="w", padx=16, pady=(2, 12))

        kpi_row = ctk.CTkFrame(page, fg_color="transparent")
        kpi_row.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        kpi_row.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="kpi")
        self.kpi_labels: dict[str, ctk.CTkLabel] = {}
        kpis = [
            ("ai_replies", "ИИ-ОТВЕТЫ", PALETTE["accent"]),
            ("media_replies", "МЕДИА", "#C4B5FD"),
            ("fallback_replies", "ОТКАТЫ (429)", PALETTE["warning_text"]),
            ("skipped", "ПРОПУЩЕНО", PALETTE["text_muted"]),
        ]
        for idx, (k, title, color) in enumerate(kpis):
            pad_l = 0 if idx == 0 else 5
            pad_r = 0 if idx == 3 else 5
            card = make_card(kpi_row, radius=12)
            card.grid(row=0, column=idx, sticky="ew", padx=(pad_l, pad_r))
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill=tk.X, padx=14, pady=10)
            ctk.CTkLabel(
                inner, text=title, font=(FONT_UI, 9, "bold"), text_color=PALETTE["text_dim"]
            ).pack(side=tk.LEFT)
            val = ctk.CTkLabel(inner, text="0", font=(FONT_UI, 18, "bold"), text_color=color)
            val.pack(side=tk.RIGHT)
            self.kpi_labels[k] = val

        log_card = make_card(page)
        log_card.grid(row=3, column=0, sticky="nsew")
        log_card.grid_rowconfigure(1, weight=1)
        log_card.grid_columnconfigure(0, weight=1)

        lh = ctk.CTkFrame(log_card, fg_color="transparent")
        lh.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        ctk.CTkLabel(
            lh, text="Журнал событий", font=(FONT_UI, 13, "bold"), text_color=PALETTE["text"]
        ).pack(side=tk.LEFT)
        ctk.CTkLabel(
            lh, text="  ·  night_tg.log", font=(FONT_UI, 11), text_color=PALETTE["text_dim"]
        ).pack(side=tk.LEFT)
        ctk.CTkButton(
            lh,
            text="Очистить",
            height=26,
            width=82,
            corner_radius=8,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 11),
            command=self._clear_log,
        ).pack(side=tk.RIGHT)

        self.log_box = ctk.CTkTextbox(
            log_card,
            height=220,
            fg_color=PALETTE["terminal"],
            text_color=PALETTE["text_muted"],
            font=(FONT_MONO, 11),
            corner_radius=10,
            border_width=1,
            border_color="#1B2436",
            wrap="word",
            state="disabled",
        )
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._configure_log_tags()
        self._append_log("Готово к работе. Настрой ключи во вкладке «Настройки» или проверь Telegram.", logging.INFO)
        return page

    def _configure_log_tags(self) -> None:
        try:
            tb = self.log_box._textbox  # type: ignore[attr-defined]
            tb.tag_config("info", foreground="#94A3B8")
            tb.tag_config("ok", foreground=PALETTE["success_text"])
            tb.tag_config("warn", foreground=PALETTE["warning_text"])
            tb.tag_config("err", foreground=PALETTE["danger_text"])
        except (AttributeError, tk.TclError):
            return

    def _append_log(self, text: str, levelno: int = logging.INFO) -> None:
        tag = "info"
        low = text.lower()
        if levelno >= logging.ERROR or "ошибка" in low:
            tag = "err"
        elif "[replied:" in low or "запущено как" in low or "утренний отчёт" in low or "сохранены" in low:
            tag = "ok"
        elif levelno >= logging.WARNING or "[skip]" in low or "откат" in low or "резервный" in low:
            tag = "warn"

        self.log_box.configure(state="normal")
        try:
            self.log_box._textbox.insert("end", text + "\n", tag)  # type: ignore[attr-defined]
        except (AttributeError, tk.TclError):
            self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _on_work_mode_changed(self, choice: str) -> None:
        mode_map = {"Авто": "auto", "День": "day", "Ночь": "night"}
        mode = mode_map.get(choice, "auto")
        vals = night_tg.read_env_values()
        vals["WORK_MODE"] = mode
        night_tg.save_env_file(vals)
        self.worker.update_live_styles(work_mode=mode)

        target_style = self._resolve_editor_mode_from_work_mode(mode, vals)
        self._switch_style_editor_mode(target_style)
        self._refresh_periodic_labels()
        labels = {"auto": "Авто (по расписанию)", "day": "День (принудительно)", "night": "Ночь (принудительно)"}
        logging.getLogger("night_tg").info("Режим работы переключён: %s", labels[mode])

    def _on_toggle_bot(self) -> None:
        if self.worker.is_running:
            self.worker.stop_bot()
        else:
            self.worker.start_bot()

    def _apply_bot_state(self, state: str, detail: str) -> None:
        if state == "running":
            self.side_dot.configure(text_color=PALETTE["success"])
            self.side_state_lbl.configure(text="Работает")
            self.side_sub_lbl.configure(text="Слушает личные сообщения")
            self.btn_toggle_bot.configure(
                text="■  Остановить", fg_color=PALETTE["danger"], hover_color=PALETTE["danger_hover"], state="normal"
            )
            self._update_tray_icon(True)
        elif state == "starting":
            self.side_dot.configure(text_color=PALETTE["warning"])
            self.side_state_lbl.configure(text="Запуск...")
            self.side_sub_lbl.configure(text=detail[:30])
            self.btn_toggle_bot.configure(text="Подключение...", state="disabled")
        elif state == "error":
            self.side_dot.configure(text_color=PALETTE["danger"])
            self.side_state_lbl.configure(text="Ошибка")
            self.side_sub_lbl.configure(text="См. журнал событий")
            self.btn_toggle_bot.configure(
                text="▶  Запустить", fg_color=PALETTE["accent"], hover_color=PALETTE["accent_hover"], state="normal"
            )
            self._update_tray_icon(False)
            self._append_log(f"Ошибка: {detail}", logging.ERROR)
        else:
            self.side_dot.configure(text_color=PALETTE["text_dim"])
            self.side_state_lbl.configure(text="Остановлен")
            self.side_sub_lbl.configure(text="В режиме ожидания")
            self.btn_toggle_bot.configure(
                text="▶  Запустить", fg_color=PALETTE["accent"], hover_color=PALETTE["accent_hover"], state="normal"
            )
            self._update_tray_icon(False)

    def _apply_tg_snapshot(self, snap: dict[str, Any]) -> None:
        who = f"{snap['name']} {snap['username']}".strip()
        self.card_tg_state.configure(text="Подключён", text_color=PALETTE["success_text"])
        self.card_tg_sub.configure(text=f"{who} · ID {snap['user_id']}")

        kind = snap.get("status_kind")
        checked_at = (snap.get("local_time") or "").strip()
        ts_suffix = f" · {checked_at}" if checked_at else ""
        if kind == "online":
            self.card_net_state.configure(text="Онлайн", text_color=PALETTE["warning_text"])
            self.card_net_sub.configure(text=f"Бот молчит{ts_suffix}")
        elif kind == "offline":
            age = snap.get("offline_age_sec")
            age_txt = f"{age}с назад" if age is not None else "офлайн"
            if snap.get("offline_eligible"):
                self.card_net_state.configure(text="Офлайн ✓", text_color=PALETTE["success_text"])
                self.card_net_sub.configure(text=f"Готов · {age_txt}{ts_suffix}")
            else:
                self.card_net_state.configure(text="Недавно вышел", text_color=PALETTE["warning_text"])
                self.card_net_sub.configure(text=f"Пауза · {age_txt}{ts_suffix}")
        else:
            self.card_net_state.configure(text="Статус скрыт", text_color=PALETTE["danger_text"])
            self.card_net_sub.configure(text=f"{snap.get('status_raw')} · пропуск{ts_suffix}")
