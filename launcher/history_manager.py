#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Менеджер истории чекпоинтов (до 20 автоснимков + закреплённые слоты + prevFloor)
и сканирование/синхронизация установленных модов Isaac.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

MOD_DIR_NAME = "zzz_online_desync_shield"
MAX_AUTO_SNAPSHOTS = 20

PLAYER_TYPE_NAMES: dict[int, str] = {
    0: "Isaac",
    1: "Magdalene",
    2: "Cain",
    3: "Judas",
    4: "???",
    5: "Eve",
    6: "Samson",
    7: "Azazel",
    8: "Lazarus",
    9: "Eden",
    10: "The Lost",
    11: "Lazarus Risen",
    12: "Dark Judas",
    13: "Lilith",
    14: "Keeper",
    15: "Apollyon",
    16: "The Forgotten",
    17: "The Soul",
    18: "Bethany",
    19: "Jacob",
    20: "Esau",
    21: "T. Isaac",
    22: "T. Magdalene",
    23: "T. Cain",
    24: "T. Judas",
    25: "T. ???",
    26: "T. Eve",
    27: "T. Samson",
    28: "T. Azazel",
    29: "T. Lazarus",
    30: "T. Eden",
    31: "T. Lost",
    32: "T. Lilith",
    33: "T. Keeper",
    34: "T. Apollyon",
    35: "T. Forgotten",
    36: "T. Bethany",
    37: "T. Jacob",
    38: "T. Lazarus (Dead)",
    39: "T. Jacob (Ghost)",
    40: "T. Soul",
}

MARK_LABELS: list[tuple[str, str]] = [
    ("bossRush", "Boss Rush"),
    ("momsHeart", "Mom's Heart"),
    ("hush", "Hush"),
    ("mother", "Mother"),
    ("isaac", "Isaac"),
    ("satan", "Satan"),
    ("blueBaby", "???"),
    ("lamb", "The Lamb"),
    ("delirium", "Delirium"),
    ("megaSatan", "Mega Satan"),
]

# Точная копия STAGE_NAMES из main.lua
STAGE_LIST: list[tuple[int, int, str]] = [
    (1, 0, "Basement I"),
    (1, 1, "Cellar I"),
    (1, 2, "Burning Basement I"),
    (1, 4, "Downpour I"),
    (1, 5, "Dross I"),
    (2, 0, "Basement II"),
    (2, 1, "Cellar II"),
    (2, 2, "Burning Basement II"),
    (2, 4, "Downpour II"),
    (2, 5, "Dross II"),
    (3, 0, "Caves I"),
    (3, 1, "Catacombs I"),
    (3, 2, "Flooded Caves I"),
    (3, 4, "Mines I"),
    (3, 5, "Ashpit I"),
    (4, 0, "Caves II"),
    (4, 1, "Catacombs II"),
    (4, 2, "Flooded Caves II"),
    (4, 4, "Mines II"),
    (4, 5, "Ashpit II"),
    (5, 0, "Depths I"),
    (5, 1, "Necropolis I"),
    (5, 2, "Dank Depths I"),
    (5, 4, "Mausoleum I"),
    (5, 5, "Gehenna I"),
    (6, 0, "Depths II"),
    (6, 1, "Necropolis II"),
    (6, 2, "Dank Depths II"),
    (6, 4, "Mausoleum II"),
    (6, 5, "Gehenna II"),
    (7, 0, "Womb I"),
    (7, 1, "Utero I"),
    (7, 2, "Scarred Womb I"),
    (7, 4, "Corpse I"),
    (8, 0, "Womb II"),
    (8, 1, "Utero II"),
    (8, 2, "Scarred Womb II"),
    (8, 4, "Corpse II"),
    (9, 0, "Blue Womb"),
    (10, 0, "Sheol"),
    (10, 1, "Cathedral"),
    (11, 0, "Dark Room"),
    (11, 1, "Chest"),
    (12, 0, "The Void"),
    (13, 0, "Home (Day)"),
    (13, 1, "Home (Night)"),
]

TRINKET_GOLDEN_FLAG = 32768

