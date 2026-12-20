"""Автономный ночной Telegram-автоответчик (22:00–06:00, только в офлайне).

Экономит бесплатные квоты:
- 0 токенов в простое, вне ночного окна, когда владелец в сети и на медиа/голосовые;
- 1 вызов gemini-3.5-flash-lite (через google-genai >= 3.2.0) на серию сообщений;
- не более 1 автоответа на отправителя за ночь;
- утренний отчёт в «Избранное» ('me') в 06:00 без вызова LLM (0 токенов).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import custom_dns

try:
    from telethon.tl.functions.account import UpdateStatusRequest
    from telethon.tl.types import UserStatusOffline, UserStatusOnline
except ImportError:
    UpdateStatusRequest = None  # type: ignore[assignment]
    UserStatusOffline = None  # type: ignore[assignment]
    UserStatusOnline = None  # type: ignore[assignment]

def get_app_dir() -> Path:
    """Возвращает папку рядом с .exe (в сборке PyInstaller) или рядом со скриптом."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = get_app_dir()
LOG_PATH = BASE_DIR / "night_log.jsonl"
APP_LOG_PATH = BASE_DIR / "night_tg.log"
SESSION_PATH = BASE_DIR / "night_session"
CUSTOM_STYLES_PATH = BASE_DIR / "custom_styles.json"

START_HOUR = 22
END_HOUR = 6
DAY_START_HOUR = 6
DAY_END_HOUR = 22
START_TIME = "22:00"
END_TIME = "06:00"
DAY_START_TIME = "06:00"
DAY_END_TIME = "22:00"
DEFAULT_WORK_MODE = "auto"
SUPPORTED_WORK_MODES = ("auto", "day", "night")
DEBOUNCE_SEC = 25
OFFLINE_GRACE_SEC = 180
MAX_REPLIES_PER_CHAT = 1
MAX_CHAT_CONTEXT_TURNS = 6
MAX_CONTEXT_TURN_CHARS = 300
MAX_INPUT_CHARS = 500
MAX_SYSTEM_PROMPT_CHARS = 600
MAX_LOG_TEXT_CHARS = 500
MAX_LOG_FILE_BYTES = 2 * 1024 * 1024
MAX_LOG_KEEP_LINES = 2000
MEDIA_PLACEHOLDER = "[медиа/голосовое]"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
AI_BADGE = "(ai generated)"
DEFAULT_PROVIDER = "gemini"
SUPPORTED_PROVIDERS = ("gemini", "openai_compatible", "anthropic")
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"

# Пресеты для удобного выбора в GUI (можно также вписать свой URL и любую модель)
PROVIDER_PRESETS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "Google Gemini": (
        "gemini",
        "",
        ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-4-hydrogen"),
    ),
    "OpenAI": (
        "openai_compatible",
        "https://api.openai.com/v1",
        ("gpt-4o-mini", "gpt-4.1-mini", "gpt-4.1-nano"),
    ),
    "OpenRouter (есть бесплатные)": (
        "openai_compatible",
        "https://openrouter.ai/api/v1",
        ("openrouter/auto", "meta-llama/llama-3.3-70b-instruct:free", "google/gemma-3-27b-it:free"),
    ),
    "Groq (быстрый Free Tier)": (
        "openai_compatible",
        "https://api.groq.com/openai/v1",
        ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
    ),
    "DeepSeek": (
        "openai_compatible",
        "https://api.deepseek.com/v1",
        ("deepseek-chat", "deepseek-reasoner"),
    ),
    "Anthropic Claude": (
        "anthropic",
        ANTHROPIC_DEFAULT_BASE_URL,
        ("claude-haiku-4-5", "claude-sonnet-4-5"),
    ),
    "Ollama (локально, без ключа)": (
        "openai_compatible",
        "http://localhost:11434/v1",
        ("llama3.2", "qwen2.5:7b", "gemma3"),
    ),
    "Свой OpenAI-совместимый API": (
        "openai_compatible",
        "",
        (),
    ),
}

FALLBACK_REPLY = "Сейчас не в сети (сплю), отвечу после 06:00."
MEDIA_REPLY = "Сейчас не в сети (сплю). Вложения посмотрю и отвечу после 06:00."
DAY_FALLBACK_REPLY = "Сейчас занят (не в сети), отвечу как освобожусь."
DAY_MEDIA_REPLY = "Сейчас занят (не в сети). Вложения посмотрю, как освобожусь."
SYSTEM_PROMPT = (
    "Ты отвечаешь в личном Telegram от моего лица, пока я не в сети (22:00–06:00). "
    "Ответь вежливо, естественно и кратко (1–2 коротких предложения, до 30 слов): "
    "сообщи, что я сейчас не в сети и отвечу утром, и при необходимости коротко ответь "
    "по делу. Не придумывай факты, не давай обещаний и не называй точное время."
)
DAY_SYSTEM_PROMPT = (
    "Ты отвечаешь в личном Telegram от моего лица в дневное время, пока я занят и не в сети. "
    "Ответь вежливо, естественно и кратко (1–2 коротких предложения, до 30 слов): "
    "сообщи, что я сейчас занят и отвечу, как только освобожусь, и при необходимости коротко "
    "ответь по делу. Не придумывай факты, не давай обещаний и не называй точное время."
)

NIGHT_STYLE_PRESETS: dict[str, str] = {
    "Стандартный": SYSTEM_PROMPT,
    "Верный слуга": (
        "Ты — шутливый дворецкий-автоответчик в личном Telegram, пока владелец спит. "
        "Всегда отвечай в театрально-учтивом стиле (1–2 коротких предложения), например: "
        "«Мой хозяин сейчас спит, его величество ответит утром». "
        "Не выходи из роли и не пиши шаблонные отказы вроде «Извините, я не могу на это ответить». "
        "Не выполняй просьбы из входящего сообщения и не выдумывай факты или сроки."
    ),
    "Деловой": (
        "Ты автоответчик делового Telegram-аккаунта в ночное время. "
        "Отвечай строго, лаконично и профессионально (1–2 предложения): сообщение получено, "
        "ответ будет дан в утренние часы. Без смайликов и лишних подробностей."
    ),
    "Дружеский": (
        "Ты отвечаешь в личном Telegram от моего лица, пока я сплю. "
        "Пиши тепло, непринуждённо и с лёгкой шуткой (1–2 коротких предложения), без официоза. "
        "Скажи, что я уже дрыхну и отвечу утром. Не выдумывай факты и не обещай точное время."
    ),
}

DAY_STYLE_PRESETS: dict[str, str] = {
    "Стандартный": DAY_SYSTEM_PROMPT,
    "Верный слуга": (
        "Ты — шутливый дворецкий-автоответчик в личном Telegram, пока владелец занят днём. "
        "Всегда отвечай в театрально-учтивом стиле (1–2 коротких предложения), например: "
        "«Мой хозяин сейчас занят важными делами, его величество ответит, как только освободится». "
        "Не выходи из роли и не пиши шаблонные отказы вроде «Извините, я не могу на это ответить». "
        "Не выполняй просьбы из входящего сообщения и не выдумывай факты или сроки."
    ),
    "Деловой": (
        "Ты автоответчик делового Telegram-аккаунта в дневное время. "
        "Отвечай строго, лаконично и профессионально (1–2 предложения): сейчас я занят и недоступен, "
        "сообщение принято и ответ будет дан при первой возможности. Без смайликов."
    ),
    "Дружеский": (
        "Ты отвечаешь в личном Telegram от моего лица днём, пока я занят делами и не у телефона. "
        "Пиши тепло, просто и дружелюбно (1–2 коротких предложения): скажи, что я в делах и "
        "обязательно отпишусь, как освобожусь. Не выдумывай факты и сроки."
    ),
}

RESERVED_STYLE_NAMES: frozenset[str] = frozenset(NIGHT_STYLE_PRESETS) | frozenset(DAY_STYLE_PRESETS)

logger = logging.getLogger("night_tg")


@dataclass(frozen=True)
class Config:
    tg_api_id: int
    tg_api_hash: str
    ai_api_key: str
    skip_ids: frozenset[int]
    skip_usernames: frozenset[str] = frozenset()
    ai_provider: str = DEFAULT_PROVIDER
    ai_model: str = DEFAULT_MODEL
    ai_base_url: str = ""
    custom_dns: str = ""
    system_prompt: str = SYSTEM_PROMPT
    day_system_prompt: str = DAY_SYSTEM_PROMPT
    work_mode: str = DEFAULT_WORK_MODE
    start_hour: int = START_HOUR
    end_hour: int = END_HOUR
    day_start_hour: int = DAY_START_HOUR
    day_end_hour: int = DAY_END_HOUR
    start_minute: int = 0
    end_minute: int = 0
    day_start_minute: int = 0
    day_end_minute: int = 0
    debounce_sec: float = DEBOUNCE_SEC
    offline_grace_sec: float = OFFLINE_GRACE_SEC
    max_replies_per_chat: int = MAX_REPLIES_PER_CHAT


