"""Пользовательский DNS-резолвер на уровне приложения (IP UDP/TCP или DoH).

Не требует прав администратора и не меняет системные настройки Windows.
Работает для всех HTTPS-клиентов Python (google-genai, requests, OpenAI/OpenRouter/Groq/Anthropic).
"""

from __future__ import annotations

import ipaddress
import logging
import random
import socket
import struct
import threading
import time
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("night_tg")

DNS_PRESETS: tuple[str, ...] = (
    "",
    "1.1.1.1",
    "8.8.8.8",
    "9.9.9.9",
    "https://dns.google/dns-query",
    "https://cloudflare-dns.com/dns-query",
    "https://dns.quad9.net/dns-query",
)

QTYPE_A = 1
QTYPE_AAAA = 28
DEFAULT_DNS_PORT = 53
DEFAULT_TIMEOUT_SEC = 4.0

_ORIG_GETADDRINFO = socket.getaddrinfo
_TLS = threading.local()
_LOCK = threading.Lock()
_ACTIVE_SPEC: str = ""
_CACHE: dict[tuple[str, str, int], tuple[float, list[str]]] = {}


def _is_ip_literal(host: str) -> bool:
    clean = host.strip().strip("[]")
    try:
        ipaddress.ip_address(clean)
        return True
    except ValueError:
        return False


def _should_bypass(host: str) -> bool:
    if not host:
        return True
    low = host.strip().lower().rstrip(".")
    if not low or low == "localhost" or low.endswith(".local") or low.endswith(".localhost"):
        return True
    if _is_ip_literal(low):
        return True
    if "." not in low:
        return True
    return False


def parse_dns_spec(raw: str) -> tuple[str, str, int]:
    """Проверяет и разбирает CUSTOM_DNS.

    Возвращает ("none", "", 0), ("doh", url, 0) либо ("ip", host_ip, port).
    """
    spec = (raw or "").strip()
    if not spec:
        return "none", "", 0

    if spec.startswith(("https://", "http://")):
        parsed = urlparse(spec)
        if not parsed.hostname:
            raise ValueError(f"Некорректный DoH URL: {spec!r}")
        return "doh", spec, 0

    # [IPv6]:port
    if spec.startswith("["):
        if "]:" in spec:
            ip_part, port_part = spec[1:].rsplit("]:", 1)
            port = _parse_port(port_part)
        elif spec.endswith("]"):
            ip_part, port = spec[1:-1], DEFAULT_DNS_PORT
        else:
            raise ValueError(f"Некорректный IPv6 DNS адрес: {spec!r}")
        ipaddress.ip_address(ip_part)
        return "ip", ip_part, port

    # IPv4:port
    if spec.count(":") == 1:
        ip_part, port_part = spec.rsplit(":", 1)
        ipaddress.IPv4Address(ip_part)
        return "ip", ip_part, _parse_port(port_part)

    # Чистый IPv4 или IPv6
    try:
        ipaddress.ip_address(spec)
    except ValueError as exc:
        raise ValueError(
            "Укажите IP DNS-сервера (напр. 1.1.1.1 или 8.8.8.8:53) "
            f"либо DoH URL (https://dns.google/dns-query), получено: {spec!r}"
        ) from exc
    return "ip", spec, DEFAULT_DNS_PORT


def _parse_port(raw_port: str) -> int:
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"Порт DNS должен быть числом: {raw_port!r}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Порт DNS вне диапазона 1..65535: {port}")
    return port


def build_dns_query(host: str, qtype: int, txid: int | None = None) -> tuple[int, bytes]:
    """Собирает стандартный бинарный DNS-запрос RFC 1035."""
    tid = txid if txid is not None else random.randint(0, 0xFFFF)
    idna_host = host.strip().rstrip(".").encode("idna")
    labels = idna_host.split(b".")
    if len(idna_host) > 253 or any(not lbl or len(lbl) > 63 for lbl in labels):
        raise ValueError(f"Некорректное доменное имя: {host!r}")
    header = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(lbl)]) + lbl for lbl in labels) + b"\x00"
    question = qname + struct.pack("!HH", qtype, 1)
    return tid, header + question