# Идентификаторы пикапов в мешке Tainted Cain (Bag of Crafting, ID 1..29)
BAG_PICKUP_NAMES: dict[int, tuple[str, str]] = {
    1: ("Красное сердце", "Red Heart"),
    2: ("Синее сердце", "Soul Heart"),
    3: ("Чёрное сердце", "Black Heart"),
    4: ("Вечное сердце", "Eternal Heart"),
    5: ("Золотое сердце", "Gold Heart"),
    6: ("Костяное сердце", "Bone Heart"),
    7: ("Гнилое сердце", "Rotten Heart"),
    8: ("Монетка", "Penny"),
    9: ("Пятачок", "Nickel"),
    10: ("Десять центов", "Dime"),
    11: ("Счастливая монетка", "Lucky Penny"),
    12: ("Ключ", "Key"),
    13: ("Золотой ключ", "Golden Key"),
    14: ("Заряженный ключ", "Charged Key"),
    15: ("Бомба", "Bomb"),
    16: ("Золотая бомба", "Golden Bomb"),
    17: ("Гига-бомба", "Giga Bomb"),
    18: ("Микро-батарейка", "Micro Battery"),
    19: ("Батарейка", "Lil' Battery"),
    20: ("Мега-батарейка", "Mega Battery"),
    21: ("Карта", "Card"),
    22: ("Пилюля", "Pill"),
    23: ("Руна", "Rune"),
    24: ("Осколок кубика", "Dice Shard"),
    25: ("Треснувший ключ", "Cracked Key"),
    26: ("Золотая монетка", "Golden Penny"),
    27: ("Золотая пилюля", "Golden Pill"),
    28: ("Золотая батарейка", "Golden Battery"),
    29: ("Какашка", "Poop Nugget"),
}


def _hash_step(h: int, v) -> int:
    try:
        num = int(float(v or 0))
    except (TypeError, ValueError):
        num = 0
    return ((h * 33) + num + 17) % 65536


def compute_checkpoint_hash(cp: dict) -> str:
    """Точная Python-реализация computeCheckpointHash(cp) из Online Desync Shield v2.1."""
    h = 5381
    h = _hash_step(h, cp.get("stage", 1))
    h = _hash_step(h, cp.get("stageType", 0))
    h = _hash_step(h, cp.get("numPlayers", len(cp.get("players") or [])))
    for p in cp.get("players") or []:
        for k in ("playerType", "maxHearts", "hearts", "soulHearts", "coins", "bombs", "keys"):
            h = _hash_step(h, p.get(k, 0))
        for a in p.get("actives") or []:
            h = _hash_step(h, a.get("slot", 0))
            h = _hash_step(h, a.get("id", 0))
            h = _hash_step(h, a.get("charge", 0))
        for it in p.get("passives") or []:
            h = _hash_step(h, it.get("id", 0))
            h = _hash_step(h, it.get("n", 0))
        for t in p.get("trinkets") or []:
            h = _hash_step(h, t)
        for st in p.get("smelted") or []:
            h = _hash_step(h, st)
        if (p.get("soulCharge") or 0) > 0:
            h = _hash_step(h, p["soulCharge"])
        if (p.get("bloodCharge") or 0) > 0:
            h = _hash_step(h, p["bloodCharge"])
        for k in ("wisps", "itemWisps", "bloodClots", "abyssLocusts"):
            arr = p.get(k) or []
            if len(arr) > 0:
                h = _hash_step(h, len(arr))
        for k in ("largerPills", "smallerPills", "prettyFlies", "blueFlies", "blueSpiders"):
            if (p.get(k) or 0) > 0:
                h = _hash_step(h, p[k])
        for k in ("touchedTransform", "voidActives"):
            arr = p.get(k) or []
            if len(arr) > 0:
                h = _hash_step(h, len(arr))
        cs = p.get("cleanStats")
        if isinstance(cs, dict):
            h = _hash_step(h, int((cs.get("damage") or 0) * 100))
            h = _hash_step(h, int((cs.get("tears") or 0) * 100))
        bag = p.get("bagOfCrafting")
        if isinstance(bag, list) and len(bag) > 0:
            h = _hash_step(h, len(bag))
        twin = p.get("twin")
        if isinstance(twin, dict):
            h = _hash_step(h, twin.get("playerType", 0))
            h = _hash_step(h, len(twin.get("passives") or []))
        if p.get("holyCardMantle") is True:
            h = _hash_step(h, 313)
        if (p.get("poopMana") or 0) > 0:
            h = _hash_step(h, p["poopMana"])
    rs = cp.get("runState")
    if isinstance(rs, dict):
        h = _hash_step(h, rs.get("devilDeals", 0))
        if rs.get("megaSatanDoorOpen"):
            h = _hash_step(h, 777)
        if (rs.get("treasureRoomsSkipped") or 0) > 0:
            h = _hash_step(h, rs["treasureRoomsSkipped"])
        if rs.get("ascent") is True:
            h = _hash_step(h, 888)
        if rs.get("strangeDoorOpen") is True:
            h = _hash_step(h, 999)
        for f in rs.get("flags") or []:
            if isinstance(f, dict) and f.get("id") in (5, 6):
                h = _hash_step(h, 1 if f.get("v") else 0)
    km = cp.get("killedMarks")
    if isinstance(km, dict):
        mark_count = sum(1 for key, _ in MARK_LABELS if km.get(key))
        h = _hash_step(h, mark_count)
    return f"{h:04X}"


