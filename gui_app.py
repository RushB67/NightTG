"""NightTG — настольное GUI-приложение (customtkinter) для Telegram-автоответчика.

Все пользовательские данные (.env, night_session.session, night_log.jsonl,
custom_styles.json, night_tg.log) хранятся рядом с NightTG.exe, а интерфейс
разделён на модули в пакете ui/.
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import night_tg
from ui.dialogs import DarkPromptDialog, SkipContactsDialog
from ui.pages_dashboard import DashboardPageMixin
from ui.pages_history import HistoryPageMixin
from ui.pages_settings import SettingsPageMixin
from ui.pages_style import StylePageMixin
from ui.pages_tests import TestsPageMixin
from ui.theme import (
    APP_VERSION,
    FONT_UI,
    PALETTE,
    TRAY_AVAILABLE,
    Image,
    QueueLogHandler,
    enable_dark_titlebar,
    get_asset_path,
    make_tray_icon,
    pystray,
)
from ui.worker import AsyncWorker

__all__ = [
    "APP_VERSION",
    "AsyncWorker",
    "DarkPromptDialog",
    "NightTGApp",
    "PALETTE",
    "SkipContactsDialog",
    "main",
]


class NightTGApp(
    DashboardPageMixin,
    HistoryPageMixin,
    StylePageMixin,
    TestsPageMixin,
    SettingsPageMixin,
):
    """Главное окно NightTG в стиле Midnight Telegram."""

    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.ui_queue: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self._configure_logging()
        self.worker = AsyncWorker(self.ui_queue)
        self.tray_icon: Any = None
        self._tray_running_state: bool | None = None
        self._current_page: str = "dashboard"
        self._logo_img: ctk.CTkImage | None = None
        self._tick_count: int = 0
        self._tg_poll_inflight: bool = False
        self._history_sig: tuple[int, int] | None = None
        self._history_entries: list[dict[str, Any]] = []

        self.root = ctk.CTk()
        self.root.title("NightTG — Telegram-автоответчик")
        self.root.geometry("980x660")
        self.root.minsize(880, 590)
        self.root.configure(fg_color=PALETTE["bg"])
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        ico_path = get_asset_path("night_tg.ico")
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except tk.TclError:
                pass
        enable_dark_titlebar(self.root)

        self._load_logo()
        self._build_layout()
        self._load_settings_into_form()
        self._apply_saved_dns()
        self._refresh_periodic_labels()
        self._show_page("dashboard")

        self.root.after(120, self._poll_ui_queue)
        self.root.after(2000, self._periodic_tick)

    def _configure_logging(self) -> None:
        night_tg.configure_logging()
        q_handler = QueueLogHandler(self.ui_queue)
        q_handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(q_handler)

    def _load_logo(self) -> None:
        logo_path = get_asset_path("night_tg_logo.png")
        if logo_path.exists() and Image is not None:
            try:
                pil_img = Image.open(logo_path).convert("RGBA")
                self._logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(42, 42))
            except OSError as exc:
                logging.getLogger("night_tg").warning("Не удалось загрузить логотип: %s", exc)
                self._logo_img = None

    def _build_layout(self) -> None:
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        self._build_sidebar()

        self.content = ctk.CTkScrollableFrame(
            self.root,
            fg_color=PALETTE["bg"],
            corner_radius=0,
            scrollbar_button_color="#2A364F",
            scrollbar_button_hover_color="#3B4D70",
        )
        self.content.grid(row=0, column=1, sticky="nsew", padx=(14, 6), pady=10)
        self.content.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {
            "dashboard": self._build_dashboard_page(self.content),
            "history": self._build_history_page(self.content),
            "style": self._build_style_page(self.content),
            "tests": self._build_tests_page(self.content),
            "settings": self._build_settings_page(self.content),
        }

    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(self.root, width=224, fg_color=PALETTE["sidebar"], corner_radius=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill=tk.X, padx=16, pady=(20, 14))
        if self._logo_img is not None:
            ctk.CTkLabel(brand, text="", image=self._logo_img).pack(side=tk.LEFT, padx=(0, 10))
        brand_text = ctk.CTkFrame(brand, fg_color="transparent")
        brand_text.pack(side=tk.LEFT, fill=tk.X)
        ctk.CTkLabel(
            brand_text, text="NightTG", font=(FONT_UI, 19, "bold"), text_color=PALETTE["text"], anchor="w"
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand_text, text="Автоответчик Telegram", font=(FONT_UI, 11), text_color=PALETTE["text_dim"], anchor="w"
        ).pack(anchor="w")

        self.side_status_card = ctk.CTkFrame(
            side,
            fg_color=PALETTE["card"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        self.side_status_card.pack(fill=tk.X, padx=14, pady=(0, 16))
        row_top = ctk.CTkFrame(self.side_status_card, fg_color="transparent")
        row_top.pack(fill=tk.X, padx=12, pady=(10, 2))
        self.side_dot = ctk.CTkLabel(
            row_top, text="●", font=(FONT_UI, 13), text_color=PALETTE["text_dim"], width=14
        )
        self.side_dot.pack(side=tk.LEFT)
        self.side_state_lbl = ctk.CTkLabel(
            row_top, text="Остановлен", font=(FONT_UI, 12, "bold"), text_color=PALETTE["text"]
        )
        self.side_state_lbl.pack(side=tk.LEFT, padx=(6, 0))
        self.side_sub_lbl = ctk.CTkLabel(
            self.side_status_card,
            text="В режиме ожидания",
            font=(FONT_UI, 10),
            text_color=PALETTE["text_dim"],
            anchor="w",
        )
        self.side_sub_lbl.pack(fill=tk.X, padx=12, pady=(0, 10))

        ctk.CTkLabel(
            side, text="РАЗДЕЛЫ", font=(FONT_UI, 10, "bold"), text_color=PALETTE["text_dim"], anchor="w"
        ).pack(fill=tk.X, padx=18, pady=(4, 6))

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.nav_bars: dict[str, ctk.CTkFrame] = {}
        for key, label in (
            ("dashboard", "⚡  Панель управления"),
            ("history", "💬  История ответов"),
            ("style", "🎭  Стиль ответа"),
            ("tests", "🧪  Ручные тесты"),
            ("settings", "⚙  Настройки"),
        ):
            holder = ctk.CTkFrame(side, fg_color="transparent")
            holder.pack(fill=tk.X, padx=12, pady=3)
            bar = ctk.CTkFrame(holder, width=3, height=24, corner_radius=2, fg_color="transparent")
            bar.pack(side=tk.LEFT, padx=(0, 6))
            btn = ctk.CTkButton(
                holder,
                text=label,
                height=38,
                corner_radius=10,
                anchor="w",
                font=(FONT_UI, 13),
                fg_color="transparent",
                hover_color=PALETTE["card"],
                text_color=PALETTE["text_muted"],
                command=lambda k=key: self._show_page(k),
            )
            btn.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self.nav_bars[key] = bar
            self.nav_buttons[key] = btn

        bottom = ctk.CTkFrame(side, fg_color="transparent")
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=14, pady=14)
        if TRAY_AVAILABLE:
            ctk.CTkButton(
                bottom,
                text="Свернуть в трей",
                height=32,
                corner_radius=9,
                fg_color=PALETTE["card"],
                hover_color=PALETTE["card_alt"],
                border_width=1,
                border_color=PALETTE["border"],
                text_color=PALETTE["text_muted"],
                font=(FONT_UI, 12),
                command=self._minimize_to_tray,
            ).pack(fill=tk.X, pady=(0, 6))
        ctk.CTkButton(
            bottom,
            text="Открыть папку данных",
            height=32,
            corner_radius=9,
            fg_color="transparent",
            hover_color=PALETTE["card"],
            text_color=PALETTE["text_dim"],
            font=(FONT_UI, 12),
            command=self._open_data_dir,
        ).pack(fill=tk.X)
        self.footer_model_lbl = ctk.CTkLabel(
            bottom, text=f"{APP_VERSION} · Gemini", font=(FONT_UI, 10), text_color=PALETTE["text_dim"]
        )
        self.footer_model_lbl.pack(pady=(8, 0))

    def _show_page(self, key: str) -> None:
        self._current_page = key
        for name, frame in self.pages.items():
            if name == key:
                frame.grid(row=0, column=0, sticky="new", padx=(4, 10), pady=(4, 10))
                self.nav_buttons[name].configure(
                    fg_color=PALETTE["card_alt"], text_color=PALETTE["text"], font=(FONT_UI, 13, "bold")
                )
                self.nav_bars[name].configure(fg_color=PALETTE["accent"])
            else:
                frame.grid_forget()
                self.nav_buttons[name].configure(
                    fg_color="transparent", text_color=PALETTE["text_muted"], font=(FONT_UI, 13)
                )
                self.nav_bars[name].configure(fg_color="transparent")
        if key == "history":
            self._refresh_history(force=True)
        try:
            self.content._parent_canvas.yview_moveto(0)  # type: ignore[attr-defined]
        except (AttributeError, tk.TclError):
            return

    def _load_settings_into_form(self) -> None:
        vals = night_tg.read_env_values()
        for key, var in self.env_vars.items():
            var.set(vals.get(key, ""))
        preset = self._detect_preset_name(vals.get("AI_PROVIDER", "gemini"), vals.get("AI_BASE_URL", ""))
        self.preset_var.set(preset)
        models = night_tg.PROVIDER_PRESETS.get(preset, ("gemini", "", ()))[2]
        self.model_combo.configure(values=list(models))
        self._update_ai_field_hints(vals.get("AI_PROVIDER", "gemini"), vals.get("AI_BASE_URL", ""))
        self._night_prompt_draft = vals.get("AI_SYSTEM_PROMPT", "").strip() or night_tg.SYSTEM_PROMPT
        self._day_prompt_draft = vals.get("AI_DAY_SYSTEM_PROMPT", "").strip() or night_tg.DAY_SYSTEM_PROMPT
        mode = night_tg.parse_work_mode(vals.get("WORK_MODE", night_tg.DEFAULT_WORK_MODE))
        self.work_mode_btn.set({"auto": "Авто", "day": "День", "night": "Ночь"}[mode])
        self._style_mode = self._resolve_editor_mode_from_work_mode(mode, vals)
        shown = self._day_prompt_draft if self._style_mode == "day" else self._night_prompt_draft
        self.style_textbox.delete("1.0", "end")
        self.style_textbox.insert("1.0", shown)
        self._refresh_preset_bar_for_mode()
        self._update_prompt_counter()
        self._update_schedule_gap_label()

    def _update_tray_icon(self, running: bool) -> None:
        if self.tray_icon is not None and self._tray_running_state != running:
            self.tray_icon.icon = make_tray_icon(running)
            self._tray_running_state = running

    def _minimize_to_tray(self) -> None:
        if not TRAY_AVAILABLE:
            self.root.iconify()
            return
        self.root.withdraw()
        if self.tray_icon is None:
            menu = pystray.Menu(
                pystray.MenuItem("Открыть NightTG", lambda _i, _it: self.ui_queue.put(("show_window",))),
                pystray.MenuItem("Проверить статус TG", lambda _i, _it: self.ui_queue.put(("trigger_check_tg",))),
                pystray.MenuItem("Выход", lambda _i, _it: self.ui_queue.put(("quit_app",))),
            )
            self.tray_icon = pystray.Icon(
                "NightTG", make_tray_icon(self.worker.is_running), "NightTG — автоответчик", menu
            )
            self._tray_running_state = self.worker.is_running
            threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _restore_from_tray(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _poll_ui_queue(self) -> None:
        try:
            while True:
                item = self.ui_queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._append_log(item[1], item[2] if len(item) > 2 else logging.INFO)
                elif kind == "bot_state":
                    self._apply_bot_state(item[1], item[2])
                elif kind == "tg_snapshot":
                    self._apply_tg_snapshot(item[1])
                elif kind == "tg_poll_done":
                    self._tg_poll_inflight = False
                elif kind == "skip_dialogs":
                    self._handle_skip_dialogs_loaded(item[1])
                elif kind == "skip_dialogs_err":
                    self.pick_chats_btn.configure(text="Выбрать чаты", state="normal")
                    messagebox.showerror("Не удалось загрузить чаты", item[1], parent=self.root)
                elif kind == "test_result":
                    self._set_test_result(item[1], item[2] if len(item) > 2 else "idle")
                elif kind == "style_preview":
                    color = PALETTE["success_text"] if item[2] else PALETTE["danger_text"]
                    self.style_preview_lbl.configure(text=item[1], text_color=color)
                elif kind == "prompt":
                    _, title, prompt_text, secret, box = item
                    self._restore_from_tray()
                    dlg = DarkPromptDialog(self.root, title, prompt_text, secret=secret)
                    box["value"] = dlg.result
                    box["done"].set()
                elif kind == "show_window":
                    self._restore_from_tray()
                elif kind == "trigger_check_tg":
                    self._restore_from_tray()
                    self._on_check_tg()
                elif kind == "quit_app":
                    self._force_quit()
                    return
        except queue.Empty:
            pass
        self.root.after(120, self._poll_ui_queue)

    def _refresh_periodic_labels(self) -> None:
        vals = night_tg.read_env_values()
        ns_hm, ne_hm, ds_hm, de_hm = night_tg.read_schedule_hm(vals)
        ns_s, ne_s = night_tg.format_hhmm(*ns_hm), night_tg.format_hhmm(*ne_hm)
        ds_s, de_s = night_tg.format_hhmm(*ds_hm), night_tg.format_hhmm(*de_hm)

        now_local = night_tg.default_now_local()
        now_min = night_tg.time_to_minutes(now_local.hour, now_local.minute)
        work_mode = night_tg.parse_work_mode(vals.get("WORK_MODE", night_tg.DEFAULT_WORK_MODE))
        auto_period: str | None = None

        raw_lim = vals.get("MAX_REPLIES_PER_CHAT", "").strip()
        try:
            rep_lim = max(0, int(raw_lim)) if raw_lim != "" else night_tg.MAX_REPLIES_PER_CHAT
        except ValueError:
            rep_lim = night_tg.MAX_REPLIES_PER_CHAT
        lim_lbl = "∞" if rep_lim == 0 else str(rep_lim)

        if work_mode == "night":
            self.window_badge.configure(
                text=f"  🌙 Ночной режим (вручную) · {now_local.strftime('%H:%M')}  ",
                fg_color=PALETTE["violet_soft"], text_color="#C4B5FD",
            )
            self.card_win_sub.configure(text=f"Всегда ночные стили · лимит {lim_lbl}/ночь")
        elif work_mode == "day":
            self.window_badge.configure(
                text=f"  ☀ Дневной режим (вручную) · {now_local.strftime('%H:%M')}  ",
                fg_color=PALETTE["accent_soft"], text_color=PALETTE["accent"],
            )
            self.card_win_sub.configure(text=f"Всегда дневные стили · лимит {lim_lbl}/день")
        elif night_tg.is_in_time_window(now_min, night_tg.time_to_minutes(*ns_hm), night_tg.time_to_minutes(*ne_hm)):
            auto_period = "night"
            self.window_badge.configure(
                text=f"  🌙 Авто: Ночной режим · {now_local.strftime('%H:%M')}  ",
                fg_color=PALETTE["violet_soft"], text_color="#C4B5FD",
            )
            self.card_win_sub.configure(text=f"Ночь {ns_s}–{ne_s} · День {ds_s}–{de_s}")
        elif night_tg.is_in_time_window(now_min, night_tg.time_to_minutes(*ds_hm), night_tg.time_to_minutes(*de_hm)):
            auto_period = "day"
            self.window_badge.configure(
                text=f"  ☀ Авто: Дневной («занят») · {now_local.strftime('%H:%M')}  ",
                fg_color=PALETTE["accent_soft"], text_color=PALETTE["accent"],
            )
            self.card_win_sub.configure(text=f"День {ds_s}–{de_s} · Ночь {ns_s}–{ne_s}")
        else:
            self.window_badge.configure(
                text=f"  ⏸ Пауза (вне расписания) · {now_local.strftime('%H:%M')}  ",
                fg_color=PALETTE["warning_soft"], text_color=PALETTE["warning_text"],
            )
            self.card_win_sub.configure(text="Вне расписания — бот молчит")

        if auto_period is not None and auto_period != self._style_mode:
            self._switch_style_editor_mode(auto_period)

        st = self.worker.get_stats()
        for key, lbl in self.kpi_labels.items():
            lbl.configure(text=str(st.get(key, 0)))

        prov = (vals.get("AI_PROVIDER") or "gemini").strip()
        model = (vals.get("AI_MODEL") or night_tg.DEFAULT_MODEL).strip()
        short_model = model if len(model) <= 22 else (model[:20] + "…")
        self.footer_model_lbl.configure(text=f"{APP_VERSION} · {prov} · {short_model}")

    def _periodic_tick(self) -> None:
        self._tick_count += 1
        self._refresh_periodic_labels()
        if self._current_page == "history":
            self._refresh_history(force=False)
        if self._tick_count % 5 == 0 and self.worker.has_active_responder and not self._tg_poll_inflight:
            self._tg_poll_inflight = True
            self.worker.submit(self.worker.refresh_live_snapshot_coro())
        self.root.after(2000, self._periodic_tick)

    def _on_close(self) -> None:
        if self.worker.is_running and TRAY_AVAILABLE:
            choice = messagebox.askyesnocancel(
                "NightTG работает",
                "Автоответчик сейчас запущен.\n\nДа — свернуть в трей\nНет — остановить и выйти\nОтмена — остаться",
                parent=self.root,
            )
            if choice is None:
                return
            if choice is True:
                self._minimize_to_tray()
                return
        self._force_quit()

    def _force_quit(self) -> None:
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except RuntimeError:
                pass
            self.tray_icon = None
        self.worker.shutdown()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    NightTGApp().run()


if __name__ == "__main__":
    main()