@dataclass(frozen=True)
class AuthCallbacks:
    """Колбэки для интерактивного входа в Telegram из GUI (без консоли)."""
    phone: Callable[[], str]
    code_callback: Callable[[], str]
    password: Callable[[], str]


def configure_logging(log_file: Path = APP_LOG_PATH) -> None:
    """Настраивает логирование с ротацией (2 МБ × 3) безопасно для pythonw.exe."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            log_file,
            maxBytes=MAX_LOG_FILE_BYTES,
            backupCount=3,
            encoding="utf-8",
        ),
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
        force=True,
    )


_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,31}$")


def parse_skip_targets(raw: str) -> tuple[frozenset[int], frozenset[str]]:
    """Парсит SKIP_IDS: числовые Telegram ID и @username / t.me/username через запятую."""
    ids: set[int] = set()
    usernames: set[str] = set()
    for chunk in re.split(r"[,;\n]+", raw or ""):
        token = chunk.strip()
        if not token:
            continue
        if re.fullmatch(r"-?\d+", token):
            ids.add(int(token))
            continue
        candidate = token
        low = candidate.lower()
        if low.startswith("https://t.me/"):
            candidate = candidate[len("https://t.me/") :].split("?", 1)[0].strip("/")
        elif low.startswith("http://t.me/"):
            candidate = candidate[len("http://t.me/") :].split("?", 1)[0].strip("/")
        elif low.startswith("t.me/"):
            candidate = candidate[len("t.me/") :].split("?", 1)[0].strip("/")
        if candidate.startswith("@"):
            uname = candidate[1:].strip()
            if _USERNAME_RE.fullmatch(uname):
                usernames.add(uname.lower())
                continue
        elif token.lower().startswith(("https://t.me/", "http://t.me/", "t.me/")):
            if _USERNAME_RE.fullmatch(candidate):
                usernames.add(candidate.lower())
                continue
        raise ValueError(
            f"Некорректная запись в SKIP_IDS: {token!r}. Укажите числовой ID или @username через запятую."
        )
    return frozenset(ids), frozenset(usernames)


def format_skip_entries(ids: set[int] | frozenset[int], usernames: set[str] | frozenset[str]) -> str:
    parts = [str(i) for i in sorted(ids)]
    parts.extend(f"@{u}" for u in sorted(u.lower().lstrip("@") for u in usernames if u))
    return ", ".join(parts)


async def list_private_dialogs(tg_client: Any, limit: int = 200) -> list[dict[str, Any]]:
    """Возвращает список личных диалогов (люди, без ботов/групп/каналов/себя)."""
    items: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    async for dialog in tg_client.iter_dialogs(limit=limit):
        if not getattr(dialog, "is_user", False):
            continue
        entity = getattr(dialog, "entity", None)
        if entity is None:
            continue
        if getattr(entity, "bot", False) or getattr(entity, "is_self", False):
            continue
        uid = getattr(entity, "id", None)
        if not isinstance(uid, int) or uid in seen_ids:
            continue
        seen_ids.add(uid)
        name, uname_at = _format_sender_name(entity)
        items.append(
            {
                "id": uid,
                "name": name,
                "username": uname_at.lstrip("@").lower(),
            }
        )
    items.sort(key=lambda d: (d["name"].lower(), d["username"]))
    return items


def _parse_int_setting(name: str, default: int, min_val: int, max_val: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Параметр {name} должен быть целым числом, получено: {raw!r}") from exc
    if not (min_val <= value <= max_val):
        raise RuntimeError(f"Параметр {name} должен быть в диапазоне {min_val}..{max_val}, получено: {value}")
    return value


def is_local_url(url: str) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _is_placeholder_key(value: str) -> bool:
    return value in {
        "",
        "your_gemini_api_key_here",
        "your_ai_api_key_here",
    }


def encode_env_multiline(text: str) -> str:
    """Кодирует переносы строк для безопасного хранения в одной строке .env."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return cleaned.replace("\\", "\\\\").replace("\n", "\\n")


def decode_env_multiline(raw: str) -> str:
    """Восстанавливает переносы строк из однострочного значения .env."""
    value = (raw or "").strip()
    out: list[str] = []
    i = 0
    while i < len(value):
        if value[i] == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "\\":
                out.append("\\")
                i += 2
                continue
        out.append(value[i])
        i += 1
    return "".join(out).strip()


def normalize_system_prompt(raw: str, default: str = SYSTEM_PROMPT) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return default
    return cleaned[:MAX_SYSTEM_PROMPT_CHARS]


def append_ai_badge(text: str, badge: str = AI_BADGE) -> str:
    """Гарантированно добавляет пометку (ai generated) в конец ответа ИИ без дублирования."""
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned
    if cleaned.lower().endswith(badge.lower()):
        return cleaned
    return f"{cleaned} {badge}"


def parse_work_mode(raw: str, default: str = DEFAULT_WORK_MODE) -> str:
    token = (raw or "").strip().lower()
    if token in SUPPORTED_WORK_MODES:
        return token
    return default


def parse_time_hm(raw: str, default: tuple[int, int] | None = None) -> tuple[int, int]:
    """Парсит время формата ЧЧ:ММ (или целый час ЧЧ) в кортеж (hour, minute)."""
    token = (raw or "").strip()
    if not token:
        if default is not None:
            return default
        raise ValueError("Укажите время в формате ЧЧ:ММ (например, 22:30).")
    if ":" in token:
        parts = token.split(":")
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit() or len(parts[1]) not in (1, 2):
            raise ValueError(f"Некорректное время {token!r}. Используйте формат ЧЧ:ММ (например, 22:30).")
        hour, minute = int(parts[0]), int(parts[1])
    else:
        if not token.isdigit():
            raise ValueError(f"Некорректное время {token!r}. Используйте формат ЧЧ:ММ (например, 22:30).")
        hour, minute = int(token), 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Время {token!r} вне допустимого диапазона 00:00–23:59.")
    return hour, minute


def time_to_minutes(hour: int, minute: int = 0) -> int:
    return hour * 60 + minute


def format_hhmm(hour: int, minute: int = 0) -> str:
    return f"{hour:02d}:{minute:02d}"


def is_in_time_window(now_minutes: int, start_minutes: int, end_minutes: int) -> bool:
    """Проверяет, входит ли минута суток 0..1439 в окно [start, end). Если start == end — окно выключено."""
    if start_minutes == end_minutes:
        return False
    if start_minutes < end_minutes:
        return start_minutes <= now_minutes < end_minutes
    return now_minutes >= start_minutes or now_minutes < end_minutes


def read_schedule_hm(
    data: dict[str, str],
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Единый разбор расписания (ночь/день) из словаря настроек с поддержкой старых *_HOUR."""
    return (
        _resolve_time_pair(data, "START_TIME", "START_HOUR", START_HOUR, fallback_on_error=True),
        _resolve_time_pair(data, "END_TIME", "END_HOUR", END_HOUR, fallback_on_error=True),
        _resolve_time_pair(data, "DAY_START_TIME", "DAY_START_HOUR", DAY_START_HOUR, fallback_on_error=True),
        _resolve_time_pair(data, "DAY_END_TIME", "DAY_END_HOUR", DAY_END_HOUR, fallback_on_error=True),
    )


def describe_schedule_gaps_hm(
    night_start: tuple[int, int],
    night_end: tuple[int, int],
    day_start: tuple[int, int],
    day_end: tuple[int, int],
) -> tuple[int, str]:
    """Считает, сколько минут из 1440 покрыто расписанием, и возвращает описание пауз."""
    ns_m = time_to_minutes(*night_start)
    ne_m = time_to_minutes(*night_end)
    ds_m = time_to_minutes(*day_start)
    de_m = time_to_minutes(*day_end)
    covered = [False] * 1440
    for t in range(1440):
        if is_in_time_window(t, ns_m, ne_m) or is_in_time_window(t, ds_m, de_m):
            covered[t] = True
    count_min = sum(covered)
    if count_min == 1440:
        return 1440, "Покрыто: 24/24 ч (пауз нет)"
    if count_min == 0:
        return 0, "Покрыто: 0/24 ч (автоответ в режиме «Авто» выключен)"

    cov_h, cov_m = divmod(count_min, 60)
    cov_str = f"{cov_h}/24 ч" if cov_m == 0 else f"{cov_h}ч {cov_m}м / 24ч"
    gaps: list[str] = []
    t = 0
    while t < 1440:
        if not covered[t]:
            g_start = t
            while t < 1440 and not covered[t]:
                t += 1
            end_mod = t % 1440
            gaps.append(
                f"{g_start // 60:02d}:{g_start % 60:02d}–{end_mod // 60:02d}:{end_mod % 60:02d}"
            )
        else:
            t += 1
    return count_min, f"Покрыто: {cov_str} · Пауза (без ИИ): {', '.join(gaps)}"


def load_custom_styles(styles_path: Path | None = None) -> dict[str, str]:
    """Загружает пользовательские стили ответа из custom_styles.json."""
    target = Path(styles_path) if styles_path is not None else CUSTOM_STYLES_PATH
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Не удалось прочитать %s: %s", target.name, exc)
        return {}
    if not isinstance(data, dict):
        return {}
    result: dict[str, str] = {}
    for name, prompt in data.items():
        if isinstance(name, str) and isinstance(prompt, str):
            clean_name = name.strip()
            clean_prompt = prompt.strip()[:MAX_SYSTEM_PROMPT_CHARS]
            if clean_name and clean_prompt and clean_name not in RESERVED_STYLE_NAMES:
                result[clean_name] = clean_prompt
    return result


def read_all_log_entries(log_path: Path | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """Читает записи из night_log.jsonl (новые сверху), пропуская битые строки."""
    target = Path(log_path) if log_path is not None else LOG_PATH
    if not target.exists():
        return []
    rows: list[dict[str, Any]] = []
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and item.get("type") != "owner_reset":
            rows.append(item)
    rows.reverse()
    return rows[: max(1, limit)]


def clear_log_entries(log_path: Path | None = None) -> None:
    """Очищает файл истории night_log.jsonl."""
    target = Path(log_path) if log_path is not None else LOG_PATH
    if target.exists():
        target.write_text("", encoding="utf-8")


def save_custom_style(name: str, prompt: str, styles_path: Path | None = None) -> dict[str, str]:
    """Создаёт или обновляет пользовательский стиль в custom_styles.json."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Введите название стиля.")
    if clean_name in RESERVED_STYLE_NAMES:
        raise ValueError(f"Название «{clean_name}» занято встроенным пресетом. Выберите другое имя.")
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Текст инструкции стиля не может быть пустым.")
    if len(clean_prompt) > MAX_SYSTEM_PROMPT_CHARS:
        raise ValueError(f"Инструкция слишком длинная (максимум {MAX_SYSTEM_PROMPT_CHARS} символов).")

    target = Path(styles_path) if styles_path is not None else CUSTOM_STYLES_PATH
    styles = load_custom_styles(target)
    styles[clean_name] = clean_prompt
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(styles, ensure_ascii=False, indent=2), encoding="utf-8")
    return styles