def _skip_dns_name(packet: bytes, offset: int) -> int:
    end = len(packet)
    while offset < end:
        length = packet[offset]
        if length == 0:
            return offset + 1
        if (length & 0xC0) == 0xC0:
            if offset + 1 >= end:
                raise RuntimeError("Повреждённый указатель имени в DNS-ответе")
            return offset + 2
        if length > 63:
            raise RuntimeError("Некорректная длина метки в DNS-ответе")
        offset += 1 + length
    raise RuntimeError("Неполное имя в DNS-ответе")


def parse_dns_response(packet: bytes, expected_txid: int) -> tuple[list[str], int]:
    """Разбирает ответ RFC 1035 и возвращает (список IP, минимальный TTL в секундах)."""
    if len(packet) < 12:
        raise RuntimeError("DNS-ответ короче 12 байт")
    tid, flags, qdcount, ancount, _nscount, _arcount = struct.unpack("!HHHHHH", packet[:12])
    if tid != expected_txid:
        raise RuntimeError("Несовпадение ID транзакции в DNS-ответе")
    rcode = flags & 0x000F
    if rcode == 3:
        return [], 30
    if rcode != 0:
        raise RuntimeError(f"DNS вернул ошибку RCODE={rcode}")

    offset = 12
    for _ in range(qdcount):
        offset = _skip_dns_name(packet, offset)
        offset += 4
        if offset > len(packet):
            raise RuntimeError("Повреждённая секция вопросов в DNS-ответе")

    ips: list[str] = []
    min_ttl: int | None = None
    for _ in range(ancount):
        if offset >= len(packet):
            break
        offset = _skip_dns_name(packet, offset)
        if offset + 10 > len(packet):
            raise RuntimeError("Повреждённая запись ответа DNS")
        rtype, _rclass, ttl, rdlength = struct.unpack("!HHIH", packet[offset : offset + 10])
        offset += 10
        if offset + rdlength > len(packet):
            raise RuntimeError("Выход за границы rdata в DNS-ответе")
        rdata = packet[offset : offset + rdlength]
        offset += rdlength

        if rtype == QTYPE_A and rdlength == 4:
            ips.append(socket.inet_ntop(socket.AF_INET, rdata))
            min_ttl = ttl if min_ttl is None else min(min_ttl, ttl)
        elif rtype == QTYPE_AAAA and rdlength == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, rdata))
            min_ttl = ttl if min_ttl is None else min(min_ttl, ttl)

    clamped_ttl = 60 if min_ttl is None else max(30, min(600, int(min_ttl)))
    return ips, clamped_ttl


