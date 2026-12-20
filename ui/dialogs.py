"""Модальные диалоги NightTG в тёмной теме."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import customtkinter as ctk

import night_tg
from ui.theme import FONT_UI, PALETTE, enable_dark_titlebar


class DarkPromptDialog(ctk.CTkToplevel):
    """Тёмное модальное окно ввода (номер телефона / код / 2FA / название стиля)."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        prompt: str,
        *,
        secret: bool = False,
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.geometry("420x210")
        self.resizable(False, False)
        self.configure(fg_color=PALETTE["bg"])
        self.transient(parent)
        self.grab_set()
        self.result: str | None = None

        enable_dark_titlebar(self)

        card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["card"],
            corner_radius=14,
            border_width=1,
            border_color=PALETTE["border"],
        )
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card, text=title, font=(FONT_UI, 15, "bold"), text_color=PALETTE["text"], anchor="w"
        ).pack(fill=tk.X, padx=18, pady=(16, 4))

        ctk.CTkLabel(
            card,
            text=prompt,
            font=(FONT_UI, 12),
            text_color=PALETTE["text_muted"],
            wraplength=360,
            justify="left",
            anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(0, 10))

        self.entry = ctk.CTkEntry(
            card,
            height=36,
            corner_radius=10,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            show="•" if secret else "",
            font=(FONT_UI, 13),
        )
        self.entry.pack(fill=tk.X, padx=18, pady=(0, 14))
        self.entry.bind("<Return>", lambda _e: self._submit())
        self.entry.bind("<Escape>", lambda _e: self._cancel())

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill=tk.X, padx=18, pady=(0, 12))
        ctk.CTkButton(
            btns,
            text="Продолжить",
            height=34,
            corner_radius=10,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 12, "bold"),
            command=self._submit,
        ).pack(side=tk.RIGHT, padx=(8, 0))
        ctk.CTkButton(
            btns,
            text="Отмена",
            height=34,
            width=90,
            corner_radius=10,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12),
            command=self._cancel,
        ).pack(side=tk.RIGHT)

        self.after(50, self.entry.focus_set)
        self.wait_window(self)

    def _submit(self) -> None:
        self.result = self.entry.get()
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()


