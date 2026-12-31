#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сетевой протокол синхронизации лаунчеров поверх того же TCP-порта 27055
(совместим с Porthole, Wi-Fi автопоиском, Radmin VPN / Tailscale и пинг-тестом winmm.dll).
"""

from __future__ import annotations

import ctypes
import json
import select
import socket
import struct
import threading
import time
import zlib

WIRE_MAGIC = 0x49534C4E  # "ISLN"
MSG_HELLO = 1
MSG_DATA = 2
MSG_PING = 3
MSG_PONG = 4

# Расширенные JSON-сообщения между лаунчерами (используют тот же заголовок WireHeader 107 байт)
MSG_SYNC_HELLO = 10
MSG_SYNC_STATE = 11
MSG_SAVE_OFFER = 12
MSG_SAVE_REQUEST = 13
MSG_SAVE_RESULT = 14
MSG_MOD_OFFER = 15
MSG_MOD_RESULT = 16

WIRE_FMT = "<IBBH33s33s33s"
WIRE_SIZE = struct.calcsize(WIRE_FMT)  # 107 bytes
MAX_PLAIN_PAYLOAD = 50000
MAX_WIRE_PAYLOAD = 65535


def recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def pack_wire(
    msg_type: int,
    payload: bytes = b"",
    channel: int = 0,
    sender: bytes = b"",
    target: bytes = b"",
    sock_name: bytes = b"",
) -> bytes:
    if len(payload) > MAX_WIRE_PAYLOAD:
        raise ValueError(f"Слишком большой пакет ({len(payload)} > {MAX_WIRE_PAYLOAD} байт)")
    hdr = struct.pack(
        WIRE_FMT,
        WIRE_MAGIC,
        msg_type,
        channel,
        len(payload),
        sender[:32],
        target[:32],
        sock_name[:32],
    )
    return hdr + payload


def pack_json_msg(msg_type: int, obj: dict) -> bytes:
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    channel = 0
    if len(raw) > MAX_PLAIN_PAYLOAD:
        raw = zlib.compress(raw, level=6)
        channel = 1
    return pack_wire(msg_type, raw, channel=channel)


def recv_msg(sock: socket.socket) -> tuple[int, int, bytes] | None:
    raw_hdr = recv_exact(sock, WIRE_SIZE)
    if not raw_hdr:
        return None
    magic, mtype, channel, plen, _snd, _tgt, _sn = struct.unpack(WIRE_FMT, raw_hdr)
    if magic != WIRE_MAGIC:
        return None
    payload = recv_exact(sock, plen) if plen > 0 else b""
    if payload is None:
        return None
    return mtype, channel, payload


def decode_json_payload(channel: int, payload: bytes) -> dict | None:
    try:
        raw = zlib.decompress(payload) if channel == 1 else payload
        obj = json.loads(raw.decode("utf-8"))
        return obj if isinstance(obj, dict) else None
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def _get_ipv4_interfaces() -> list[tuple[str, str]]:
    """Возвращает [(ip, directed_broadcast), ...] для всех активных не-loopback IPv4-интерфейсов."""
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        class MIB_IPADDRROW(ctypes.Structure):
            _fields_ = [
                ("dwAddr", ctypes.c_uint32),
                ("dwIndex", ctypes.c_uint32),
                ("dwMask", ctypes.c_uint32),
                ("dwBCastAddr", ctypes.c_uint32),
                ("dwReasmSize", ctypes.c_uint32),
                ("unused1", ctypes.c_uint16),
                ("wType", ctypes.c_uint16),
            ]

        size = ctypes.c_uint32(0)
        iphlpapi = ctypes.windll.iphlpapi
        iphlpapi.GetIpAddrTable(None, ctypes.byref(size), False)
        if size.value > 0:
            buf = (ctypes.c_ubyte * size.value)()
            if iphlpapi.GetIpAddrTable(buf, ctypes.byref(size), False) == 0:
                num = struct.unpack_from("<I", buf, 0)[0]
                row_size = ctypes.sizeof(MIB_IPADDRROW)
                for i in range(num):
                    row = MIB_IPADDRROW.from_buffer(buf, 4 + i * row_size)
                    ip_bytes = struct.pack("<I", row.dwAddr)
                    ip_str = socket.inet_ntoa(ip_bytes)
                    if ip_str.startswith("127.") or ip_str == "0.0.0.0" or ip_str in seen:
                        continue
                    mask_val = struct.unpack("<I", struct.pack("<I", row.dwMask))[0]
                    if mask_val not in (0, 0xFFFFFFFF):
                        bcast_int = (row.dwAddr & row.dwMask) | (~row.dwMask & 0xFFFFFFFF)
                        bcast_str = socket.inet_ntoa(struct.pack("<I", bcast_int))
                    else:
                        bcast_str = "255.255.255.255"
                    seen.add(ip_str)
                    result.append((ip_str, bcast_str))
    except Exception:
        pass

    if not result:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip_str = info[4][0]
                if not ip_str.startswith("127.") and ip_str not in seen:
                    seen.add(ip_str)
                    result.append((ip_str, "255.255.255.255"))
        except OSError:
            pass
    return result


def _ip_priority(ip: str) -> int:
    """Меньше = выше приоритет отображения (сначала виртуальные LAN/VPN Porthole/Radmin/Tailscale)."""
    parts = ip.split(".")
    if len(parts) != 4:
        return 9
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return 9
    if a == 10:  # Porthole Virtual LAN / VPN
        return 0
    if a == 26:  # Radmin VPN
        return 1
    if a == 100 and 64 <= b <= 127:  # Tailscale / CGNAT
        return 2
    if (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31):  # Стандартная локалка Wi-Fi/Ethernet
        return 3
    if a == 169 and b == 254:  # Link-local
        return 5
    return 4


def prioritize_display_ips(ips: list[str]) -> list[str]:
    """Дедуплицирует IPv4-список и поднимает виртуальные LAN-адреса (Porthole 10.x, Radmin 26.x, Tailscale 100.64/10) наверх."""
    seen: set[str] = set()
    uniq: list[str] = []
    for ip in ips:
        s = (ip or "").strip()
        if not s or s.startswith("127.") or s == "0.0.0.0" or s in seen:
            continue
        seen.add(s)
        uniq.append(s)
    return sorted(uniq, key=_ip_priority)


def get_all_local_ipv4s() -> list[str]:
    """Возвращает все активные локальные IPv4-адреса с приоритетом виртуальных LAN/VPN."""
    ips = [ip for ip, _ in _get_ipv4_interfaces()]
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ips.append(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    ordered = prioritize_display_ips(ips)
    return ordered or ["127.0.0.1"]


def discover_wifi_host(port: int, timeout: float = 1.2) -> str | None:
    """Мульти-интерфейсный UDP-автопоиск (Wi-Fi / Ethernet / Porthole Virtual LAN / Radmin / Tailscale)."""
    socks: list[socket.socket] = []
    disc_port = port + 1
    msg = b"ISAAC_LAN_DISCOVER"
    ifaces = _get_ipv4_interfaces()
    self_ips = {ip for ip, _ in ifaces} | {"127.0.0.1"}

    def _try_send(s: socket.socket, dest: str) -> None:
        try:
            s.sendto(msg, (dest, disc_port))
        except OSError:
            pass

    try:
        for ip_str, bcast_str in ifaces:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                s.setblocking(False)
                s.bind((ip_str, 0))
            except OSError:
                s.close()
                continue
            _try_send(s, "255.255.255.255")
            if bcast_str != "255.255.255.255":
                _try_send(s, bcast_str)
            socks.append(s)

        # Unbound fallback socket
        fb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            fb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            fb.setblocking(False)
            _try_send(fb, "255.255.255.255")
            socks.append(fb)
        except OSError:
            fb.close()

        deadline = time.monotonic() + timeout
        while socks:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            try:
                readable, _, _ = select.select(socks, [], [], rem)
            except (OSError, ValueError):
                break
            if not readable:
                break
            for s in readable:
                try:
                    data, addr = s.recvfrom(128)
                    if data.startswith(b"ISAAC_LAN_HERE:"):
                        if addr[0] in self_ips:
                            continue
                        return addr[0]
                except OSError:
                    continue
        return None
    finally:
        for s in socks:
            try:
                s.close()
            except OSError:
                pass


def _resolve_target(host: str, port: int) -> tuple[str | None, str | None]:
    target = host.strip()
    if not target or target.lower() == "auto":
        found = discover_wifi_host(port, timeout=1.2)
        if not found:
            return None, (
                f"Хост не найден по Wi-Fi (UDP {port + 1}). "
                "Введите IP вручную (или 127.0.0.1 для Porthole) и включите лобби-сверку у хоста."
            )
        return found, None
    return target, None


def _format_net_error(prefix: str, target: str, port: int, exc: Exception) -> str:
    we = getattr(exc, "winerror", None)
    if we == 10060 or isinstance(exc, TimeoutError):
        return f"{prefix}: нет ответа от {target}:{port} — у друга должна быть открыта «Лобби-сверка»."
    if we == 10061 or isinstance(exc, ConnectionRefusedError):
        return f"{prefix}: порт {target}:{port} закрыт — пусть друг откроет «Лобби-сверку»."
    first_line = (str(exc).splitlines() or [type(exc).__name__])[0][:90]
    return f"{prefix}: {first_line}"


def ping_bridge_host(host: str, port: int, timeout: float = 2.0) -> tuple[bool, str]:
    target, err = _resolve_target(host, port)
    if not target:
        return False, err or "Хост не найден."
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.connect((target, port))
        t0 = time.perf_counter()
        s.sendall(pack_wire(MSG_PING, b"PINGTEST"))
        res = recv_msg(s)
        rtt = (time.perf_counter() - t0) * 1000.0
        if not res:
            return False, f"{target}:{port} — соединение закрыто без ответа."
        mtype, _, _ = res
        if mtype == MSG_PONG:
            return True, f"OK! {target}:{port} — пинг {rtt:.1f} мс"
        return False, f"{target}:{port} — неожиданный ответ (type={mtype})."
    except OSError as exc:
        return False, _format_net_error("Нет связи", target, port, exc)
    finally:
        s.close()


def sync_with_peer(
    host: str,
    port: int,
    local_manifest: dict,
    timeout: float = 4.0,
) -> tuple[bool, str, dict | None, float]:
    """Обменивается манифестами модов и сводкой save1.dat с сервером сверки."""
    target, err = _resolve_target(host, port)
    if not target:
        return False, err or "Хост не найден.", None, 0.0
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.connect((target, port))
        t0 = time.perf_counter()
        s.sendall(pack_json_msg(MSG_SYNC_HELLO, local_manifest))
        res = recv_msg(s)
        rtt = (time.perf_counter() - t0) * 1000.0
        if not res:
            return False, f"{target}:{port} — сервер закрыл соединение без ответа.", None, rtt
        mtype, ch, payload = res
        if mtype != MSG_SYNC_STATE:
            return False, f"{target}:{port} — у хоста, похоже, запущена старая версия лаунчера или сама игра.", None, rtt
        remote = decode_json_payload(ch, payload)
        if not remote:
            return False, f"{target}:{port} — повреждённый манифест.", None, rtt
        return True, f"Сверено с {target}:{port} ({rtt:.1f} мс)", remote, rtt
    except (OSError, ValueError) as exc:
        return False, _format_net_error("Нет связи", target, port, exc), None, 0.0
    finally:
        s.close()


def offer_save_to_peer(
    host: str,
    port: int,
    summary: dict,
    raw_json: str,
    timeout: float = 65.0,
) -> tuple[bool, str]:
    """Отправляет save1.dat другу и ждёт его подтверждения."""
    target, err = _resolve_target(host, port)
    if not target:
        return False, err or "Хост не найден."
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(min(5.0, timeout))
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.connect((target, port))
        s.settimeout(timeout)
        s.sendall(pack_json_msg(MSG_SAVE_OFFER, {"summary": summary, "raw": raw_json}))
        res = recv_msg(s)
        if not res:
            return False, "Соединение закрыто до ответа друга."
        mtype, ch, payload = res
        if mtype != MSG_SAVE_RESULT:
            return False, f"Неожиданный ответ от друга (type={mtype})."
        obj = decode_json_payload(ch, payload) or {}
        return bool(obj.get("accepted")), str(obj.get("message") or ("Принято" if obj.get("accepted") else "Отклонено"))
    except (OSError, ValueError) as exc:
        return False, _format_net_error("Ошибка передачи сейва", target, port, exc)
    finally:
        s.close()


def request_save_from_peer(
    host: str,
    port: int,
    timeout: float = 65.0,
) -> tuple[bool, str, dict | None, str | None]:
    """Запрашивает save1.dat у друга. Друг подтверждает отправку, а клиент потом подтверждает запись."""
    target, err = _resolve_target(host, port)
    if not target:
        return False, err or "Хост не найден.", None, None
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(min(5.0, timeout))
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.connect((target, port))
        s.settimeout(timeout)
        s.sendall(pack_json_msg(MSG_SAVE_REQUEST, {"ts": time.time()}))
        res = recv_msg(s)
        if not res:
            return False, "Соединение закрыто до ответа друга.", None, None
        mtype, ch, payload = res
        obj = decode_json_payload(ch, payload) or {}
        if mtype == MSG_SAVE_RESULT:
            return False, str(obj.get("message") or "Друг отклонил запрос."), None, None
        if mtype == MSG_SAVE_OFFER:
            raw = obj.get("raw")
            summary = obj.get("summary")
            if isinstance(raw, str) and isinstance(summary, dict):
                return True, "Сейв получен — подтверди замену.", summary, raw
            return False, "Получен некорректный save1.dat.", None, None
        return False, f"Неожиданный ответ (type={mtype}).", None, None
    except (OSError, ValueError) as exc:
        return False, _format_net_error("Ошибка запроса сейва", target, port, exc), None, None
    finally:
        s.close()


def offer_mod_to_peer(
    host: str,
    port: int,
    version: str,
    lua_hash: str,
    main_lua: str,
    metadata_xml: str,
    timeout: float = 65.0,
) -> tuple[bool, str]:
    """Отправляет обновление Online Desync Shield другу и ждёт его подтверждения."""
    target, err = _resolve_target(host, port)
    if not target:
        return False, err or "Хост не найден."
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(min(5.0, timeout))
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.connect((target, port))
        s.settimeout(timeout)
        s.sendall(pack_json_msg(MSG_MOD_OFFER, {
            "version": version,
            "luaHash": lua_hash,
            "mainLua": main_lua,
            "metadataXml": metadata_xml,
        }))
        res = recv_msg(s)
        if not res:
            return False, "Соединение закрыто до ответа друга."
        mtype, ch, payload = res
        if mtype != MSG_MOD_RESULT:
            return False, f"У друга, похоже, старая версия лаунчера (ответ type={mtype})."
        obj = decode_json_payload(ch, payload) or {}
        return bool(obj.get("accepted")), str(obj.get("message") or ("Обновлено" if obj.get("accepted") else "Отклонено"))
    except (OSError, ValueError) as exc:
        return False, _format_net_error("Ошибка передачи мода", target, port, exc)
    finally:
        s.close()


class CoopSyncServer:
    """
    Лёгкий TCP+UDP сервер сверки на порту 27055 (UDP 27056 для Wi-Fi автопоиска).
    Обрабатывает пинг, сверку модов и передачу save1.dat с обязательным подтверждением.
    Останавливается автоматически при нажатии «Запустить Isaac».
    """

    def __init__(
        self,
        port: int,
        get_local_manifest,
        get_local_save_raw,
        on_status,
        on_peer_manifest,
        on_incoming_save_offer,
        on_incoming_save_request,
        on_incoming_mod_offer=None,
    ):
        self.port = port
        self.get_local_manifest = get_local_manifest
        self.get_local_save_raw = get_local_save_raw
        self.on_status = on_status
        self.on_peer_manifest = on_peer_manifest
        self.on_incoming_save_offer = on_incoming_save_offer
        self.on_incoming_save_request = on_incoming_save_request
        self.on_incoming_mod_offer = on_incoming_mod_offer
        self.running = False
        self._tcp: socket.socket | None = None
        self._udp: socket.socket | None = None

    def start(self) -> tuple[bool, str]:
        self.running = True
        try:
            self._tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._tcp.bind(("0.0.0.0", self.port))
            self._tcp.listen(4)
            self._tcp.settimeout(0.5)
        except OSError as exc:
            self.running = False
            self.stop()
            return False, f"Не удалось открыть TCP {self.port}: {exc}"

        try:
            self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            self._udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._udp.bind(("0.0.0.0", self.port + 1))
            self._udp.settimeout(0.5)
        except OSError:
            self._udp = None

        threading.Thread(target=self._tcp_loop, daemon=True).start()
        if self._udp:
            threading.Thread(target=self._udp_loop, daemon=True).start()
        return True, f"Лобби-сверка открыта: TCP {self.port}, UDP {self.port + 1}"

    def _tcp_loop(self):
        while self.running and self._tcp:
            try:
                cs, addr = self._tcp.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(cs, addr), daemon=True).start()

    def _handle_client(self, cs: socket.socket, addr):
        peer_ip = addr[0]
        try:
            cs.settimeout(10.0)
            res = recv_msg(cs)
            if not res:
                return
            mtype, ch, payload = res

            if mtype == MSG_PING:
                cs.sendall(pack_wire(MSG_PONG, payload))
                self.on_status(f"Тест-пинг от {peer_ip}:{addr[1]} — ответ отправлен.")
                return

            if mtype == MSG_SYNC_HELLO:
                remote_manifest = decode_json_payload(ch, payload)
                local_manifest = self.get_local_manifest()
                cs.sendall(pack_json_msg(MSG_SYNC_STATE, local_manifest))
                if remote_manifest:
                    self.on_peer_manifest(peer_ip, remote_manifest)
                return

            if mtype == MSG_SAVE_OFFER:
                obj = decode_json_payload(ch, payload) or {}
                summary = obj.get("summary")
                raw_json = obj.get("raw")
                if not isinstance(summary, dict) or not isinstance(raw_json, str):
                    cs.sendall(pack_json_msg(MSG_SAVE_RESULT, {"accepted": False, "message": "Некорректные данные сейва."}))
                    return
                cs.settimeout(65.0)
                accepted, msg = self.on_incoming_save_offer(peer_ip, summary, raw_json)
                cs.sendall(pack_json_msg(MSG_SAVE_RESULT, {"accepted": bool(accepted), "message": msg}))
                return

            if mtype == MSG_SAVE_REQUEST:
                raw_json, summary = self.get_local_save_raw()
                if not raw_json or not summary:
                    cs.sendall(pack_json_msg(MSG_SAVE_RESULT, {"accepted": False, "message": "У хоста нет активного save1.dat."}))
                    return
                cs.settimeout(65.0)
                allowed = self.on_incoming_save_request(peer_ip, summary)
                if not allowed:
                    cs.sendall(pack_json_msg(MSG_SAVE_RESULT, {"accepted": False, "message": "Хост отклонил отправку сейва."}))
                    return
                cs.sendall(pack_json_msg(MSG_SAVE_OFFER, {"summary": summary, "raw": raw_json}))
                self.on_status(f"Сейв [{summary.get('hash', '?')}] отправлен {peer_ip} по запросу.")
                return

            if mtype == MSG_MOD_OFFER:
                if not self.on_incoming_mod_offer:
                    cs.sendall(pack_json_msg(MSG_MOD_RESULT, {"accepted": False, "message": "Приём обновлений мода отключён."}))
                    return
                obj = decode_json_payload(ch, payload) or {}
                ver = str(obj.get("version") or "?")
                lua_hash = str(obj.get("luaHash") or "?")
                main_lua = obj.get("mainLua")
                meta_xml = obj.get("metadataXml")
                if not isinstance(main_lua, str) or not isinstance(meta_xml, str) or not main_lua:
                    cs.sendall(pack_json_msg(MSG_MOD_RESULT, {"accepted": False, "message": "Некорректные файлы мода."}))
                    return
                cs.settimeout(65.0)
                accepted, msg = self.on_incoming_mod_offer(peer_ip, ver, lua_hash, main_lua, meta_xml)
                cs.sendall(pack_json_msg(MSG_MOD_RESULT, {"accepted": bool(accepted), "message": msg}))
                return
        except (OSError, ValueError):
            pass
        finally:
            try:
                cs.close()
            except OSError:
                pass

    def _udp_loop(self):
        reply = f"ISAAC_LAN_HERE:{self.port}".encode("ascii")
        # Ignore WSAECONNRESET (10054) on Windows UDP sockets when a discovery client closes early
        try:
            self._udp.ioctl(socket.SIO_UDP_CONNRESET, False)
        except (AttributeError, OSError):
            pass
        while self.running and self._udp:
            try:
                data, addr = self._udp.recvfrom(128)
                if data.startswith(b"ISAAC_LAN_DISCOVER"):
                    try:
                        self._udp.sendto(reply, addr)
                    except OSError:
                        pass
            except socket.timeout:
                continue
            except OSError as exc:
                if not self.running:
                    break
                if getattr(exc, "winerror", None) == 10054:
                    continue
                break

    def stop(self):
        self.running = False
        for s in (self._tcp, self._udp):
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        self._tcp = None
        self._udp = None