def _send_udp_or_tcp(server_ip: str, port: int, packet: bytes, timeout: float) -> bytes:
    af = socket.AF_INET6 if ":" in server_ip else socket.AF_INET
    addr = (server_ip, port, 0, 0) if af == socket.AF_INET6 else (server_ip, port)

    with socket.socket(af, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(packet, addr)
        resp, _ = sock.recvfrom(4096)

    if len(resp) >= 4:
        flags = struct.unpack("!H", resp[2:4])[0]
        if flags & 0x0200:  # TC=1 -> повтор по TCP
            with socket.socket(af, socket.SOCK_STREAM) as tsock:
                tsock.settimeout(timeout)
                tsock.connect(addr)
                tsock.sendall(struct.pack("!H", len(packet)) + packet)
                raw_len = _recv_exact(tsock, 2)
                msg_len = struct.unpack("!H", raw_len)[0]
                return _recv_exact(tsock, msg_len)
    return resp


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise RuntimeError("Соединение TCP DNS закрыто раньше времени")
        buf.extend(chunk)
    return bytes(buf)


def _query_doh(url: str, packet: bytes, timeout: float) -> bytes:
    import requests

    headers = {
        "Content-Type": "application/dns-message",
        "Accept": "application/dns-message",
    }
    resp = requests.post(url, data=packet, headers=headers, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"DoH вернул HTTP {resp.status_code}")
    return resp.content


def resolve_host(
    host: str,
    dns_spec: str,
    qtype: int = QTYPE_A,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    *,
    use_cache: bool = True,
) -> list[str]:
    """Разрешает домен через указанный пользовательский DNS (IP или DoH)."""
    mode, target, port = parse_dns_spec(dns_spec)
    if mode == "none":
        infos = _ORIG_GETADDRINFO(host, None, socket.AF_INET6 if qtype == QTYPE_AAAA else socket.AF_INET)
        return list(dict.fromkeys(str(info[4][0]) for info in infos))

    cache_key = (dns_spec.strip(), host.strip().lower().rstrip("."), qtype)
    now = time.monotonic()
    if use_cache:
        with _LOCK:
            cached = _CACHE.get(cache_key)
            if cached is not None and cached[0] > now:
                return list(cached[1])

    tid, query = build_dns_query(host, qtype)
    prev_flag = getattr(_TLS, "in_resolver", False)
    _TLS.in_resolver = True
    try:
        if mode == "doh":
            raw_resp = _query_doh(target, query, timeout)
        else:
            raw_resp = _send_udp_or_tcp(target, port, query, timeout)
    finally:
        _TLS.in_resolver = prev_flag

    ips, ttl = parse_dns_response(raw_resp, tid)
    if use_cache and ips:
        with _LOCK:
            _CACHE[cache_key] = (now + ttl, list(ips))
    return ips


def _custom_getaddrinfo(
    host: Any,
    port: Any,
    family: int = 0,
    type: int = 0,
    proto: int = 0,
    flags: int = 0,
) -> list[Any]:
    spec = _ACTIVE_SPEC
    if (
        not spec
        or getattr(_TLS, "in_resolver", False)
        or not isinstance(host, (str, bytes))
    ):
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)

    host_str = host.decode("ascii", errors="ignore") if isinstance(host, bytes) else host
    if _should_bypass(host_str):
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)

    # Если запрошен только IPv6 -> AAAA, иначе A (и AAAA при AF_UNSPEC, если A пуст)
    qtypes = [QTYPE_AAAA] if family == socket.AF_INET6 else [QTYPE_A]
    if family in (0, socket.AF_UNSPEC):
        qtypes = [QTYPE_A, QTYPE_AAAA]

    resolved_ips: list[str] = []
    last_error: Exception | None = None
    for qt in qtypes:
        try:
            ips = resolve_host(host_str, spec, qtype=qt, use_cache=True)
            resolved_ips.extend(ips)
            if ips and qt == QTYPE_A:
                break
        except Exception as exc:
            last_error = exc

    if resolved_ips:
        results: list[Any] = []
        for ip in dict.fromkeys(resolved_ips):
            try:
                results.extend(_ORIG_GETADDRINFO(ip, port, family, type, proto, flags))
            except OSError:
                continue
        if results:
            return results

    if last_error is not None:
        logger.warning("Свой DNS (%s) не смог разрешить %s: %s — откат на системный DNS", spec, host_str, last_error)
    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


def apply_custom_dns(dns_spec: str) -> str:
    """Активирует или отключает пользовательский DNS для текущего процесса."""
    global _ACTIVE_SPEC
    mode, _target, _port = parse_dns_spec(dns_spec)
    with _LOCK:
        _CACHE.clear()
        if mode == "none":
            _ACTIVE_SPEC = ""
            socket.getaddrinfo = _ORIG_GETADDRINFO
            return ""
        _ACTIVE_SPEC = dns_spec.strip()
        socket.getaddrinfo = _custom_getaddrinfo
        return _ACTIVE_SPEC


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def get_active_dns() -> str:
    return _ACTIVE_SPEC


def pick_test_host(ai_provider: str, ai_base_url: str) -> str:
    """Выбирает домен для проверки DNS на основе текущего провайдера ИИ."""
    url = (ai_base_url or "").strip()
    if url:
        host = urlparse(url).hostname
        if host and not _should_bypass(host):
            return host
    if (ai_provider or "").strip().lower() == "anthropic":
        return "api.anthropic.com"
    return "generativelanguage.googleapis.com"


def test_dns_spec(dns_spec: str, host: str = "generativelanguage.googleapis.com") -> str:
    """Проверяет пользовательский DNS без отката на системный и возвращает отчёт."""
    mode, _target, _port = parse_dns_spec(dns_spec)
    t0 = time.perf_counter()
    ips = resolve_host(host, dns_spec, qtype=QTYPE_A, timeout=5.0, use_cache=False)
    ms = int((time.perf_counter() - t0) * 1000)
    if not ips:
        raise RuntimeError(f"DNS {dns_spec or 'системный'} не вернул IPv4 для {host}")
    label = "системный DNS" if mode == "none" else f"{mode.upper()} ({dns_spec.strip()})"
    return f"DNS OK · {ms} мс · {label}\nДомен: {host}\nIP: {', '.join(ips)}"
