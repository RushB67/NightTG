"""Управление автозапуском NightTG через папку Startup Windows."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import night_tg


def get_startup_shortcut_path() -> Path | None:
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "NightTG.lnk"


def is_autostart_enabled(shortcut_path: Path | None = None) -> bool:
    target = shortcut_path if shortcut_path is not None else get_startup_shortcut_path()
    return target is not None and target.exists()


def _resolve_launch_command() -> tuple[str, str, str]:
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        return exe, "", str(Path(exe).parent)
    py_exe = Path(sys.executable).resolve()
    pyw = py_exe.with_name("pythonw.exe")
    runner = str(pyw if pyw.exists() else py_exe)
    script = str((Path(__file__).resolve().parent.parent / "gui_app.py").resolve())
    return runner, f'"{script}"', str(night_tg.BASE_DIR)


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def set_autostart_enabled(enabled: bool, shortcut_path: Path | None = None) -> bool:
    target = shortcut_path if shortcut_path is not None else get_startup_shortcut_path()
    if target is None:
        raise RuntimeError("Автозапуск поддерживается только в Windows.")
    if not enabled:
        if target.exists():
            target.unlink()
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    exe, args, workdir = _resolve_launch_command()
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{_ps_quote(str(target))}'); "
        f"$sc.TargetPath = '{_ps_quote(exe)}'; "
        f"$sc.Arguments = '{_ps_quote(args)}'; "
        f"$sc.WorkingDirectory = '{_ps_quote(workdir)}'; "
        "$sc.Save()"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=creationflags,
    )
    if res.returncode != 0 or not target.exists():
        detail = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"Не удалось создать ярлык автозапуска: {detail or 'неизвестная ошибка'}")
    return True
