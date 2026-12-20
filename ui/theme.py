"""Палитра, шрифты, ресурсы и вспомогательные функции оформления NightTG."""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import tkinter as tk
from pathlib import Path
from typing import Any

import customtkinter as ctk

try:
    import pystray
    from PIL import Image, ImageDraw

    TRAY_AVAILABLE = True
except ImportError:
    pystray = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    TRAY_AVAILABLE = False

APP_VERSION = "v3.0"

PALETTE = {
    "bg": "#0B0F19",
    "sidebar": "#101624",
    "card": "#151C2C",
    "card_alt": "#1A2336",
    "input": "#0E1422",
    "terminal": "#090D16",
    "border": "#243047",
    "border_strong": "#334361",
    "accent": "#2AABEE",
    "accent_hover": "#1E96D6",
    "accent_soft": "#102A3D",
    "violet": "#8B5CF6",
    "violet_hover": "#7C3AED",
    "violet_soft": "#22193B",
    "success": "#22C55E",
    "success_soft": "#102D20",
    "success_text": "#4ADE80",
    "warning": "#F59E0B",
    "warning_soft": "#32230C",
    "warning_text": "#FCD34D",
    "danger": "#EF4444",
    "danger_hover": "#DC2626",
    "danger_soft": "#35161B",
    "danger_text": "#FCA5A5",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "text_dim": "#64748B",
}

FONT_UI = "Segoe UI"
FONT_MONO = "Consolas"


def get_asset_path(filename: str) -> Path:
    """Возвращает путь к встроенным ресурсам (PyInstaller _MEIPASS или корень проекта)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = Path(sys._MEIPASS) / filename  # type: ignore[attr-defined]
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent.parent / filename


def enable_dark_titlebar(win: tk.Misc) -> None:
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
        )
    except (OSError, AttributeError, tk.TclError):
        return


def make_card(parent: Any, *, fg: str | None = None, radius: int = 14) -> ctk.CTkFrame:
    return ctk.CTkFrame(
        parent,
        fg_color=fg or PALETTE["card"],
        corner_radius=radius,
        border_width=1,
        border_color=PALETTE["border"],
    )


class QueueLogHandler(logging.Handler):
    """Потокобезопасно отправляет записи logging в очередь интерфейса."""

    def __init__(self, ui_queue: queue.Queue[tuple[Any, ...]]) -> None:
        super().__init__()
        self.ui_queue = ui_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.ui_queue.put_nowait(("log", self.format(record), record.levelno))
        except queue.Full:
            return


def make_tray_icon(running: bool) -> Any:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (16, 45, 32, 255) if running else (21, 28, 44, 255)
    ring = (34, 197, 94, 255) if running else (100, 116, 139, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg, outline=ring, width=5)
    draw.ellipse((19, 17, 45, 43), fill=(241, 245, 249, 255))
    draw.ellipse((26, 13, 48, 35), fill=bg)
    dot = (74, 222, 128, 255) if running else (148, 163, 184, 255)
    draw.ellipse((42, 42, 58, 58), fill=dot, outline=(11, 15, 25, 255), width=2)
    return img
