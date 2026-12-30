#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Визуальный редактор save1.dat v2.7:
- Переключение вида инвентаря: «Список» или «Плитки» (4 колонки как в Айзеке).
- Редактор активных предметов с живым изменением зарядов (− [зар.] + и иконкой батарейки).
- Выбор предмета в руке (97 карт/рун/камней душ + 51 эффект пилюль + Horse Pill) и тринкетов (в руку / вплавить).
- Поддержка Чёрных сердец (soulHearts + blackMask) и живой пиксельный HUD сердец.
- Реальные пиксельные марки боссов на Post-it, портреты 41 персонажа, шрифт IsaacTeamMeat.
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import sys
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from history_manager import (
    BAG_PICKUP_NAMES,
    PLAYER_TYPE_NAMES,
    STAGE_LIST,
    TRINKET_GOLDEN_FLAG,
    HistoryManager,
    ItemCatalog,
    compute_checkpoint_hash,
    get_save_path,
)
from ui_widgets import SketchButton

# Воздушная скетчбук-палитра, откалиброванная под bg_isaac_menu.png (#ece3da)
DESK_BG = "#2b2421"
SHADOW_BG = "#16110e"
PAPER_BG = "#ece3da"
PAPER_WASH = "#f2ece2"
PAPER_CARD = "#f2ece2"
PAPER_ROW = "#ebe3d7"
PAPER_INNER = "#f7f2e9"
PAPER_ALT = "#e4d9cc"
PAPER_DEEP = "#d6c9b8"
STICKY_BG = "#f3ede1"
LINE_SOFT = "#c7b9a9"
LINE_MED = "#9a8b7d"
INK = "#241c19"
INK_SOFT = "#63554d"
INK_BORDER = "#8d7d70"
INK_FAINT = "#afa296"
BLOOD_RED = "#9a1d1d"
BLOOD_HOVER = "#b52626"
MOSS_GREEN = "#3d6b38"
MOSS_HOVER = "#4b8245"
GOLD_BG = "#c79a2e"
GOLD_HOVER = "#d9ac3c"
INK_BTN = "#3f302a"
INK_BTN_HOVER = "#544139"

FONT_FAMILY = "Segoe UI"
FONT_ISAAC = "Segoe UI"
_ISAAC_FONT_LOADED: str | None = None

PILL_GIANT_FLAG = 2048
PILL_COLOR_COUNT = 13


def load_isaac_font() -> str:
    """Приватно регистрирует IsaacTeamMeat.ttf в текущем процессе (до создания CTk)."""
    global FONT_ISAAC, _ISAAC_FONT_LOADED
    if _ISAAC_FONT_LOADED is not None:
        return _ISAAC_FONT_LOADED
    ttf_path = get_asset_path("IsaacTeamMeat.ttf")
    loaded = False
    if ttf_path and sys.platform == "win32":
        try:
            FR_PRIVATE = 0x10
            added = ctypes.windll.gdi32.AddFontResourceExW(str(ttf_path), FR_PRIVATE, 0)
            loaded = added > 0
        except Exception:
            loaded = False
    FONT_ISAAC = "IsaacTeamMeat" if loaded else "Segoe UI"
    _ISAAC_FONT_LOADED = FONT_ISAAC
    return FONT_ISAAC


POSTIT_MARKS: list[tuple[str, str, int, int]] = [
    # Row 0 (3): Heart, Isaac, Satan
    ("momsHeart", "Heart", 0, 0),
    ("isaac", "Isaac", 1, 0),
    ("satan", "Satan", 2, 0),
    # Row 1 (4): Rush, ???, Lamb, Hush
    ("bossRush", "Rush", 0, 1),
    ("blueBaby", "???", 1, 1),
    ("lamb", "Lamb", 2, 1),
    ("hush", "Hush", 3, 1),
    # Row 2 (3): Mother, Delirium, M.Satan
    ("mother", "Mother", 0, 2),
    ("delirium", "Delir.", 1, 2),
    ("megaSatan", "M.Satan", 2, 2),
]

PLAYER_DROPDOWN_ITEMS = [f"{pid}: {name}" for pid, name in sorted(PLAYER_TYPE_NAMES.items())]
STAGE_LABELS = [name for _, _, name in STAGE_LIST]


def decode_soul_and_black(soul_hearts: int, black_mask: int) -> tuple[int, int]:
    """Разбирает soulHearts + blackMask (как restoreHearts в main.lua) на (blue_soul, black_hearts)."""
    soul_total = max(0, int(soul_hearts or 0))
    mask = max(0, int(black_mask or 0))
    blue_soul = 0
    black_hearts = 0
    if soul_total > 0:
        slots = (soul_total + 1) // 2
        for s in range(slots):
            amt = min(2, soul_total - s * 2)
            if (mask >> s) & 1:
                black_hearts += amt
            else:
                blue_soul += amt
    return blue_soul, black_hearts


def encode_soul_and_black(blue_soul: int, black_hearts: int) -> tuple[int, int]:
    """Собирает (blue_soul, black_hearts) обратно в (soulHearts, blackMask) для main.lua."""
    b = max(0, int(blue_soul or 0))
    k = max(0, int(black_hearts or 0))
    total = b + k
    if total == 0:
        return 0, 0
    if b % 2 == 1 and k % 2 == 0:
        black_slots = k // 2
        mask = sum(1 << s for s in range(black_slots))
    else:
        blue_slots = b // 2
        black_slots = (k + 1) // 2
        mask = sum(1 << (blue_slots + s) for s in range(black_slots))
    return total, mask


def resolve_player_pill_effect(cp: dict, pill_color: int) -> tuple[int | None, bool]:
    """Переводит PillColor (1..13, +2048 Horse Pill) через cp['pills'] в (effect_id, is_giant)."""
    pc = int(pill_color or 0)
    if pc <= 0:
        return None, False
    is_giant = pc >= PILL_GIANT_FLAG
    base = pc % PILL_GIANT_FLAG
    if not (1 <= base <= PILL_COLOR_COUNT):
        return None, is_giant
    pool = cp.get("pills")
    if isinstance(pool, list) and base - 1 < len(pool):
        entry = pool[base - 1]
        if isinstance(entry, dict) and entry.get("e") is not None:
            try:
                eff = int(entry["e"])
                return (eff if eff >= 0 else None), is_giant
            except (TypeError, ValueError):
                return None, is_giant
    return None, is_giant


def assign_player_pill_effect(
    cp: dict, pd: dict, effect_id: int, slot: int = 0, giant: bool = False
) -> int:
    """Назначает пилюлю по эффекту через 13-цветный пул cp['pills'] (совместимо с main.lua)."""
    eff = int(effect_id)
    pool = cp.get("pills")
    if not isinstance(pool, list):
        pool = []
        cp["pills"] = pool
    while len(pool) < PILL_COLOR_COUNT:
        pool.append({"e": -1, "i": False})

    # 1. Ищем уже существующий цвет с таким эффектом
    chosen_color: int | None = None
    for idx in range(PILL_COLOR_COUNT):
        entry = pool[idx]
        if isinstance(entry, dict) and int(entry.get("e", -1)) == eff:
            chosen_color = idx + 1
            break

    # 2. Иначе занимаем цвет, который сейчас не держит ни один игрок
    if chosen_color is None:
        used_colors: set[int] = set()
        for p in cp.get("players") or []:
            if isinstance(p, dict):
                for pc in p.get("pills") or []:
                    if pc and int(pc) > 0:
                        used_colors.add(int(pc) % PILL_GIANT_FLAG)
        for c in range(PILL_COLOR_COUNT, 0, -1):
            if c not in used_colors:
                chosen_color = c
                break
        if chosen_color is None:
            chosen_color = PILL_COLOR_COUNT

    pool[chosen_color - 1] = {"e": eff, "i": True}
    pill_val = chosen_color + (PILL_GIANT_FLAG if giant else 0)

    pills = pd.setdefault("pills", [0, 0])
    while len(pills) <= slot:
        pills.append(0)
    pills[slot] = pill_val

    cards = pd.setdefault("cards", [0, 0])
    while len(cards) <= slot:
        cards.append(0)
    cards[slot] = 0
    return pill_val


def assign_player_card(pd: dict, card_id: int, slot: int = 0) -> None:
    """Кладет карту/руну/камень душ в карманный слот и очищает пилюлю в этом же слоте."""
    cards = pd.setdefault("cards", [0, 0])
    while len(cards) <= slot:
        cards.append(0)
    cards[slot] = int(card_id)

    pills = pd.setdefault("pills", [0, 0])
    while len(pills) <= slot:
        pills.append(0)
    pills[slot] = 0


def get_asset_path(name: str) -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / name)
    candidates.append(Path(__file__).resolve().parent / "assets" / name)
    for c in candidates:
        if c.is_file():
            return c
    return None


def _safe_int(text: str, default: int = 0) -> int:
    try:
        return max(0, int((text or "").strip() or "0"))
    except ValueError:
        return default


def _trunc(text: str, max_len: int = 12) -> str:
    s = (text or "").strip()
    return s if len(s) <= max_len else s[: max_len - 1].rstrip() + "…"


def _is_rune_label(label: str) -> bool:
    ll = (label or "").lower()
    return any(w in ll for w in ("рун", "rune", "soul of ", "душа "))