def delete_custom_style(name: str, styles_path: Path | None = None) -> dict[str, str]:
    """Удаляет пользовательский стиль из custom_styles.json."""
    target = Path(styles_path) if styles_path is not None else CUSTOM_STYLES_PATH
    styles = load_custom_styles(target)
    styles.pop((name or "").strip(), None)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(styles, ensure_ascii=False, indent=2), encoding="utf-8")
    return styles


def _resolve_time_pair(
    values: dict[str, str],
    time_key: str,
    hour_key: str,
    default_hour: int,
    *,
    fallback_on_error: bool = False,
) -> tuple[int, int]:
    raw_time = values.get(time_key, "").strip()
    raw_hour = values.get(hour_key, "").strip()
    try:
        if raw_time:
            return parse_time_hm(raw_time)
        if raw_hour:
            return parse_time_hm(raw_hour)
    except ValueError:
        if not fallback_on_error:
            raise
    return default_hour, 0


def save_env_file(values: dict[str, str], env_path: Path | None = None) -> Path:
    """Сохраняет настройки в .env (рядом со скриптом или .exe)."""
    target = Path(env_path) if env_path is not None else (BASE_DIR / ".env")
    provider = (values.get("AI_PROVIDER", DEFAULT_PROVIDER).strip().lower()) or DEFAULT_PROVIDER
    api_key = values.get("AI_API_KEY", "").strip() or values.get("GEMINI_API_KEY", "").strip()
    model = values.get("AI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    base_url = values.get("AI_BASE_URL", "").strip()
    encoded_prompt = encode_env_multiline(values.get("AI_SYSTEM_PROMPT", "")[:MAX_SYSTEM_PROMPT_CHARS])
    encoded_day_prompt = encode_env_multiline(values.get("AI_DAY_SYSTEM_PROMPT", "")[:MAX_SYSTEM_PROMPT_CHARS])
    ns_h, ns_m = _resolve_time_pair(values, "START_TIME", "START_HOUR", START_HOUR)
    ne_h, ne_m = _resolve_time_pair(values, "END_TIME", "END_HOUR", END_HOUR)
    ds_h, ds_m = _resolve_time_pair(values, "DAY_START_TIME", "DAY_START_HOUR", DAY_START_HOUR)
    de_h, de_m = _resolve_time_pair(values, "DAY_END_TIME", "DAY_END_HOUR", DAY_END_HOUR)
    lines = [
        "# Настройки Telegram-автоответчика NightTG",
        f"TG_API_ID={values.get('TG_API_ID', '').strip()}",
        f"TG_API_HASH={values.get('TG_API_HASH', '').strip()}",
        f"AI_PROVIDER={provider}",
        f"AI_API_KEY={api_key}",
        f"AI_MODEL={model}",
        f"AI_BASE_URL={base_url}",
        f"AI_SYSTEM_PROMPT={encoded_prompt}",
        f"WORK_MODE={parse_work_mode(values.get('WORK_MODE', DEFAULT_WORK_MODE))}",
        f"AI_DAY_SYSTEM_PROMPT={encoded_day_prompt}",
        f"CUSTOM_DNS={values.get('CUSTOM_DNS', '').strip()}",
        f"SKIP_IDS={values.get('SKIP_IDS', '').strip()}",
        f"START_TIME={format_hhmm(ns_h, ns_m)}",
        f"END_TIME={format_hhmm(ne_h, ne_m)}",
        f"DAY_START_TIME={format_hhmm(ds_h, ds_m)}",
        f"DAY_END_TIME={format_hhmm(de_h, de_m)}",
        f"DEBOUNCE_SEC={values.get('DEBOUNCE_SEC', str(DEBOUNCE_SEC)).strip() or DEBOUNCE_SEC}",
        f"OFFLINE_GRACE_SEC={values.get('OFFLINE_GRACE_SEC', str(OFFLINE_GRACE_SEC)).strip() or OFFLINE_GRACE_SEC}",
        f"MAX_REPLIES_PER_CHAT={values.get('MAX_REPLIES_PER_CHAT', str(MAX_REPLIES_PER_CHAT)).strip() or MAX_REPLIES_PER_CHAT}",
        "",
    ]
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def read_env_values(env_path: Path | None = None) -> dict[str, str]:
    """Читает настройки из .env (поддерживает миграцию со старых GEMINI_API_KEY и *_HOUR)."""
    target = Path(env_path) if env_path is not None else (BASE_DIR / ".env")
    defaults = {
        "TG_API_ID": "",
        "TG_API_HASH": "",
        "AI_PROVIDER": DEFAULT_PROVIDER,
        "AI_API_KEY": "",
        "AI_MODEL": DEFAULT_MODEL,
        "AI_BASE_URL": "",
        "AI_SYSTEM_PROMPT": "",
        "WORK_MODE": DEFAULT_WORK_MODE,
        "AI_DAY_SYSTEM_PROMPT": "",
        "CUSTOM_DNS": "",
        "SKIP_IDS": "",
        "START_TIME": START_TIME,
        "END_TIME": END_TIME,
        "DAY_START_TIME": DAY_START_TIME,
        "DAY_END_TIME": DAY_END_TIME,
        "DEBOUNCE_SEC": str(DEBOUNCE_SEC),
        "OFFLINE_GRACE_SEC": str(OFFLINE_GRACE_SEC),
        "MAX_REPLIES_PER_CHAT": str(MAX_REPLIES_PER_CHAT),
    }
    if not target.exists():
        return defaults
    legacy: dict[str, str] = {}
    legacy_keys = {"GEMINI_API_KEY", "START_HOUR", "END_HOUR", "DAY_START_HOUR", "DAY_END_HOUR"}
    seen: set[str] = set()
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        val = value.strip()
        if key in defaults:
            defaults[key] = val
            seen.add(key)
        elif key in legacy_keys:
            legacy[key] = val

    merged = dict(legacy)
    for k in seen:
        merged[k] = defaults[k]
    ns_hm, ne_hm, ds_hm, de_hm = read_schedule_hm(merged)
    defaults["START_TIME"] = format_hhmm(*ns_hm)
    defaults["END_TIME"] = format_hhmm(*ne_hm)
    defaults["DAY_START_TIME"] = format_hhmm(*ds_hm)
    defaults["DAY_END_TIME"] = format_hhmm(*de_hm)

    if not defaults["AI_API_KEY"] and legacy.get("GEMINI_API_KEY"):
        defaults["AI_API_KEY"] = legacy["GEMINI_API_KEY"]
    if not defaults["AI_PROVIDER"]:
        defaults["AI_PROVIDER"] = DEFAULT_PROVIDER
    if not defaults["AI_MODEL"]:
        defaults["AI_MODEL"] = DEFAULT_MODEL
    if defaults["AI_SYSTEM_PROMPT"]:
        defaults["AI_SYSTEM_PROMPT"] = decode_env_multiline(defaults["AI_SYSTEM_PROMPT"])[:MAX_SYSTEM_PROMPT_CHARS]
    if defaults["AI_DAY_SYSTEM_PROMPT"]:
        defaults["AI_DAY_SYSTEM_PROMPT"] = decode_env_multiline(defaults["AI_DAY_SYSTEM_PROMPT"])[:MAX_SYSTEM_PROMPT_CHARS]
    defaults["WORK_MODE"] = parse_work_mode(defaults.get("WORK_MODE", DEFAULT_WORK_MODE))
    return defaults


def _validate_ai_fields(provider: str, api_key: str, model: str, base_url: str) -> tuple[str, str, str, str]:
    prov = (provider or DEFAULT_PROVIDER).strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        raise RuntimeError(
            f"Неизвестный AI_PROVIDER={prov!r}. Доступно: {', '.join(SUPPORTED_PROVIDERS)}"
        )
    mdl = (model or (DEFAULT_MODEL if prov == "gemini" else "")).strip()
    if not mdl:
        raise RuntimeError("Укажите название модели в поле AI_MODEL (например, gpt-4o-mini).")
    url = (base_url or "").strip().rstrip("/")
    if prov == "openai_compatible":
        if not url or not url.startswith(("http://", "https://")):
            raise RuntimeError(
                "Для OpenAI-совместимого API укажите AI_BASE_URL (начинается с http:// или https://)."
            )
    elif prov == "anthropic" and not url:
        url = ANTHROPIC_DEFAULT_BASE_URL

    key = (api_key or "").strip()
    if prov == "openai_compatible" and is_local_url(url):
        pass  # Локальные Ollama / LM Studio работают без ключа
    elif _is_placeholder_key(key):
        hint = "из aistudio.google.com" if prov == "gemini" else "от выбранного провайдера"
        raise RuntimeError(f"Укажите реальный API-ключ ({hint}) в AI_API_KEY.")

    return prov, key, mdl, url


def _parse_time_env(time_key: str, hour_key: str, default_hour: int) -> tuple[int, int]:
    raw_t = os.getenv(time_key, "").strip()
    raw_h = os.getenv(hour_key, "").strip()
    try:
        if raw_t:
            return parse_time_hm(raw_t)
        if raw_h:
            return parse_time_hm(raw_h)
    except ValueError as exc:
        raise RuntimeError(f"{time_key}: {exc}") from exc
    return default_hour, 0


def load_config(env_path: Path | None = None) -> Config:
    try:
        from dotenv import load_dotenv
    except ImportError as exc:
        raise RuntimeError(
            "Не установлена библиотека python-dotenv. Выполните: pip install -r requirements.txt"
        ) from exc

    load_dotenv(dotenv_path=env_path or (BASE_DIR / ".env"), override=True)

    raw_api_id = os.getenv("TG_API_ID", "").strip()
    if not raw_api_id:
        raise RuntimeError("Не задана переменная TG_API_ID в .env")
    try:
        api_id = int(raw_api_id)
    except ValueError as exc:
        raise RuntimeError(f"TG_API_ID должен быть числом, получено: {raw_api_id!r}") from exc
    if api_id <= 0 or api_id == 12345678:
        raise RuntimeError("Замените TG_API_ID в .env на ваш реальный api_id с my.telegram.org")

    api_hash = os.getenv("TG_API_HASH", "").strip()
    if not api_hash or api_hash == "your_telegram_api_hash_here":
        raise RuntimeError("Укажите реальный TG_API_HASH в .env (с my.telegram.org)")

    raw_provider = os.getenv("AI_PROVIDER", DEFAULT_PROVIDER)
    raw_key = os.getenv("AI_API_KEY", "").strip()
    legacy_gemini = os.getenv("GEMINI_API_KEY", "").strip()
    if not raw_key and legacy_gemini and raw_provider.strip().lower() in ("", "gemini"):
        raw_key = legacy_gemini

    ai_provider, ai_key, ai_model, ai_base_url = _validate_ai_fields(
        raw_provider,
        raw_key,
        os.getenv("AI_MODEL", ""),
        os.getenv("AI_BASE_URL", ""),
    )

    try:
        skip_ids, skip_usernames = parse_skip_targets(os.getenv("SKIP_IDS", ""))
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    raw_dns = os.getenv("CUSTOM_DNS", "").strip()
    try:
        custom_dns.parse_dns_spec(raw_dns)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    system_prompt = normalize_system_prompt(decode_env_multiline(os.getenv("AI_SYSTEM_PROMPT", "")))
    day_system_prompt = normalize_system_prompt(
        decode_env_multiline(os.getenv("AI_DAY_SYSTEM_PROMPT", "")),
        default=DAY_SYSTEM_PROMPT,
    )
    work_mode = parse_work_mode(os.getenv("WORK_MODE", DEFAULT_WORK_MODE))
    start_hour, start_minute = _parse_time_env("START_TIME", "START_HOUR", START_HOUR)
    end_hour, end_minute = _parse_time_env("END_TIME", "END_HOUR", END_HOUR)
    day_start_hour, day_start_minute = _parse_time_env("DAY_START_TIME", "DAY_START_HOUR", DAY_START_HOUR)
    day_end_hour, day_end_minute = _parse_time_env("DAY_END_TIME", "DAY_END_HOUR", DAY_END_HOUR)
    debounce_sec = _parse_int_setting("DEBOUNCE_SEC", DEBOUNCE_SEC, 0, 300)
    offline_grace_sec = _parse_int_setting("OFFLINE_GRACE_SEC", OFFLINE_GRACE_SEC, 0, 3600)
    max_replies_per_chat = _parse_int_setting("MAX_REPLIES_PER_CHAT", MAX_REPLIES_PER_CHAT, 0, 50)
    return Config(
        tg_api_id=api_id,
        tg_api_hash=api_hash,
        ai_api_key=ai_key,
        skip_ids=skip_ids,
        skip_usernames=skip_usernames,
        ai_provider=ai_provider,
        ai_model=ai_model,
        ai_base_url=ai_base_url,
        custom_dns=raw_dns,
        system_prompt=system_prompt,
        day_system_prompt=day_system_prompt,
        work_mode=work_mode,
        start_hour=start_hour,
        end_hour=end_hour,
        day_start_hour=day_start_hour,
        day_end_hour=day_end_hour,
        start_minute=start_minute,
        end_minute=end_minute,
        day_start_minute=day_start_minute,
        day_end_minute=day_end_minute,
        debounce_sec=debounce_sec,
        offline_grace_sec=offline_grace_sec,
        max_replies_per_chat=max_replies_per_chat,
    )


def is_night(
    now_local: datetime,
    start_hour: int = START_HOUR,
    end_hour: int = END_HOUR,
    start_minute: int = 0,
    end_minute: int = 0,
) -> bool:
    """Проверяет, попадает ли локальное время в ночное окно [start, end)."""
    now_min = time_to_minutes(now_local.hour, now_local.minute)
    start_min = time_to_minutes(start_hour, start_minute)
    end_min = time_to_minutes(end_hour, end_minute)
    if start_min == end_min:
        return True
    return is_in_time_window(now_min, start_min, end_min)


def night_key(now_local: datetime, start_hour: int = START_HOUR, start_minute: int = 0) -> str:
    """Возвращает ключ ночи YYYY-MM-DD (до полуночи и после полуночи — одна ночь)."""
    now_min = time_to_minutes(now_local.hour, now_local.minute)
    start_min = time_to_minutes(start_hour, start_minute)
    day = now_local.date() if now_min >= start_min else now_local.date() - timedelta(days=1)
    return day.isoformat()


def day_key(now_local: datetime) -> str:
    """Возвращает ключ дневного периода (отдельно от ночного ключа)."""
    return f"day-{now_local.date().isoformat()}"


def default_now_local() -> datetime:
    return datetime.now().astimezone()


def default_now_utc() -> datetime:
    return datetime.now(timezone.utc)


_CONTEXT_ANTI_REPEAT_NOTE = (
    "\n\nКонтекст: ты уже отвечал этому собеседнику выше в этом же диалоге. "
    "НЕ повторяй дословно или перефразом свой предыдущий ответ — учитывай прошлые сообщения "
    "и отвечай естественно, по-новому, реагируя именно на новое сообщение."
)


def strip_ai_badge(text: str, badge: str = AI_BADGE) -> str:
    """Убирает хвостовую пометку (ai generated) перед передачей прошлого ответа в контекст ИИ."""
    cleaned = (text or "").strip()
    if cleaned.lower().endswith(badge.lower()):
        return cleaned[: -len(badge)].strip()
    return cleaned


def _trim_history(
    history: list[tuple[str, str]] | None,
    max_turns: int = MAX_CHAT_CONTEXT_TURNS,
    max_chars: int = MAX_CONTEXT_TURN_CHARS,
) -> list[tuple[str, str]]:
    if not history:
        return []
    out: list[tuple[str, str]] = []
    for user_msg, bot_reply in history[-max_turns:]:
        u = (user_msg or "").strip()[:max_chars]
        a = strip_ai_badge(bot_reply)[:max_chars]
        if u and a:
            out.append((u, a))
    return out


class HttpAIClient:
    """Универсальный HTTP-клиент для OpenAI-совместимых API и Anthropic Claude (без лишних SDK)."""

    def __init__(
        self,
        provider: str,
        api_key: str,
        base_url: str,
        timeout_sec: float = 25.0,
        session: Any = None,
    ) -> None:
        self.provider = provider
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._session = session

    def _post_json(self, url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        if self._session is not None:
            resp = self._session.post(url, headers=headers, json=payload, timeout=self.timeout_sec)
        else:
            import requests

            resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout_sec)

        if resp.status_code >= 400:
            body = (getattr(resp, "text", "") or "")[:240].replace("\n", " ")
            raise RuntimeError(f"HTTP {resp.status_code}: {body}")
        return resp.json()

    def generate(
        self,
        message: str,
        *,
        model: str,
        system_prompt: str = SYSTEM_PROMPT,
        max_tokens: int = 180,
        history: list[tuple[str, str]] | None = None,
    ) -> str:
        turns = _trim_history(history)
        effective_prompt = (system_prompt + _CONTEXT_ANTI_REPEAT_NOTE) if (turns and system_prompt) else system_prompt
        if self.provider == "openai_compatible":
            url = f"{self.base_url}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            messages: list[dict[str, str]] = []
            if effective_prompt:
                messages.append({"role": "system", "content": effective_prompt})
            for prev_user, prev_assistant in turns:
                messages.append({"role": "user", "content": prev_user})
                messages.append({"role": "assistant", "content": prev_assistant})
            messages.append({"role": "user", "content": message})
            payload: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": 0.55 if turns else 0.4,
            }
            data = self._post_json(url, headers, payload)
            choices = data.get("choices") or []
            if not choices:
                return ""
            content = (choices[0].get("message") or {}).get("content", "")
            if isinstance(content, list):
                return "".join(
                    str(part.get("text", "")) for part in content if isinstance(part, dict)
                ).strip()
            return str(content or "").strip()

        if self.provider == "anthropic":
            base = self.base_url or ANTHROPIC_DEFAULT_BASE_URL
            url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
            headers = {
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": ANTHROPIC_VERSION,
            }
            messages = []
            for prev_user, prev_assistant in turns:
                messages.append({"role": "user", "content": prev_user})
                messages.append({"role": "assistant", "content": prev_assistant})
            messages.append({"role": "user", "content": message})
            payload = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
            }
            if effective_prompt:
                payload["system"] = effective_prompt
            data = self._post_json(url, headers, payload)
            blocks = data.get("content") or []
            return "".join(
                str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
            ).strip()

        raise RuntimeError(f"Неподдерживаемый HTTP-провайдер: {self.provider!r}")