class ItemCatalog:
    """Русско-английский каталог предметов, тринкетов, карт и пилюль из item_catalog.json."""

    def __init__(self, json_path: Path | None = None):
        self.collectibles: dict[int, tuple[str, str]] = {}
        self.trinkets: dict[int, tuple[str, str]] = {}
        self.cards: dict[int, tuple[str, str]] = {}
        self.pills: dict[int, tuple[str, str]] = {}
        path = json_path or self._find_catalog_path()
        if path and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                for sec in ("collectibles", "trinkets", "cards", "pills"):
                    target = getattr(self, sec)
                    for k, v in (raw.get(sec) or {}).items():
                        if isinstance(v, list) and len(v) >= 2:
                            target[int(k)] = (str(v[0]), str(v[1]))
            except (OSError, json.JSONDecodeError, ValueError):
                pass

    @staticmethod
    def _find_catalog_path() -> Path | None:
        candidates: list[Path] = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "item_catalog.json")
            candidates.append(Path(meipass) / "launcher" / "item_catalog.json")
        candidates.append(Path(__file__).resolve().parent / "item_catalog.json")
        for c in candidates:
            if c.is_file():
                return c
        return None

    def get_collectible_label(self, cid: int) -> str:
        pair = self.collectibles.get(int(cid))
        if not pair:
            return f"#{cid} Unknown Item"
        ru, en = pair
        if ru and en and ru.lower() != en.lower():
            return f"#{cid} {ru} ({en})"
        return f"#{cid} {ru or en}"

    def get_collectible_short(self, cid: int) -> tuple[str, str]:
        pair = self.collectibles.get(int(cid))
        if not pair:
            return f"#{cid}", ""
        return pair[0] or pair[1], pair[1]

    def get_trinket_label(self, tid: int) -> str:
        is_gold = tid >= TRINKET_GOLDEN_FLAG
        base = tid % TRINKET_GOLDEN_FLAG
        pair = self.trinkets.get(base)
        prefix = "✨ " if is_gold else ""
        if not pair:
            return f"{prefix}#{base} Trinket"
        ru, en = pair
        if ru and en and ru.lower() != en.lower():
            return f"{prefix}#{base} {ru} ({en})"
        return f"{prefix}#{base} {ru or en}"

    def search_collectibles(self, query: str, limit: int = 25) -> list[tuple[int, str]]:
        q = query.strip().lower()
        matches: list[tuple[int, str]] = []
        for cid in sorted(self.collectibles.keys()):
            ru, en = self.collectibles[cid]
            if not q or q == str(cid) or str(cid).startswith(q) or q in ru.lower() or q in en.lower():
                matches.append((cid, self.get_collectible_label(cid)))
                if len(matches) >= limit:
                    break
        return matches

    def get_card_label(self, cid: int) -> str:
        pair = self.cards.get(int(cid))
        if not pair:
            return f"#{cid} Card"
        ru, en = pair
        if ru and en and ru.lower() != en.lower():
            return f"#{cid} {ru} ({en})"
        return f"#{cid} {ru or en}"

    def get_card_short(self, cid: int) -> str:
        pair = self.cards.get(int(cid))
        if not pair:
            return f"Card #{cid}"
        return pair[0] or pair[1]

    def get_pill_label(self, eid: int) -> str:
        pair = self.pills.get(int(eid))
        if not pair:
            return f"#{eid} Pill"
        ru, en = pair
        if ru and en and ru.lower() != en.lower():
            return f"#{eid} {ru} ({en})"
        return f"#{eid} {ru or en}"

    def get_pill_short(self, eid: int) -> str:
        pair = self.pills.get(int(eid))
        if not pair:
            return f"Pill #{eid}"
        return pair[0] or pair[1]

    def get_trinket_short(self, tid: int) -> str:
        is_gold = tid >= TRINKET_GOLDEN_FLAG
        base = tid % TRINKET_GOLDEN_FLAG
        pair = self.trinkets.get(base)
        name = (pair[0] or pair[1]) if pair else f"#{base}"
        return f"★{name}" if is_gold else name

    def search_trinkets(self, query: str, limit: int = 30) -> list[tuple[int, str]]:
        q = query.strip().lower()
        matches: list[tuple[int, str]] = []
        for tid in sorted(self.trinkets.keys()):
            ru, en = self.trinkets[tid]
            if not q or q == str(tid) or str(tid).startswith(q) or q in ru.lower() or q in en.lower():
                matches.append((tid, self.get_trinket_label(tid)))
                if len(matches) >= limit:
                    break
        return matches

    def search_pocket(self, query: str, limit: int = 40) -> list[tuple[tuple[str, int], str]]:
        q = query.strip().lower()
        exact: list[tuple[tuple[str, int], str]] = []
        cards_out: list[tuple[tuple[str, int], str]] = []
        pills_out: list[tuple[tuple[str, int], str]] = []

        for cid in sorted(self.cards.keys()):
            ru, en = self.cards[cid]
            label = f"[Карта] {self.get_card_label(cid)}"
            if q and q == str(cid):
                exact.append((("card", cid), label))
            elif not q or str(cid).startswith(q) or q in ru.lower() or q in en.lower() or "карт" in q or "card" in q or "рун" in q or "rune" in q:
                cards_out.append((("card", cid), label))

        for eid in sorted(self.pills.keys()):
            ru, en = self.pills[eid]
            label = f"[Пилюля] {self.get_pill_label(eid)}"
            if q and q == str(eid):
                exact.append((("pill", eid), label))
            elif not q or str(eid).startswith(q) or q in ru.lower() or q in en.lower() or "пилюл" in q or "pill" in q:
                pills_out.append((("pill", eid), label))

        combined = exact + cards_out + pills_out
        return combined[:limit]