class SkipContactsDialog(ctk.CTkToplevel):
    """Тёмное модальное окно выбора личных чатов для исключения из автоответа."""

    def __init__(
        self,
        parent: tk.Misc,
        dialogs: list[dict[str, Any]],
        selected_ids: frozenset[int],
        selected_usernames: frozenset[str],
    ) -> None:
        super().__init__(parent)
        self.title("Исключённые чаты (SKIP_IDS)")
        self.geometry("480x520")
        self.minsize(420, 400)
        self.configure(fg_color=PALETTE["bg"])
        self.transient(parent)
        self.grab_set()
        self.result: str | None = None

        dialog_ids = {d["id"] for d in dialogs}
        dialog_unames = {d["username"] for d in dialogs if d.get("username")}
        self._extra_ids = set(selected_ids - dialog_ids)
        self._extra_usernames = set(selected_usernames - dialog_unames)
        self._vars: dict[int, tk.BooleanVar] = {}
        self._rows: list[tuple[str, ctk.CTkFrame]] = []

        enable_dark_titlebar(self)

        card = ctk.CTkFrame(
            self, fg_color=PALETTE["card"], corner_radius=14, border_width=1, border_color=PALETTE["border"]
        )
        card.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card, text="Кому НЕ отвечать", font=(FONT_UI, 15, "bold"), text_color=PALETTE["text"], anchor="w"
        ).pack(fill=tk.X, padx=16, pady=(14, 2))
        ctk.CTkLabel(
            card,
            text="Отметь личные чаты (группы, каналы и боты пропускаются всегда).",
            font=(FONT_UI, 11),
            text_color=PALETTE["text_muted"],
            anchor="w",
        ).pack(fill=tk.X, padx=16, pady=(0, 8))

        self.search_var = tk.StringVar()
        search_ent = ctk.CTkEntry(
            card,
            textvariable=self.search_var,
            height=34,
            corner_radius=10,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            placeholder_text="Поиск по имени, @username или ID...",
            font=(FONT_UI, 12),
        )
        search_ent.pack(fill=tk.X, padx=16, pady=(0, 8))
        search_ent.bind("<KeyRelease>", lambda _e: self._apply_filter())

        self.list_frame = ctk.CTkScrollableFrame(
            card, fg_color=PALETTE["card_alt"], corner_radius=10, border_width=1, border_color=PALETTE["border"]
        )
        self.list_frame.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 10))

        for d in dialogs:
            uid = d["id"]
            uname = d.get("username", "")
            checked = uid in selected_ids or (bool(uname) and uname in selected_usernames)
            var = tk.BooleanVar(value=checked)
            self._vars[uid] = var
            row = ctk.CTkFrame(self.list_frame, fg_color="transparent")
            row.pack(fill=tk.X, padx=6, pady=2)
            label = f"{d['name']} (@{uname})" if uname else d["name"]
            label = f"{label}  ·  {uid}"
            ctk.CTkCheckBox(
                row,
                text=label,
                variable=var,
                command=self._update_count,
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
                fg_color=PALETTE["accent"],
                hover_color=PALETTE["accent_hover"],
                text_color=PALETTE["text"],
                font=(FONT_UI, 12),
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="w", padx=2, pady=2)
            self._rows.append((f"{d['name']} @{uname} {uid}".lower(), row))

        if not dialogs:
            ctk.CTkLabel(
                self.list_frame,
                text="Личных чатов пока не найдено.",
                font=(FONT_UI, 12),
                text_color=PALETTE["text_dim"],
            ).pack(pady=24)

        if self._extra_ids or self._extra_usernames:
            cnt = len(self._extra_ids) + len(self._extra_usernames)
            ctk.CTkLabel(
                card,
                text=f"Вне списка (сохранятся): {cnt}",
                font=(FONT_UI, 10),
                text_color=PALETTE["text_dim"],
                anchor="w",
            ).pack(fill=tk.X, padx=16, pady=(0, 6))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill=tk.X, padx=16, pady=(0, 12))
        ctk.CTkButton(
            btns,
            text="Снять все",
            height=34,
            width=96,
            corner_radius=10,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12),
            command=self._clear_all,
        ).pack(side=tk.LEFT)
        self.apply_btn = ctk.CTkButton(
            btns,
            text="Применить (0)",
            height=34,
            corner_radius=10,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 12, "bold"),
            command=self._apply,
        )
        self.apply_btn.pack(side=tk.RIGHT, padx=(8, 0))
        ctk.CTkButton(
            btns,
            text="Отмена",
            height=34,
            width=86,
            corner_radius=10,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12),
            command=self._cancel,
        ).pack(side=tk.RIGHT)

        self.bind("<Escape>", lambda _e: self._cancel())
        self._update_count()
        self.after(60, search_ent.focus_set)
        self.wait_window(self)

    def _apply_filter(self) -> None:
        q = self.search_var.get().strip().lower()
        for hay, row in self._rows:
            if not q or q in hay:
                row.pack(fill=tk.X, padx=6, pady=2)
            else:
                row.pack_forget()

    def _clear_all(self) -> None:
        for var in self._vars.values():
            var.set(False)
        self._update_count()

    def _update_count(self) -> None:
        n = sum(1 for v in self._vars.values() if v.get()) + len(self._extra_ids) + len(self._extra_usernames)
        self.apply_btn.configure(text=f"Применить ({n})")

    def _apply(self) -> None:
        ids = set(self._extra_ids)
        for uid, var in self._vars.items():
            if var.get():
                ids.add(uid)
        self.result = night_tg.format_skip_entries(ids, self._extra_usernames)
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()
