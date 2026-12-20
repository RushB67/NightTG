"""Вкладка «История ответов» (night_log.jsonl)."""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import night_tg
from ui.theme import FONT_UI, PALETTE, make_card


class HistoryPageMixin:
    """Карточки переписки, поиск, фильтры, автообновление и очистка истории."""

    def _build_history_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            hdr, text="История ответов", font=(FONT_UI, 20, "bold"), text_color=PALETTE["text"], anchor="w"
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            hdr,
            text="Кто писал и как ответила модель (night_log.jsonl, новые сверху)",
            font=(FONT_UI, 11),
            text_color=PALETTE["text_muted"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        hdr_btns = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_btns.grid(row=0, column=1, rowspan=2, sticky="e")
        ctk.CTkButton(
            hdr_btns,
            text="↻  Обновить",
            height=32,
            width=110,
            corner_radius=9,
            fg_color=PALETTE["accent_soft"],
            hover_color=PALETTE["accent"],
            text_color=PALETTE["accent"],
            font=(FONT_UI, 11, "bold"),
            command=lambda: self._refresh_history(force=True),
        ).pack(side=tk.LEFT, padx=(0, 6))
        ctk.CTkButton(
            hdr_btns,
            text="Очистить",
            height=32,
            width=86,
            corner_radius=9,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["danger"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 11),
            command=self._on_clear_history,
        ).pack(side=tk.LEFT)

        bar = make_card(page)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        self.history_search_var = tk.StringVar()
        s_ent = ctk.CTkEntry(
            bar,
            textvariable=self.history_search_var,
            height=33,
            corner_radius=9,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            placeholder_text="Поиск по имени, @username, сообщению или ответу...",
            font=(FONT_UI, 12),
        )
        s_ent.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=10)
        s_ent.bind("<KeyRelease>", lambda _e: self._render_history_cards())

        self.history_filter_btn = ctk.CTkSegmentedButton(
            bar,
            values=["Все", "Ночь", "День", "Без ответа"],
            command=lambda _v: self._render_history_cards(),
            fg_color=PALETTE["input"],
            selected_color=PALETTE["accent"],
            selected_hover_color=PALETTE["accent_hover"],
            unselected_color=PALETTE["card_alt"],
            unselected_hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 11, "bold"),
            height=30,
        )
        self.history_filter_btn.set("Все")
        self.history_filter_btn.grid(row=0, column=1, padx=(0, 10), pady=10)

        self.history_count_lbl = ctk.CTkLabel(
            bar, text="Записей: 0", font=(FONT_UI, 10), text_color=PALETTE["text_dim"]
        )
        self.history_count_lbl.grid(row=0, column=2, padx=(0, 12), pady=10)

        self.history_list_frame = ctk.CTkFrame(page, fg_color="transparent")
        self.history_list_frame.grid(row=2, column=0, sticky="ew")
        self.history_list_frame.grid_columnconfigure(0, weight=1)
        return page

    def _history_file_sig(self) -> tuple[int, int] | None:
        try:
            st = night_tg.LOG_PATH.stat()
            return (st.st_size, st.st_mtime_ns)
        except OSError:
            return None

    def _refresh_history(self, *, force: bool = False) -> None:
        sig = self._history_file_sig()
        if not force and sig == self._history_sig:
            return
        self._history_sig = sig
        self._history_entries = night_tg.read_all_log_entries(night_tg.LOG_PATH, limit=200)
        self._render_history_cards()

    def _on_clear_history(self) -> None:
        if not self._history_entries:
            return
        ok = messagebox.askyesno(
            "Очистить историю",
            "Удалить все записи из night_log.jsonl?\n"
            "(Текущая защита от повторных ответов в запущенной сессии сохранится.)",
            parent=self.root,
        )
        if not ok:
            return
        night_tg.clear_log_entries(night_tg.LOG_PATH)
        self._refresh_history(force=True)
        logging.getLogger("night_tg").info("История ответов очищена (night_log.jsonl).")

    def _render_history_cards(self) -> None:
        for child in self.history_list_frame.winfo_children():
            child.destroy()

        query = self.history_search_var.get().strip().lower()
        mode = self.history_filter_btn.get()
        filtered: list[dict[str, Any]] = []
        for row in self._history_entries:
            night_raw = str(row.get("night") or "")
            is_day = row.get("period") == "day" or night_raw.startswith("day-")
            replied = row.get("replied")
            if mode == "Ночь" and is_day:
                continue
            if mode == "День" and not is_day:
                continue
            if mode == "Без ответа" and replied:
                continue
            if query:
                hay = " ".join(
                    str(row.get(k) or "")
                    for k in ("name", "username", "sender_id", "text", "replied", "night", "time")
                ).lower()
                if query not in hay:
                    continue
            filtered.append(row)

        total = len(filtered)
        shown = filtered[:50]
        self.history_count_lbl.configure(
            text=f"Записей: {total}" if total == len(shown) else f"Показано {len(shown)} из {total}"
        )

        if not shown:
            empty = make_card(self.history_list_frame)
            empty.grid(row=0, column=0, sticky="ew", pady=(0, 8))
            msg = (
                "Пока нет записей. Когда бот ответит на первое сообщение, здесь появится переписка."
                if not self._history_entries
                else "По выбранному фильтру записей не найдено."
            )
            ctk.CTkLabel(
                empty, text=msg, font=(FONT_UI, 12), text_color=PALETTE["text_dim"], wraplength=560
            ).pack(padx=20, pady=28)
            return

        for idx, row in enumerate(shown):
            card = make_card(self.history_list_frame, radius=12)
            card.grid(row=idx, column=0, sticky="ew", pady=(0, 8))
            card.grid_columnconfigure(0, weight=1)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))

            name = str(row.get("name") or row.get("sender_id") or "Неизвестный")
            uname = str(row.get("username") or "").strip()
            uid = row.get("sender_id")
            who = f"{name} {uname}".strip()
            if uid is not None:
                who = f"{who} · ID {uid}"
            ctk.CTkLabel(
                top, text=who, font=(FONT_UI, 12, "bold"), text_color=PALETTE["text"], anchor="w"
            ).pack(side=tk.LEFT)

            night_raw = str(row.get("night") or "")
            is_day = row.get("period") == "day" or night_raw.startswith("day-")
            date_str = night_raw.removeprefix("day-")
            time_str = str(row.get("time") or "--:--")
            rkind = row.get("reply_kind")
            replied = row.get("replied")

            if not replied:
                badge_txt, badge_bg, badge_fg = "Без ответа (лимит)", PALETTE["card_alt"], PALETTE["text_muted"]
            elif rkind == "media":
                badge_txt, badge_bg, badge_fg = "📎 Медиа (без ИИ)", PALETTE["card_alt"], "#C4B5FD"
            elif rkind == "fallback":
                badge_txt, badge_bg, badge_fg = "⚠ Резервный ответ", PALETTE["warning_soft"], PALETTE["warning_text"]
            elif is_day:
                badge_txt, badge_bg, badge_fg = "☀ День · ИИ", PALETTE["accent_soft"], PALETTE["accent"]
            else:
                badge_txt, badge_bg, badge_fg = "🌙 Ночь · ИИ", PALETTE["violet_soft"], "#C4B5FD"

            ctk.CTkLabel(
                top,
                text=f"  {badge_txt}  ",
                font=(FONT_UI, 10, "bold"),
                fg_color=badge_bg,
                text_color=badge_fg,
                corner_radius=7,
            ).pack(side=tk.RIGHT, padx=(8, 0))
            ctk.CTkLabel(
                top, text=f"{date_str} {time_str}".strip(), font=(FONT_UI, 10), text_color=PALETTE["text_dim"]
            ).pack(side=tk.RIGHT)

            incoming_txt = str(row.get("text") or "").strip() or "(пусто)"
            ctk.CTkLabel(
                card, text="ВХОДЯЩЕЕ", font=(FONT_UI, 9, "bold"), text_color=PALETTE["text_dim"], anchor="w"
            ).grid(row=1, column=0, sticky="w", padx=14, pady=(2, 0))
            ctk.CTkLabel(
                card,
                text=incoming_txt,
                font=(FONT_UI, 12),
                text_color=PALETTE["text"],
                wraplength=640,
                justify="left",
                anchor="w",
            ).grid(row=2, column=0, sticky="w", padx=14, pady=(0, 6))

            reply_box = ctk.CTkFrame(
                card,
                fg_color=PALETTE["card_alt"],
                corner_radius=10,
                border_width=1,
                border_color=PALETTE["border"],
            )
            reply_box.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 11))
            reply_box.grid_columnconfigure(0, weight=1)
            if replied:
                r_hdr = ctk.CTkFrame(reply_box, fg_color="transparent")
                r_hdr.grid(row=0, column=0, sticky="ew", padx=10, pady=(6, 0))
                ctk.CTkLabel(
                    r_hdr,
                    text="ОТВЕТ МОДЕЛИ",
                    font=(FONT_UI, 9, "bold"),
                    text_color=PALETTE["accent"] if rkind == "ai" else PALETTE["text_dim"],
                ).pack(side=tk.LEFT)
                reply_str = str(replied)
                ctk.CTkButton(
                    r_hdr,
                    text="Копировать",
                    width=76,
                    height=20,
                    corner_radius=6,
                    fg_color="transparent",
                    hover_color=PALETTE["border_strong"],
                    text_color=PALETTE["text_dim"],
                    font=(FONT_UI, 9),
                    command=lambda txt=reply_str: self._copy_text(txt),
                ).pack(side=tk.RIGHT)
                ctk.CTkLabel(
                    reply_box,
                    text=reply_str,
                    font=(FONT_UI, 12),
                    text_color=PALETTE["text"],
                    wraplength=620,
                    justify="left",
                    anchor="w",
                ).grid(row=1, column=0, sticky="w", padx=10, pady=(2, 8))
            else:
                ctk.CTkLabel(
                    reply_box,
                    text="Достигнут лимит ответов на этот чат за период — повторный ответ не отправлялся.",
                    font=(FONT_UI, 11),
                    text_color=PALETTE["text_muted"],
                    anchor="w",
                ).grid(row=0, column=0, sticky="w", padx=10, pady=8)

    def _copy_text(self, text: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
        except tk.TclError:
            return