def get_save_path(isaac_dir: Path) -> Path:
    return isaac_dir / "data" / MOD_DIR_NAME / "save1.dat"


def parse_checkpoint_summary(data: dict) -> dict:
    """Формирует компактную человекочитаемую сводку по JSON чекпоинта."""
    stage = int(data.get("stage", 0) or 0)
    stage_type = int(data.get("stageType", 0) or 0)
    stage_name = str(data.get("stageName") or f"Stage {stage}.{stage_type}")
    cp_hash = str(data.get("hash") or "????")
    km = data.get("killedMarks") or {}
    marks = [label for key, label in MARK_LABELS if isinstance(km, dict) and km.get(key)]
    rs = data.get("runState") or {}
    mega_open = bool(isinstance(rs, dict) and rs.get("megaSatanDoorOpen"))
    ascent = bool(isinstance(rs, dict) and rs.get("ascent"))
    skipped_tr = int(rs.get("treasureRoomsSkipped", 0) or 0) if isinstance(rs, dict) else 0
    raw_tc = rs.get("timeCounter") if isinstance(rs, dict) else None
    time_counter = int(raw_tc) if isinstance(raw_tc, (int, float)) and raw_tc > 0 else None

    players_info: list[dict] = []
    for p in data.get("players") or []:
        if not isinstance(p, dict):
            continue
        pt = int(p.get("playerType", 0) or 0)
        items = len(p.get("passives") or []) + len(p.get("actives") or [])
        wisps = (
            len(p.get("wisps") or [])
            + len(p.get("itemWisps") or [])
            + len(p.get("bloodClots") or [])
            + len(p.get("abyssLocusts") or [])
        )
        players_info.append({
            "playerType": pt,
            "name": PLAYER_TYPE_NAMES.get(pt, f"#{pt}"),
            "items": items,
            "wisps": wisps,
        })

    return {
        "stage": stage,
        "stageType": stage_type,
        "stageName": stage_name,
        "hash": cp_hash,
        "marks": marks,
        "megaSatanDoorOpen": mega_open,
        "ascent": ascent,
        "treasureRoomsSkipped": skipped_tr,
        "timeCounter": time_counter,
        "numPlayers": int(data.get("numPlayers", len(players_info)) or len(players_info)),
        "players": players_info,
        "hasPrevFloor": isinstance(data.get("prevFloor"), dict),
    }


def format_summary_text(summary: dict) -> str:
    marks = ", ".join(summary.get("marks") or []) or "нет"
    players = " + ".join(
        f"{p['name']} ({p['items']} предм." + (f", {p['wisps']} ог." if p.get("wisps") else "") + ")"
        for p in (summary.get("players") or [])
    ) or "—"
    mega = " | Дверь Мега Сатаны: ОТКРЫТА" if summary.get("megaSatanDoorOpen") else ""
    tc = summary.get("timeCounter")
    time_str = ""
    if isinstance(tc, (int, float)) and tc > 0:
        secs = int(tc) // 30
        time_str = f"  |  ⏱ {secs // 60:02d}:{secs % 60:02d}"
    return (
        f"Этаж: {summary.get('stageName', '?')}  |  Хэш: {summary.get('hash', '?')}{time_str}{mega}\n"
        f"Марки: {marks}\n"
        f"Игроки: {players}"
    )


def load_active_save(isaac_dir: Path) -> tuple[str | None, dict | None, float]:
    """Возвращает (raw_json, summary, mtime) для текущего save1.dat."""
    sp = get_save_path(isaac_dir)
    if not sp.is_file():
        return None, None, 0.0
    try:
        raw = sp.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None, None, 0.0
        return raw, parse_checkpoint_summary(data), sp.stat().st_mtime
    except (OSError, json.JSONDecodeError, ValueError):
        return None, None, 0.0


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, path)