class ItemIconBank:
    """Ленивая загрузка 909 иконок предметов/тринкетов из item_icons.zip через нативный tk.PhotoImage."""

    def __init__(self, zip_path: Path | None):
        self._zip: zipfile.ZipFile | None = None
        self._names: set[str] = set()
        self._cache: dict[str, tk.PhotoImage | None] = {}
        self._tile_cache: dict[str, tk.PhotoImage | None] = {}
        if zip_path and zip_path.is_file():
            try:
                self._zip = zipfile.ZipFile(zip_path, "r")
                self._names = set(self._zip.namelist())
            except Exception:
                self._zip = None

    def _get(self, key: str) -> tk.PhotoImage | None:
        if key in self._cache:
            return self._cache[key]
        if not self._zip or key not in self._names:
            self._cache[key] = None
            return None
        try:
            raw = self._zip.read(key)
            im = tk.PhotoImage(data=base64.b64encode(raw))
        except (tk.TclError, KeyError, OSError):
            im = None
        self._cache[key] = im
        return im

    def _get_tile(self, key: str) -> tk.PhotoImage | None:
        if key in self._tile_cache:
            return self._tile_cache[key]
        base = self._get(key)
        if base is None:
            self._tile_cache[key] = None
            return None
        try:
            # 22x22 -> 44x44 без потерь и без PIL!
            zoomed = base.zoom(2, 2)
        except tk.TclError:
            zoomed = base
        self._tile_cache[key] = zoomed
        return zoomed

    def get_collectible(self, cid: int) -> tk.PhotoImage | None:
        return self._get(f"c/{int(cid)}.png")

    def get_collectible_tile(self, cid: int) -> tk.PhotoImage | None:
        return self._get_tile(f"c/{int(cid)}.png")

    def get_trinket(self, tid: int) -> tk.PhotoImage | None:
        base = int(tid) % TRINKET_GOLDEN_FLAG
        return self._get(f"t/{base}.png")

    def get_trinket_tile(self, tid: int) -> tk.PhotoImage | None:
        base = int(tid) % TRINKET_GOLDEN_FLAG
        return self._get_tile(f"t/{base}.png")

    def close(self):
        if self._zip:
            try:
                self._zip.close()
            except Exception:
                pass
            self._zip = None