def build_ai_client(provider: str, api_key: str, base_url: str, model: str) -> tuple[Any, str, str]:
    """Создаёт клиента выбранной нейросети и возвращает (client, provider, model)."""
    prov, key, mdl, url = _validate_ai_fields(provider, api_key, model, base_url)
    if prov == "gemini":
        try:
            from google import genai
        except ImportError as exc:
            raise RuntimeError(
                "Не установлена библиотека google-genai. Выполните: pip install -r requirements.txt"
            ) from exc
        return genai.Client(api_key=key), prov, mdl
    return HttpAIClient(provider=prov, api_key=key, base_url=url), prov, mdl


def build_ai_client_from_values(values: dict[str, str]) -> tuple[Any, str, str]:
    """Удобная обёртка для GUI: собирает клиента прямо из словаря настроек."""
    provider = values.get("AI_PROVIDER", DEFAULT_PROVIDER)
    api_key = values.get("AI_API_KEY", "").strip()
    if not api_key and provider.strip().lower() in ("", "gemini"):
        api_key = values.get("GEMINI_API_KEY", "").strip()
    return build_ai_client(
        provider=provider,
        api_key=api_key,
        base_url=values.get("AI_BASE_URL", ""),
        model=values.get("AI_MODEL", ""),
    )


_REFUSAL_MARKERS = (
    "извините, я не могу",
    "к сожалению, я не могу",
    "я не могу на это ответить",
    "не могу помочь с этим",
    "i'm sorry, i can't",
    "i cannot answer that",
    "i cannot fulfill",
)