class HistoryManager:
    """Потокобезопасное хранилище истории чекпоинтов."""

    def __init__(self, base_dir: Path | None = None):
        if base_dir is None:
            local_app = os.environ.get("LOCALAPPDATA")
            root = Path(local_app) if local_app else Path.home()
            base_dir = root / "IsaacLanBridge" / "history"
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.base_dir / "index.json"
        self._lock = threading.Lock()
        self._entries: list[dict] = self._load_index()

        self._watch_stop = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._last_sig: tuple[int, int] | None = None

    def _load_index(self) -> list[dict]:
        if not self.index_path.is_file():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [e for e in data if isinstance(e, dict) and e.get("id")]
        except (OSError, json.JSONDecodeError):
            pass
        return []

    def _save_index_locked(self) -> None:
        _atomic_write_text(
            self.index_path,
            json.dumps(self._entries, ensure_ascii=False, indent=2),
        )

    def _new_id(self) -> str:
        return f"snap_{int(time.time() * 1000)}_{os.getpid() % 1000}"

    def _trim_locked(self) -> None:
        unpinned = [e for e in self._entries if not e.get("pinned")]
        if len(unpinned) <= MAX_AUTO_SNAPSHOTS:
            return
        unpinned.sort(key=lambda x: x.get("ts", 0), reverse=True)
        to_remove = {e["id"] for e in unpinned[MAX_AUTO_SNAPSHOTS:]}
        kept = []
        for e in self._entries:
            if e["id"] in to_remove:
                fp = self.base_dir / f"{e['id']}.json"
                try:
                    if fp.is_file():
                        fp.unlink()
                except OSError:
                    pass
            else:
                kept.append(e)
        self._entries = kept

    def _record_single_locked(
        self,
        raw_json: str,
        data: dict,
        source: str,
        label: str,
        pinned: bool,
        dedup_any: bool = False,
    ) -> dict | None:
        summary = parse_checkpoint_summary(data)
        key = (summary["hash"], summary["stage"], summary["stageType"])

        if source == "auto" and not pinned:
            autos = sorted(
                (e for e in self._entries if not e.get("pinned") and e.get("source") == "auto"),
                key=lambda x: x.get("ts", 0),
                reverse=True,
            )
            if autos:
                top = autos[0]
                if (top.get("hash"), top.get("stage"), top.get("stageType")) == key:
                    return None
        elif dedup_any:
            for e in self._entries:
                if (e.get("hash"), e.get("stage"), e.get("stageType")) == key:
                    return None

        snap_id = self._new_id()
        while (self.base_dir / f"{snap_id}.json").exists():
            time.sleep(0.002)
            snap_id = self._new_id()

        _atomic_write_text(self.base_dir / f"{snap_id}.json", raw_json)
        entry = {
            "id": snap_id,
            "ts": time.time(),
            "timeStr": datetime.now().strftime("%d.%m %H:%M:%S"),
            "source": source,
            "label": label.strip(),
            "pinned": bool(pinned),
            "hash": summary["hash"],
            "stage": summary["stage"],
            "stageType": summary["stageType"],
            "stageName": summary["stageName"],
            "marks": summary["marks"],
            "megaSatanDoorOpen": summary["megaSatanDoorOpen"],
            "players": summary["players"],
        }
        self._entries.append(entry)
        self._trim_locked()
        self._save_index_locked()
        return entry

    def record_snapshot(
        self,
        raw_json: str,
        source: str = "auto",
        label: str = "",
        pinned: bool = False,
    ) -> dict | None:
        try:
            data = json.loads(raw_json)
            if not isinstance(data, dict) or not data.get("players"):
                return None
        except (json.JSONDecodeError, ValueError):
            return None

        with self._lock:
            entry = self._record_single_locked(raw_json, data, source, label, pinned)
            # Подхватываем встроенный prevFloor, если лаунчер был закрыт во время забега
            prev = data.get("prevFloor")
            if isinstance(prev, dict) and prev.get("players"):
                prev_raw = json.dumps(prev, separators=(",", ":"), ensure_ascii=False)
                self._record_single_locked(
                    prev_raw,
                    prev,
                    source="prevFloor",
                    label="",
                    pinned=False,
                    dedup_any=True,
                )
            return entry

    def list_snapshots(self) -> list[dict]:
        with self._lock:
            items = list(self._entries)
        items.sort(key=lambda e: (1 if e.get("pinned") else 0, e.get("ts", 0)), reverse=True)
        return items

    def get_snapshot_raw(self, snap_id: str) -> str | None:
        fp = self.base_dir / f"{snap_id}.json"
        if not fp.is_file():
            return None
        try:
            return fp.read_text(encoding="utf-8")
        except OSError:
            return None

    def pin_snapshot(self, snap_id: str, pinned: bool, label: str = "") -> bool:
        with self._lock:
            for e in self._entries:
                if e["id"] == snap_id:
                    e["pinned"] = bool(pinned)
                    if pinned or label != "":
                        e["label"] = label.strip()
                    self._save_index_locked()
                    return True
        return False

    def rename_snapshot(self, snap_id: str, label: str) -> bool:
        with self._lock:
            for e in self._entries:
                if e["id"] == snap_id:
                    e["label"] = label.strip()
                    self._save_index_locked()
                    return True
        return False

    def delete_snapshot(self, snap_id: str) -> bool:
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e["id"] != snap_id]
            if len(self._entries) == before:
                return False
            fp = self.base_dir / f"{snap_id}.json"
            try:
                if fp.is_file():
                    fp.unlink()
            except OSError:
                pass
            self._save_index_locked()
            return True

    def activate_snapshot(
        self,
        isaac_dir: Path,
        raw_json: str,
        backup_label: str = "До замены",
    ) -> tuple[bool, str]:
        try:
            data = json.loads(raw_json)
            if not isinstance(data, dict) or not data.get("players"):
                return False, "Некорректный формат чекпоинта."
        except (json.JSONDecodeError, ValueError) as exc:
            return False, f"Ошибка JSON: {exc}"

        sp = get_save_path(isaac_dir)
        # Автобэкап текущего сейва в историю перед заменой
        if sp.is_file():
            try:
                old_raw = sp.read_text(encoding="utf-8")
                self.record_snapshot(old_raw, source="backup", label=backup_label, pinned=False)
            except OSError:
                pass

        try:
            _atomic_write_text(sp, raw_json)
            try:
                st = sp.stat()
                self._last_sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
            summary = parse_checkpoint_summary(data)
            return True, f"Активирован сейв: {summary['stageName']} [{summary['hash']}]"
        except OSError as exc:
            return False, f"Не удалось записать save1.dat: {exc}"

    def start_watcher(self, get_isaac_dir_fn, on_change_callback) -> None:
        if self._watch_thread and self._watch_thread.is_alive():
            return
        self._watch_stop.clear()

        def _loop():
            while not self._watch_stop.is_set():
                try:
                    d = get_isaac_dir_fn()
                    if d is not None:
                        sp = get_save_path(d)
                        if sp.is_file():
                            st = sp.stat()
                            sig = (st.st_mtime_ns, st.st_size)
                            if sig != self._last_sig:
                                self._last_sig = sig
                                raw = sp.read_text(encoding="utf-8")
                                added = self.record_snapshot(raw, source="auto")
                                if added is not None:
                                    on_change_callback()
                except Exception:
                    pass
                self._watch_stop.wait(2.0)

        self._watch_thread = threading.Thread(target=_loop, daemon=True)
        self._watch_thread.start()

    def stop_watcher(self) -> None:
        self._watch_stop.set()


