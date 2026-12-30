#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Локальная диагностика десинков, Lua-ошибок и сетевого моста (чистый stdlib, без PIL).
Разбирает log.txt Айзека (включая скрытые [SYNC:XXXX]) и isaac_lan_bridge.log.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

LOG_NAME = "isaac_lan_bridge.log"

_RE_LOADED = re.compile(r"\[DesyncShield\]\s+Loaded\s+(v[^\s|]+)(.*)")
_RE_RUN_STARTED = re.compile(r"\[DesyncShield\]\s+Run started\s*\|\s*(.*)")
_RE_SYNC = re.compile(r"\[DesyncShield\]\s+\[SYNC:([0-9A-Fa-f]{4})\]\s*(.*)")
_RE_CKPT = re.compile(r"\[DesyncShield\]\s+(Checkpoint saved.*|Restored build.*|Finished restore.*|Final restore error.*|Checkpoint .*error.*)")
_RE_LUA_ERR = re.compile(
    r"(Lua stack traceback|\[ASSERT\]|ERR:\s|attempt to (?:index|call|perform)|"
    r"DesyncShield.*(?:error|failed)|stack traceback:)",
    re.IGNORECASE,
)
_RE_NET_WARN = re.compile(
    r"(fallback|eos|timeout|disconnect|failed|error|reset|refused|10054|10061|10060)",
    re.IGNORECASE,
)
_RE_LINK_Q = re.compile(
    r"LinkQuality:\s*rtt_avg=([\d.]+)ms\s+rtt_max=([\d.]+)ms\s+jitter=([\d.]+)ms\s+samples=(\d+)\s+"
    r"tx_lan=(\d+)\s+rx_lan=(\d+)\s+tx_eos=(\d+)\s+rx_eos=(\d+)"
)


def find_isaac_log() -> Path | None:
    """Ищет актуальный log.txt Repentance+ / Repentance."""
    home = Path.home()
    candidates: list[Path] = []
    for base in (
        home / "Documents",
        home / "OneDrive" / "Documents",
    ):
        for folder in (
            "Binding of Isaac Repentance+",
            "Binding of Isaac Repentance",
        ):
            candidates.append(base / "My Games" / folder / "log.txt")
    # Also honour USERPROFILE explicitly if different
    up = os.environ.get("USERPROFILE")
    if up:
        up_p = Path(up)
        candidates.append(up_p / "Documents" / "My Games" / "Binding of Isaac Repentance+" / "log.txt")
        candidates.append(up_p / "Documents" / "My Games" / "Binding of Isaac Repentance" / "log.txt")

    found = [p for p in candidates if p.is_file()]
    if not found:
        return None
    # Deduplicate by resolved path, pick most recently modified
    uniq: dict[str, Path] = {}
    for p in found:
        try:
            uniq[str(p.resolve()).lower()] = p
        except OSError:
            uniq[str(p).lower()] = p
    return max(uniq.values(), key=lambda p: p.stat().st_mtime)


def _read_tail_lines(path: Path, max_bytes: int = 512_000) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            raw = f.read()
        text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines()
        if size > max_bytes and len(lines) > 1:
            lines = lines[1:]
        return lines
    except OSError:
        return []


