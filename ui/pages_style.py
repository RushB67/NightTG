"""Вкладка «Стиль ответа ИИ»."""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import night_tg
from ui.dialogs import DarkPromptDialog
from ui.theme import FONT_MONO, FONT_UI, PALETTE, make_card


class StylePageMixin:
    """Выбор встроенных пресетов, подсветка активного стиля, пользовательские стили и тест."""

    def _build_style_page(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        self._style_mode = "night"
        self._night_prompt_draft = night_tg.SYSTEM_PROMPT
        self._day_prompt_draft = night_tg.DAY_SYSTEM_PROMPT

        ctk.CTkLabel(
            page, text="Стиль ответа ИИ", font=(FONT_UI, 22, "bold"), text_color=PALETTE["text"], anchor="w"
        ).grid(row=0, column=0, sticky="w", pady=(0, 2))
        ctk.CTkLabel(
            page,
            text="Режим (Авто / День / Ночь) выбирается на «Панели управления» — в конце ответа ИИ добавляется (ai generated).",
            font=(FONT_UI, 11),
            text_color=PALETTE["text_dim"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(0, 10))

        preset_card = make_card(page, radius=12)
        preset_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        p_inner = ctk.CTkFrame(preset_card, fg_color="transparent")
        p_inner.pack(fill=tk.X, padx=14, pady=(10, 6))
        self.preset_row_lbl = ctk.CTkLabel(
            p_inner, text="НОЧНЫЕ СТИЛИ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"], width=94, anchor="w"
        )
        self.preset_row_lbl.pack(side=tk.LEFT, padx=(0, 6))
        self._preset_buttons: dict[str, ctk.CTkButton] = {}
        for preset_name in night_tg.NIGHT_STYLE_PRESETS:
            btn = ctk.CTkButton(
                p_inner,
                text=preset_name,
                height=28,
                width=0,
                corner_radius=9,
                fg_color=PALETTE["card_alt"],
                hover_color=PALETTE["violet"],
                border_width=1,
                border_color=PALETTE["border_strong"],
                text_color=PALETTE["text_muted"],
                font=(FONT_UI, 11, "bold"),
                command=lambda name=preset_name: self._apply_style_preset(name),
            )
            btn.pack(side=tk.LEFT, padx=4)
            self._preset_buttons[preset_name] = btn

        self._custom_styles: dict[str, str] = night_tg.load_custom_styles()
        self._empty_custom_label = "— нет своих стилей —"
        self.custom_style_var = tk.StringVar(value=self._empty_custom_label)

        c_row = ctk.CTkFrame(preset_card, fg_color="transparent")
        c_row.pack(fill=tk.X, padx=14, pady=(0, 10))
        ctk.CTkLabel(
            c_row, text="МОИ СТИЛИ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"], width=90, anchor="w"
        ).pack(side=tk.LEFT, padx=(0, 8))
        self.custom_style_menu = ctk.CTkOptionMenu(
            c_row,
            values=[self._empty_custom_label],
            variable=self.custom_style_var,
            command=self._on_select_custom_style,
            height=30,
            corner_radius=9,
            fg_color=PALETTE["input"],
            button_color=PALETTE["accent"],
            button_hover_color=PALETTE["accent_hover"],
            dropdown_fg_color=PALETTE["card"],
            dropdown_hover_color=PALETTE["card_alt"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 11),
        )
        self.custom_style_menu.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        ctk.CTkButton(
            c_row,
            text="+ Сохранить как...",
            height=30,
            corner_radius=9,
            fg_color=PALETTE["accent_soft"],
            hover_color=PALETTE["accent"],
            border_width=1,
            border_color=PALETTE["accent"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 11, "bold"),
            command=self._on_save_custom_style_as,
        ).pack(side=tk.LEFT, padx=(0, 6))
        self.btn_delete_style = ctk.CTkButton(
            c_row,
            text="Удалить",
            height=30,
            width=78,
            corner_radius=9,
            fg_color=PALETTE["danger_soft"],
            hover_color=PALETTE["danger"],
            text_color=PALETTE["danger_text"],
            font=(FONT_UI, 11, "bold"),
            command=self._on_delete_custom_style,
            state="disabled",
        )
        self.btn_delete_style.pack(side=tk.LEFT)
        self._refresh_custom_styles_menu()

        ed_card = make_card(page)
        ed_card.grid(row=3, column=0, sticky="nsew", pady=(0, 12))
        ed_card.grid_columnconfigure(0, weight=1)
        ed_card.grid_rowconfigure(1, weight=1)

        eh = ctk.CTkFrame(ed_card, fg_color="transparent")
        eh.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        self.style_mode_lbl = ctk.CTkLabel(
            eh, text="Инструкция поведения · 🌙 Ночной стиль", font=(FONT_UI, 13, "bold"), text_color=PALETTE["text"]
        )
        self.style_mode_lbl.pack(side=tk.LEFT)
        self.prompt_count_lbl = ctk.CTkLabel(
            eh, text=f"0 / {night_tg.MAX_SYSTEM_PROMPT_CHARS}", font=(FONT_MONO, 11), text_color=PALETTE["text_dim"]
        )
        self.prompt_count_lbl.pack(side=tk.RIGHT)

        self.style_textbox = ctk.CTkTextbox(
            ed_card,
            height=175,
            fg_color=PALETTE["input"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 13),
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border_strong"],
            wrap="word",
        )
        self.style_textbox.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 10))
        self.style_textbox.bind("<KeyRelease>", lambda _e: self._update_prompt_counter())

        actions = ctk.CTkFrame(ed_card, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
        ctk.CTkButton(
            actions,
            text="💾  Сохранить стиль",
            height=36,
            corner_radius=10,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 12, "bold"),
            command=self._on_save_style,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="Сбросить по умолчанию",
            height=36,
            corner_radius=10,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12),
            command=self._on_reset_style_default,
        ).pack(side=tk.LEFT)

        test_card = make_card(page, radius=12)
        test_card.grid(row=4, column=0, sticky="ew")
        test_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            test_card,
            text="Попробовать стиль прямо сейчас (не сохраняя в .env)",
            font=(FONT_UI, 12, "bold"),
            text_color=PALETTE["text"],
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 6))
        self.style_sample_var = tk.StringVar(value="Привет, ты спишь? Завтра увидимся?")
        ctk.CTkEntry(
            test_card,
            textvariable=self.style_sample_var,
            height=35,
            corner_radius=10,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12),
        ).grid(row=1, column=0, sticky="ew", padx=(14, 8), pady=(0, 10))
        ctk.CTkButton(
            test_card,
            text="▶  Тест стиля (1 запрос)",
            height=35,
            corner_radius=10,
            fg_color=PALETTE["violet"],
            hover_color=PALETTE["violet_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 12, "bold"),
            command=self._on_test_style,
        ).grid(row=1, column=1, sticky="e", padx=(0, 14), pady=(0, 10))
        self.style_preview_lbl = ctk.CTkLabel(
            test_card,
            text="Ответ появится здесь.",
            font=(FONT_UI, 12),
            text_color=PALETTE["text_muted"],
            wraplength=680,
            justify="left",
            anchor="w",
        )
        self.style_preview_lbl.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 12))
        return page

    def _refresh_custom_styles_menu(self, select_name: str | None = None) -> None:
        self._custom_styles = night_tg.load_custom_styles()
        names = list(self._custom_styles.keys())
        if names:
            self.custom_style_menu.configure(values=names, state="normal")
            self.custom_style_var.set(select_name if select_name in names else names[0])
            self.btn_delete_style.configure(state="normal")
        else:
            self.custom_style_menu.configure(values=[self._empty_custom_label], state="disabled")
            self.custom_style_var.set(self._empty_custom_label)
            self.btn_delete_style.configure(state="disabled")

    def _on_select_custom_style(self, name: str) -> None:
        prompt = self._custom_styles.get(name)
        if not prompt:
            return
        self.style_textbox.delete("1.0", "end")
        self.style_textbox.insert("1.0", prompt)
        self._sync_current_draft()
        self._update_prompt_counter()

    def _on_save_custom_style_as(self) -> None:
        prompt = self._get_style_text()
        if not prompt:
            messagebox.showwarning("Пустой стиль", "Сначала введите текст инструкции.", parent=self.root)
            return
        if len(prompt) > night_tg.MAX_SYSTEM_PROMPT_CHARS:
            messagebox.showwarning(
                "Слишком длинный текст",
                f"Сократите инструкцию до {night_tg.MAX_SYSTEM_PROMPT_CHARS} символов.",
                parent=self.root,
            )
            return
        dlg = DarkPromptDialog(
            self.root,
            "Сохранить свой стиль",
            "Введите название нового стиля (если имя уже есть, стиль обновится):",
        )
        if dlg.result is None:
            return
        name = dlg.result.strip()
        try:
            night_tg.save_custom_style(name, prompt)
        except ValueError as exc:
            messagebox.showerror("Не удалось сохранить", str(exc), parent=self.root)
            return
        self._refresh_custom_styles_menu(select_name=name)
        self._update_preset_highlight()
        logging.getLogger("night_tg").info("Сохранён пользовательский стиль «%s»", name)
        messagebox.showinfo("Готово", f"Стиль «{name}» сохранён в «Мои стили».", parent=self.root)

    def _on_delete_custom_style(self) -> None:
        name = self.custom_style_var.get().strip()
        if not name or name not in self._custom_styles:
            return
        if not messagebox.askyesno("Удалить стиль", f"Удалить стиль «{name}»?", parent=self.root):
            return
        night_tg.delete_custom_style(name)
        self._refresh_custom_styles_menu()
        self._update_preset_highlight()
        logging.getLogger("night_tg").info("Удалён пользовательский стиль «%s»", name)

    def _sync_current_draft(self) -> None:
        text = self._get_style_text()
        if self._style_mode == "day":
            self._day_prompt_draft = text
        else:
            self._night_prompt_draft = text

    def _active_presets_dict(self) -> dict[str, str]:
        return night_tg.DAY_STYLE_PRESETS if self._style_mode == "day" else night_tg.NIGHT_STYLE_PRESETS

    def _resolve_editor_mode_from_work_mode(self, work_mode: str, vals: dict[str, str] | None = None) -> str:
        if work_mode == "day":
            return "day"
        if work_mode == "night":
            return "night"
        data = vals if vals is not None else night_tg.read_env_values()
        ns_hm, ne_hm, ds_hm, de_hm = night_tg.read_schedule_hm(data)
        now_local = night_tg.default_now_local()
        now_min = night_tg.time_to_minutes(now_local.hour, now_local.minute)
        if night_tg.is_in_time_window(now_min, night_tg.time_to_minutes(*ns_hm), night_tg.time_to_minutes(*ne_hm)):
            return "night"
        if night_tg.is_in_time_window(now_min, night_tg.time_to_minutes(*ds_hm), night_tg.time_to_minutes(*de_hm)):
            return "day"
        return self._style_mode if hasattr(self, "_style_mode") else "night"

    def _detect_active_style_label(self) -> tuple[str | None, str]:
        current = self._get_style_text()
        for name, prompt in self._active_presets_dict().items():
            if current == prompt.strip():
                return name, f"«{name}»"
        for name, prompt in getattr(self, "_custom_styles", {}).items():
            if current == prompt.strip():
                return None, f"«{name}» (мой стиль)"
        return None, "свой текст"

    def _update_preset_highlight(self) -> None:
        if not hasattr(self, "style_textbox") or not hasattr(self, "_preset_buttons"):
            return
        active_name, display_label = self._detect_active_style_label()
        if self._style_mode == "day":
            mode_txt, active_bg, active_border, hover = (
                "☀ Дневной стиль", PALETTE["accent_soft"], PALETTE["accent"], PALETTE["accent"]
            )
        else:
            mode_txt, active_bg, active_border, hover = (
                "🌙 Ночной стиль", PALETTE["violet_soft"], PALETTE["violet"], PALETTE["violet"]
            )
        self.style_mode_lbl.configure(text=f"Инструкция поведения · {mode_txt} · {display_label}")
        for name, btn in self._preset_buttons.items():
            if name == active_name:
                btn.configure(
                    fg_color=active_bg,
                    border_color=active_border,
                    border_width=2,
                    text_color="#FFFFFF",
                    hover_color=hover,
                )
            else:
                btn.configure(
                    fg_color=PALETTE["card_alt"],
                    border_color=PALETTE["border_strong"],
                    border_width=1,
                    text_color=PALETTE["text_muted"],
                    hover_color=hover,
                )

    def _refresh_preset_bar_for_mode(self) -> None:
        if self._style_mode == "day":
            self.preset_row_lbl.configure(text="ДНЕВНЫЕ СТИЛИ", text_color=PALETTE["accent"])
        else:
            self.preset_row_lbl.configure(text="НОЧНЫЕ СТИЛИ", text_color="#C4B5FD")
        self._update_preset_highlight()

    def _switch_style_editor_mode(self, target_mode: str) -> None:
        if target_mode == self._style_mode:
            self._refresh_preset_bar_for_mode()
            return
        self._sync_current_draft()
        self._style_mode = target_mode
        target_text = self._day_prompt_draft if target_mode == "day" else self._night_prompt_draft
        self.style_textbox.delete("1.0", "end")
        self.style_textbox.insert("1.0", target_text)
        self._refresh_preset_bar_for_mode()
        self._update_prompt_counter()

    def _on_reset_style_default(self) -> None:
        default_text = night_tg.DAY_SYSTEM_PROMPT if self._style_mode == "day" else night_tg.SYSTEM_PROMPT
        self.style_textbox.delete("1.0", "end")
        self.style_textbox.insert("1.0", default_text)
        self._sync_current_draft()
        self._update_prompt_counter()

    def _apply_style_preset(self, preset_name: str) -> None:
        fallback = night_tg.DAY_SYSTEM_PROMPT if self._style_mode == "day" else night_tg.SYSTEM_PROMPT
        text = self._active_presets_dict().get(preset_name, fallback)
        self.style_textbox.delete("1.0", "end")
        self.style_textbox.insert("1.0", text)
        self._sync_current_draft()
        self._update_prompt_counter()

    def _get_style_text(self) -> str:
        return self.style_textbox.get("1.0", "end").strip()

    def _update_prompt_counter(self) -> None:
        n = len(self._get_style_text())
        limit = night_tg.MAX_SYSTEM_PROMPT_CHARS
        color = PALETTE["danger_text"] if n > limit else (PALETTE["warning_text"] if n > 450 else PALETTE["text_dim"])
        self.prompt_count_lbl.configure(text=f"{n} / {limit}", text_color=color)
        self._update_preset_highlight()

    def _on_save_style(self) -> None:
        self._sync_current_draft()
        for label, txt in (("Ночной стиль", self._night_prompt_draft), ("Дневной стиль", self._day_prompt_draft)):
            if len(txt) > night_tg.MAX_SYSTEM_PROMPT_CHARS:
                messagebox.showwarning(
                    "Слишком длинный текст",
                    f"{label}: сократите инструкцию до {night_tg.MAX_SYSTEM_PROMPT_CHARS} символов (сейчас {len(txt)}).",
                    parent=self.root,
                )
                return
        vals = night_tg.read_env_values()
        vals["AI_SYSTEM_PROMPT"] = self._night_prompt_draft
        vals["AI_DAY_SYSTEM_PROMPT"] = self._day_prompt_draft
        path = night_tg.save_env_file(vals)
        live = self.worker.update_live_styles(
            night_prompt=self._night_prompt_draft, day_prompt=self._day_prompt_draft
        )
        self._refresh_periodic_labels()
        note = " (применено на лету к работающему боту)" if live else ""
        logging.getLogger("night_tg").info("Стили (ночь/день) сохранены в %s%s", path, note)
        messagebox.showinfo("Сохранено", f"Ночной и дневной стили сохранены в {path}{note}", parent=self.root)

    def _on_test_style(self) -> None:
        prompt = self._get_style_text()
        if len(prompt) > night_tg.MAX_SYSTEM_PROMPT_CHARS:
            messagebox.showwarning(
                "Слишком длинный текст",
                f"Сократите инструкцию до {night_tg.MAX_SYSTEM_PROMPT_CHARS} символов.",
                parent=self.root,
            )
            return
        self.style_preview_lbl.configure(text="Запрашиваю ответ...", text_color=PALETTE["accent"])
        future = self.worker.submit(self.worker.test_style_coro(self.style_sample_var.get(), prompt))

        def _done(fut: Any) -> None:
            try:
                self.ui_queue.put(("style_preview", fut.result(), True))
            except Exception as exc:
                self.ui_queue.put(("style_preview", f"Ошибка: {exc}", False))

        future.add_done_callback(_done)