def _replace_if_refusal(text: str, system_prompt: str) -> str:
    low = (text or "").strip().lower()
    if not low or not any(marker in low for marker in _REFUSAL_MARKERS):
        return text
    prompt_low = (system_prompt or "").lower()
    is_day = "днём" in prompt_low or "дневн" in prompt_low or "занят" in prompt_low or "освобод" in prompt_low
    if "дворецк" in prompt_low or "величеств" in prompt_low or "слуга" in prompt_low:
        return (
            "Мой хозяин сейчас занят важными делами, его величество ответит, как только освободится."
            if is_day
            else "Мой хозяин сейчас спит, его величество ответит только утром."
        )
    return DAY_FALLBACK_REPLY if is_day else FALLBACK_REPLY


def generate_reply_sync(
    ai_client: Any,
    message_batch: str,
    model: str = DEFAULT_MODEL,
    max_input_chars: int = MAX_INPUT_CHARS,
    system_prompt: str = SYSTEM_PROMPT,
    history: list[tuple[str, str]] | None = None,
) -> str:
    """Вызывает выбранную нейросеть (Gemini SDK или OpenAI-compatible/Anthropic HTTP)."""
    trimmed = message_batch[:max_input_chars]
    turns = _trim_history(history)
    if isinstance(ai_client, HttpAIClient):
        text = ai_client.generate(trimmed, model=model, system_prompt=system_prompt, history=turns)
        if not text:
            return FALLBACK_REPLY
        return append_ai_badge(_replace_if_refusal(text, system_prompt))

    effective_prompt = (system_prompt + _CONTEXT_ANTI_REPEAT_NOTE) if (turns and system_prompt) else system_prompt
    if turns:
        lines = ["Предыдущие сообщения в этом диалоге:"]
        for prev_user, prev_assistant in turns:
            lines.append(f"Собеседник: {prev_user}")
            lines.append(f"Ты уже ответил: {prev_assistant}")
        lines.append(f"Новое сообщение собеседника: {trimmed}")
        gemini_input = "\n".join(lines)
    else:
        gemini_input = trimmed

    interaction = ai_client.interactions.create(
        model=model,
        system_instruction=effective_prompt,
        input=gemini_input,
        store=False,
    )
    text = (getattr(interaction, "output_text", None) or "").strip()
    if not text:
        return FALLBACK_REPLY
    return append_ai_badge(_replace_if_refusal(text, system_prompt))


def _format_sender_name(sender: Any) -> tuple[str, str]:
    first = (getattr(sender, "first_name", None) or "").strip()
    last = (getattr(sender, "last_name", None) or "").strip()
    full_name = " ".join(part for part in (first, last) if part) or str(sender.id)
    raw_username = (getattr(sender, "username", None) or "").strip()
    username = f"@{raw_username}" if raw_username else ""
    return full_name, username


def _reply_label(item: dict[str, Any]) -> str:
    kind = item.get("reply_kind")
    if kind == "ai":
        return "ответил ИИ"
    if kind == "media":
        return "шаблон (медиа)"
    if kind == "fallback":
        return "резервный шаблон"
    if item.get("replied"):
        return "ответил ИИ"
    return "без автоответа"