class SaveEditorView(ctk.CTkFrame):
    """Встраиваемый визуальный редактор save1.dat с плитками, карманом, тринкетами и зарядами."""

    def __init__(
        self,
        parent,
        get_isaac_dir,
        history: HistoryManager,
        catalog: ItemCatalog,
        on_saved_callback,
        on_save_and_send_callback,
        on_status_callback,
    ):
        super().__init__(parent, fg_color=PAPER_BG, corner_radius=0)
        self.get_isaac_dir = get_isaac_dir
        self.history = history
        self.catalog = catalog
        self.on_saved = on_saved_callback
        self.on_save_and_send = on_save_and_send_callback
        self.on_status = on_status_callback

        self.cp: dict | None = None
        self.selected_player = 0
        self.dirty = False
        self._loaded_soul_black: tuple[int, int] = (0, 0)

        self.hash_var = ctk.StringVar(value="----")
        self.stage_var = ctk.StringVar(value="Basement I")
        self.player_type_var = ctk.StringVar(value="0: Isaac")
        self.search_var = ctk.StringVar(value="")
        self.pick_var = ctk.StringVar(value="")
        self.add_mode_var = ctk.StringVar(value="Пассив")
        self.view_mode_var = ctk.StringVar(value="Плитки")
        self.giant_pill_var = ctk.BooleanVar(value=False)
        self.golden_bomb_var = ctk.BooleanVar(value=False)
        self.golden_key_var = ctk.BooleanVar(value=False)
        self.ascent_var = ctk.BooleanVar(value=False)
        self.planet_var = ctk.StringVar(value="0 (1%)")

        self.stat_vars: dict[str, ctk.StringVar] = {
            "maxHearts": ctk.StringVar(value="0"),
            "hearts": ctk.StringVar(value="0"),
            "blueSoul": ctk.StringVar(value="0"),
            "blackHearts": ctk.StringVar(value="0"),
            "boneHearts": ctk.StringVar(value="0"),
            "coins": ctk.StringVar(value="0"),
            "bombs": ctk.StringVar(value="0"),
            "keys": ctk.StringVar(value="0"),
        }
        self._search_map: dict[str, object] = {}
        self._inv_summary_text: str = "Инвентарь (0 предметов)"
        self._mark_hitboxes: list[tuple[str, float, float, float, float]] = []
        self._postit_img: tk.PhotoImage | None = None
        self._pixel_icons: dict[str, tk.PhotoImage] = {}
        self._mark_icons: dict[tuple[str, bool], tk.PhotoImage] = {}
        self._char_icons: dict[int, tk.PhotoImage] = {}
        self.item_icons = ItemIconBank(get_asset_path("item_icons.zip"))

        self._load_sprites()
        self._build_ui()

    def _load_img(self, fname: str) -> tk.PhotoImage | None:
        p = get_asset_path(fname)
        if not p:
            return None
        try:
            return tk.PhotoImage(file=str(p))
        except tk.TclError:
            return None

    def _load_sprites(self):
        self._postit_img = self._load_img("postit_marks.png")
        for key, fname in (
            ("maxHearts", "ico_empty_heart.png"),
            ("hearts", "ico_heart.png"),
            ("halfHeart", "ico_half_heart.png"),
            ("blueSoul", "ico_soul.png"),
            ("halfSoul", "ico_half_soul.png"),
            ("blackHearts", "ico_black.png"),
            ("halfBlack", "ico_half_black.png"),
            ("boneHearts", "ico_bone.png"),
            ("emptyBone", "ico_empty_bone.png"),
            ("coins", "ico_coin.png"),
            ("bombs", "ico_bomb.png"),
            ("keys", "ico_key.png"),
            ("goldenBomb", "ico_gbomb.png"),
            ("goldenKey", "ico_gkey.png"),
            ("megaSatan", "ico_mega_satan.png"),
            ("search", "ico_search.png"),
            ("card", "ico_card.png"),
            ("pill", "ico_pill.png"),
            ("rune", "ico_rune.png"),
            ("battery", "ico_battery.png"),
        ):
            im = self._load_img(fname)
            if im:
                self._pixel_icons[key] = im

        for key, _label, _col, _row in POSTIT_MARKS:
            im_on = self._load_img(f"mark_{key}_on.png")
            im_off = self._load_img(f"mark_{key}_off.png")
            if im_on:
                self._mark_icons[(key, True)] = im_on
            if im_off:
                self._mark_icons[(key, False)] = im_off

        for pid in range(41):
            im = self._load_img(f"char_{pid}.png")
            if im:
                self._char_icons[pid] = im

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=0, minsize=270)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ЛЕВАЯ КОЛОНКА (Этаж + Post-it + Мега Сатана + Сохранение)
        left = ctk.CTkFrame(
            self, fg_color=PAPER_WASH, corner_radius=7, border_width=1, border_color=LINE_SOFT
        )
        left.grid(row=0, column=0, sticky="nsew", padx=(2, 5), pady=2)

        top_l = ctk.CTkFrame(left, fg_color="transparent")
        top_l.pack(fill="x", padx=9, pady=(4, 1))
        ctk.CTkLabel(
            top_l, text="ЗАБЕГ И МАРКИ", font=ctk.CTkFont(family=FONT_ISAAC, size=12), text_color=INK
        ).pack(side="left")
        ctk.CTkLabel(
            top_l,
            textvariable=self.hash_var,
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            fg_color=BLOOD_RED,
            text_color="#fff7ea",
            corner_radius=5,
            padx=7,
            pady=1,
        ).pack(side="right")

        row_st = ctk.CTkFrame(left, fg_color="transparent")
        row_st.pack(fill="x", padx=9, pady=(0, 1))
        self.stage_combo = ctk.CTkComboBox(
            row_st,
            values=STAGE_LABELS,
            variable=self.stage_var,
            height=25,
            fg_color=PAPER_INNER,
            border_width=1,
            border_color=LINE_SOFT,
            button_color=PAPER_ALT,
            button_hover_color=PAPER_DEEP,
            dropdown_fg_color=PAPER_INNER,
            dropdown_text_color=INK,
            dropdown_hover_color=PAPER_ALT,
            text_color=INK,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_stage_changed,
        )
        self.stage_combo.pack(side="left", fill="x", expand=True, padx=(0, 4))
        SketchButton(
            row_st, text="↻", width=30, height=25, variant="paper", bg=PAPER_WASH,
            font_family=FONT_FAMILY, font_size=12, command=self.reload_from_disk,
        ).pack(side="right")

        self.postit_canvas = tk.Canvas(
            left, width=256, height=182, bg=PAPER_WASH, highlightthickness=0, cursor="hand2"
        )
        self.postit_canvas.pack(padx=4, pady=(0, 1))
        self.postit_canvas.bind("<Button-1>", self._on_postit_click)

        self.mega_btn = SketchButton(
            left,
            text="Мега Сатана: ЗАКРЫТА",
            variant="paper",
            icon=self._pixel_icons.get("megaSatan"),
            height=25,
            bg=PAPER_WASH,
            font_family=FONT_ISAAC,
            font_size=10,
            command=self._toggle_mega_satan,
        )
        self.mega_btn.pack(fill="x", padx=9, pady=(0, 1))

        # Компактная строка v2.2: Ascent (Beast/Home) + Планетарий (пропущенные сокровищницы 0..6)
        v22_row = ctk.CTkFrame(left, fg_color="transparent", height=22)
        v22_row.pack(fill="x", padx=9, pady=(0, 2))
        self.ascent_chk = ctk.CTkCheckBox(
            v22_row, text="Ascent", variable=self.ascent_var, width=68,
            checkbox_width=14, checkbox_height=14, border_width=1, border_color=LINE_MED,
            fg_color=BLOOD_RED, hover_color=BLOOD_HOVER, text_color=INK,
            font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            command=self._on_ascent_toggled,
        )
        self.ascent_chk.pack(side="left")

        pl_box = ctk.CTkFrame(v22_row, fg_color="transparent")
        pl_box.pack(side="right")
        ctk.CTkLabel(
            pl_box, text="Планет.:", font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            text_color=INK_SOFT, height=18,
        ).pack(side="left", padx=(0, 2))
        ctk.CTkButton(
            pl_box, text="−", width=18, height=18, fg_color=PAPER_ALT, hover_color=PAPER_DEEP,
            border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda: self._adjust_planetarium(-1),
        ).pack(side="left", padx=1)
        self.planet_lbl = ctk.CTkLabel(
            pl_box, textvariable=self.planet_var, width=54, height=18,
            font=ctk.CTkFont(family="Consolas", size=9, weight="bold"), text_color=INK,
        )
        self.planet_lbl.pack(side="left", padx=1)
        ctk.CTkButton(
            pl_box, text="+", width=18, height=18, fg_color=MOSS_GREEN, hover_color=MOSS_HOVER,
            border_width=0, text_color="#fffaf0",
            font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda: self._adjust_planetarium(1),
        ).pack(side="left", padx=(1, 0))

        self.dirty_lbl = ctk.CTkLabel(
            left,
            text="Клик по стикеру — перекл. марки",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=INK_SOFT,
            height=14,
        )
        self.dirty_lbl.pack(anchor="center", pady=(0, 1))

        SketchButton(
            left,
            text="Сохранить в save1.dat",
            variant="hero",
            height=28,
            bg=PAPER_WASH,
            font_family=FONT_ISAAC,
            font_size=11,
            command=lambda: self._save_changes(and_send=False),
        ).pack(fill="x", padx=9, pady=(0, 2))

        SketchButton(
            left,
            text="Сохранить и отправить другу",
            variant="paper",
            height=24,
            bg=PAPER_WASH,
            font_family=FONT_ISAAC,
            font_size=10,
            command=lambda: self._save_changes(and_send=True),
        ).pack(fill="x", padx=9, pady=(0, 3))

        # ПРАВАЯ КОЛОНКА (фиксируем высоту под рабочую область вкладки, чтобы не перекрывать статус-бар)
        right = ctk.CTkFrame(
            self, fg_color=PAPER_WASH, corner_radius=7, border_width=1, border_color=LINE_SOFT, height=388
        )
        right.grid(row=0, column=1, sticky="nsew", padx=(2, 2), pady=2)
        right.pack_propagate(False)

        # Выбор игрока + портрет
        p_row = ctk.CTkFrame(right, fg_color="transparent", height=34)
        p_row.pack(fill="x", padx=8, pady=(5, 2))
        self.player_seg = ctk.CTkSegmentedButton(
            p_row,
            values=["P1"],
            fg_color=PAPER_ALT,
            selected_color=INK_BTN,
            selected_hover_color=INK_BTN_HOVER,
            unselected_color=PAPER_ALT,
            unselected_hover_color=PAPER_DEEP,
            text_color=INK,
            height=26,
            font=ctk.CTkFont(family=FONT_ISAAC, size=10),
            command=self._on_player_switch,
        )
        self.player_seg.pack(side="left", padx=(0, 6))

        self.char_portrait_wrap = ctk.CTkFrame(
            p_row, width=34, height=34, fg_color=PAPER_ROW, corner_radius=6, border_width=1, border_color=LINE_SOFT
        )
        self.char_portrait_wrap.pack_propagate(False)
        self.char_portrait_wrap.pack(side="right", padx=(5, 0))
        self.char_portrait_lbl = tk.Label(self.char_portrait_wrap, bg=PAPER_ROW, bd=0)
        self.char_portrait_lbl.pack(expand=True)

        self.ptype_combo = ctk.CTkComboBox(
            p_row,
            values=PLAYER_DROPDOWN_ITEMS,
            variable=self.player_type_var,
            width=148,
            height=26,
            fg_color=PAPER_INNER,
            border_width=1,
            border_color=LINE_SOFT,
            button_color=PAPER_ALT,
            button_hover_color=PAPER_DEEP,
            dropdown_fg_color=PAPER_INNER,
            dropdown_text_color=INK,
            dropdown_hover_color=PAPER_ALT,
            text_color=INK,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_player_type_changed,
        )
        self.ptype_combo.pack(side="right")

        # Кнопка мешка T. Cain (показывается только для T. Cain или если мешок не пуст)
        self.bag_btn = SketchButton(
            p_row, text="Мешок (0/8)", width=90, height=25, variant="gold", bg=PAPER_WASH,
            font_family=FONT_ISAAC, font_size=9, command=self._open_bag_modal,
        )

        # Блок сердец + ресурсов + КОМПАКТНАЯ СТРОКА ТЕКУЩЕЙ ЭКИПИРОВКИ (В руке + Тринкет)
        stats_box = ctk.CTkFrame(
            right, fg_color=PAPER_ROW, corner_radius=6, border_width=1, border_color=LINE_SOFT
        )
        stats_box.pack(fill="x", padx=8, pady=(0, 3))

        hud_row = ctk.CTkFrame(stats_box, fg_color="transparent")
        hud_row.pack(fill="x", padx=6, pady=(3, 1))
        ctk.CTkLabel(
            hud_row, text="ЗДОРОВЬЕ:", font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            text_color=INK, width=78, anchor="w", height=18,
        ).pack(side="left")
        self.hearts_hud_canvas = tk.Canvas(
            hud_row, width=320, height=20, bg=PAPER_ROW, highlightthickness=0
        )
        self.hearts_hud_canvas.pack(side="left", fill="x", expand=True)

        tk.Frame(stats_box, height=1, bg=LINE_SOFT).pack(fill="x", padx=6, pady=(1, 1))

        hearts_grid = ctk.CTkFrame(stats_box, fg_color="transparent")
        hearts_grid.pack(fill="x", padx=4, pady=(0, 1))
        for c in range(5):
            hearts_grid.grid_columnconfigure(c, weight=1)

        heart_keys = {"maxHearts", "hearts", "blueSoul", "blackHearts", "boneHearts"}
        for key, lbl, col in (
            ("maxHearts", "Конт", 0),
            ("hearts", "Красн", 1),
            ("blueSoul", "Синие", 2),
            ("blackHearts", "Чёрн", 3),
            ("boneHearts", "Кость", 4),
        ):
            cell = ctk.CTkFrame(hearts_grid, fg_color="transparent")
            cell.grid(row=0, column=col, sticky="ew", padx=1, pady=0)
            ico = self._pixel_icons.get(key)
            if ico:
                tk.Label(cell, image=ico, bg=PAPER_ROW, bd=0).pack(side="left", padx=(2, 2))
            else:
                ctk.CTkLabel(cell, text=lbl, font=ctk.CTkFont(size=9), text_color=INK_SOFT).pack(side="left")
            ent = ctk.CTkEntry(
                cell, textvariable=self.stat_vars[key], width=36, height=21,
                fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
                font=ctk.CTkFont(family="Consolas", size=11, weight="bold"), justify="center",
            )
            ent.pack(side="left", padx=(1, 1))
            if key in heart_keys:
                ent.bind("<KeyRelease>", lambda _e: self._draw_hearts_hud_from_vars())
            ent.bind("<FocusOut>", lambda _e: self._apply_stat_vars())
            ent.bind("<Return>", lambda _e: self._apply_stat_vars())

        res_grid = ctk.CTkFrame(stats_box, fg_color="transparent")
        res_grid.pack(fill="x", padx=4, pady=(1, 2))
        for c in range(4):
            res_grid.grid_columnconfigure(c, weight=1)

        for key, lbl, col in (("coins", "Мон.", 0), ("bombs", "Бомб.", 1), ("keys", "Ключ.", 2)):
            cell = ctk.CTkFrame(res_grid, fg_color="transparent")
            cell.grid(row=0, column=col, sticky="ew", padx=1, pady=0)
            ico = self._pixel_icons.get(key)
            if ico:
                tk.Label(cell, image=ico, bg=PAPER_ROW, bd=0).pack(side="left", padx=(3, 2))
            ent = ctk.CTkEntry(
                cell, textvariable=self.stat_vars[key], width=40, height=21,
                fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
                font=ctk.CTkFont(family="Consolas", size=11, weight="bold"), justify="center",
            )
            ent.pack(side="left", padx=(1, 1))
            ent.bind("<FocusOut>", lambda _e: self._apply_stat_vars())
            ent.bind("<Return>", lambda _e: self._apply_stat_vars())

        gold_cell = ctk.CTkFrame(res_grid, fg_color="transparent")
        gold_cell.grid(row=0, column=3, sticky="ew", padx=1, pady=0)
        if "goldenBomb" in self._pixel_icons:
            tk.Label(gold_cell, image=self._pixel_icons["goldenBomb"], bg=PAPER_ROW, bd=0).pack(side="left", padx=(0, 1))
        ctk.CTkCheckBox(
            gold_cell, text="", variable=self.golden_bomb_var, width=18,
            checkbox_width=14, checkbox_height=14, border_width=1, border_color=LINE_MED, fg_color=GOLD_BG,
            command=self._apply_stat_vars,
        ).pack(side="left", padx=(0, 6))
        if "goldenKey" in self._pixel_icons:
            tk.Label(gold_cell, image=self._pixel_icons["goldenKey"], bg=PAPER_ROW, bd=0).pack(side="left", padx=(0, 1))
        ctk.CTkCheckBox(
            gold_cell, text="", variable=self.golden_key_var, width=18,
            checkbox_width=14, checkbox_height=14, border_width=1, border_color=LINE_MED, fg_color=GOLD_BG,
            command=self._apply_stat_vars,
        ).pack(side="left")

        # Строка экипировки: В руке (карта/руна/пилюля) + Тринкет в руке
        tk.Frame(stats_box, height=1, bg=LINE_SOFT).pack(fill="x", padx=6, pady=(1, 1))
        self.loadout_strip = ctk.CTkFrame(stats_box, fg_color="transparent", height=24)
        self.loadout_strip.pack_propagate(False)
        self.loadout_strip.pack(fill="x", padx=5, pady=(0, 2))
        self.loadout_pocket_frame = ctk.CTkFrame(self.loadout_strip, fg_color="transparent")
        self.loadout_pocket_frame.pack(side="left", fill="x", expand=True)
        tk.Frame(self.loadout_strip, width=1, bg=LINE_SOFT).pack(side="left", fill="y", padx=4, pady=2)
        self.loadout_trink_frame = ctk.CTkFrame(self.loadout_strip, fg_color="transparent")
        self.loadout_trink_frame.pack(side="left", fill="x", expand=True)

        # 4-режимный пикер: Пассив | Актив | Тринкет | В руке
        mode_hdr = ctk.CTkFrame(right, fg_color="transparent")
        mode_hdr.pack(fill="x", padx=8, pady=(0, 2))
        ctk.CTkLabel(
            mode_hdr, text="Добавить / надеть:", font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            text_color=INK_SOFT, anchor="w", height=18,
        ).pack(side="left", padx=(1, 6))
        self.add_mode_seg = ctk.CTkSegmentedButton(
            mode_hdr,
            values=["Пассив", "Актив", "Тринкет", "В руке"],
            variable=self.add_mode_var,
            fg_color=PAPER_ALT,
            selected_color=INK_BTN,
            selected_hover_color=INK_BTN_HOVER,
            unselected_color=PAPER_ALT,
            unselected_hover_color=PAPER_DEEP,
            text_color=INK,
            height=22,
            font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            command=self._on_add_mode_changed,
        )
        self.add_mode_seg.pack(side="right")
        self._sync_seg_colors(self.add_mode_seg, self.add_mode_var.get())

        add_bar = ctk.CTkFrame(right, fg_color="transparent")
        add_bar.pack(fill="x", padx=8, pady=(0, 2))
        if "search" in self._pixel_icons:
            tk.Label(add_bar, image=self._pixel_icons["search"], bg=PAPER_WASH, bd=0).pack(side="left", padx=(0, 2))
        self.search_entry = ctk.CTkEntry(
            add_bar, textvariable=self.search_var, width=68, height=25,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
        )
        self.search_entry.pack(side="left", padx=(0, 3))
        self.search_entry.bind("<KeyRelease>", lambda _e: self._refresh_search_results())

        self.pick_combo = ctk.CTkComboBox(
            add_bar, values=["—"], variable=self.pick_var, height=25,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT,
            button_color=PAPER_ALT, button_hover_color=PAPER_DEEP,
            dropdown_fg_color=PAPER_INNER, dropdown_text_color=INK, dropdown_hover_color=PAPER_ALT,
            text_color=INK, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_pick_changed,
        )
        self.pick_combo.pack(side="left", fill="x", expand=True, padx=(0, 3))

        self.pick_preview_wrap = ctk.CTkFrame(
            add_bar, width=26, height=25, fg_color=PAPER_INNER, corner_radius=4, border_width=1, border_color=LINE_SOFT
        )
        self.pick_preview_wrap.pack_propagate(False)
        self.pick_preview_wrap.pack(side="left", padx=(0, 3))
        self.pick_preview_lbl = tk.Label(self.pick_preview_wrap, bg=PAPER_INNER, bd=0)
        self.pick_preview_lbl.pack(expand=True)

        # Кнопка действия справа + опциональные элементы (Вплав. / ×2 Horse Pill) СЛЕВА от неё
        self.add_primary_btn = SketchButton(
            add_bar, text="+ Доб.", variant="hero", width=62, height=26,
            bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=10,
            command=lambda: self._add_selected_item(smelt=False),
        )
        self.add_primary_btn.pack(side="right")

        self.add_right_opts = ctk.CTkFrame(add_bar, fg_color="transparent")
        self.giant_pill_chk = ctk.CTkCheckBox(
            self.add_right_opts, text="×2", variable=self.giant_pill_var, width=38,
            checkbox_width=14, checkbox_height=14, border_width=1, border_color=LINE_MED,
            fg_color=GOLD_BG, text_color=INK, font=ctk.CTkFont(family="Consolas", size=10, weight="bold"),
        )
        self.smelt_btn = SketchButton(
            self.add_right_opts, text="Вплав.", variant="paper", width=52, height=26,
            bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=9,
            command=lambda: self._add_selected_item(smelt=True),
        )

        # Шапка инвентаря (при наведении на плитку показывает полное имя предмета!) + переключатель Список/Плитки
        inv_hdr = ctk.CTkFrame(right, fg_color="transparent")
        inv_hdr.pack(fill="x", padx=8, pady=(1, 1))
        self.inv_hdr_lbl = ctk.CTkLabel(
            inv_hdr, text=self._inv_summary_text, font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            text_color=INK_SOFT, anchor="w", height=20,
        )
        self.inv_hdr_lbl.pack(side="left", fill="x", expand=True, padx=(1, 4))

        self.view_mode_seg = ctk.CTkSegmentedButton(
            inv_hdr,
            values=["Список", "Плитки"],
            variable=self.view_mode_var,
            fg_color=PAPER_ALT,
            selected_color=INK_BTN,
            selected_hover_color=INK_BTN_HOVER,
            unselected_color=PAPER_ALT,
            unselected_hover_color=PAPER_DEEP,
            text_color=INK,
            height=21,
            font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            command=self._on_view_mode_changed,
        )
        self.view_mode_seg.pack(side="right")
        self._sync_seg_colors(self.view_mode_seg, self.view_mode_var.get())

        self.inv_scroll = ctk.CTkScrollableFrame(
            right,
            height=170,
            fg_color=PAPER_INNER,
            corner_radius=6,
            border_width=1,
            border_color=LINE_SOFT,
            scrollbar_button_color=LINE_MED,
            scrollbar_button_hover_color=INK_BTN,
        )
        self.inv_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        self._refresh_search_results()
        self._draw_postit()
        self._draw_hearts_hud_from_vars()
        self._refresh_loadout_strip()

    # ========================================================================
    # Загрузка и синхронизация
    # ========================================================================
    @staticmethod
    def _sync_seg_colors(seg, active_val: str):
        try:
            for val, btn in seg._buttons_dict.items():
                btn.configure(text_color="#fff7ea" if val == active_val else INK)
        except Exception:
            pass

    def reload_from_disk(self):
        d = self.get_isaac_dir()
        if not d:
            self.cp = None
            self.hash_var.set("----")
            self._loaded_soul_black = (0, 0)
            self._draw_postit()
            self._draw_hearts_hud_from_vars()
            self._refresh_loadout_strip()
            self._update_char_portrait(0)
            self._render_inventory()
            return
        sp = get_save_path(d)
        if not sp.is_file():
            self.cp = None
            self.hash_var.set("----")
            self.dirty = False
            self._loaded_soul_black = (0, 0)
            self._draw_postit()
            self._draw_hearts_hud_from_vars()
            self._refresh_loadout_strip()
            self._update_char_portrait(0)
            self._render_inventory()
            return
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("players"):
                raise ValueError("Некорректный save1.dat")
            self.cp = copy.deepcopy(data)
            self.selected_player = 0
            self.dirty = False
            self._sync_ui_from_cp()
        except Exception as exc:
            self.on_status(f"Ошибка загрузки save1.dat в редактор: {exc}", BLOOD_RED)

    def _update_char_portrait(self, pid: int):
        im = self._char_icons.get(int(pid))
        if im:
            self.char_portrait_lbl.configure(image=im, text="")
        else:
            self.char_portrait_lbl.configure(image="", text="?", fg=INK_SOFT)

    def _sync_ui_from_cp(self):
        if not self.cp:
            return
        st_name = self.cp.get("stageName") or "Basement I"
        if st_name in STAGE_LABELS:
            self.stage_var.set(st_name)
        else:
            st, stt = int(self.cp.get("stage", 1)), int(self.cp.get("stageType", 0))
            matched = next((n for s, t, n in STAGE_LIST if s == st and t == stt), None)
            self.stage_var.set(matched or st_name)

        rs = self.cp.setdefault("runState", {})
        if bool(rs.get("megaSatanDoorOpen")):
            self.mega_btn.configure(text="Мега Сатана: ОТКРЫТА", variant="gold")
        else:
            self.mega_btn.configure(text="Мега Сатана: ЗАКРЫТА", variant="paper")

        self.ascent_var.set(bool(rs.get("ascent")))
        skipped = max(0, min(6, int(rs.get("treasureRoomsSkipped", 0) or 0)))
        self.planet_var.set(f"{skipped} ({min(100, 1 + skipped * 20)}%)")

        players = self.cp.get("players") or []
        seg_vals = [
            f"P{i + 1}: {PLAYER_TYPE_NAMES.get(int(p.get('playerType', 0)), '?')}"
            for i, p in enumerate(players)
        ] or ["P1"]
        self.player_seg.configure(values=seg_vals)
        if self.selected_player >= len(players):
            self.selected_player = 0
        self.player_seg.set(seg_vals[self.selected_player])
        self._sync_seg_colors(self.player_seg, seg_vals[self.selected_player])

        self._sync_player_fields()
        self._draw_postit()
        self._render_inventory()
        self._refresh_hash_badge()

    def _current_player(self) -> dict | None:
        if not self.cp:
            return None
        players = self.cp.get("players") or []
        return players[self.selected_player] if 0 <= self.selected_player < len(players) else None

    def _sync_player_fields(self):
        pd = self._current_player()
        if not pd:
            return
        pt = int(pd.get("playerType", 0) or 0)
        self.player_type_var.set(f"{pt}: {PLAYER_TYPE_NAMES.get(pt, f'#{pt}')}")
        self._update_char_portrait(pt)

        self.stat_vars["maxHearts"].set(str(int(pd.get("maxHearts", 0) or 0)))
        self.stat_vars["hearts"].set(str(int(pd.get("hearts", 0) or 0)))
        blue_s, black_h = decode_soul_and_black(pd.get("soulHearts", 0), pd.get("blackMask", 0))
        self._loaded_soul_black = (blue_s, black_h)
        self.stat_vars["blueSoul"].set(str(blue_s))
        self.stat_vars["blackHearts"].set(str(black_h))
        self.stat_vars["boneHearts"].set(str(int(pd.get("boneHearts", 0) or 0)))
        self.stat_vars["coins"].set(str(int(pd.get("coins", 0) or 0)))
        self.stat_vars["bombs"].set(str(int(pd.get("bombs", 0) or 0)))
        self.stat_vars["keys"].set(str(int(pd.get("keys", 0) or 0)))

        self.golden_bomb_var.set(bool(pd.get("goldenBomb")))
        self.golden_key_var.set(bool(pd.get("goldenKey")))
        self._refresh_bag_button(pd)
        self._draw_hearts_hud(
            int(pd.get("maxHearts", 0) or 0),
            int(pd.get("hearts", 0) or 0),
            int(pd.get("soulHearts", 0) or 0),
            int(pd.get("blackMask", 0) or 0),
            int(pd.get("boneHearts", 0) or 0),
        )
        self._refresh_loadout_strip()

    def _refresh_loadout_strip(self):
        for w in self.loadout_pocket_frame.winfo_children():
            w.destroy()
        for w in self.loadout_trink_frame.winfo_children():
            w.destroy()

        pd = self._current_player()

        def _jump_mode(mode: str):
            self.add_mode_var.set(mode)
            self._on_add_mode_changed(mode)

        # --- Левая часть: В руке (карта / руна / пилюля) ---
        lbl_p = ctk.CTkLabel(
            self.loadout_pocket_frame, text="В РУКЕ:", font=ctk.CTkFont(family=FONT_ISAAC, size=8),
            text_color=INK_SOFT, height=18,
        )
        lbl_p.pack(side="left", padx=(2, 3))
        lbl_p.bind("<Button-1>", lambda _e: _jump_mode("В руке"))

        card_id = int((pd.get("cards") or [0])[0] or 0) if pd else 0
        pill_col = int((pd.get("pills") or [0])[0] or 0) if pd else 0
        if card_id > 0:
            clabel = self.catalog.get_card_short(card_id)
            ikey = "rune" if _is_rune_label(self.catalog.get_card_label(card_id)) else "card"
            if ikey in self._pixel_icons:
                il = tk.Label(self.loadout_pocket_frame, image=self._pixel_icons[ikey], bg=PAPER_ROW, bd=0, cursor="hand2")
                il.pack(side="left", padx=(0, 2))
                il.bind("<Button-1>", lambda _e: _jump_mode("В руке"))
            nl = ctk.CTkLabel(
                self.loadout_pocket_frame, text=_trunc(clabel, 14),
                font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"), text_color=INK, cursor="hand2",
            )
            nl.pack(side="left")
            nl.bind("<Button-1>", lambda _e: _jump_mode("В руке"))
            ctk.CTkButton(
                self.loadout_pocket_frame, text="✕", width=18, height=18, fg_color="transparent",
                hover_color=PAPER_DEEP, text_color=BLOOD_RED, font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda: self._clear_pocket_slot(0),
            ).pack(side="right", padx=(2, 0))
        elif pill_col > 0 and self.cp:
            eff_id, is_giant = resolve_player_pill_effect(self.cp, pill_col)
            plabel = self.catalog.get_pill_short(eff_id) if eff_id is not None else f"Pill #{pill_col % PILL_GIANT_FLAG}"
            if is_giant:
                plabel = f"×2 {plabel}"
            if "pill" in self._pixel_icons:
                il = tk.Label(self.loadout_pocket_frame, image=self._pixel_icons["pill"], bg=PAPER_ROW, bd=0, cursor="hand2")
                il.pack(side="left", padx=(0, 2))
                il.bind("<Button-1>", lambda _e: _jump_mode("В руке"))
            nl = ctk.CTkLabel(
                self.loadout_pocket_frame, text=_trunc(plabel, 14),
                font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"), text_color=INK, cursor="hand2",
            )
            nl.pack(side="left")
            nl.bind("<Button-1>", lambda _e: _jump_mode("В руке"))
            ctk.CTkButton(
                self.loadout_pocket_frame, text="✕", width=18, height=18, fg_color="transparent",
                hover_color=PAPER_DEEP, text_color=BLOOD_RED, font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda: self._clear_pocket_slot(0),
            ).pack(side="right", padx=(2, 0))
        else:
            nl = ctk.CTkLabel(
                self.loadout_pocket_frame, text="пусто (выбрать)",
                font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=INK_SOFT, cursor="hand2",
            )
            nl.pack(side="left")
            nl.bind("<Button-1>", lambda _e: _jump_mode("В руке"))

        # --- Правая часть: Тринкет в руке ---
        lbl_t = ctk.CTkLabel(
            self.loadout_trink_frame, text="ТРИНК:", font=ctk.CTkFont(family=FONT_ISAAC, size=8),
            text_color=INK_SOFT, height=18,
        )
        lbl_t.pack(side="left", padx=(2, 3))
        lbl_t.bind("<Button-1>", lambda _e: _jump_mode("Тринкет"))

        held = [int(t) for t in ((pd.get("trinkets") or []) if pd else []) if t and int(t) > 0]
        if held:
            im0 = self.item_icons.get_trinket(held[0])
            if im0:
                il = tk.Label(self.loadout_trink_frame, image=im0, bg=PAPER_ROW, bd=0, cursor="hand2")
                il.pack(side="left", padx=(0, 2))
                il.bind("<Button-1>", lambda _e: _jump_mode("Тринкет"))
            short_t = _trunc(self.catalog.get_trinket_short(held[0]), 12)
            if len(held) > 1:
                short_t += f" +{len(held) - 1}"
            nl = ctk.CTkLabel(
                self.loadout_trink_frame, text=short_t,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"), text_color=INK, cursor="hand2",
            )
            nl.pack(side="left")
            nl.bind("<Button-1>", lambda _e: _jump_mode("Тринкет"))
            ctk.CTkButton(
                self.loadout_trink_frame, text="✕", width=18, height=18, fg_color="transparent",
                hover_color=PAPER_DEEP, text_color=BLOOD_RED, font=ctk.CTkFont(size=10, weight="bold"),
                command=lambda: self._remove_trinket("held", 0),
            ).pack(side="right", padx=(2, 0))
        else:
            nl = ctk.CTkLabel(
                self.loadout_trink_frame, text="нет (выбрать)",
                font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=INK_SOFT, cursor="hand2",
            )
            nl.pack(side="left")
            nl.bind("<Button-1>", lambda _e: _jump_mode("Тринкет"))

    def _clear_pocket_slot(self, slot: int = 0):
        pd = self._current_player()
        if not pd:
            return
        cards = pd.setdefault("cards", [0, 0])
        pills = pd.setdefault("pills", [0, 0])
        if slot < len(cards):
            cards[slot] = 0
        if slot < len(pills):
            pills[slot] = 0
        self._mark_dirty()
        self._refresh_loadout_strip()

    def _refresh_hash_badge(self):
        if not self.cp:
            self.hash_var.set("----")
            self.dirty_lbl.configure(text="save1.dat не найден", text_color=INK_SOFT)
            return
        h = compute_checkpoint_hash(self.cp)
        self.cp["hash"] = h
        self.hash_var.set(f"#{h}")
        if self.dirty:
            self.dirty_lbl.configure(text="● Есть несохранённые правки", text_color=BLOOD_RED)
        else:
            self.dirty_lbl.configure(text="Клик по стикеру — перекл. марки", text_color=INK_SOFT)

    def _mark_dirty(self):
        self.dirty = True
        self._refresh_hash_badge()

    # ========================================================================
    # Живой пиксельный HUD сердец
    # ========================================================================
    def _draw_hearts_hud_from_vars(self):
        max_h = _safe_int(self.stat_vars["maxHearts"].get())
        red_h = _safe_int(self.stat_vars["hearts"].get())
        blue_s = _safe_int(self.stat_vars["blueSoul"].get())
        black_h = _safe_int(self.stat_vars["blackHearts"].get())
        bone_h = _safe_int(self.stat_vars["boneHearts"].get())

        pd = self._current_player()
        if pd and (blue_s, black_h) == self._loaded_soul_black:
            soul_total = int(pd.get("soulHearts", 0) or 0)
            black_mask = int(pd.get("blackMask", 0) or 0)
        else:
            soul_total, black_mask = encode_soul_and_black(blue_s, black_h)
        self._draw_hearts_hud(max_h, red_h, soul_total, black_mask, bone_h)

    def _draw_hearts_hud(self, max_h: int, red_h: int, soul_total: int, black_mask: int, bone_h: int):
        c = self.hearts_hud_canvas
        c.delete("all")
        items: list[str] = []
        red_containers = max(0, max_h // 2)
        rem_red = max(0, red_h)
        for _ in range(red_containers):
            if rem_red >= 2:
                items.append("hearts")
                rem_red -= 2
            elif rem_red == 1:
                items.append("halfHeart")
                rem_red -= 1
            else:
                items.append("maxHearts")
        for _ in range(max(0, bone_h)):
            if rem_red > 0:
                items.append("boneHearts")
                rem_red = max(0, rem_red - 2)
            else:
                items.append("emptyBone")
        if soul_total > 0:
            slots = (soul_total + 1) // 2
            for s in range(slots):
                amt = min(2, soul_total - s * 2)
                is_black = bool((black_mask >> s) & 1)
                if is_black:
                    items.append("blackHearts" if amt >= 2 else "halfBlack")
                else:
                    items.append("blueSoul" if amt >= 2 else "halfSoul")
        if not items:
            c.create_text(4, 10, anchor="w", text="нет сердец (0)", fill=INK_SOFT, font=(FONT_FAMILY, 9, "italic"))
            return
        shown = items[:12]
        extra = len(items) - len(shown)
        x = 11
        for key in shown:
            im = self._pixel_icons.get(key)
            if im:
                c.create_image(x, 10, image=im)
            x += 21
        if extra > 0:
            c.create_text(x + 2, 10, anchor="w", text=f"+{extra}", fill=INK_SOFT, font=("Consolas", 9, "bold"))

    # ========================================================================
    # Post-it марки боссов
    # ========================================================================
    def _draw_postit(self):
        c = self.postit_canvas
        c.delete("all")
        self._mark_hitboxes.clear()
        if self._postit_img:
            c.create_image(128, 91, image=self._postit_img)
        else:
            c.create_rectangle(10, 6, 246, 176, fill=STICKY_BG, outline=LINE_MED, width=1)
        km = (self.cp.get("killedMarks") or {}) if self.cp else {}
        row_counts = {0: 3, 1: 4, 2: 3}
        cell_h, start_y = 40, 40
        for key, label, col, row in POSTIT_MARKS:
            rc = row_counts.get(row, 3)
            cell_w = 56 if rc == 3 else 46
            row_total = rc * cell_w
            start_x = 128 - (row_total / 2.0) + 1
            x0, y0 = start_x + col * cell_w, start_y + row * cell_h
            x1, y1 = x0 + cell_w - 4, y0 + cell_h - 4
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            active = bool(km.get(key))
            if active:
                c.create_rectangle(x0, y0, x1, y1, fill="#f3dad4", outline=BLOOD_RED, width=1)
            im = self._mark_icons.get((key, active))
            if im:
                c.create_image(cx, cy - 5, image=im)
            c.create_text(cx, cy + 12, text=label, fill=BLOOD_RED if active else "#7f7164", font=(FONT_ISAAC, 7))
            self._mark_hitboxes.append((key, x0, y0, x1, y1))

    def _on_postit_click(self, event):
        if not self.cp:
            return
        for key, x0, y0, x1, y1 in self._mark_hitboxes:
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                km = self.cp.setdefault("killedMarks", {})
                if km.get(key):
                    km.pop(key, None)
                else:
                    km[key] = True
                self._draw_postit()
                self._mark_dirty()
                return

    # ========================================================================
    # События редактирования
    # ========================================================================
    def _on_stage_changed(self, chosen_name: str):
        if not self.cp:
            return
        for s, st, name in STAGE_LIST:
            if name == chosen_name:
                self.cp["stage"] = s
                self.cp["stageType"] = st
                self.cp["stageName"] = name
                self._mark_dirty()
                return

    def _toggle_mega_satan(self):
        if not self.cp:
            return
        rs = self.cp.setdefault("runState", {})
        rs["megaSatanDoorOpen"] = not bool(rs.get("megaSatanDoorOpen"))
        self._mark_dirty()
        self._sync_ui_from_cp()

    def _on_ascent_toggled(self):
        if not self.cp:
            return
        rs = self.cp.setdefault("runState", {})
        val = bool(self.ascent_var.get())
        rs["ascent"] = val
        flags = rs.setdefault("flags", [])
        for fid in (48, 49):
            found = next((f for f in flags if isinstance(f, dict) and f.get("id") == fid), None)
            if found is not None:
                found["v"] = val
            else:
                flags.append({"id": fid, "v": val})
        self._mark_dirty()

    def _adjust_planetarium(self, delta: int):
        if not self.cp:
            return
        rs = self.cp.setdefault("runState", {})
        cur = int(rs.get("treasureRoomsSkipped", 0) or 0)
        nxt = max(0, min(6, cur + delta))
        if nxt == cur:
            return
        rs["treasureRoomsSkipped"] = nxt
        self.planet_var.set(f"{nxt} ({min(100, 1 + nxt * 20)}%)")
        self._mark_dirty()

    def _refresh_bag_button(self, pd: dict | None):
        if not pd:
            self.bag_btn.pack_forget()
            return
        pt = int(pd.get("playerType", 0) or 0)
        bag = pd.get("bagOfCrafting") or []
        if pt == 23 or (isinstance(bag, list) and len(bag) > 0):
            cnt = len(bag) if isinstance(bag, list) else 0
            self.bag_btn.configure(text=f"Мешок ({cnt}/8)")
            self.bag_btn.pack(side="right", padx=(0, 5), before=self.ptype_combo)
        else:
            self.bag_btn.pack_forget()

    def _open_bag_modal(self):
        pd = self._current_player()
        if not pd or not self.cp:
            return
        win = ctk.CTkToplevel(self)
        win.title("Мешок T. Cain (Bag of Crafting)")
        win.geometry("420x400")
        win.configure(fg_color=PAPER_BG)
        win.transient(self.winfo_toplevel())
        win.grab_set()

        ctk.CTkLabel(
            win, text="МЕШОК TAINTED CAIN (ДО 8 ПИКАПОВ)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=12), text_color=INK,
        ).pack(anchor="w", padx=14, pady=(12, 4))

        slots_frame = ctk.CTkScrollableFrame(
            win, height=215, fg_color=PAPER_INNER, corner_radius=6,
            border_width=1, border_color=LINE_SOFT,
            scrollbar_button_color=LINE_MED, scrollbar_button_hover_color=INK_BTN,
        )
        slots_frame.pack(fill="both", expand=True, padx=14, pady=4)

        options = [f"#{pid} {ru} ({en})" for pid, (ru, en) in sorted(BAG_PICKUP_NAMES.items())]
        opt_var = ctk.StringVar(value=options[0])

        def _render_slots():
            for w in slots_frame.winfo_children():
                w.destroy()
            bag = list(pd.get("bagOfCrafting") or [])
            if not bag:
                ctk.CTkLabel(slots_frame, text="Мешок пуст.", text_color=INK_SOFT).pack(pady=18)
                return
            for i, pid in enumerate(bag):
                row = ctk.CTkFrame(slots_frame, fg_color=PAPER_WASH, corner_radius=5, border_width=1, border_color=LINE_SOFT)
                row.pack(fill="x", padx=2, pady=2)
                ru, en = BAG_PICKUP_NAMES.get(int(pid), (f"#{pid}", "Pickup"))
                ctk.CTkLabel(
                    row, text=f"{i + 1}. #{pid} {ru} ({en})", anchor="w",
                    text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=10),
                ).pack(side="left", fill="x", expand=True, padx=8, pady=4)
                ctk.CTkButton(
                    row, text="✕", width=22, height=20, fg_color=BLOOD_RED, hover_color=BLOOD_HOVER,
                    text_color="#fffaf0", font=ctk.CTkFont(size=9, weight="bold"),
                    command=lambda idx=i: _remove_slot(idx),
                ).pack(side="right", padx=5, pady=3)

        def _add_slot():
            bag = list(pd.get("bagOfCrafting") or [])
            if len(bag) >= 8:
                return
            try:
                pid = int(opt_var.get().split(" ", 1)[0].lstrip("#"))
            except ValueError:
                return
            bag.append(pid)
            pd["bagOfCrafting"] = bag
            self._mark_dirty()
            self._refresh_bag_button(pd)
            _render_slots()

        def _remove_slot(idx: int):
            bag = list(pd.get("bagOfCrafting") or [])
            if 0 <= idx < len(bag):
                bag.pop(idx)
            pd["bagOfCrafting"] = bag
            self._mark_dirty()
            self._refresh_bag_button(pd)
            _render_slots()

        def _clear_bag():
            pd["bagOfCrafting"] = []
            self._mark_dirty()
            self._refresh_bag_button(pd)
            _render_slots()

        pick_row = ctk.CTkFrame(win, fg_color="transparent")
        pick_row.pack(fill="x", padx=14, pady=(4, 4))
        ctk.CTkComboBox(
            pick_row, values=options, variable=opt_var, height=26,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT,
            button_color=PAPER_ALT, button_hover_color=PAPER_DEEP,
            dropdown_fg_color=PAPER_INNER, dropdown_text_color=INK,
            text_color=INK, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        SketchButton(
            pick_row, text="+ В мешок", width=92, height=26, variant="hero", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=10, command=_add_slot,
        ).pack(side="right")

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(2, 12))
        SketchButton(
            btn_row, text="Очистить", width=96, height=28, variant="blood", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=10, command=_clear_bag,
        ).pack(side="left")
        SketchButton(
            btn_row, text="Готово", width=96, height=28, variant="ink", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=10, command=win.destroy,
        ).pack(side="right")

        _render_slots()

    def _on_player_switch(self, seg_text: str):
        if not self.cp:
            return
        for i in range(len(self.cp.get("players") or [])):
            if seg_text.startswith(f"P{i + 1}:"):
                self.selected_player = i
                break
        self._sync_seg_colors(self.player_seg, seg_text)
        self._sync_player_fields()
        self._render_inventory()

    def _on_player_type_changed(self, text: str):
        pd = self._current_player()
        if not pd:
            return
        try:
            pid = int(text.split(":", 1)[0].strip())
        except ValueError:
            return
        pd["playerType"] = pid
        self._update_char_portrait(pid)
        self._mark_dirty()
        self._sync_ui_from_cp()

    def _apply_stat_vars(self):
        pd = self._current_player()
        if not pd:
            return
        changed = False
        for k in ("maxHearts", "hearts", "boneHearts", "coins", "bombs", "keys"):
            var = self.stat_vars[k]
            try:
                val = max(0, int(var.get().strip() or "0"))
            except ValueError:
                val = int(pd.get(k, 0) or 0)
                var.set(str(val))
            if int(pd.get(k, 0) or 0) != val:
                pd[k] = val
                changed = True
        try:
            blue_s = max(0, int(self.stat_vars["blueSoul"].get().strip() or "0"))
        except ValueError:
            blue_s = self._loaded_soul_black[0]
            self.stat_vars["blueSoul"].set(str(blue_s))
        try:
            black_h = max(0, int(self.stat_vars["blackHearts"].get().strip() or "0"))
        except ValueError:
            black_h = self._loaded_soul_black[1]
            self.stat_vars["blackHearts"].set(str(black_h))
        if (blue_s, black_h) != self._loaded_soul_black:
            soul_total, black_mask = encode_soul_and_black(blue_s, black_h)
            pd["soulHearts"] = soul_total
            pd["blackMask"] = black_mask
            self._loaded_soul_black = (blue_s, black_h)
            changed = True
        gb, gk = bool(self.golden_bomb_var.get()), bool(self.golden_key_var.get())
        if bool(pd.get("goldenBomb")) != gb:
            pd["goldenBomb"] = gb
            changed = True
        if bool(pd.get("goldenKey")) != gk:
            pd["goldenKey"] = gk
            changed = True
        self._draw_hearts_hud(
            int(pd.get("maxHearts", 0) or 0),
            int(pd.get("hearts", 0) or 0),
            int(pd.get("soulHearts", 0) or 0),
            int(pd.get("blackMask", 0) or 0),
            int(pd.get("boneHearts", 0) or 0),
        )
        if changed:
            self._mark_dirty()

    # ========================================================================
    # 4-режимный пикер (Пассив / Актив / Тринкет / В руке)
    # ========================================================================
    def _on_add_mode_changed(self, mode: str):
        self._sync_seg_colors(self.add_mode_seg, mode)
        self.smelt_btn.pack_forget()
        self.giant_pill_chk.pack_forget()
        self.add_right_opts.pack_forget()
        if mode == "Пассив":
            self.add_primary_btn.configure(text="+ Доб.", width=62)
        elif mode == "Актив":
            self.add_primary_btn.configure(text="В слот 1", width=68)
        elif mode == "Тринкет":
            self.add_primary_btn.configure(text="В руку", width=58)
            self.smelt_btn.pack(side="left")
            self.add_right_opts.pack(side="right", padx=(0, 3), after=self.add_primary_btn)
        else:  # "В руке"
            self.add_primary_btn.configure(text="Взять", width=58)
        self._refresh_search_results()

    def _on_pick_changed(self, chosen: str):
        val = self._search_map.get(chosen)
        mode = self.add_mode_var.get()
        self.giant_pill_chk.pack_forget()
        if mode != "Тринкет":
            self.add_right_opts.pack_forget()
        im: tk.PhotoImage | None = None
        if mode in ("Пассив", "Актив") and isinstance(val, int):
            im = self.item_icons.get_collectible(val)
        elif mode == "Тринкет" and isinstance(val, int):
            im = self.item_icons.get_trinket(val)
        elif mode == "В руке" and isinstance(val, tuple):
            kind, iid = val
            if kind == "pill":
                im = self._pixel_icons.get("pill")
                self.giant_pill_chk.pack(side="left")
                self.add_right_opts.pack(side="right", padx=(0, 3), after=self.add_primary_btn)
            else:
                im = self._pixel_icons.get("rune" if _is_rune_label(chosen) else "card")
        if im:
            self.pick_preview_lbl.configure(image=im, text="")
        else:
            self.pick_preview_lbl.configure(image="", text="?", fg=INK_SOFT, font=(FONT_FAMILY, 9))

    def _refresh_search_results(self):
        q = self.search_var.get()
        mode = self.add_mode_var.get()
        if mode in ("Пассив", "Актив"):
            results = self.catalog.search_collectibles(q, limit=30)
            self._search_map = {label: cid for cid, label in results}
            labels = [label for _, label in results] or ["Ничего не найдено"]
        elif mode == "Тринкет":
            results = self.catalog.search_trinkets(q, limit=30)
            self._search_map = {label: tid for tid, label in results}
            labels = [label for _, label in results] or ["Ничего не найдено"]
        else:  # "В руке"
            results = self.catalog.search_pocket(q, limit=40)
            self._search_map = {label: pair for pair, label in results}
            labels = [label for _, label in results] or ["Ничего не найдено"]
        self.pick_combo.configure(values=labels)
        self.pick_var.set(labels[0])
        self._on_pick_changed(labels[0])

    def _add_selected_item(self, smelt: bool = False):
        pd = self._current_player()
        if not pd or not self.cp:
            return
        val = self._search_map.get(self.pick_var.get())
        if val is None:
            return
        mode = self.add_mode_var.get()
        if mode == "Пассив" and isinstance(val, int):
            passives = pd.setdefault("passives", [])
            found = next((it for it in passives if int(it.get("id", 0)) == val), None)
            if found:
                found["n"] = int(found.get("n", 1)) + 1
            else:
                passives.append({"id": val, "n": 1})
                passives.sort(key=lambda x: int(x.get("id", 0)))
        elif mode == "Актив" and isinstance(val, int):
            actives = pd.setdefault("actives", [])
            existing = next((a for a in actives if int(a.get("slot", 0)) == 0), None)
            if existing:
                existing["id"] = val
                existing["charge"] = 6
                existing["battery"] = 0
            else:
                actives.insert(0, {"slot": 0, "id": val, "charge": 6, "battery": 0})
                actives.sort(key=lambda a: int(a.get("slot", 0)))
        elif mode == "Тринкет" and isinstance(val, int):
            if smelt:
                sm = pd.setdefault("smelted", [])
                sm.append(val)
            else:
                tr = pd.setdefault("trinkets", [0, 0])
                while len(tr) < 2:
                    tr.append(0)
                if not tr[0]:
                    tr[0] = val
                elif not tr[1]:
                    tr[1] = val
                else:
                    tr[0] = val
            self._refresh_loadout_strip()
        elif mode == "В руке" and isinstance(val, tuple):
            kind, iid = val
            if kind == "card":
                assign_player_card(pd, iid, slot=0)
            else:
                assign_player_pill_effect(self.cp, pd, iid, slot=0, giant=bool(self.giant_pill_var.get()))
            self._refresh_loadout_strip()
        else:
            return
        self._mark_dirty()
        self._render_inventory()

    # ========================================================================
    # Действия с активками, пассивками и тринкетами
    # ========================================================================
    def _set_active_charge(self, slot: int, new_charge: int):
        pd = self._current_player()
        if not pd:
            return
        val = max(0, int(new_charge))
        for a in pd.get("actives") or []:
            if int(a.get("slot", 0)) == slot:
                if int(a.get("charge", 0)) != val or int(a.get("battery", 0)) != 0:
                    a["charge"] = val
                    a["battery"] = 0
                    self._mark_dirty()
                return

    def _adjust_active_charge(self, slot: int, delta: int):
        pd = self._current_player()
        if not pd:
            return
        for a in pd.get("actives") or []:
            if int(a.get("slot", 0)) == slot:
                cur = int(a.get("charge", 0) or 0)
                nxt = max(0, cur + delta)
                a["charge"] = nxt
                a["battery"] = 0
                self._mark_dirty()
                self._render_inventory()
                return

    def _adjust_passive(self, cid: int, delta: int):
        pd = self._current_player()
        if not pd:
            return
        passives = pd.setdefault("passives", [])
        for idx, it in enumerate(passives):
            if int(it.get("id", 0)) == cid:
                new_n = int(it.get("n", 1)) + delta
                if new_n <= 0:
                    passives.pop(idx)
                else:
                    it["n"] = new_n
                break
        self._mark_dirty()
        self._render_inventory()

    def _remove_active(self, slot: int):
        pd = self._current_player()
        if not pd:
            return
        pd["actives"] = [a for a in (pd.get("actives") or []) if int(a.get("slot", 0)) != slot]
        self._mark_dirty()
        self._render_inventory()

    def _remove_trinket(self, kind: str, index: int):
        pd = self._current_player()
        if not pd:
            return
        if kind == "held":
            tr = pd.setdefault("trinkets", [0, 0])
            if 0 <= index < len(tr):
                tr[index] = 0
            # Сдвигаем второй тринкет на первое место, если первый сняли
            if len(tr) >= 2 and not tr[0] and tr[1]:
                tr[0], tr[1] = tr[1], 0
        else:
            sm = pd.setdefault("smelted", [])
            if 0 <= index < len(sm):
                sm.pop(index)
        self._mark_dirty()
        self._refresh_loadout_strip()
        self._render_inventory()

    # ========================================================================
    # Рендер инвентаря: АКТИВНЫЕ (всегда с зарядами) + «Плитки» (4 колонки) / «Список»
    # ========================================================================
    def _on_view_mode_changed(self, mode: str):
        self._sync_seg_colors(self.view_mode_seg, mode)
        self._render_inventory()

    def _set_hover_text(self, text: str | None):
        if text:
            self.inv_hdr_lbl.configure(text=text, text_color=INK)
        else:
            self.inv_hdr_lbl.configure(text=self._inv_summary_text, text_color=INK_SOFT)

    def _render_inventory(self):
        for w in self.inv_scroll.winfo_children():
            w.destroy()
        pd = self._current_player()
        if not pd:
            self._inv_summary_text = "Инвентарь (нет save1.dat)"
            self._set_hover_text(None)
            ctk.CTkLabel(
                self.inv_scroll, text="Загрузи save1.dat для редактирования.", text_color=INK_SOFT
            ).pack(pady=16)
            return

        actives = pd.get("actives") or []
        passives = pd.get("passives") or []
        held_entries = [(i, int(t)) for i, t in enumerate(pd.get("trinkets") or []) if t and int(t) > 0]
        smelted_entries = [(i, int(t)) for i, t in enumerate(pd.get("smelted") or []) if t and int(t) > 0]
        total_cnt = len(actives) + sum(int(i.get("n", 1)) for i in passives)
        self._inv_summary_text = (
            f"{len(actives)} акт. • {len(passives)} пасс. ({total_cnt} шт.) • {len(held_entries) + len(smelted_entries)} тринк."
        )
        self._set_hover_text(None)

        # --- АКТИВНЫЕ (всегда с редактируемыми зарядами − [N] +) ---
        if actives:
            self._inv_section("АКТИВНЫЕ (ЗАРЯДЫ РЕДАКТИРУЮТСЯ)")
            for a in actives:
                slot = int(a.get("slot", 0))
                aid = int(a.get("id", 0))
                ch = int(a.get("charge", 0) or 0) + int(a.get("battery", 0) or 0)
                sl = "Pocket" if slot == 2 else f"Сл.{slot + 1}"
                self._active_row(slot, sl, aid, ch)

        is_tiles = self.view_mode_var.get() == "Плитки"

        # --- ПАССИВНЫЕ ---
        if passives:
            hint = "  (ЛКМ +1 • ПКМ −1)" if is_tiles else ""
            self._inv_section("ПАССИВНЫЕ" + hint)
            if is_tiles:
                grid = ctk.CTkFrame(self.inv_scroll, fg_color="transparent")
                grid.pack(fill="x", padx=2, pady=1)
                for col in range(4):
                    grid.grid_columnconfigure(col, weight=1, uniform="ptile")
                for idx, it in enumerate(passives):
                    cid, cnt = int(it.get("id", 0)), int(it.get("n", 1))
                    full_lbl = self.catalog.get_collectible_label(cid)
                    short_ru, _en = self.catalog.get_collectible_short(cid)
                    self._make_tile(
                        grid,
                        row=idx // 4,
                        col=idx % 4,
                        icon=self.item_icons.get_collectible_tile(cid),
                        short_name=short_ru,
                        badge=f"×{cnt}" if cnt > 1 else "",
                        badge_color=INK_BTN,
                        hover_text=f"{full_lbl}  ×{cnt}  • ЛКМ +1 / ПКМ −1",
                        on_left=lambda c=cid: self._adjust_passive(c, 1),
                        on_right=lambda c=cid: self._adjust_passive(c, -1),
                        on_delete=lambda c=cid: self._adjust_passive(c, -999),
                    )
            else:
                for it in passives:
                    cid, cnt = int(it.get("id", 0)), int(it.get("n", 1))
                    self._inv_row(
                        self.catalog.get_collectible_label(cid), f"×{cnt}",
                        on_minus=lambda c=cid: self._adjust_passive(c, -1),
                        on_plus=lambda c=cid: self._adjust_passive(c, 1),
                        on_remove=lambda c=cid: self._adjust_passive(c, -999),
                        badge_color=INK_BTN,
                        icon=self.item_icons.get_collectible(cid),
                    )

        # --- ТРИНКЕТЫ ---
        if held_entries or smelted_entries:
            self._inv_section("ТРИНКЕТЫ")
            all_t = [("held", i, t, "рука", "#6a5844") for i, t in held_entries] + [
                ("smelt", i, t, "smelt", "#7c4f2b") for i, t in smelted_entries
            ]
            if is_tiles:
                grid_t = ctk.CTkFrame(self.inv_scroll, fg_color="transparent")
                grid_t.pack(fill="x", padx=2, pady=1)
                for col in range(4):
                    grid_t.grid_columnconfigure(col, weight=1, uniform="ttile")
                for idx, (kind, orig_i, tid, badge, bcol) in enumerate(all_t):
                    self._make_tile(
                        grid_t,
                        row=idx // 4,
                        col=idx % 4,
                        icon=self.item_icons.get_trinket_tile(tid),
                        short_name=self.catalog.get_trinket_short(tid),
                        badge=badge,
                        badge_color=bcol,
                        hover_text=f"{self.catalog.get_trinket_label(tid)} [{badge}] • ПКМ снять",
                        on_left=None,
                        on_right=lambda k=kind, oi=orig_i: self._remove_trinket(k, oi),
                        on_delete=lambda k=kind, oi=orig_i: self._remove_trinket(k, oi),
                    )
            else:
                for kind, orig_i, tid, badge, bcol in all_t:
                    self._inv_row(
                        self.catalog.get_trinket_label(tid), badge,
                        on_remove=lambda k=kind, oi=orig_i: self._remove_trinket(k, oi),
                        badge_color=bcol,
                        icon=self.item_icons.get_trinket(tid),
                    )

    def _inv_section(self, title: str):
        ctk.CTkLabel(
            self.inv_scroll, text=title, font=ctk.CTkFont(family=FONT_ISAAC, size=9),
            text_color=INK_SOFT, anchor="w", height=15,
        ).pack(fill="x", padx=4, pady=(3, 1))

    def _active_row(self, slot: int, slot_label: str, aid: int, charge: int):
        row = ctk.CTkFrame(
            self.inv_scroll, fg_color=PAPER_WASH, corner_radius=5, border_width=1, border_color=LINE_SOFT
        )
        row.pack(fill="x", padx=2, pady=1)
        im = self.item_icons.get_collectible(aid)
        if im is not None:
            tk.Label(row, image=im, bg=PAPER_WASH, bd=0).pack(side="left", padx=(4, 2), pady=2)
        ctk.CTkLabel(
            row, text=slot_label, width=48, height=20, corner_radius=4, fg_color=GOLD_BG,
            text_color="#221814", font=ctk.CTkFont(family="Consolas", size=9, weight="bold"),
        ).pack(side="left", padx=(2, 4), pady=2)
        short_ru, _en = self.catalog.get_collectible_short(aid)
        ctk.CTkLabel(
            row, text=f"#{aid} {short_ru}", anchor="w", text_color=INK,
            font=ctk.CTkFont(family=FONT_ISAAC, size=10),
        ).pack(side="left", fill="x", expand=True)

        # Кнопка удаления справа
        ctk.CTkButton(
            row, text="✕", width=21, height=20, fg_color=BLOOD_RED, hover_color=BLOOD_HOVER,
            border_width=0, text_color="#fffaf0", font=ctk.CTkFont(size=9, weight="bold"),
            command=lambda s=slot: self._remove_active(s),
        ).pack(side="right", padx=(2, 3), pady=2)

        # Степпер зарядов: батарейка − [entry] +
        ctk.CTkButton(
            row, text="+", width=20, height=20, fg_color=MOSS_GREEN, hover_color=MOSS_HOVER,
            border_width=0, text_color="#fffaf0", font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda s=slot: self._adjust_active_charge(s, 1),
        ).pack(side="right", padx=(1, 1), pady=2)

        ch_var = ctk.StringVar(value=str(charge))
        ch_ent = ctk.CTkEntry(
            row, textvariable=ch_var, width=38, height=20,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(family="Consolas", size=10, weight="bold"), justify="center",
        )
        ch_ent.pack(side="right", padx=1, pady=2)

        def _commit(_e=None, s=slot, v=ch_var):
            try:
                nv = max(0, int(v.get().strip() or "0"))
            except ValueError:
                nv = 0
                v.set("0")
            self._set_active_charge(s, nv)

        ch_ent.bind("<FocusOut>", _commit)
        ch_ent.bind("<Return>", _commit)

        ctk.CTkButton(
            row, text="−", width=20, height=20, fg_color=PAPER_ALT, hover_color=PAPER_DEEP,
            border_width=1, border_color=LINE_SOFT, text_color=INK, font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda s=slot: self._adjust_active_charge(s, -1),
        ).pack(side="right", padx=(1, 1), pady=2)

        if "battery" in self._pixel_icons:
            tk.Label(row, image=self._pixel_icons["battery"], bg=PAPER_WASH, bd=0).pack(side="right", padx=(2, 1))

    def _make_tile(
        self,
        parent,
        row: int,
        col: int,
        icon: tk.PhotoImage | None,
        short_name: str,
        badge: str,
        badge_color: str,
        hover_text: str,
        on_left,
        on_right,
        on_delete,
    ):
        tile = tk.Frame(
            parent, bg=PAPER_WASH, highlightbackground=LINE_SOFT, highlightthickness=1,
            width=92, height=66, cursor="hand2",
        )
        tile.grid(row=row, column=col, sticky="nsew", padx=2, pady=2)
        tile.pack_propagate(False)
        tile.grid_propagate(False)

        # Иконка 44x44 по центру
        ico_lbl = tk.Label(tile, image=icon if icon else "", text="" if icon else "?", bg=PAPER_WASH, bd=0)
        ico_lbl.place(relx=0.5, rely=0.40, anchor="center")

        # Короткое название снизу
        name_lbl = tk.Label(
            tile, text=_trunc(short_name, 12), bg=PAPER_WASH, fg=INK,
            font=(FONT_ISAAC, 7), bd=0,
        )
        name_lbl.place(relx=0.5, rely=0.86, anchor="center")

        # Кнопка быстрого удаления в левом верхнем углу
        del_lbl = tk.Label(
            tile, text="×", bg=PAPER_WASH, fg="#a99888", font=(FONT_FAMILY, 9, "bold"), bd=0, cursor="hand2"
        )
        del_lbl.place(x=3, y=0)

        # Бейдж количества / слота в правом верхнем углу
        badge_lbl = None
        if badge:
            badge_lbl = tk.Label(
                tile, text=badge, bg=badge_color, fg="#fffaf0",
                font=("Consolas", 8, "bold"), padx=3, pady=0, bd=0,
            )
            badge_lbl.place(relx=0.97, y=2, anchor="ne")

        def _set_bg(bg_col: str, border_col: str):
            tile.configure(bg=bg_col, highlightbackground=border_col)
            ico_lbl.configure(bg=bg_col)
            name_lbl.configure(bg=bg_col)
            del_lbl.configure(bg=bg_col)

        def _enter(_e=None):
            _set_bg("#ece0cb", LINE_MED)
            self._set_hover_text(hover_text)

        def _leave(_e=None):
            _set_bg(PAPER_WASH, LINE_SOFT)
            self._set_hover_text(None)

        widgets = [tile, ico_lbl, name_lbl]
        if badge_lbl:
            widgets.append(badge_lbl)
        for w in widgets:
            w.bind("<Enter>", _enter)
            w.bind("<Leave>", _leave)
            if on_left:
                w.bind("<Button-1>", lambda _e: on_left())
            if on_right:
                w.bind("<Button-3>", lambda _e: on_right())

        del_lbl.bind("<Enter>", lambda _e: (del_lbl.configure(fg=BLOOD_RED), _enter()))
        del_lbl.bind("<Leave>", lambda _e: (del_lbl.configure(fg="#a99888"), _leave()))
        del_lbl.bind("<Button-1>", lambda _e: on_delete())

    def _inv_row(
        self, title: str, badge: str, on_minus=None, on_plus=None, on_remove=None,
        badge_color: str = INK_BTN, icon: tk.PhotoImage | None = None,
    ):
        row = ctk.CTkFrame(
            self.inv_scroll, fg_color=PAPER_WASH, corner_radius=4, border_width=1, border_color=LINE_SOFT
        )
        row.pack(fill="x", padx=1, pady=1)
        if icon is not None:
            tk.Label(row, image=icon, bg=PAPER_WASH, bd=0).pack(side="left", padx=(4, 2), pady=1)
        ctk.CTkLabel(
            row, text=badge, width=50, height=21, corner_radius=4, fg_color=badge_color,
            text_color="#fffaf0", font=ctk.CTkFont(family="Consolas", size=10, weight="bold"),
        ).pack(side="left", padx=(2, 5), pady=2)
        ctk.CTkLabel(
            row, text=title, anchor="w", text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=10),
        ).pack(side="left", fill="x", expand=True)
        if on_remove:
            ctk.CTkButton(
                row, text="✕", width=22, height=20, fg_color=BLOOD_RED, hover_color=BLOOD_HOVER,
                border_width=0, text_color="#fffaf0", font=ctk.CTkFont(size=9, weight="bold"), command=on_remove,
            ).pack(side="right", padx=(1, 3), pady=2)
        if on_plus:
            ctk.CTkButton(
                row, text="+", width=22, height=20, fg_color=MOSS_GREEN, hover_color=MOSS_HOVER,
                border_width=0, text_color="#fffaf0", font=ctk.CTkFont(size=10, weight="bold"), command=on_plus,
            ).pack(side="right", padx=1, pady=2)
        if on_minus:
            ctk.CTkButton(
                row, text="−", width=22, height=20, fg_color=PAPER_ALT, hover_color=PAPER_DEEP,
                border_width=1, border_color=LINE_SOFT, text_color=INK,
                font=ctk.CTkFont(size=10, weight="bold"), command=on_minus,
            ).pack(side="right", padx=1, pady=2)

    def _save_changes(self, and_send: bool = False):
        if not self.cp:
            messagebox.showinfo("Нет сейва", "Сначала загрузи save1.dat.", parent=self)
            return
        d = self.get_isaac_dir()
        if not d:
            messagebox.showwarning("Нет папки", "Выбери папку с isaac-ng.exe на вкладке «▶ СЕТЬ И МОД».", parent=self)
            return
        self._apply_stat_vars()
        self.cp["hash"] = compute_checkpoint_hash(self.cp)
        raw = json.dumps(self.cp, separators=(",", ":"), ensure_ascii=False)
        ok, msg = self.history.activate_snapshot(d, raw, backup_label="До правки в редакторе")
        if not ok:
            self.on_status(msg, BLOOD_RED)
            return
        self.dirty = False
        self._refresh_hash_badge()
        self.on_saved()
        self.on_status(f"Сохранено в save1.dat! [{self.cp['hash']}] (прежний сейв в истории).", MOSS_GREEN)
        if and_send:
            self.on_save_and_send()