def analyze_local_logs(isaac_dir: Path | None) -> dict:
    """Разбирает локальный log.txt Айзека и isaac_lan_bridge.log."""
    isaac_log = find_isaac_log()
    bridge_log = (isaac_dir / LOG_NAME) if (isaac_dir and (isaac_dir / LOG_NAME).is_file()) else None

    loaded_line = ""
    run_line = ""
    sync_lines: list[str] = []
    ckpt_lines: list[str] = []
    lua_errors: list[str] = []
    seen_err: set[str] = set()

    if isaac_log:
        lines = _read_tail_lines(isaac_log)
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            m_ld = _RE_LOADED.search(line)
            if m_ld:
                loaded_line = f"{m_ld.group(1)}{m_ld.group(2)}".strip()
                continue
            m_rs = _RE_RUN_STARTED.search(line)
            if m_rs:
                run_line = m_rs.group(1).strip()
                continue
            m_sy = _RE_SYNC.search(line)
            if m_sy:
                sync_lines.append(f"[SYNC:{m_sy.group(1).upper()}] {m_sy.group(2)}".strip())
                continue
            m_ck = _RE_CKPT.search(line)
            if m_ck:
                ckpt_lines.append(m_ck.group(1).strip())
            if _RE_LUA_ERR.search(line):
                norm = line[:180]
                if norm not in seen_err:
                    seen_err.add(norm)
                    lua_errors.append(norm)

    sync_lines = sync_lines[-10:]
    ckpt_lines = ckpt_lines[-6:]
    lua_errors = lua_errors[-15:]

    bridge_events: list[str] = []
    bridge_warnings: list[str] = []
    bridge_tail: list[str] = []
    link_quality: dict | None = None
    if bridge_log:
        blines = [ln.strip() for ln in _read_tail_lines(bridge_log, max_bytes=256_000) if ln.strip()]
        bridge_tail = blines[-8:]
        for ln in blines:
            m_lq = _RE_LINK_Q.search(ln)
            if m_lq:
                tx_l, rx_l = int(m_lq.group(5)), int(m_lq.group(6))
                tx_e, rx_e = int(m_lq.group(7)), int(m_lq.group(8))
                total_pkts = tx_l + rx_l + tx_e + rx_e
                lan_pct = (100.0 * (tx_l + rx_l) / total_pkts) if total_pkts > 0 else 0.0
                link_quality = {
                    "rttAvgMs": float(m_lq.group(1)),
                    "rttMaxMs": float(m_lq.group(2)),
                    "jitterMs": float(m_lq.group(3)),
                    "samples": int(m_lq.group(4)),
                    "txLan": tx_l,
                    "rxLan": rx_l,
                    "txEos": tx_e,
                    "rxEos": rx_e,
                    "lanPct": lan_pct,
                }
                continue
            if _RE_NET_WARN.search(ln):
                bridge_warnings.append(ln[:180])
            elif any(k in ln.lower() for k in ("mode", "role", "host", "client", "connected", "listening", "peer")):
                bridge_events.append(ln[:180])
        bridge_events = bridge_events[-6:]
        bridge_warnings = bridge_warnings[-10:]

    if lua_errors:
        severity = "error"
        headline = f"Найдены ошибки Lua / мода: {len(lua_errors)} шт."
    elif bridge_warnings:
        severity = "warn"
        headline = f"Есть сетевые предупреждения / откаты EOS: {len(bridge_warnings)} шт."
    elif not isaac_log and not bridge_log:
        severity = "warn"
        headline = "Логи игры и LAN-моста пока не найдены."
    else:
        severity = "ok"
        headline = "Критичных ошибок Lua и сбоев сети не обнаружено."

    parts: list[str] = []
    parts.append("=== ДИАГНОСТИКА ISAAC LAN BRIDGE / DESYNC SHIELD ===")
    parts.append(f"Итог: {headline}")
    parts.append("")

    parts.append("── 1. ЛОГ ИГРЫ (log.txt) ──")
    if isaac_log:
        parts.append(f"Файл: {isaac_log}")
        parts.append(f"Desync Shield: {loaded_line or 'запись Loaded не найдена в хвосте лога'}")
        if run_line:
            parts.append(f"Последний забег: {run_line}")
    else:
        parts.append("Файл log.txt не найден.")
    parts.append("")

    parts.append(f"── 2. ОШИБКИ LUA / ASSERT ({len(lua_errors)}) ──")
    if lua_errors:
        for e in lua_errors:
            parts.append(f"  ! {e}")
    else:
        parts.append("  Ошибок не найдено.")
    parts.append("")

    parts.append(f"── 3. СКРЫТЫЕ ХЭШИ [SYNC:XXXX] (последние {len(sync_lines)}) ──")
    if sync_lines:
        for s in sync_lines:
            parts.append(f"  • {s}")
    else:
        parts.append("  Пока нет записей (появятся после запуска забега с Desync Shield v2.4).")
    parts.append("")

    parts.append(f"── 4. ПОСЛЕДНИЕ ЧЕКПОИНТЫ ({len(ckpt_lines)}) ──")
    if ckpt_lines:
        for c in ckpt_lines:
            parts.append(f"  • {c}")
    else:
        parts.append("  Нет записей сохранения/восстановления.")
    parts.append("")

    parts.append("── 5. LAN-МОСТ (isaac_lan_bridge.log) ──")
    if bridge_log:
        parts.append(f"Файл: {bridge_log}")
        if link_quality:
            parts.append(
                f"Качество LAN-связи: ср. пинг {link_quality['rttAvgMs']:.1f} мс | "
                f"макс. {link_quality['rttMaxMs']:.1f} мс | джиттер {link_quality['jitterMs']:.1f} мс | "
                f"через LAN {link_quality['lanPct']:.0f}% "
                f"(LAN {link_quality['txLan'] + link_quality['rxLan']} / EOS {link_quality['txEos'] + link_quality['rxEos']})"
            )
        if bridge_warnings:
            parts.append(f"Предупреждения / EOS / обрывы ({len(bridge_warnings)}):")
            for w in bridge_warnings:
                parts.append(f"  ! {w}")
        if bridge_events:
            parts.append("События подключения:")
            for ev in bridge_events:
                parts.append(f"  • {ev}")
        if not bridge_warnings and not bridge_events and not link_quality and bridge_tail:
            parts.append("Последние строки:")
            for ln in bridge_tail:
                parts.append(f"  • {ln[:180]}")
    else:
        parts.append("Файл isaac_lan_bridge.log не найден (включи запись лога и запусти игру).")

    return {
        "severity": severity,
        "headline": headline,
        "isaac_log": str(isaac_log) if isaac_log else "",
        "bridge_log": str(bridge_log) if bridge_log else "",
        "loaded_line": loaded_line,
        "run_line": run_line,
        "lua_errors": lua_errors,
        "sync_lines": sync_lines,
        "ckpt_lines": ckpt_lines,
        "bridge_warnings": bridge_warnings,
        "link_quality": link_quality,
        "report_text": "\n".join(parts),
    }
