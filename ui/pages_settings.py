"""Вкладка «Настройки» (Telegram, расписание, ИИ API, DNS и автозапуск Windows)."""

from __future__ import annotations

import logging
import os
import sys
import tkinter as tk
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import custom_dns
import night_tg
from ui import autostart
from ui.dialogs import SkipContactsDialog
from ui.theme import FONT_UI, PALETTE, make_card


class SettingsPageMixin:
    """Форма настроек `.env`, выбор исключённых чатов и тумблер автозапуска Windows."""

    def _build_settings_page(self, parent: ctk.CTkFrame) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            page, text="Настройки", font=(FONT_UI, 22, "bold"), text_color=PALETTE["text"], anchor="w"
        ).grid(row=0, column=0, sticky="w", pady=(0, 2))
        ctk.CTkLabel(
            page,
            text=f"Файл конфигурации: {night_tg.BASE_DIR / '.env'}",
            font=(FONT_UI, 11),
            text_color=PALETTE["text_dim"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(0, 10))

        self.env_vars: dict[str, tk.StringVar] = {
            "TG_API_ID": tk.StringVar(),
            "TG_API_HASH": tk.StringVar(),
            "AI_PROVIDER": tk.StringVar(value=night_tg.DEFAULT_PROVIDER),
            "AI_API_KEY": tk.StringVar(),
            "AI_MODEL": tk.StringVar(value=night_tg.DEFAULT_MODEL),
            "AI_BASE_URL": tk.StringVar(),
            "CUSTOM_DNS": tk.StringVar(),
            "SKIP_IDS": tk.StringVar(),
            "START_TIME": tk.StringVar(value=night_tg.START_TIME),
            "END_TIME": tk.StringVar(value=night_tg.END_TIME),
            "DAY_START_TIME": tk.StringVar(value=night_tg.DAY_START_TIME),
            "DAY_END_TIME": tk.StringVar(value=night_tg.DAY_END_TIME),
            "DEBOUNCE_SEC": tk.StringVar(value="25"),
            "OFFLINE_GRACE_SEC": tk.StringVar(value="180"),
            "MAX_REPLIES_PER_CHAT": tk.StringVar(value=str(night_tg.MAX_REPLIES_PER_CHAT)),
        }
        self.preset_var = tk.StringVar(value="Google Gemini")
        self.show_secrets_var = tk.BooleanVar(value=False)
        self.autostart_var = tk.BooleanVar(value=autostart.is_autostart_enabled())
        self._secret_entries: list[ctk.CTkEntry] = []

        top_row = ctk.CTkFrame(page, fg_color="transparent")
        top_row.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        top_row.grid_columnconfigure(0, weight=3)
        top_row.grid_columnconfigure(1, weight=2)

        tg_card = make_card(top_row)
        tg_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tg_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            tg_card, text="Telegram (MTProto)", font=(FONT_UI, 13, "bold"), text_color=PALETTE["text"]
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 6))

        for r, (lbl, key, secret, ph) in enumerate(
            [
                ("TG_API_ID", "TG_API_ID", False, "12345678"),
                ("TG_API_HASH", "TG_API_HASH", True, "api_hash с my.telegram.org"),
                ("SKIP_IDS", "SKIP_IDS", False, "111222, @username"),
            ],
            start=1,
        ):
            ctk.CTkLabel(
                tg_card, text=lbl, font=(FONT_UI, 11), text_color=PALETTE["text_muted"], width=95, anchor="w"
            ).grid(row=r, column=0, sticky="w", padx=(14, 6), pady=4)
            if key == "SKIP_IDS":
                skip_wrap = ctk.CTkFrame(tg_card, fg_color="transparent")
                skip_wrap.grid(row=r, column=1, sticky="ew", padx=(4, 14), pady=4)
                skip_wrap.grid_columnconfigure(0, weight=1)
                ctk.CTkEntry(
                    skip_wrap,
                    textvariable=self.env_vars[key],
                    height=31,
                    corner_radius=9,
                    fg_color=PALETTE["input"],
                    border_color=PALETTE["border_strong"],
                    text_color=PALETTE["text"],
                    placeholder_text=ph,
                    font=(FONT_UI, 12),
                ).grid(row=0, column=0, sticky="ew", padx=(0, 6))
                self.pick_chats_btn = ctk.CTkButton(
                    skip_wrap,
                    text="Выбрать чаты",
                    width=112,
                    height=31,
                    corner_radius=9,
                    fg_color=PALETTE["accent_soft"],
                    hover_color=PALETTE["accent"],
                    text_color=PALETTE["accent"],
                    font=(FONT_UI, 11, "bold"),
                    command=self._on_pick_skip_chats,
                )
                self.pick_chats_btn.grid(row=0, column=1)
            else:
                ent = ctk.CTkEntry(
                    tg_card,
                    textvariable=self.env_vars[key],
                    height=31,
                    corner_radius=9,
                    fg_color=PALETTE["input"],
                    border_color=PALETTE["border_strong"],
                    text_color=PALETTE["text"],
                    placeholder_text=ph,
                    show="•" if secret else "",
                    font=(FONT_UI, 12),
                )
                ent.grid(row=r, column=1, sticky="ew", padx=(4, 14), pady=4)
                if secret:
                    self._secret_entries.append(ent)
        ctk.CTkFrame(tg_card, height=8, fg_color="transparent").grid(row=4, column=0)

        sched_card = make_card(top_row)
        sched_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        sched_card.grid_columnconfigure((0, 1, 2), weight=1, uniform="sc")
        ctk.CTkLabel(
            sched_card, text="Расписание (ЧЧ:ММ) и тайминги", font=(FONT_UI, 12, "bold"), text_color=PALETTE["text"]
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 4))

        for r, c, lbl, key in (
            (1, 0, "Ночь с", "START_TIME"),
            (1, 1, "Ночь до", "END_TIME"),
            (1, 2, "Дебаунс (с)", "DEBOUNCE_SEC"),
            (3, 0, "День с", "DAY_START_TIME"),
            (3, 1, "День до", "DAY_END_TIME"),
            (3, 2, "Пауза (с)", "OFFLINE_GRACE_SEC"),
        ):
            px = (12, 4) if c == 0 else ((4, 12) if c == 2 else 4)
            ctk.CTkLabel(
                sched_card, text=lbl, font=(FONT_UI, 10), text_color=PALETTE["text_muted"]
            ).grid(row=r, column=c, sticky="w", padx=px, pady=(1, 1))
            ent = ctk.CTkEntry(
                sched_card,
                textvariable=self.env_vars[key],
                height=28,
                corner_radius=8,
                fg_color=PALETTE["input"],
                border_color=PALETTE["border_strong"],
                text_color=PALETTE["text"],
                font=(FONT_UI, 12, "bold"),
                justify="center",
            )
            ent.grid(row=r + 1, column=c, sticky="ew", padx=px, pady=(0, 3))
            if key in {"START_TIME", "END_TIME", "DAY_START_TIME", "DAY_END_TIME"}:
                ent.bind("<KeyRelease>", lambda _e: self._update_schedule_gap_label())

        ctk.CTkLabel(
            sched_card,
            text="Ответов на 1 чат (0 = без лимита)",
            font=(FONT_UI, 10),
            text_color=PALETTE["text_muted"],
            anchor="w",
        ).grid(row=5, column=0, columnspan=2, sticky="w", padx=(12, 4), pady=(3, 2))
        ctk.CTkEntry(
            sched_card,
            textvariable=self.env_vars["MAX_REPLIES_PER_CHAT"],
            height=28,
            corner_radius=8,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12, "bold"),
            justify="center",
        ).grid(row=5, column=2, sticky="ew", padx=(4, 12), pady=(3, 2))

        self.schedule_gap_lbl = ctk.CTkLabel(
            sched_card,
            text="Покрыто: 24/24 ч (пауз нет)",
            font=(FONT_UI, 9),
            text_color=PALETTE["text_dim"],
            anchor="w",
            wraplength=260,
            justify="left",
        )
        self.schedule_gap_lbl.grid(row=6, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 8))

        ai_card = make_card(page)
        ai_card.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        ai_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            ai_card, text="Нейросеть (любой API)", font=(FONT_UI, 14, "bold"), text_color=PALETTE["text"]
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))
        ctk.CTkSwitch(
            ai_card,
            text="Показать ключи",
            variable=self.show_secrets_var,
            command=self._toggle_secrets,
            progress_color=PALETTE["accent"],
            font=(FONT_UI, 11),
            text_color=PALETTE["text_muted"],
        ).grid(row=0, column=1, sticky="e", padx=14, pady=(12, 8))

        ctk.CTkLabel(
            ai_card, text="Провайдер", font=(FONT_UI, 12), text_color=PALETTE["text_muted"], width=150, anchor="w"
        ).grid(row=1, column=0, sticky="w", padx=(14, 6), pady=5)
        self.preset_menu = ctk.CTkOptionMenu(
            ai_card,
            values=list(night_tg.PROVIDER_PRESETS.keys()),
            variable=self.preset_var,
            command=self._on_preset_changed,
            height=33,
            corner_radius=9,
            fg_color=PALETTE["card_alt"],
            button_color=PALETTE["accent"],
            button_hover_color=PALETTE["accent_hover"],
            dropdown_fg_color=PALETTE["card"],
            dropdown_hover_color=PALETTE["card_alt"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12, "bold"),
        )
        self.preset_menu.grid(row=1, column=1, sticky="ew", padx=(4, 14), pady=5)

        ctk.CTkLabel(
            ai_card, text="Модель (любой ID)", font=(FONT_UI, 12), text_color=PALETTE["text_muted"], width=150, anchor="w"
        ).grid(row=2, column=0, sticky="w", padx=(14, 6), pady=5)
        self.model_combo = ctk.CTkComboBox(
            ai_card,
            values=list(night_tg.PROVIDER_PRESETS["Google Gemini"][2]),
            variable=self.env_vars["AI_MODEL"],
            height=33,
            corner_radius=9,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            button_color=PALETTE["card_alt"],
            button_hover_color=PALETTE["border_strong"],
            dropdown_fg_color=PALETTE["card"],
            dropdown_hover_color=PALETTE["card_alt"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12),
        )
        self.model_combo.grid(row=2, column=1, sticky="ew", padx=(4, 14), pady=5)

        ctk.CTkLabel(
            ai_card, text="API-ключ", font=(FONT_UI, 12), text_color=PALETTE["text_muted"], width=150, anchor="w"
        ).grid(row=3, column=0, sticky="w", padx=(14, 6), pady=5)
        self.ai_key_entry = ctk.CTkEntry(
            ai_card,
            textvariable=self.env_vars["AI_API_KEY"],
            height=33,
            corner_radius=9,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            placeholder_text="ключ API (для локальной Ollama можно пусто)",
            show="•",
            font=(FONT_UI, 12),
        )
        self.ai_key_entry.grid(row=3, column=1, sticky="ew", padx=(4, 14), pady=5)
        self._secret_entries.append(self.ai_key_entry)

        ctk.CTkLabel(
            ai_card, text="Base URL", font=(FONT_UI, 12), text_color=PALETTE["text_muted"], width=150, anchor="w"
        ).grid(row=4, column=0, sticky="w", padx=(14, 6), pady=(5, 12))
        self.ai_url_entry = ctk.CTkEntry(
            ai_card,
            textvariable=self.env_vars["AI_BASE_URL"],
            height=33,
            corner_radius=9,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            placeholder_text="не нужен для Gemini (напр. https://openrouter.ai/api/v1)",
            font=(FONT_UI, 12),
        )
        self.ai_url_entry.grid(row=4, column=1, sticky="ew", padx=(4, 14), pady=(5, 12))

        dns_card = make_card(page, radius=12)
        dns_card.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        dns_card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            dns_card, text="Свой DNS (DoH / IP)", font=(FONT_UI, 12, "bold"), text_color=PALETTE["text"], width=150, anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 4))
        self.dns_combo = ctk.CTkComboBox(
            dns_card,
            values=list(custom_dns.DNS_PRESETS),
            variable=self.env_vars["CUSTOM_DNS"],
            height=32,
            corner_radius=9,
            fg_color=PALETTE["input"],
            border_color=PALETTE["border_strong"],
            button_color=PALETTE["card_alt"],
            button_hover_color=PALETTE["border_strong"],
            dropdown_fg_color=PALETTE["card"],
            dropdown_hover_color=PALETTE["card_alt"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12),
        )
        self.dns_combo.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=(10, 4))
        ctk.CTkButton(
            dns_card,
            text="Тест DNS",
            height=32,
            width=96,
            corner_radius=9,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            border_width=1,
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 11, "bold"),
            command=self._on_check_dns,
        ).grid(row=0, column=2, sticky="e", padx=(0, 14), pady=(10, 4))
        ctk.CTkLabel(
            dns_card,
            text="Пусто = системный DNS · IP (1.1.1.1) или DoH (https://dns.google/dns-query) · не меняет IP/регион",
            font=(FONT_UI, 10),
            text_color=PALETTE["text_dim"],
            anchor="w",
        ).grid(row=1, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 6))

        sys_row = ctk.CTkFrame(dns_card, fg_color="transparent")
        sys_row.grid(row=2, column=0, columnspan=3, sticky="ew", padx=14, pady=(2, 10))
        self.autostart_switch = ctk.CTkSwitch(
            sys_row,
            text="Автозапуск вместе с Windows (ярлык в shell:startup)",
            variable=self.autostart_var,
            command=self._on_toggle_autostart,
            progress_color=PALETTE["accent"],
            font=(FONT_UI, 11),
            text_color=PALETTE["text_muted"],
            state="normal" if sys.platform == "win32" else "disabled",
        )
        self.autostart_switch.pack(side=tk.LEFT)

        actions = ctk.CTkFrame(page, fg_color="transparent")
        actions.grid(row=5, column=0, sticky="ew", pady=(2, 0))
        ctk.CTkButton(
            actions,
            text="💾  Сохранить .env",
            height=38,
            corner_radius=11,
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 13, "bold"),
            command=self._on_save_settings,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="🧪  Тест ИИ",
            height=38,
            corner_radius=11,
            fg_color=PALETTE["card_alt"],
            hover_color=PALETTE["border_strong"],
            border_width=1,
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text"],
            font=(FONT_UI, 12, "bold"),
            command=lambda: self._on_check_ai(use_form=True),
        ).pack(side=tk.LEFT, padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="🔑  Вход TG",
            height=38,
            corner_radius=11,
            fg_color=PALETTE["violet"],
            hover_color=PALETTE["violet_hover"],
            text_color="#FFFFFF",
            font=(FONT_UI, 13, "bold"),
            command=self._on_login_tg,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="Открыть README",
            height=38,
            corner_radius=11,
            fg_color=PALETTE["card"],
            hover_color=PALETTE["card_alt"],
            border_width=1,
            border_color=PALETTE["border_strong"],
            text_color=PALETTE["text_muted"],
            font=(FONT_UI, 12),
            command=self._open_readme,
        ).pack(side=tk.RIGHT)
        return page

    def _on_toggle_autostart(self) -> None:
        want = bool(self.autostart_var.get())
        try:
            actual = autostart.set_autostart_enabled(want)
        except Exception as exc:
            self.autostart_var.set(autostart.is_autostart_enabled())
            messagebox.showerror("Автозапуск", str(exc), parent=self.root)
            return
        state_txt = "включён" if actual else "выключен"
        logging.getLogger("night_tg").info("Автозапуск Windows %s.", state_txt)

    def _on_preset_changed(self, preset_name: str) -> None:
        prov, url, models = night_tg.PROVIDER_PRESETS.get(preset_name, ("openai_compatible", "", ()))
        self.env_vars["AI_PROVIDER"].set(prov)
        if preset_name != "Свой OpenAI-совместимый API":
            self.env_vars["AI_BASE_URL"].set(url)
        self.model_combo.configure(values=list(models))
        if models:
            self.env_vars["AI_MODEL"].set(models[0])
        self._update_ai_field_hints(prov, url)

    def _update_ai_field_hints(self, provider: str, base_url: str) -> None:
        self.ai_url_entry.configure(state="disabled" if provider == "gemini" else "normal")
        if provider == "openai_compatible" and night_tg.is_local_url(base_url):
            self.ai_key_entry.configure(placeholder_text="не нужен для локального сервера")
        elif provider == "gemini":
            self.ai_key_entry.configure(placeholder_text="бесплатный ключ из AI Studio")
        else:
            self.ai_key_entry.configure(placeholder_text="API-ключ выбранного провайдера")

    def _detect_preset_name(self, provider: str, base_url: str) -> str:
        prov = (provider or "gemini").strip().lower()
        norm_url = (base_url or "").strip().rstrip("/").lower()
        for name, (p_id, p_url, _models) in night_tg.PROVIDER_PRESETS.items():
            if name == "Свой OpenAI-совместимый API":
                continue
            if p_id == prov and (prov == "gemini" or p_url.rstrip("/").lower() == norm_url):
                return name
        if prov == "anthropic":
            return "Anthropic Claude"
        return "Свой OpenAI-совместимый API"

    def _toggle_secrets(self) -> None:
        mask = "" if self.show_secrets_var.get() else "•"
        for entry in self._secret_entries:
            entry.configure(show=mask)

    def _update_schedule_gap_label(self) -> None:
        try:
            ns_hm = night_tg.parse_time_hm(self.env_vars["START_TIME"].get())
            ne_hm = night_tg.parse_time_hm(self.env_vars["END_TIME"].get())
            ds_hm = night_tg.parse_time_hm(self.env_vars["DAY_START_TIME"].get())
            de_hm = night_tg.parse_time_hm(self.env_vars["DAY_END_TIME"].get())
        except ValueError:
            self.schedule_gap_lbl.configure(
                text="Укажите время в формате ЧЧ:ММ (например, 22:30)", text_color=PALETTE["danger_text"]
            )
            return
        count_min, text = night_tg.describe_schedule_gaps_hm(ns_hm, ne_hm, ds_hm, de_hm)
        color = (
            PALETTE["success_text"]
            if count_min == 1440
            else (PALETTE["danger_text"] if count_min == 0 else PALETTE["warning_text"])
        )
        self.schedule_gap_lbl.configure(text=text, text_color=color)

    def _apply_saved_dns(self) -> None:
        raw_dns = self.env_vars["CUSTOM_DNS"].get().strip()
        try:
            applied = custom_dns.apply_custom_dns(raw_dns)
            if applied:
                logging.getLogger("night_tg").info("Активен пользовательский DNS: %s", applied)
        except Exception as exc:
            logging.getLogger("night_tg").warning("Не удалось применить CUSTOM_DNS (%s): %s", raw_dns, exc)

    def _on_pick_skip_chats(self) -> None:
        self.pick_chats_btn.configure(text="Загрузка...", state="disabled")
        future = self.worker.submit(self.worker.list_private_dialogs_coro())

        def _done(fut: Any) -> None:
            try:
                self.ui_queue.put(("skip_dialogs", fut.result()))
            except Exception as exc:
                self.ui_queue.put(("skip_dialogs_err", str(exc)))

        future.add_done_callback(_done)

    def _handle_skip_dialogs_loaded(self, dialogs: list[dict[str, Any]]) -> None:
        self.pick_chats_btn.configure(text="Выбрать чаты", state="normal")
        try:
            cur_ids, cur_unames = night_tg.parse_skip_targets(self.env_vars["SKIP_IDS"].get())
        except ValueError as exc:
            logging.getLogger("night_tg").warning("Сброс некорректного SKIP_IDS перед выбором: %s", exc)
            cur_ids, cur_unames = frozenset(), frozenset()
        dlg = SkipContactsDialog(self.root, dialogs, cur_ids, cur_unames)
        if dlg.result is None:
            return
        self.env_vars["SKIP_IDS"].set(dlg.result)
        vals = night_tg.read_env_values()
        vals["SKIP_IDS"] = dlg.result
        night_tg.save_env_file(vals)
        new_ids, new_unames = night_tg.parse_skip_targets(dlg.result)
        live = self.worker.update_live_styles(skip_ids=new_ids, skip_usernames=new_unames)
        note = " (применено на лету)" if live else ""
        logging.getLogger("night_tg").info(
            "Обновлены исключения SKIP_IDS: id=%d, @username=%d%s", len(new_ids), len(new_unames), note
        )

    def _on_save_settings(self) -> None:
        existing = night_tg.read_env_values()
        self._sync_current_draft()
        vals = {k: v.get().strip() for k, v in self.env_vars.items()}
        vals["AI_SYSTEM_PROMPT"] = self._night_prompt_draft[: night_tg.MAX_SYSTEM_PROMPT_CHARS]
        vals["AI_DAY_SYSTEM_PROMPT"] = self._day_prompt_draft[: night_tg.MAX_SYSTEM_PROMPT_CHARS]
        vals["WORK_MODE"] = existing.get("WORK_MODE", night_tg.DEFAULT_WORK_MODE)
        try:
            skip_ids, skip_usernames = night_tg.parse_skip_targets(vals["SKIP_IDS"])
            custom_dns.parse_dns_spec(vals["CUSTOM_DNS"])
            night_tg._validate_ai_fields(
                vals["AI_PROVIDER"], vals["AI_API_KEY"], vals["AI_MODEL"], vals["AI_BASE_URL"]
            )
            parsed_times: dict[str, tuple[int, int]] = {}
            for tkey, label in (
                ("START_TIME", "Ночь с"),
                ("END_TIME", "Ночь до"),
                ("DAY_START_TIME", "День с"),
                ("DAY_END_TIME", "День до"),
            ):
                try:
                    h, m = night_tg.parse_time_hm(vals[tkey])
                except ValueError as exc:
                    raise ValueError(f"Поле «{label}»: {exc}") from exc
                parsed_times[tkey] = (h, m)
                vals[tkey] = night_tg.format_hhmm(h, m)
            for key, lo, hi in (
                ("DEBOUNCE_SEC", 0, 300),
                ("OFFLINE_GRACE_SEC", 0, 3600),
                ("MAX_REPLIES_PER_CHAT", 0, 50),
            ):
                num = int(vals[key])
                if not (lo <= num <= hi):
                    raise ValueError(f"{key} должен быть в диапазоне {lo}..{hi}")
        except Exception as exc:
            messagebox.showerror("Ошибка в настройках", str(exc), parent=self.root)
            return

        for tkey, (h, m) in parsed_times.items():
            self.env_vars[tkey].set(night_tg.format_hhmm(h, m))
        path = night_tg.save_env_file(vals)
        applied_dns = custom_dns.apply_custom_dns(vals["CUSTOM_DNS"])
        ns_h, ns_m = parsed_times["START_TIME"]
        ne_h, ne_m = parsed_times["END_TIME"]
        ds_h, ds_m = parsed_times["DAY_START_TIME"]
        de_h, de_m = parsed_times["DAY_END_TIME"]
        live = self.worker.update_live_styles(
            start_hour=ns_h,
            end_hour=ne_h,
            day_start_hour=ds_h,
            day_end_hour=de_h,
            start_minute=ns_m,
            end_minute=ne_m,
            day_start_minute=ds_m,
            day_end_minute=de_m,
            debounce_sec=int(vals["DEBOUNCE_SEC"]),
            offline_grace_sec=int(vals["OFFLINE_GRACE_SEC"]),
            max_replies_per_chat=int(vals["MAX_REPLIES_PER_CHAT"]),
            skip_ids=skip_ids,
            skip_usernames=skip_usernames,
        )
        self._update_schedule_gap_label()
        self._refresh_periodic_labels()
        live_note = " (применено на лету)" if live else ""
        dns_note = f", DNS: {applied_dns}" if applied_dns else ", DNS: системный"
        logging.getLogger("night_tg").info(
            "Настройки сохранены (%s / %s%s, исключений: %d) в %s%s",
            vals["AI_PROVIDER"], vals["AI_MODEL"], dns_note, len(skip_ids) + len(skip_usernames), path, live_note,
        )
        messagebox.showinfo("Сохранено", f"Настройки записаны в\n{path}{live_note}", parent=self.root)

    def _open_data_dir(self) -> None:
        try:
            os.startfile(str(night_tg.BASE_DIR))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror("Ошибка", str(exc), parent=self.root)

    def _open_readme(self) -> None:
        readme = night_tg.BASE_DIR / "README.md"
        if not readme.exists():
            messagebox.showwarning("Нет файла", f"Не найден {readme}", parent=self.root)
            return
        try:
            os.startfile(str(readme))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror("Ошибка", str(exc), parent=self.root)