# ============================================================================
# Сканирование и сравнение модов
# ============================================================================

def compute_lua_hash(data: bytes) -> str:
    """Нормализует переводы строк (CRLF/CR → LF), чтобы хэш main.lua совпадал на любых ОС/сборках."""
    normalized = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(normalized).hexdigest()[:8]


def scan_installed_mods(isaac_dir: Path) -> list[dict]:
    mods_root = isaac_dir / "mods"
    if not mods_root.is_dir():
        return []
    result: list[dict] = []
    for entry in sorted(mods_root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        meta_path = entry / "metadata.xml"
        if not meta_path.is_file() and not (entry / "main.lua").is_file():
            continue
        name = entry.name
        mod_id = ""
        version = ""
        if meta_path.is_file():
            try:
                root = ET.parse(meta_path).getroot()
                name = (root.findtext("name") or entry.name).strip()
                mod_id = (root.findtext("id") or "").strip()
                version = (root.findtext("version") or "").strip()
            except ET.ParseError:
                pass
        enabled = not (entry / "disable.it").exists()
        lua_hash = ""
        if entry.name == MOD_DIR_NAME:
            ml = entry / "main.lua"
            if ml.is_file():
                try:
                    lua_hash = compute_lua_hash(ml.read_bytes())
                except OSError:
                    pass
        result.append({
            "folder": entry.name,
            "name": name,
            "id": mod_id,
            "version": version,
            "enabled": enabled,
            "luaHash": lua_hash,
        })
    return result


def compare_mod_lists(local_mods: list[dict], remote_mods: list[dict]) -> dict:
    local_map = {m["folder"]: m for m in local_mods}
    remote_map = {m["folder"]: m for m in remote_mods}
    all_folders = sorted(set(local_map.keys()) | set(remote_map.keys()), key=str.lower)

    differences: list[str] = []
    align_targets: dict[str, bool] = {}
    shield_match = True

    for folder in all_folders:
        lm = local_map.get(folder)
        rm = remote_map.get(folder)
        if lm and not rm:
            if lm.get("enabled"):
                differences.append(f"• {lm['name']}: включён только у тебя (у друга не установлен)")
            continue
        if rm and not lm:
            if rm.get("enabled"):
                differences.append(f"• {rm['name']}: включён только у друга (у тебя не установлен)")
            continue
        if bool(lm["enabled"]) != bool(rm["enabled"]):
            l_st = "ВКЛ" if lm["enabled"] else "ВЫКЛ"
            r_st = "ВКЛ" if rm["enabled"] else "ВЫКЛ"
            differences.append(f"• {lm['name']}: у тебя {l_st}, у друга {r_st}")
            align_targets[folder] = bool(rm["enabled"])
        if folder == MOD_DIR_NAME:
            if lm.get("version") != rm.get("version") or (
                lm.get("luaHash") and rm.get("luaHash") and lm.get("luaHash") != rm.get("luaHash")
            ):
                shield_match = False
                differences.append(
                    f"• Desync Shield: у тебя v{lm.get('version') or '?'} ({lm.get('luaHash') or '?'}), "
                    f"у друга v{rm.get('version') or '?'} ({rm.get('luaHash') or '?'})"
                )
        elif lm.get("version") != rm.get("version") and lm.get("enabled") and rm.get("enabled"):
            differences.append(
                f"• {lm['name']}: разные версии (у тебя {lm.get('version') or '?'}, у друга {rm.get('version') or '?'})"
            )

    return {
        "synced": len(differences) == 0,
        "differences": differences,
        "canAutoAlign": len(align_targets) > 0,
        "alignTargets": align_targets,
        "desyncShieldMatch": shield_match,
    }


def apply_mod_enable_states(isaac_dir: Path, align_targets: dict[str, bool]) -> list[str]:
    changed: list[str] = []
    mods_root = isaac_dir / "mods"
    for folder, should_enable in align_targets.items():
        mod_dir = mods_root / folder
        if not mod_dir.is_dir():
            continue
        dis_file = mod_dir / "disable.it"
        if should_enable:
            if dis_file.exists():
                dis_file.unlink()
                changed.append(f"{folder} → ВКЛ")
        else:
            if not dis_file.exists():
                dis_file.write_text("", encoding="utf-8")
                changed.append(f"{folder} → ВЫКЛ")
    return changed


def _collect_item_counts(pd: dict) -> dict[int, int]:
    counts: dict[int, int] = {}
    for a in pd.get("actives") or []:
        aid = int(a.get("id", 0) or 0)
        if aid > 0:
            counts[aid] = counts.get(aid, 0) + 1
    for it in pd.get("passives") or []:
        cid = int(it.get("id", 0) or 0)
        n = int(it.get("n", 1) or 0)
        if cid > 0 and n > 0:
            counts[cid] = counts.get(cid, 0) + n
    return counts


def _collect_trinket_counts(pd: dict) -> dict[int, int]:
    counts: dict[int, int] = {}
    for key in ("trinkets", "smelted"):
        for t in pd.get(key) or []:
            tid = int(t or 0)
            if tid > 0:
                counts[tid] = counts.get(tid, 0) + 1
    return counts


def diff_checkpoints(old_cp: dict, new_cp: dict, catalog: ItemCatalog) -> dict:
    """Сравнивает два чекпоинта (old_cp -> new_cp) и возвращает структурированную разницу."""
    old_stage = str(old_cp.get("stageName") or f"Stage {old_cp.get('stage', '?')}.{old_cp.get('stageType', '?')}")
    new_stage = str(new_cp.get("stageName") or f"Stage {new_cp.get('stage', '?')}.{new_cp.get('stageType', '?')}")
    stage_changed = f"{old_stage} → {new_stage}" if old_stage != new_stage else ""

    okm = old_cp.get("killedMarks") or {}
    nkm = new_cp.get("killedMarks") or {}
    marks_added = [lbl for k, lbl in MARK_LABELS if not okm.get(k) and nkm.get(k)]
    marks_removed = [lbl for k, lbl in MARK_LABELS if okm.get(k) and not nkm.get(k)]

    ors = old_cp.get("runState") or {}
    nrs = new_cp.get("runState") or {}
    old_mega = bool(ors.get("megaSatanDoorOpen"))
    new_mega = bool(nrs.get("megaSatanDoorOpen"))
    mega_changed = ("ЗАКР → ОТКР" if new_mega else "ОТКР → ЗАКР") if old_mega != new_mega else ""

    old_asc = bool(ors.get("ascent"))
    new_asc = bool(nrs.get("ascent"))
    ascent_changed = ("НЕТ → ДА" if new_asc else "ДА → НЕТ") if old_asc != new_asc else ""

    old_pl = int(ors.get("treasureRoomsSkipped", 0) or 0)
    new_pl = int(nrs.get("treasureRoomsSkipped", 0) or 0)
    planetarium_changed = f"{old_pl} → {new_pl}" if old_pl != new_pl else ""

    o_players = old_cp.get("players") or []
    n_players = new_cp.get("players") or []
    players_diff: list[dict] = []
    for idx in range(max(len(o_players), len(n_players))):
        op = o_players[idx] if idx < len(o_players) else {}
        np_ = n_players[idx] if idx < len(n_players) else {}
        pt = int(np_.get("playerType", op.get("playerType", 0)) or 0)
        pname = f"P{idx + 1}: {PLAYER_TYPE_NAMES.get(pt, f'#{pt}')}"

        oi = _collect_item_counts(op)
        ni = _collect_item_counts(np_)
        added_items: list[str] = []
        removed_items: list[str] = []
        for cid in sorted(set(oi) | set(ni)):
            delta = ni.get(cid, 0) - oi.get(cid, 0)
            if delta > 0:
                lbl = catalog.get_collectible_label(cid)
                added_items.append(f"{lbl}" + (f" (×{delta})" if delta > 1 else ""))
            elif delta < 0:
                lbl = catalog.get_collectible_label(cid)
                removed_items.append(f"{lbl}" + (f" (×{-delta})" if delta < -1 else ""))

        ot = _collect_trinket_counts(op)
        nt = _collect_trinket_counts(np_)
        added_tr: list[str] = []
        removed_tr: list[str] = []
        for tid in sorted(set(ot) | set(nt)):
            delta = nt.get(tid, 0) - ot.get(tid, 0)
            if delta > 0:
                added_tr.append(catalog.get_trinket_label(tid) + (f" (×{delta})" if delta > 1 else ""))
            elif delta < 0:
                removed_tr.append(catalog.get_trinket_label(tid) + (f" (×{-delta})" if delta < -1 else ""))

        res_diff: dict[str, int] = {}
        for rk in ("coins", "bombs", "keys", "hearts", "soulHearts"):
            d = int(np_.get(rk, 0) or 0) - int(op.get(rk, 0) or 0)
            if d != 0:
                res_diff[rk] = d

        players_diff.append({
            "name": pname,
            "addedItems": added_items,
            "removedItems": removed_items,
            "addedTrinkets": added_tr,
            "removedTrinkets": removed_tr,
            "resDiff": res_diff,
        })

    return {
        "stageChanged": stage_changed,
        "marksAdded": marks_added,
        "marksRemoved": marks_removed,
        "megaChanged": mega_changed,
        "ascentChanged": ascent_changed,
        "planetariumChanged": planetarium_changed,
        "players": players_diff,
    }


def format_diff_text(diff: dict, old_title: str, new_title: str) -> str:
    lines = [f"Сравнение: {old_title}  →  {new_title}", ""]
    any_change = False
    if diff.get("stageChanged"):
        lines.append(f"Этаж: {diff['stageChanged']}")
        any_change = True
    if diff.get("marksAdded"):
        lines.append("Марки (+): " + ", ".join(diff["marksAdded"]))
        any_change = True
    if diff.get("marksRemoved"):
        lines.append("Марки (-): " + ", ".join(diff["marksRemoved"]))
        any_change = True
    if diff.get("megaChanged"):
        lines.append(f"Мега Сатана: {diff['megaChanged']}")
        any_change = True
    if diff.get("ascentChanged"):
        lines.append(f"Ascent (Beast): {diff['ascentChanged']}")
        any_change = True
    if diff.get("planetariumChanged"):
        lines.append(f"Пропущено сокровищниц (Планетарий): {diff['planetariumChanged']}")
        any_change = True

    res_names = {"coins": "Монеты", "bombs": "Бомбы", "keys": "Ключи", "hearts": "Красн. HP", "soulHearts": "Синие HP"}
    for pd in diff.get("players") or []:
        plines: list[str] = []
        if pd.get("resDiff"):
            parts = [f"{res_names.get(k, k)} {v:+d}" for k, v in pd["resDiff"].items()]
            plines.append("  Ресурсы: " + ", ".join(parts))
        for it in pd.get("addedItems") or []:
            plines.append(f"  + {it}")
        for it in pd.get("removedItems") or []:
            plines.append(f"  - {it}")
        for tr in pd.get("addedTrinkets") or []:
            plines.append(f"  + [Тринкет] {tr}")
        for tr in pd.get("removedTrinkets") or []:
            plines.append(f"  - [Тринкет] {tr}")
        if plines:
            any_change = True
            lines.append("")
            lines.append(f"── {pd['name']} ──")
            lines.extend(plines)

    if not any_change:
        lines.append("Различий не найдено — сейвы совпадают.")
    return "\n".join(lines)