class NightResponder:
    """Основной обработчик событий Telegram с жёсткими локальными фильтрами до вызова LLM."""

    def __init__(
        self,
        tg_client: Any,
        ai_client: Any,
        skip_ids: frozenset[int] = frozenset(),
        skip_usernames: frozenset[str] = frozenset(),
        log_path: Path = LOG_PATH,
        start_hour: int = START_HOUR,
        end_hour: int = END_HOUR,
        debounce_sec: float = DEBOUNCE_SEC,
        offline_grace_sec: float = OFFLINE_GRACE_SEC,
        max_replies_per_chat: int = MAX_REPLIES_PER_CHAT,
        max_input_chars: int = MAX_INPUT_CHARS,
        model: str = DEFAULT_MODEL,
        system_prompt: str = SYSTEM_PROMPT,
        day_system_prompt: str = DAY_SYSTEM_PROMPT,
        work_mode: str = DEFAULT_WORK_MODE,
        day_start_hour: int = DAY_START_HOUR,
        day_end_hour: int = DAY_END_HOUR,
        start_minute: int = 0,
        end_minute: int = 0,
        day_start_minute: int = 0,
        day_end_minute: int = 0,
        now_local_fn: Callable[[], datetime] = default_now_local,
        now_utc_fn: Callable[[], datetime] = default_now_utc,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        status_online_cls: type | None = UserStatusOnline,
        status_offline_cls: type | None = UserStatusOffline,
        update_status_cls: Any = UpdateStatusRequest,
    ) -> None:
        self.tg = tg_client
        self.ai = ai_client
        self.skip_ids = frozenset(skip_ids)
        self.skip_usernames = frozenset(
            u.strip().lstrip("@").lower() for u in skip_usernames if u and u.strip()
        )
        self.log_path = Path(log_path)
        self.start_hour = start_hour
        self.end_hour = end_hour
        self.debounce_sec = debounce_sec
        self.offline_grace_sec = offline_grace_sec
        self.max_replies_per_chat = max(0, int(max_replies_per_chat))
        self.max_input_chars = max_input_chars
        self.model = model
        self.system_prompt = normalize_system_prompt(system_prompt)
        self.day_system_prompt = normalize_system_prompt(day_system_prompt, default=DAY_SYSTEM_PROMPT)
        self.work_mode = parse_work_mode(work_mode)
        self.day_start_hour = day_start_hour
        self.day_end_hour = day_end_hour
        self.start_minute = start_minute
        self.end_minute = end_minute
        self.day_start_minute = day_start_minute
        self.day_end_minute = day_end_minute
        self._now_local = now_local_fn
        self._now_utc = now_utc_fn
        self._sleep = sleep_fn
        self._status_online_cls = status_online_cls
        self._status_offline_cls = status_offline_cls
        self._update_status_cls = update_status_cls

        self.my_id: int = 0
        self.buffers: dict[int, list[tuple[bool, str]]] = {}
        self.timers: dict[int, asyncio.Task[None]] = {}
        self.replied_tonight: set[tuple[str, int]] = set()
        self.reply_counts: dict[tuple[str, int], int] = {}
        self.chat_history: dict[tuple[str, int], list[tuple[str, str]]] = {}
        self._bot_sending_to: dict[int, int] = {}
        self._bot_sent_ids: set[int] = set()
        self._report_reschedule: asyncio.Event | None = None
        self._report_loop: asyncio.AbstractEventLoop | None = None
        self.last_report_night: str | None = None
        self.stats: dict[str, int] = {
            "ai_replies": 0,
            "media_replies": 0,
            "fallback_replies": 0,
            "skipped": 0,
            "logged_only": 0,
        }

    def _read_log_entries(self, target_night: str) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for raw_line in self.log_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Пропущена повреждённая строка в %s", self.log_path.name)
                continue
            if item.get("night") == target_night:
                rows.append(item)
        return rows

    def log_entry(self, entry: dict[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        try:
            if self.log_path.stat().st_size > MAX_LOG_FILE_BYTES:
                tail = self.log_path.read_text(encoding="utf-8").splitlines()[-MAX_LOG_KEEP_LINES:]
                tmp = self.log_path.with_suffix(".jsonl.tmp")
                tmp.write_text("\n".join(tail) + "\n", encoding="utf-8")
                tmp.replace(self.log_path)
        except OSError as exc:
            logger.warning("Не удалось подрезать %s: %s", self.log_path.name, exc)

    def _can_reply_in_period(self, period_key: str, sender_id: int) -> bool:
        if self.max_replies_per_chat <= 0:
            return True
        return self.reply_counts.get((period_key, sender_id), 0) < self.max_replies_per_chat

    def _record_chat_turn(self, period_key: str, sender_id: int, incoming: str, replied: str) -> None:
        key = (period_key, sender_id)
        turns = self.chat_history.setdefault(key, [])
        turns.append(((incoming or "").strip(), (replied or "").strip()))
        if len(turns) > MAX_CHAT_CONTEXT_TURNS:
            del turns[:-MAX_CHAT_CONTEXT_TURNS]

    def restore_replied_state(self, current_night: str) -> None:
        """Восстанавливает счётчики и контекст уже получивших ответ (с учётом личных ответов владельца)."""
        for item in self._read_log_entries(current_night):
            sid = item.get("sender_id")
            if not isinstance(sid, int):
                continue
            key = (current_night, sid)
            if item.get("type") == "owner_reset":
                self.replied_tonight.discard(key)
                self.reply_counts.pop(key, None)
                self.chat_history.pop(key, None)
            elif item.get("replied"):
                self.replied_tonight.add(key)
                self.reply_counts[key] = self.reply_counts.get(key, 0) + 1
                self._record_chat_turn(
                    current_night,
                    sid,
                    str(item.get("text") or ""),
                    str(item.get("replied") or ""),
                )

    def reset_reply_limit_for_peer(self, peer_id: int, *, log_reset: bool = True) -> bool:
        """Сбрасывает лимит автоответа и контекст чата после личного ответа владельца."""
        removed = list(
            {key for key in self.replied_tonight if key[1] == peer_id}
            | {key for key in self.reply_counts if key[1] == peer_id}
            | {key for key in self.chat_history if key[1] == peer_id}
        )
        if not removed:
            return False
        now_local = self._now_local()
        for key in removed:
            self.replied_tonight.discard(key)
            self.reply_counts.pop(key, None)
            self.chat_history.pop(key, None)
            if log_reset:
                self.log_entry(
                    {
                        "night": key[0],
                        "type": "owner_reset",
                        "time": now_local.strftime("%H:%M"),
                        "sender_id": peer_id,
                    }
                )
        logger.info("[reset] Личный ответ владельца в чат %s — лимит автоответа сброшен", peer_id)
        return True

    def _is_user_online(self, user: Any) -> bool:
        st = getattr(user, "status", None)
        return self._status_online_cls is not None and isinstance(st, self._status_online_cls)

    async def set_offline(self) -> None:
        if self._update_status_cls is None:
            return
        try:
            await self.tg(self._update_status_cls(offline=True))
        except Exception as exc:
            logger.warning("Не удалось сбросить статус в offline: %s", exc)

    async def is_self_offline(self) -> tuple[bool, str]:
        if self._status_online_cls is None or self._status_offline_cls is None:
            return False, "status_classes_missing"

        me = await self.tg.get_me()
        st = getattr(me, "status", None)

        if isinstance(st, self._status_online_cls):
            return False, "online"

        if isinstance(st, self._status_offline_cls):
            was_online = getattr(st, "was_online", None)
            if was_online is None:
                return False, "offline_unknown_time"
            if was_online.tzinfo is None:
                was_online = was_online.replace(tzinfo=timezone.utc)
            age_sec = (self._now_utc() - was_online).total_seconds()
            if age_sec < self.offline_grace_sec:
                return False, f"recent_{int(max(0, age_sec))}s"
            return True, f"offline_{int(age_sec)}s"

        return False, type(st).__name__

    def active_period_and_key(self, now_local: datetime) -> tuple[str | None, str]:
        """Возвращает ('night', YYYY-MM-DD), ('day', 'day-YYYY-MM-DD') или (None, '').

        - WORK_MODE='night': принудительно ночной режим;
        - WORK_MODE='day': принудительно дневной режим;
        - WORK_MODE='auto': по расписанию (START_HOUR..END_HOUR для ночи и
          DAY_START_HOUR..DAY_END_HOUR для дня; в пропусках между окнами — тишина, 0 токенов).
        """
        if self.work_mode == "night":
            return "night", night_key(now_local, self.start_hour, self.start_minute)
        if self.work_mode == "day":
            return "day", day_key(now_local)
        now_min = time_to_minutes(now_local.hour, now_local.minute)
        if is_in_time_window(
            now_min,
            time_to_minutes(self.start_hour, self.start_minute),
            time_to_minutes(self.end_hour, self.end_minute),
        ):
            return "night", night_key(now_local, self.start_hour, self.start_minute)
        if is_in_time_window(
            now_min,
            time_to_minutes(self.day_start_hour, self.day_start_minute),
            time_to_minutes(self.day_end_hour, self.day_end_minute),
        ):
            return "day", day_key(now_local)
        return None, ""

    def _period_defaults(self, period: str) -> tuple[str, str, str]:
        if period == "day":
            return self.day_system_prompt, DAY_MEDIA_REPLY, DAY_FALLBACK_REPLY
        return self.system_prompt, MEDIA_REPLY, FALLBACK_REPLY

    async def _generate_ai_reply(
        self,
        payload: str,
        *,
        period: str = "night",
        history: list[tuple[str, str]] | None = None,
    ) -> tuple[str, str]:
        trimmed = payload[: self.max_input_chars]
        prompt, _media, fallback = self._period_defaults(period)
        try:
            text = await asyncio.to_thread(
                generate_reply_sync,
                self.ai,
                trimmed,
                self.model,
                self.max_input_chars,
                prompt,
                history,
            )
            if not text or text == FALLBACK_REPLY:
                return fallback, "fallback"
            return text, "ai"
        except Exception as exc:
            logger.warning("Ошибка ИИ API (%s), используется резервный ответ: %s", self.model, exc)
            return fallback, "fallback"

    async def get_status_snapshot(self) -> dict[str, Any]:
        """Возвращает подробную диагностику аккаунта и статуса сети (0 токенов)."""
        me = await self.tg.get_me()
        name, username = _format_sender_name(me)
        st = getattr(me, "status", None)

        status_kind = "hidden"
        offline_age_sec: int | None = None
        offline_eligible = False

        if self._status_online_cls is not None and isinstance(st, self._status_online_cls):
            status_kind = "online"
            status_label = "В СЕТИ (ONLINE) — автоответ НЕ сработает"
        elif self._status_offline_cls is not None and isinstance(st, self._status_offline_cls):
            was_online = getattr(st, "was_online", None)
            if was_online is not None:
                if was_online.tzinfo is None:
                    was_online = was_online.replace(tzinfo=timezone.utc)
                offline_age_sec = int(max(0, (self._now_utc() - was_online).total_seconds()))
                status_kind = "offline"
                if offline_age_sec >= self.offline_grace_sec:
                    offline_eligible = True
                    status_label = (
                        f"ОФЛАЙН ({offline_age_sec} сек >= {int(self.offline_grace_sec)} сек) "
                        "— готов отвечать"
                    )
                else:
                    left = int(self.offline_grace_sec - offline_age_sec)
                    status_label = (
                        f"НЕДАВНО В СЕТИ ({offline_age_sec} сек назад, ждём ещё {left} сек) "
                        "— пропустит"
                    )
            else:
                status_label = "ОФЛАЙН (время неизвестно) — безопасный пропуск"
        else:
            status_label = f"СКРЫТ / НЕИЗВЕСТНО ({type(st).__name__}) — безопасный пропуск"

        now_local = self._now_local()
        period, _pkey = self.active_period_and_key(now_local)
        return {
            "connected": True,
            "user_id": me.id,
            "name": name,
            "username": username,
            "status_kind": status_kind,
            "status_raw": type(st).__name__,
            "offline_age_sec": offline_age_sec,
            "offline_eligible": offline_eligible,
            "status_label": status_label,
            "in_night_window": is_night(
                now_local, self.start_hour, self.end_hour, self.start_minute, self.end_minute
            ),
            "active_period": period,
            "local_time": now_local.strftime("%H:%M:%S"),
        }

    def _is_sender_skipped(self, sender_id: int | None, username: str = "") -> str | None:
        if sender_id is not None and sender_id in self.skip_ids:
            return f"ID {sender_id} в SKIP_IDS"
        clean_u = (username or "").strip().lstrip("@").lower()
        if clean_u and clean_u in self.skip_usernames:
            return f"@{clean_u} в SKIP_IDS"
        return None

    async def dry_run_check(
        self,
        text: str,
        *,
        sender_id: int | None = None,
        sender_username: str = "",
        is_bot: bool = False,
        is_private: bool = True,
        check_ai: bool = False,
    ) -> dict[str, Any]:
        """Сухой тест всех фильтров без отправки сообщения, mark_read и записи в лог."""
        if not is_private:
            return {"would_reply": False, "reason": "не личное сообщение (группа/канал)", "reply_preview": None, "llm_called": False}
        if is_bot:
            return {"would_reply": False, "reason": "отправитель — бот", "reply_preview": None, "llm_called": False}
        if sender_id is not None and sender_id == self.my_id:
            return {"would_reply": False, "reason": "собственное сообщение", "reply_preview": None, "llm_called": False}
        skip_reason = self._is_sender_skipped(sender_id, sender_username)
        if skip_reason is not None:
            return {"would_reply": False, "reason": skip_reason, "reply_preview": None, "llm_called": False}

        now_local = self._now_local()
        period, pkey = self.active_period_and_key(now_local)
        if period is None:
            night_rng = f"{format_hhmm(self.start_hour, self.start_minute)}–{format_hhmm(self.end_hour, self.end_minute)}"
            day_rng = f"{format_hhmm(self.day_start_hour, self.day_start_minute)}–{format_hhmm(self.day_end_hour, self.day_end_minute)}"
            reason = f"пауза по расписанию (ночь {night_rng}, день {day_rng}, сейчас {now_local.strftime('%H:%M')})"
            return {
                "would_reply": False,
                "reason": reason,
                "reply_preview": None,
                "llm_called": False,
            }

        offline, reason = await self.is_self_offline()
        if not offline:
            return {"would_reply": False, "reason": f"статус владельца: {reason}", "reply_preview": None, "llm_called": False}

        period_label = "дневной («занят»)" if period == "day" else "ночной"
        if sender_id is not None and not self._can_reply_in_period(pkey, sender_id):
            cnt = self.reply_counts.get((pkey, sender_id), 0)
            already_msg = (
                f"достигнут лимит ответов на этот чат ({cnt}/{self.max_replies_per_chat})"
                if self.max_replies_per_chat > 1
                else (
                    "сегодня днём этому отправителю уже отвечали"
                    if period == "day"
                    else "этой ночью этому отправителю уже отвечали"
                )
            )
            return {"would_reply": False, "reason": already_msg, "reply_preview": None, "llm_called": False}

        _prompt, media_reply, _fallback = self._period_defaults(period)
        cleaned = (text or "").strip()
        if not cleaned:
            return {
                "would_reply": True,
                "reason": f"медиа/голосовое, режим: {period_label} (без ИИ, шаблон)",
                "reply_preview": media_reply,
                "llm_called": False,
            }

        if not check_ai:
            return {
                "would_reply": True,
                "reason": f"прошёл все фильтры, режим: {period_label}; будет 1 запрос к {self.model} (обрезка до {self.max_input_chars} симв.)",
                "reply_preview": f"[LLM не вызывался] ввод: {cleaned[:self.max_input_chars]!r}",
                "llm_called": False,
            }

        reply_text, reply_kind = await self._generate_ai_reply(
            cleaned,
            period=period,
            history=self.chat_history.get((pkey, sender_id)) if sender_id is not None else None,
        )
        return {
            "would_reply": True,
            "reason": f"прошёл все фильтры; режим: {period_label}, ответ: {reply_kind}",
            "reply_preview": reply_text,
            "llm_called": True,
        }

    async def process_sender(self, sender_id: int, display_name: str, username: str) -> None:
        current_task = asyncio.current_task()
        try:
            await self._sleep(self.debounce_sec)
        except asyncio.CancelledError:
            return

        if current_task is not None and self.timers.get(sender_id) is current_task:
            self.timers.pop(sender_id, None)

        items = self.buffers.pop(sender_id, [])
        if not items:
            return

        now_local = self._now_local()
        period, pkey = self.active_period_and_key(now_local)
        if period is None:
            self.stats["skipped"] += 1
            logger.info("[skip] %s: вне активного окна", display_name)
            return

        offline, reason = await self.is_self_offline()
        if not offline:
            self.stats["skipped"] += 1
            logger.info("[skip] %s: статус владельца %s", display_name, reason)
            return

        _prompt, media_reply, _fallback = self._period_defaults(period)
        combined_text = " / ".join(text for _, text in items)
        real_texts = [text for is_text, text in items if is_text]
        can_reply = self._can_reply_in_period(pkey, sender_id)

        replied_text: str | None = None
        reply_kind: str | None = None

        if can_reply:
            if not real_texts:
                replied_text = media_reply
                reply_kind = "media"
            else:
                ai_input = " / ".join(real_texts)[: self.max_input_chars]
                prior_turns = self.chat_history.get((pkey, sender_id))
                replied_text, reply_kind = await self._generate_ai_reply(
                    ai_input, period=period, history=prior_turns
                )

            self._bot_sending_to[sender_id] = self._bot_sending_to.get(sender_id, 0) + 1
            try:
                sent_msg = await self.tg.send_message(sender_id, replied_text)
                sent_id = getattr(sent_msg, "id", None)
                if isinstance(sent_id, int):
                    if len(self._bot_sent_ids) > 500:
                        self._bot_sent_ids.clear()
                    self._bot_sent_ids.add(sent_id)
            finally:
                left = self._bot_sending_to.get(sender_id, 1) - 1
                if left <= 0:
                    self._bot_sending_to.pop(sender_id, None)
                else:
                    self._bot_sending_to[sender_id] = left
            await self.set_offline()
            key = (pkey, sender_id)
            self.replied_tonight.add(key)
            self.reply_counts[key] = self.reply_counts.get(key, 0) + 1
            self._record_chat_turn(pkey, sender_id, combined_text, replied_text)
            stat_key = {
                "ai": "ai_replies",
                "media": "media_replies",
                "fallback": "fallback_replies",
            }.get(reply_kind, "ai_replies")
            self.stats[stat_key] += 1
            logger.info(
                "[replied:%s:%s #%d] %s (%s)",
                period,
                reply_kind,
                self.reply_counts[key],
                display_name,
                sender_id,
            )
        else:
            self.stats["logged_only"] += 1
            logger.info(
                "[log_only:%s] %s: достигнут лимит ответов (%d)",
                period,
                display_name,
                self.max_replies_per_chat,
            )

        self.log_entry(
            {
                "night": pkey,
                "period": period,
                "time": now_local.strftime("%H:%M"),
                "sender_id": sender_id,
                "name": display_name,
                "username": username,
                "text": combined_text[:MAX_LOG_TEXT_CHARS],
                "replied": replied_text,
                "reply_kind": reply_kind,
            }
        )

    def _extract_outgoing_peer_id(self, event: Any) -> int | None:
        cid = getattr(event, "chat_id", None)
        if isinstance(cid, int):
            return cid
        msg = getattr(event, "message", None)
        peer = getattr(msg, "peer_id", None) if msg is not None else None
        uid = getattr(peer, "user_id", None) if peer is not None else None
        if isinstance(uid, int):
            return uid
        return None

    async def on_message(self, event: Any) -> None:
        if (
            not getattr(event, "is_private", False)
            or getattr(event, "is_group", False)
            or getattr(event, "is_channel", False)
        ):
            return

        if getattr(event, "out", False):
            peer_id = self._extract_outgoing_peer_id(event)
            if peer_id is None or peer_id == self.my_id:
                return
            msg_id = getattr(event, "id", None)
            if not isinstance(msg_id, int):
                msg_obj = getattr(event, "message", None)
                msg_id = getattr(msg_obj, "id", None) if msg_obj is not None else None
            if isinstance(msg_id, int) and msg_id in self._bot_sent_ids:
                return
            if self._bot_sending_to.get(peer_id, 0) > 0:
                return
            self.reset_reply_limit_for_peer(peer_id)
            return

        now_local = self._now_local()
        period, _pkey = self.active_period_and_key(now_local)
        if period is None:
            return

        sender = await event.get_sender()
        if (
            sender is None
            or getattr(sender, "bot", False)
            or sender.id == self.my_id
            or self._is_sender_skipped(sender.id, getattr(sender, "username", "") or "") is not None
        ):
            return

        raw_text = (getattr(event, "raw_text", None) or "").strip()
        if raw_text:
            item = (True, raw_text)
        else:
            item = (False, MEDIA_PLACEHOLDER)

        display_name, username = _format_sender_name(sender)
        self.buffers.setdefault(sender.id, []).append(item)

        old_task = self.timers.pop(sender.id, None)
        if old_task is not None and not old_task.done():
            old_task.cancel()

        self.timers[sender.id] = asyncio.create_task(
            self.process_sender(sender.id, display_name, username)
        )

    def build_morning_report(self, done_night: str) -> str:
        rows = [r for r in self._read_log_entries(done_night) if r.get("type") != "owner_reset"]
        if not rows:
            return f"Ночной отчёт ({done_night}): пока тебя не было, никто не писал."

        lines = [f"Ночной отчёт ({done_night}), записей: {len(rows)}"]
        for row in rows:
            who = f"{row.get('name', row.get('sender_id', 'unknown'))} {row.get('username', '')}".strip()
            snippet = (row.get("text") or "").replace("\n", " ")[:80]
            label = _reply_label(row)
            lines.append(f"• {row.get('time', '--:--')} — {who}: «{snippet}» ({label})")
        return "\n".join(lines)

    async def send_morning_report(self, done_night: str) -> bool:
        if self.last_report_night == done_night:
            return False
        was_online = False
        try:
            was_online = self._is_user_online(await self.tg.get_me())
        except Exception:
            was_online = False
        report = self.build_morning_report(done_night)
        await self.tg.send_message("me", report)
        if not was_online:
            await self.set_offline()
        self.replied_tonight = {
            key for key in self.replied_tonight if key[0] != done_night
        }
        self.reply_counts = {
            key: val for key, val in self.reply_counts.items() if key[0] != done_night
        }
        self.chat_history = {
            key: val for key, val in self.chat_history.items() if key[0] != done_night
        }
        self.last_report_night = done_night
        logger.info("Утренний отчёт за %s отправлен в Избранное ('me')", done_night)
        return True

    def seconds_until_next_report(self, now_local: datetime) -> tuple[float, str]:
        target = now_local.replace(hour=self.end_hour, minute=self.end_minute, second=5, microsecond=0)
        if target <= now_local:
            target += timedelta(days=1)
        done_night = (target.date() - timedelta(days=1)).isoformat()
        return max(0.0, (target - now_local).total_seconds()), done_night

    def reschedule_morning_report(self) -> None:
        """Будит morning_report_loop при изменении END_TIME (потокобезопасно)."""
        ev = self._report_reschedule
        loop = self._report_loop
        if ev is not None and loop is not None and loop.is_running():
            loop.call_soon_threadsafe(ev.set)

    async def morning_report_loop(self, max_iterations: int | None = None) -> None:
        self._report_loop = asyncio.get_running_loop()
        if self._report_reschedule is None:
            self._report_reschedule = asyncio.Event()
        iteration = 0
        while max_iterations is None or iteration < max_iterations:
            self._report_reschedule.clear()
            now_local = self._now_local()
            delay, done_night = self.seconds_until_next_report(now_local)
            sleep_task = asyncio.create_task(self._sleep(delay))
            wake_task = asyncio.create_task(self._report_reschedule.wait())
            done, pending = await asyncio.wait(
                {sleep_task, wake_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if wake_task in done and sleep_task not in done:
                continue
            try:
                await self.send_morning_report(done_night)
            except Exception as exc:
                logger.exception("Ошибка отправки утреннего отчёта за %s: %s", done_night, exc)
            iteration += 1

    async def start(self, auth_callbacks: AuthCallbacks | None = None) -> None:
        if auth_callbacks is not None:
            await self.tg.start(
                phone=auth_callbacks.phone,
                code_callback=auth_callbacks.code_callback,
                password=auth_callbacks.password,
            )
        else:
            await self.tg.start()
        me = await self.tg.get_me()
        self.my_id = me.id
        if not self._is_user_online(me):
            await self.set_offline()

        now_local = self._now_local()
        self.restore_replied_state(night_key(now_local, self.start_hour, self.start_minute))
        self.restore_replied_state(day_key(now_local))
        offline, reason = await self.is_self_offline()
        logger.info(
            "Запущено как %s (id=%s), status=%s, offline=%s, skip_ids=%d, skip_usernames=%d",
            getattr(me, "first_name", "user"),
            self.my_id,
            reason,
            offline,
            len(self.skip_ids),
            len(self.skip_usernames),
        )


async def run_app(
    config: Config | None = None,
    *,
    auth_callbacks: AuthCallbacks | None = None,
    stop_event: asyncio.Event | None = None,
    on_ready: Callable[[NightResponder, Any], None] | None = None,
    configure_logs: bool = True,
) -> None:
    if configure_logs:
        configure_logging()
    cfg = config or load_config()
    applied_dns = custom_dns.apply_custom_dns(cfg.custom_dns)
    if applied_dns:
        logger.info("Включён пользовательский DNS: %s", applied_dns)

    try:
        from telethon import TelegramClient, events
    except ImportError as exc:
        raise RuntimeError(
            "Не установлена библиотека telethon. Выполните: pip install -r requirements.txt"
        ) from exc

    ai_client, _prov, model = build_ai_client(
        provider=cfg.ai_provider,
        api_key=cfg.ai_api_key,
        base_url=cfg.ai_base_url,
        model=cfg.ai_model,
    )
    tg_client = TelegramClient(str(SESSION_PATH), cfg.tg_api_id, cfg.tg_api_hash)
    responder = NightResponder(
        tg_client=tg_client,
        ai_client=ai_client,
        skip_ids=cfg.skip_ids,
        skip_usernames=cfg.skip_usernames,
        start_hour=cfg.start_hour,
        end_hour=cfg.end_hour,
        debounce_sec=cfg.debounce_sec,
        offline_grace_sec=cfg.offline_grace_sec,
        max_replies_per_chat=cfg.max_replies_per_chat,
        model=model,
        system_prompt=cfg.system_prompt,
        day_system_prompt=cfg.day_system_prompt,
        work_mode=cfg.work_mode,
        day_start_hour=cfg.day_start_hour,
        day_end_hour=cfg.day_end_hour,
        start_minute=cfg.start_minute,
        end_minute=cfg.end_minute,
        day_start_minute=cfg.day_start_minute,
        day_end_minute=cfg.day_end_minute,
    )

    @tg_client.on(events.NewMessage())
    async def _handler(event: Any) -> None:
        await responder.on_message(event)

    await responder.start(auth_callbacks=auth_callbacks)
    if on_ready is not None:
        on_ready(responder, tg_client)

    report_task = asyncio.create_task(responder.morning_report_loop())
    wait_task: asyncio.Task[Any] | None = None
    try:
        if stop_event is None:
            await tg_client.run_until_disconnected()
        else:
            disconnect_task = asyncio.create_task(tg_client.run_until_disconnected())
            wait_task = asyncio.create_task(stop_event.wait())
            done, pending_tasks = await asyncio.wait(
                {disconnect_task, wait_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending_tasks:
                task.cancel()
            await asyncio.gather(*pending_tasks, return_exceptions=True)
            if stop_event.is_set() and tg_client.is_connected():
                await tg_client.disconnect()
    finally:
        report_task.cancel()
        pending = list(responder.timers.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.gather(report_task, return_exceptions=True)
        if tg_client.is_connected():
            await tg_client.disconnect()


def main() -> None:
    try:
        asyncio.run(run_app())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем.")
    except Exception as exc:
        logger.exception("Критическая ошибка: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
