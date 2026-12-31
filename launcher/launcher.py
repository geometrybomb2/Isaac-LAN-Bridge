#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Isaac LAN Bridge v3.0 — Скетчбук-меню The Binding of Isaac
- Полная поддержка 17 Tainted-персонажей + Jacob & Esau / Forgotten (без REPENTOGON).
- Фиксы боссов Delirium / Mother / Mega Satan + полный путь до The Beast (Ascent / Home).
- 10-марковый Post-it стикер, LAN LinkQuality-телеметрия, тихое автообновление с SHA-256.
- 4 вкладки: «▶ КООП И СТАРТ», «▶ РЕДАКТОР СЕЙВА», «▶ ИСТОРИЯ», «▶ СЕТЬ И МОД».
"""

from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
import winreg
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from history_manager import (  # noqa: E402
    MOD_DIR_NAME,
    PLAYER_TYPE_NAMES,
    HistoryManager,
    ItemCatalog,
    apply_mod_enable_states,
    compare_mod_lists,
    compute_lua_hash,
    diff_checkpoints,
    format_diff_text,
    format_summary_text,
    load_active_save,
    scan_installed_mods,
)
from diagnostics import analyze_local_logs  # noqa: E402
from save_editor import (  # noqa: E402
    BLOOD_HOVER,
    BLOOD_RED,
    DESK_BG,
    FONT_FAMILY,
    GOLD_BG,
    INK,
    INK_BORDER,
    INK_BTN,
    INK_BTN_HOVER,
    INK_SOFT,
    LINE_MED,
    LINE_SOFT,
    MOSS_GREEN,
    MOSS_HOVER,
    PAPER_ALT,
    PAPER_BG,
    PAPER_CARD,
    PAPER_DEEP,
    PAPER_INNER,
    PAPER_ROW,
    PAPER_WASH,
    POSTIT_MARKS,
    SaveEditorView,
    get_asset_path,
    load_isaac_font,
)
from sync_protocol import (  # noqa: E402
    CoopSyncServer,
    get_all_local_ipv4s,
    offer_mod_to_peer,
    offer_save_to_peer,
    ping_bridge_host,
    request_save_from_peer,
    sync_with_peer,
)

from ui_widgets import SketchButton  # noqa: E402
from updater import (  # noqa: E402
    apply_exe_self_update,
    check_latest_release,
    download_and_verify_update,
)

# Регистрируем шрифт игры ДО создания окна CTk!
FONT_ISAAC = load_isaac_font()

APP_TITLE = "Isaac LAN Bridge v3.1.1 — Repentance+"
APP_VERSION = "3.1.1"
MOD_VERSION = "2.4"
DEFAULT_PORT = 27055
STEAM_APP_ID = "250900"
INI_NAME = "isaac_lan_bridge.ini"
LOG_NAME = "isaac_lan_bridge.log"
DLL_NAME = "winmm.dll"

AMBER_INK = "#8a5a14"
BLUE_INK = "#29537d"

ctk.set_appearance_mode("light")
ctk.deactivate_automatic_dpi_awareness()
ctk.set_widget_scaling(1.0)
ctk.set_window_scaling(1.0)


def resource_path(rel_path: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel_path
    return Path(__file__).resolve().parent.parent / rel_path


def find_isaac_dir() -> Path | None:
    candidates: list[Path] = []
    steam_roots: list[Path] = []
    for hive, subkey in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
    ):
        try:
            with winreg.OpenKey(hive, subkey) as k:
                for val_name in ("SteamPath", "InstallPath"):
                    try:
                        p, _ = winreg.QueryValueEx(k, val_name)
                        if p:
                            steam_roots.append(Path(p))
                    except OSError:
                        pass
        except OSError:
            pass

    for root in steam_roots:
        candidates.append(root / "steamapps" / "common" / "The Binding of Isaac Rebirth")
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                    lib = Path(m.group(1).replace("\\\\", "\\"))
                    candidates.append(lib / "steamapps" / "common" / "The Binding of Isaac Rebirth")
            except OSError:
                pass

    for drive in "CDEFGH":
        candidates.append(Path(f"{drive}:\\SteamLibrary\\steamapps\\common\\The Binding of Isaac Rebirth"))
        candidates.append(Path(f"{drive}:\\Program Files (x86)\\Steam\\steamapps\\common\\The Binding of Isaac Rebirth"))

    for c in candidates:
        if (c / "isaac-ng.exe").is_file():
            return c
    return None


def get_local_ipv4s() -> list[str]:
    return get_all_local_ipv4s()


class LauncherApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("960x760")
        self.resizable(False, False)
        self.configure(fg_color=DESK_BG)

        # Кастомная иконка приложения (ключ + сердце + зелёная искра)
        ico_p = get_asset_path("app_icon.ico")
        if ico_p:
            try:
                self.iconbitmap(str(ico_p))
            except Exception:
                pass

        self.isaac_dir_var = ctk.StringVar(value="")
        self.enabled_var = ctk.BooleanVar(value=True)
        self.mode_var = ctk.StringVar(value="host")
        self.port_var = ctk.StringVar(value=str(DEFAULT_PORT))
        self.host_ip_var = ctk.StringVar(value="127.0.0.1")
        self.fallback_var = ctk.BooleanVar(value=True)
        self.debug_log_var = ctk.BooleanVar(value=True)
        self.status_var = ctk.StringVar(value="Готов к работе.")

        ips = get_local_ipv4s()
        self.local_ips = ips
        self.local_ip_primary = ips[0]

        self.history = HistoryManager()
        self.catalog = ItemCatalog()
        self.sync_server: CoopSyncServer | None = None
        self.last_peer_manifest: dict | None = None
        self.last_mod_diff: dict | None = None
        self.last_peer_ip: str = ""
        self.last_rtt_ms: float | None = None

        self._bg_img: tk.PhotoImage | None = None
        self._hard_ico: tk.PhotoImage | None = None
        self._mega_ico: tk.PhotoImage | None = None
        self._char_icons: dict[int, tk.PhotoImage] = {}
        self._mark_mini_icons: dict[str, tk.PhotoImage] = {}
        self._load_ui_sprites()
        self._build_ui()
        self._entry_menu = tk.Menu(self, tearoff=0)
        self.bind_all("<Control-KeyPress>", self._on_ctrl_keypress, add="+")
        self.bind_class("Entry", "<Button-3>", self._show_entry_context_menu, add="+")

        detected = find_isaac_dir()
        if detected:
            self.isaac_dir_var.set(str(detected))
            self._load_existing_ini(detected)
            raw, _, _ = load_active_save(detected)
            if raw:
                self.history.record_snapshot(raw, source="auto")

        self._update_mode_ui()
        self._refresh_all()
        self.editor_view.reload_from_disk()
        self.history.start_watcher(self._get_isaac_dir, lambda: self.after(0, self._on_save_changed))
        self.after(800, self._start_update_check)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ========================================================================
    # Бесшовная посадка интерфейса внутрь рваного скетчбук-листа Nano Banana
    # ========================================================================
    def _load_ui_sprites(self):
        def _ld(fname: str) -> tk.PhotoImage | None:
            p = get_asset_path(fname)
            if not p:
                return None
            try:
                return tk.PhotoImage(file=str(p))
            except tk.TclError:
                return None

        self._hard_ico = _ld("ico_hard_mode.png")
        self._mega_ico = _ld("ico_mega_satan.png")
        for pid in range(41):
            im = _ld(f"char_{pid}.png")
            if im:
                self._char_icons[pid] = im
        for key, _lbl, _col, _row in POSTIT_MARKS:
            im = _ld(f"mark_{key}_mini.png")
            if im:
                self._mark_mini_icons[key] = im

    def _build_ui(self):
        # Фоновый Canvas на всё окно (960x760) с настоящим артом
        self.bg_canvas = tk.Canvas(self, width=960, height=760, bg=DESK_BG, highlightthickness=0)
        self.bg_canvas.place(x=0, y=0, relwidth=1.0, relheight=1.0)

        bg_p = get_asset_path("bg_isaac_menu.png")
        if bg_p:
            try:
                self._bg_img = tk.PhotoImage(file=str(bg_p))
                self.bg_canvas.create_image(0, 0, anchor="nw", image=self._bg_img)
            except tk.TclError:
                self._bg_img = None

        # Заголовок, аккуратно вписанный МЕЖДУ двумя металлическими кнопками-гвоздиками и НИЖЕ верхних V-вырезов!
        hdr = ctk.CTkFrame(self, width=656, height=30, fg_color=PAPER_BG, corner_radius=0)
        hdr.pack_propagate(False)
        hdr.place(x=152, y=124)
        if self._hard_ico:
            tk.Label(hdr, image=self._hard_ico, bg=PAPER_BG, bd=0).pack(side="left", padx=(2, 6))
        ctk.CTkLabel(
            hdr,
            text="ISAAC LAN BRIDGE",
            font=ctk.CTkFont(family=FONT_ISAAC, size=19),
            text_color=INK,
        ).pack(side="left", padx=(0, 8))
        self.version_pill = ctk.CTkLabel(
            hdr,
            text=f"v{APP_VERSION}",
            font=ctk.CTkFont(family=FONT_ISAAC, size=11),
            fg_color=BLOOD_RED,
            text_color="#fff7ea",
            corner_radius=9,
            padx=8,
            pady=1,
        )
        self.version_pill.pack(side="left", pady=(0, 0))
        self._update_info: dict | None = None
        ctk.CTkLabel(
            hdr,
            text=f"Desync Shield v{MOD_VERSION}  •  Wi-Fi / Porthole",
            font=ctk.CTkFont(family=FONT_ISAAC, size=11),
            text_color=INK_SOFT,
        ).pack(side="right", padx=(0, 4), pady=(1, 0))

        # Лёгкая карандашная линия строго между кнопками-гвоздиками и ниже их теней
        self.bg_canvas.create_line(148, 156, 812, 156, fill=LINE_MED, width=1)

        # Основной блок вкладок — строго ниже гвоздиков (y=159..615, 3px до status_bar)
        self.tabs = ctk.CTkTabview(
            self,
            width=742,
            height=456,
            bg_color=PAPER_BG,
            fg_color=PAPER_BG,
            segmented_button_fg_color=PAPER_ALT,
            segmented_button_selected_color=INK_BTN,
            segmented_button_selected_hover_color=INK_BTN_HOVER,
            segmented_button_unselected_color=PAPER_ALT,
            segmented_button_unselected_hover_color=PAPER_DEEP,
            text_color=INK,
            corner_radius=4,
            border_width=0,
        )
        self.tabs.place(x=108, y=159)

        t_coop = self.tabs.add("▶ КООП И СТАРТ")
        t_editor = self.tabs.add("▶ РЕДАКТОР СЕЙВА")
        t_saves = self.tabs.add("▶ ИСТОРИЯ")
        t_net = self.tabs.add("▶ СЕТЬ И МОД")

        try:
            self.tabs._segmented_button.configure(
                font=ctk.CTkFont(family=FONT_ISAAC, size=12),
                text_color=INK,
                border_width=0,
                corner_radius=5,
            )
            orig_tab_cmd = self.tabs._segmented_button.cget("command")

            def _tab_cmd_wrapped(val):
                if orig_tab_cmd:
                    orig_tab_cmd(val)
                self._sync_seg_colors(self.tabs._segmented_button, val)

            self.tabs._segmented_button.configure(command=_tab_cmd_wrapped)
            self._sync_seg_colors(self.tabs._segmented_button, self.tabs.get())
        except Exception:
            pass

        self._build_tab_coop(t_coop)
        self._build_tab_editor(t_editor)
        self._build_tab_saves(t_saves)
        self._build_tab_net(t_net)

        # Нижняя записка-статус (чётко ПОД self.tabs y=615 и ДО брызг крови справа!)
        bar = ctk.CTkFrame(
            self,
            width=654,
            height=30,
            fg_color=PAPER_WASH,
            corner_radius=5,
            border_width=1,
            border_color=LINE_SOFT,
        )
        bar.pack_propagate(False)
        bar.place(x=114, y=618)
        self.status_lbl = ctk.CTkLabel(
            bar,
            textvariable=self.status_var,
            font=ctk.CTkFont(family=FONT_ISAAC, size=11),
            text_color=INK,
            anchor="w",
            justify="left",
            wraplength=0,
        )
        self.status_lbl.pack(fill="both", expand=True, padx=10, pady=1)

    def _card(self, parent, **pack_kwargs) -> ctk.CTkFrame:
        f = ctk.CTkFrame(
            parent,
            fg_color=PAPER_WASH,
            corner_radius=7,
            border_width=1,
            border_color=LINE_SOFT,
        )
        pady = pack_kwargs.pop("pady", 2)
        f.pack(fill="x", padx=2, pady=pady, **pack_kwargs)
        return f

    # --- TAB 1: Кооп и Старт ---
    def _build_tab_coop(self, parent):
        # Визуальный баннер текущего забега (портреты + этаж + марки + хэш)
        self.run_banner = ctk.CTkFrame(
            parent, height=36, fg_color=PAPER_WASH, corner_radius=7, border_width=1, border_color=LINE_SOFT
        )
        self.run_banner.pack_propagate(False)
        self.run_banner.pack(fill="x", padx=2, pady=(1, 2))
        self.run_banner_inner = ctk.CTkFrame(self.run_banner, fg_color="transparent")
        self.run_banner_inner.pack(fill="both", expand=True, padx=10, pady=2)

        c_check = self._card(parent, pady=2)
        ctk.CTkLabel(
            c_check,
            text="ЧЕКЛИСТ ГОТОВНОСТИ К КООПУ",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10),
            text_color=INK_SOFT,
            height=15,
        ).pack(anchor="w", padx=10, pady=(3, 1))

        self.check_rows: dict[str, tuple[ctk.CTkLabel, ctk.CTkLabel]] = {}
        for key, title in (
            ("shield", f"Desync Shield v{MOD_VERSION}"),
            ("mods", "Моды с другом"),
            ("save", "Сейв save1.dat"),
            ("net", "Сеть / LAN-мост"),
        ):
            r = ctk.CTkFrame(c_check, fg_color=PAPER_ROW, corner_radius=4, border_width=0)
            r.pack(fill="x", padx=8, pady=1)
            ctk.CTkLabel(
                r, text=title, font=ctk.CTkFont(family=FONT_ISAAC, size=10),
                text_color=INK, width=180, anchor="w", height=20,
            ).pack(side="left", padx=(8, 4), pady=0)
            dot = ctk.CTkLabel(r, text="●", font=ctk.CTkFont(size=12), text_color=INK_SOFT, width=14, height=20)
            dot.pack(side="left")
            val = ctk.CTkLabel(
                r, text="ожидание...", font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color=INK_SOFT, anchor="w", height=20,
            )
            val.pack(side="left", fill="x", expand=True, padx=(2, 8))
            self.check_rows[key] = (dot, val)
        ctk.CTkFrame(c_check, height=2, fg_color="transparent").pack()

        c_sync = self._card(parent, pady=2)
        top = ctk.CTkFrame(c_sync, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(4, 1))
        ctk.CTkLabel(
            top,
            text="СИНХРОНИЗАЦИЯ С ДРУГОМ (ПОРТ 27055)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10),
            text_color=INK_SOFT,
        ).pack(side="left")
        SketchButton(
            top, text=f"Копировать IP ({self.local_ip_primary})", width=216, height=24,
            variant="paper", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=9, command=self._copy_ip,
        ).pack(side="right")

        self.sync_hint_lbl = ctk.CTkLabel(
            c_sync,
            text="Wi-Fi, Porthole Virtual LAN и Radmin/Tailscale. При запуске игры порт освобождается сам.",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=INK_SOFT,
            height=14,
        )
        self.sync_hint_lbl.pack(anchor="w", padx=10, pady=(0, 3))

        row_conn = ctk.CTkFrame(c_sync, fg_color="transparent")
        row_conn.pack(fill="x", padx=8, pady=(0, 3))
        self.srv_btn = SketchButton(
            row_conn, text="Открыть лобби-сверку (порт 27055)", height=28,
            variant="ink", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=11,
            command=self._toggle_sync_server,
        )
        self.srv_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        SketchButton(
            row_conn, text="Свериться с другом", height=28,
            variant="hero", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=11,
            command=self._run_sync,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        row_save = ctk.CTkFrame(c_sync, fg_color="transparent")
        row_save.pack(fill="x", padx=8, pady=(0, 3))
        SketchButton(
            row_save, text="Отправить мой сейв другу", height=27,
            variant="paper", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=10,
            command=self._send_save_to_peer,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        SketchButton(
            row_save, text="Запросить сейв у друга", height=27,
            variant="paper", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=10,
            command=self._request_save_from_peer,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        SketchButton(
            c_sync, text=f"• Отправить Desync Shield v{MOD_VERSION} другу (с подтверждением)", height=26,
            variant="gold", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=10,
            command=self._send_mod_to_peer,
        ).pack(fill="x", padx=8, pady=(0, 3))

        diff_hdr = ctk.CTkFrame(c_sync, fg_color="transparent")
        diff_hdr.pack(fill="x", padx=10, pady=(1, 1))
        ctk.CTkLabel(
            diff_hdr, text="Сверка модов:", font=ctk.CTkFont(family=FONT_ISAAC, size=10),
            text_color=INK_SOFT, height=16,
        ).pack(side="left")
        self.align_mods_btn = SketchButton(
            diff_hdr, text="Синхронизировать вкл/выкл модов", height=23, width=258,
            variant="gold", bg=PAPER_WASH, state="disabled", font_family=FONT_ISAAC, font_size=9,
            command=self._align_mods,
        )
        self.align_mods_btn.pack(side="right")

        self.diff_box = ctk.CTkTextbox(
            c_sync, height=38, fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT,
            text_color=INK, font=ctk.CTkFont(family="Consolas", size=11),
        )
        self.diff_box.pack(fill="x", padx=8, pady=(1, 4))
        self._set_diff_text("Нажми «Свериться с другом», чтобы проверить список модов и хэш save1.dat.")

        SketchButton(
            parent,
            text="▶  ЗАПУСТИТЬ ISAAC (STEAM)",
            height=34,
            variant="hero",
            bg=PAPER_BG,
            font_family=FONT_ISAAC,
            font_size=13,
            command=self._launch_isaac,
        ).pack(fill="x", padx=2, pady=(2, 0))

    # --- TAB 2: Редактор сейва ---
    def _build_tab_editor(self, parent):
        self.editor_view = SaveEditorView(
            parent,
            get_isaac_dir=self._get_isaac_dir,
            history=self.history,
            catalog=self.catalog,
            on_saved_callback=self._refresh_all,
            on_save_and_send_callback=self._send_save_to_peer,
            on_status_callback=self._set_status,
        )
        self.editor_view.pack(fill="both", expand=True)

    # --- TAB 3: История чекпоинтов ---
    def _build_tab_saves(self, parent):
        c_act = self._card(parent, pady=2)
        top = ctk.CTkFrame(c_act, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(6, 2))
        ctk.CTkLabel(
            top, text="АКТИВНЫЙ СЕЙВ (save1.dat)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=12), text_color=INK,
        ).pack(side="left")
        for text, cmd in (
            ("Обновить", self._refresh_saves_tab),
            ("Импорт...", self._import_save),
            ("Экспорт...", self._export_save),
        ):
            SketchButton(
                top, text=text, width=90, height=25, variant="paper", bg=PAPER_WASH,
                font_family=FONT_ISAAC, font_size=10, command=cmd,
            ).pack(side="right", padx=(5, 0))

        self.active_save_lbl = ctk.CTkLabel(
            c_act, text="Нет активного save1.dat", font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=INK_SOFT, justify="left", anchor="w",
        )
        self.active_save_lbl.pack(fill="x", padx=10, pady=(1, 6))

        c_hist = ctk.CTkFrame(parent, fg_color=PAPER_WASH, corner_radius=7, border_width=1, border_color=LINE_SOFT)
        c_hist.pack(fill="both", expand=True, padx=2, pady=3)
        ctk.CTkLabel(
            c_hist, text="ИСТОРИЯ ЧЕКПОИНТОВ И СЛОТЫ (ДО 20 АВТО + ЗАКРЕПЛЁННЫЕ + prevFloor)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10), text_color=INK_SOFT, anchor="w",
        ).pack(fill="x", padx=10, pady=(6, 2))

        self.hist_scroll = ctk.CTkScrollableFrame(
            c_hist, fg_color=PAPER_INNER, corner_radius=6, border_width=1, border_color=LINE_SOFT,
            scrollbar_button_color=LINE_MED, scrollbar_button_hover_color=INK_BTN,
        )
        self.hist_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 6))

    # --- TAB 4: Сеть и Мод (компактная вёрстка с большим запасом до нижней строки) ---
    def _build_tab_net(self, parent):
        c_dir = self._card(parent, pady=2)
        ctk.CTkLabel(
            c_dir, text="ПАПКА С ИГРОЙ (isaac-ng.exe)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10), text_color=INK_SOFT, height=16,
        ).pack(anchor="w", padx=10, pady=(5, 2))
        r_dir = ctk.CTkFrame(c_dir, fg_color="transparent")
        r_dir.pack(fill="x", padx=8, pady=(0, 2))
        ctk.CTkEntry(
            r_dir, textvariable=self.isaac_dir_var, height=25,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK, font=ctk.CTkFont(size=11),
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        SketchButton(
            r_dir, text="Выбрать...", width=96, height=26, variant="paper", bg=PAPER_WASH,
            font_family=FONT_ISAAC, font_size=10, command=self._browse_dir,
        ).pack(side="right")

        r_st = ctk.CTkFrame(c_dir, fg_color="transparent")
        r_st.pack(fill="x", padx=10, pady=(0, 4))
        self.dll_state_lbl = ctk.CTkLabel(r_st, text="DLL: проверка...", font=ctk.CTkFont(size=11), text_color=INK_SOFT, height=16)
        self.dll_state_lbl.pack(side="left")
        self.mod_state_lbl = ctk.CTkLabel(r_st, text="Мод: проверка...", font=ctk.CTkFont(size=11), text_color=INK_SOFT, height=16)
        self.mod_state_lbl.pack(side="right")

        c_sw = self._card(parent, pady=2)
        r_sw = ctk.CTkFrame(c_sw, fg_color="transparent")
        r_sw.pack(fill="x", padx=10, pady=5)
        ctk.CTkSwitch(
            r_sw, text="LAN-мост ВКЛЮЧЁН (выключить — ванильная сеть)", variable=self.enabled_var,
            progress_color=MOSS_GREEN, button_color=INK_BTN, button_hover_color=INK_BTN_HOVER,
            text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=11),
        ).pack(side="left")
        SketchButton(
            r_sw, text="Удалить DLL", width=108, height=26, variant="blood", bg=PAPER_WASH,
            font_family=FONT_ISAAC, font_size=10, command=self._uninstall_dll,
        ).pack(side="right")

        c_mode = self._card(parent, pady=2)
        ctk.CTkLabel(
            c_mode, text="РЕЖИМ ПОДКЛЮЧЕНИЯ",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10), text_color=INK_SOFT, height=16,
        ).pack(anchor="w", padx=10, pady=(4, 2))
        for val, text in (
            ("host", "Хост (Wi-Fi / Porthole Virtual LAN / Radmin)"),
            ("client_auto", "Клиент — Автопоиск (Wi-Fi / Porthole Virtual LAN / Radmin)"),
            ("client_direct", "Клиент — Прямой IP / Porthole"),
        ):
            ctk.CTkRadioButton(
                c_mode, text=text, variable=self.mode_var, value=val,
                radiobutton_width=16, radiobutton_height=16,
                fg_color=BLOOD_RED, hover_color=BLOOD_HOVER, border_color=LINE_MED,
                text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=11),
                command=self._update_mode_ui,
            ).pack(anchor="w", padx=12, pady=1)

        r_net = ctk.CTkFrame(c_mode, fg_color="transparent")
        r_net.pack(fill="x", padx=10, pady=(4, 5))
        ctk.CTkLabel(r_net, text="TCP-порт:", text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=10)).pack(side="left")
        ctk.CTkEntry(
            r_net, textvariable=self.port_var, width=68, height=25,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
        ).pack(side="left", padx=(6, 14))
        ctk.CTkLabel(r_net, text="IP хоста:", text_color=INK, font=ctk.CTkFont(family=FONT_ISAAC, size=10)).pack(side="left")
        self.ip_entry = ctk.CTkEntry(
            r_net, textvariable=self.host_ip_var, width=142, height=25,
            fg_color=PAPER_INNER, border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
        )
        self.ip_entry.pack(side="left", padx=(6, 8))
        self.ip_entry.bind("<KeyRelease>", self._on_ip_entry_edit, add="+")
        self.ip_entry.bind("<<Paste>>", self._on_ip_entry_edit, add="+")
        self.porthole_btn = SketchButton(
            r_net, text="Porthole (127.0.0.1)", width=164, height=26, variant="paper", bg=PAPER_WASH,
            font_family=FONT_ISAAC, font_size=10, command=self._preset_porthole,
        )
        self.porthole_btn.pack(side="left")

        c_opt = self._card(parent, pady=2)
        r_opt = ctk.CTkFrame(c_opt, fg_color="transparent")
        r_opt.pack(fill="x", padx=10, pady=5)
        ctk.CTkCheckBox(
            r_opt, text="Откат на EOS, если LAN не подключён", variable=self.fallback_var,
            checkbox_width=16, checkbox_height=16, border_width=1,
            fg_color=INK_BTN, border_color=LINE_MED, text_color=INK, font=ctk.CTkFont(size=11),
        ).pack(side="left", padx=(0, 22))
        ctk.CTkCheckBox(
            r_opt, text="Писать лог работы (isaac_lan_bridge.log)", variable=self.debug_log_var,
            checkbox_width=16, checkbox_height=16, border_width=1,
            fg_color=INK_BTN, border_color=LINE_MED, text_color=INK, font=ctk.CTkFont(size=11),
        ).pack(side="left")

        b1 = ctk.CTkFrame(parent, fg_color="transparent")
        b1.pack(fill="x", padx=2, pady=(6, 3))
        SketchButton(
            b1, text="Сохранить и применить", height=34, variant="hero", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=12, command=self._apply_and_save,
        ).pack(side="left", fill="x", expand=True, padx=(0, 5))
        SketchButton(
            b1, text=f"Установить / обновить Desync Shield v{MOD_VERSION}", height=34, variant="ink", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=12, command=self._install_mod,
        ).pack(side="left", fill="x", expand=True, padx=(5, 0))

        b2 = ctk.CTkFrame(parent, fg_color="transparent")
        b2.pack(fill="x", padx=2, pady=(2, 0))
        SketchButton(
            b2, text="Проверить пинг", height=29, variant="paper", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=11, command=self._run_ping,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        SketchButton(
            b2, text="Диагностика", height=29, variant="gold", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=11, command=self._open_diagnostics,
        ).pack(side="left", fill="x", expand=True, padx=4)
        SketchButton(
            b2, text="Открыть лог", height=29, variant="paper", bg=PAPER_BG,
            font_family=FONT_ISAAC, font_size=11, command=self._open_log,
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

    # ========================================================================
    # Helpers
    # ========================================================================
    @staticmethod
    def _sync_seg_colors(seg, active_val: str):
        try:
            for val, btn in seg._buttons_dict.items():
                btn.configure(text_color="#fff7ea" if val == active_val else INK)
        except Exception:
            pass

    def _set_status(self, msg: str, color: str = INK):
        single = " ".join(str(msg or "").splitlines()).strip()
        if len(single) > 96:
            single = single[:95].rstrip() + "…"

        def _do():
            self.status_var.set(single)
            self.status_lbl.configure(text_color=color)
        self.after(0, _do)

    def _set_check(self, key: str, color: str, text: str):
        dot, val = self.check_rows[key]
        dot.configure(text_color=color)
        val.configure(text=text, text_color=INK if color in (MOSS_GREEN, BLUE_INK) else color)

    def _set_diff_text(self, text: str):
        self.diff_box.configure(state="normal")
        self.diff_box.delete("1.0", "end")
        self.diff_box.insert("1.0", text)
        self.diff_box.configure(state="disabled")

    def _get_isaac_dir(self) -> Path | None:
        raw = self.isaac_dir_var.get().strip()
        if not raw:
            return None
        p = Path(raw)
        return p if (p / "isaac-ng.exe").is_file() else None

    def _parse_port(self) -> int:
        try:
            p = int(self.port_var.get().strip())
            if 1 <= p <= 65534:
                return p
        except ValueError:
            pass
        return DEFAULT_PORT

    def _self_ips(self) -> set[str]:
        return set(self.local_ips) | {"127.0.0.1", "localhost", "::1"}

    def _resolve_peer_target(self, action: str = "sync", silent: bool = False) -> str | None:
        mode = self.mode_var.get()
        self_ips = self._self_ips()

        if mode == "host":
            peer = (self.last_peer_ip or "").strip()
            if peer and peer not in self_ips:
                return peer
            if not silent:
                if action in ("sync", "ping"):
                    msg = (
                        f"Ты в режиме ХОСТА ({self.local_ip_primary}).\n\n"
                        "Просто нажми «Открыть лобби-сверку (порт 27055)» и подожди.\n"
                        "Друг (Клиент) должен нажать «Свериться с другом» — результат "
                        "автоматически появится у вас обоих!"
                    )
                else:
                    msg = (
                        f"Ты в режиме ХОСТА ({self.local_ip_primary}), и друг ещё не подключён.\n\n"
                        "Открой «Лобби-сверку (порт 27055)» и попроси друга:\n"
                        "• нажать «Свериться с другом» (чтобы сохранить его IP), или\n"
                        "• нажать «Запросить сейв у друга»."
                    )
                self._set_status("Режим хоста: открой лобби-сверку — сверку запускает друг (Клиент).", AMBER_INK)
                messagebox.showinfo("Режим Хоста", msg, parent=self)
            return None

        if mode == "client_auto":
            return "auto"

        target = self.host_ip_var.get().strip() or "127.0.0.1"
        if self.sync_server and self.sync_server.running and target in self_ips:
            if not silent:
                msg = (
                    "У тебя самого открыта лобби-сверка на этом порту.\n"
                    "Останови её, чтобы не подключаться к самому себе."
                )
                self._set_status("Останови свою лобби-сверку перед подключением к 127.0.0.1.", AMBER_INK)
                messagebox.showwarning("Сверка с самим собой", msg, parent=self)
            return None
        return target

    def _build_local_manifest(self) -> dict:
        d = self._get_isaac_dir()
        mods = scan_installed_mods(d) if d else []
        summary = load_active_save(d)[1] if d else None
        return {"launcherVersion": APP_VERSION, "mods": mods, "saveSummary": summary}

    def _ask_yesno_blocking(self, title: str, text: str) -> bool:
        ev = threading.Event()
        holder = {"ans": False}

        def _prompt():
            holder["ans"] = bool(messagebox.askyesno(title, text, parent=self))
            ev.set()

        self.after(0, _prompt)
        ev.wait(timeout=60.0)
        return holder["ans"]

    # ========================================================================
    # Refresh & State
    # ========================================================================
    def _on_save_changed(self):
        self._refresh_saves_tab()
        self._refresh_checklist()
        if hasattr(self, "editor_view") and not self.editor_view.dirty:
            self.editor_view.reload_from_disk()
        self._set_status("Обнаружено обновление save1.dat — снимок добавлен в историю.", BLUE_INK)

    def _refresh_all(self):
        self._refresh_install_status()
        self._refresh_saves_tab()
        self._refresh_checklist()

    def _refresh_install_status(self):
        d = self._get_isaac_dir()
        if not d:
            self.dll_state_lbl.configure(text="DLL: папка не выбрана")
            self.mod_state_lbl.configure(text="Desync Shield: —")
            return
        dll_ok = (d / DLL_NAME).is_file()
        en_str = ""
        ini_file = d / INI_NAME
        if ini_file.is_file():
            cfg = configparser.ConfigParser()
            try:
                cfg.read(ini_file, encoding="utf-8")
                en_str = " (ВКЛ)" if cfg.get("Bridge", "Enabled", fallback="0") == "1" else " (ВЫКЛ)"
            except Exception:
                pass
        self.dll_state_lbl.configure(text=f"DLL: {'установлен' + en_str if dll_ok else 'не установлен'}")
        sh = next((m for m in scan_installed_mods(d) if m["folder"] == MOD_DIR_NAME), None)
        if not sh:
            self.mod_state_lbl.configure(text="Desync Shield: не установлен")
        else:
            self.mod_state_lbl.configure(
                text=f"Desync Shield: v{sh.get('version') or '?'} ({'ВКЛ' if sh['enabled'] else 'ВЫКЛ'})"
            )

    def _refresh_run_banner(self, raw_json: str | None, summary: dict | None):
        for w in self.run_banner_inner.winfo_children():
            w.destroy()
        if not raw_json or not summary:
            ctk.CTkLabel(
                self.run_banner_inner,
                text="Нет активного забега (save1.dat не найден)",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color=INK_SOFT,
            ).pack(side="left", padx=4)
            return
        try:
            cp = json.loads(raw_json)
        except Exception:
            cp = {}
        players = cp.get("players") or []
        for idx, p in enumerate(players[:2]):
            pid = int(p.get("playerType", 0) or 0)
            pname = PLAYER_TYPE_NAMES.get(pid, f"#{pid}")
            im = self._char_icons.get(pid)
            if im:
                tk.Label(self.run_banner_inner, image=im, bg=PAPER_WASH, bd=0).pack(side="left", padx=(2 if idx == 0 else 8, 3))
            ctk.CTkLabel(
                self.run_banner_inner,
                text=f"P{idx + 1}: {pname}",
                font=ctk.CTkFont(family=FONT_ISAAC, size=11),
                text_color=INK,
            ).pack(side="left")

        ctk.CTkLabel(
            self.run_banner_inner,
            text=f"  •  {summary.get('stageName', '?')}",
            font=ctk.CTkFont(family=FONT_ISAAC, size=11),
            text_color=INK_SOFT,
        ).pack(side="left", padx=(4, 6))

        ctk.CTkLabel(
            self.run_banner_inner,
            text=f"#{summary.get('hash', '----')}",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            fg_color=BLOOD_RED,
            text_color="#fff7ea",
            corner_radius=5,
            padx=6,
            pady=1,
        ).pack(side="right", padx=(6, 0))

        rs = cp.get("runState") or {}
        if rs.get("megaSatanDoorOpen") and self._mega_ico:
            tk.Label(self.run_banner_inner, image=self._mega_ico, bg=PAPER_WASH, bd=0).pack(side="right", padx=(4, 2))

        km = cp.get("killedMarks") or {}
        active_marks = [k for k, _lbl, _c, _r in POSTIT_MARKS if km.get(k)]
        for k in reversed(active_marks):
            im = self._mark_mini_icons.get(k)
            if im:
                tk.Label(self.run_banner_inner, image=im, bg=PAPER_WASH, bd=0).pack(side="right", padx=1)

    def _refresh_checklist(self):
        d = self._get_isaac_dir()
        if not d:
            self._refresh_run_banner(None, None)
            self._set_check("shield", BLOOD_RED, "Папка игры не выбрана («▶ СЕТЬ И МОД»)")
            self._set_check("mods", INK_SOFT, "—")
            self._set_check("save", INK_SOFT, "—")
            self._set_check("net", INK_SOFT, "—")
            return

        sh = next((m for m in scan_installed_mods(d) if m["folder"] == MOD_DIR_NAME), None)
        if not sh:
            self._set_check("shield", BLOOD_RED, "Не установлен — открой «▶ СЕТЬ И МОД»")
        elif not sh["enabled"]:
            self._set_check("shield", AMBER_INK, f"Установлен v{sh['version']}, но ВЫКЛЮЧЕН")
        elif sh.get("version") != MOD_VERSION:
            self._set_check("shield", AMBER_INK, f"Версия v{sh.get('version') or '?'} — рекомендуется v{MOD_VERSION}")
        else:
            self._set_check("shield", MOSS_GREEN, f"Установлен v{sh['version']} ({sh.get('luaHash', '')}) — включён")

        if self.last_mod_diff is None:
            self._set_check("mods", INK_SOFT, "Не проверено (нажми «Свериться с другом»)")
        elif self.last_mod_diff["synced"]:
            self._set_check("mods", MOSS_GREEN, f"100% совпадение с {self.last_peer_ip or 'другом'}!")
        else:
            self._set_check("mods", AMBER_INK, f"Расхождений: {len(self.last_mod_diff['differences'])}")

        raw_save, local_sum, _ = load_active_save(d)
        self._refresh_run_banner(raw_save, local_sum)
        peer_sum = self.last_peer_manifest.get("saveSummary") if isinstance(self.last_peer_manifest, dict) else None
        if not local_sum and not peer_sum:
            self._set_check("save", INK_SOFT, "Нет сохранённого забега")
        elif local_sum and not peer_sum:
            self._set_check("save", BLUE_INK, f"{local_sum['stageName']} [{local_sum['hash']}] (не сверен)")
        elif not local_sum and peer_sum:
            self._set_check("save", AMBER_INK, f"Пусто, у друга: {peer_sum['stageName']} [{peer_sum['hash']}]")
        elif local_sum["hash"] == peer_sum["hash"]:
            self._set_check("save", MOSS_GREEN, f"Совпадает! {local_sum['stageName']} [{local_sum['hash']}]")
        else:
            self._set_check("save", AMBER_INK, f"Разные: ты [{local_sum['hash']}] / друг [{peer_sum['hash']}]")

        dll_ok = (d / DLL_NAME).is_file()
        mode, port = self.mode_var.get(), self._parse_port()
        if self.sync_server and self.sync_server.running:
            self._set_check("net", MOSS_GREEN, f"Лобби-сверка открыта на TCP {port} ({self.local_ip_primary})")
        elif self.last_rtt_ms is not None:
            self._set_check("net", MOSS_GREEN, f"Связь ОК ({self.last_peer_ip}:{port}, {self.last_rtt_ms:.1f} мс)")
        elif not dll_ok:
            self._set_check("net", AMBER_INK, f"DLL не установлен ({mode}, порт {port})")
        elif not self.enabled_var.get():
            self._set_check("net", AMBER_INK, "LAN-мост выключен (ванильная сеть EOS)")
        else:
            self._set_check("net", BLUE_INK, f"Готов ({mode}, порт {port})")

    def _refresh_saves_tab(self):
        d = self._get_isaac_dir()
        if not d:
            self.active_save_lbl.configure(text="Папка игры не выбрана.")
        else:
            _, summary, mtime = load_active_save(d)
            if not summary:
                self.active_save_lbl.configure(text="Активный save1.dat не найден.")
            else:
                ts = datetime.fromtimestamp(mtime).strftime("%d.%m.%Y %H:%M:%S")
                prev_note = " | есть prevFloor" if summary.get("hasPrevFloor") else ""
                self.active_save_lbl.configure(
                    text=format_summary_text(summary) + f"\nОбновлён: {ts}{prev_note}", text_color=INK
                )

        for w in self.hist_scroll.winfo_children():
            w.destroy()
        snaps = self.history.list_snapshots()
        if not snaps:
            ctk.CTkLabel(
                self.hist_scroll, text="История пока пуста.", text_color=INK_SOFT,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            ).pack(pady=18)
            return

        for s in snaps:
            row = ctk.CTkFrame(self.hist_scroll, fg_color=PAPER_WASH, corner_radius=5, border_width=1, border_color=LINE_SOFT)
            row.pack(fill="x", padx=2, pady=2)
            src = s.get("source", "auto")
            if s.get("pinned"):
                badge, bcol = "📌 СЛОТ", MOSS_GREEN
            elif src == "prevFloor":
                badge, bcol = "prevFloor", BLUE_INK
            elif src == "backup":
                badge, bcol = "Бэкап", "#8a5a14"
            else:
                badge, bcol = "Авто", INK_BTN
            ctk.CTkLabel(
                row, text=badge, width=68, height=22, corner_radius=4, fg_color=bcol,
                text_color="#fffaf0", font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
            ).pack(side="left", padx=(6, 6), pady=5)

            marks = ", ".join(s.get("marks") or []) or "без марок"
            title_txt = f"{s.get('stageName', '?')}  [{s.get('hash', '?')}]"
            if s.get("label"):
                title_txt = f"{s['label']} — {title_txt}"
            sub_txt = f"{s.get('timeStr', '')} • Марки: {marks}" + (" • Мега Сатана: ОТКР" if s.get("megaSatanDoorOpen") else "")
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, pady=2)
            ctk.CTkLabel(info, text=title_txt, anchor="w", font=ctk.CTkFont(family=FONT_ISAAC, size=11), text_color=INK).pack(fill="x")
            ctk.CTkLabel(info, text=sub_txt, anchor="w", font=ctk.CTkFont(size=11), text_color=INK_SOFT).pack(fill="x")

            sid = s["id"]
            cur_label = str(s.get("label") or "")
            SketchButton(row, text="✕", width=26, height=25, variant="blood", bg=PAPER_WASH,
                         font_family=FONT_FAMILY, font_size=10, command=lambda x=sid: self._delete_snapshot(x)).pack(side="right", padx=(2, 6))
            SketchButton(row, text="Откр." if s.get("pinned") else "Слот", width=48, height=25,
                         variant="paper", bg=PAPER_WASH, font_family=FONT_ISAAC, font_size=9,
                         command=lambda x=sid, p=bool(s.get("pinned")): self._toggle_pin(x, p)).pack(side="right", padx=2)
            SketchButton(row, text="Diff", width=42, height=25, variant="paper", bg=PAPER_WASH,
                         font_family=FONT_ISAAC, font_size=9, command=lambda x=sid: self._show_snapshot_diff(x)).pack(side="right", padx=2)
            SketchButton(row, text="✎", width=26, height=25, variant="paper", bg=PAPER_WASH,
                         font_family=FONT_FAMILY, font_size=11, command=lambda x=sid, lb=cur_label: self._rename_snapshot(x, lb)).pack(side="right", padx=2)
            SketchButton(row, text="Актив.", width=60, height=25, variant="hero", bg=PAPER_WASH,
                         font_family=FONT_ISAAC, font_size=9, command=lambda x=sid: self._activate_snapshot(x)).pack(side="right", padx=2)

    # ========================================================================
    # Actions (Sync / Save / Mod / Network)
    # ========================================================================
    def _toggle_sync_server(self):
        if self.sync_server and self.sync_server.running:
            self.sync_server.stop()
            self.sync_server = None
            self.srv_btn.configure(text="Открыть лобби-сверку (порт 27055)", variant="ink")
            self._refresh_checklist()
            self._set_status("Сервер сверки остановлен.", INK_SOFT)
            return

        port = self._parse_port()

        def _get_save():
            d = self._get_isaac_dir()
            if not d:
                return None, None
            raw, summary, _ = load_active_save(d)
            return raw, summary

        def _on_peer(peer_ip: str, remote_manifest: dict):
            self.after(0, lambda: self._apply_peer_manifest(peer_ip, remote_manifest, None))

        def _on_offer(peer_ip: str, summary: dict, raw_json: str) -> tuple[bool, str]:
            d = self._get_isaac_dir()
            if not d:
                return False, "У друга не выбрана папка с игрой."
            txt = (
                f"Игрок ({peer_ip}) предлагает заменить твой save1.dat:\n\n{format_summary_text(summary)}\n\n"
                "Текущий save1.dat сохранится в историю откатов.\nПринять сейв?"
            )
            if not self._ask_yesno_blocking("Входящий сейв save1.dat", txt):
                self._set_status(f"Отклонён входящий сейв [{summary.get('hash', '?')}] от {peer_ip}.", AMBER_INK)
                return False, "Друг отклонил замену сейва."
            ok_w, msg = self.history.activate_snapshot(d, raw_json, backup_label="До приёма от друга")
            if ok_w:
                self.after(0, lambda: (self._refresh_all(), self.editor_view.reload_from_disk()))
                self._set_status(f"Принят сейв от {peer_ip}! {msg}", MOSS_GREEN)
                return True, f"Принято: {summary.get('stageName')} [{summary.get('hash')}]"
            return False, msg

        def _on_request(peer_ip: str, summary: dict) -> bool:
            txt = (
                f"Игрок ({peer_ip}) запрашивает твой save1.dat:\n\n{format_summary_text(summary)}\n\n"
                "Отправить сейв другу?"
            )
            ok_ans = self._ask_yesno_blocking("Запрос сейва от друга", txt)
            if not ok_ans:
                self._set_status(f"Отклонён запрос сейва от {peer_ip}.", AMBER_INK)
            return ok_ans

        def _on_mod_offer(peer_ip: str, ver: str, lua_hash: str, main_lua: str, meta_xml: str) -> tuple[bool, str]:
            d = self._get_isaac_dir()
            if not d:
                return False, "У друга не выбрана папка с игрой."
            sh = next((m for m in scan_installed_mods(d) if m["folder"] == MOD_DIR_NAME), None)
            local_desc = f"v{sh.get('version') or '?'} ({sh.get('luaHash') or '?'})" if sh else "не установлен"
            txt = (
                f"Игрок ({peer_ip}) предлагает обновить Online Desync Shield:\n\n"
                f"• Сейчас у тебя: {local_desc}\n• Присланная версия: v{ver} ({lua_hash})\n\nУстановить?"
            )
            if not self._ask_yesno_blocking("Обновление Desync Shield", txt):
                self._set_status(f"Отклонено обновление Desync Shield v{ver}.", AMBER_INK)
                return False, "Друг отклонил обновление мода."
            try:
                dst = d / "mods" / MOD_DIR_NAME
                dst.mkdir(parents=True, exist_ok=True)
                for fname, content in (("main.lua", main_lua), ("metadata.xml", meta_xml)):
                    tmp = dst / (fname + ".tmp")
                    tmp.write_text(content, encoding="utf-8", newline="")
                    os.replace(tmp, dst / fname)
                self.after(0, self._refresh_all)
                self._set_status(f"Desync Shield обновлён до v{ver} ({lua_hash})! Перезапусти игру.", MOSS_GREEN)
                return True, f"Мод обновлён до v{ver} ({lua_hash})!"
            except OSError as exc:
                return False, f"Ошибка записи мода: {exc}"

        srv = CoopSyncServer(
            port=port, get_local_manifest=self._build_local_manifest, get_local_save_raw=_get_save,
            on_status=lambda m: self._set_status(m, MOSS_GREEN), on_peer_manifest=_on_peer,
            on_incoming_save_offer=_on_offer, on_incoming_save_request=_on_request, on_incoming_mod_offer=_on_mod_offer,
        )
        ok, msg = srv.start()
        if not ok:
            self._set_status(msg, BLOOD_RED)
            return
        self.sync_server = srv
        self.srv_btn.configure(text=f"Остановить сверку (TCP {port})", variant="blood")
        self._refresh_checklist()
        self._set_status(msg + " — друг может нажать «Свериться с другом».", MOSS_GREEN)

    def _apply_peer_manifest(self, peer_ip: str, remote_manifest: dict, rtt_ms: float | None):
        self.last_peer_ip, self.last_peer_manifest = peer_ip, remote_manifest
        if rtt_ms is not None:
            self.last_rtt_ms = rtt_ms
        d = self._get_isaac_dir()
        diff = compare_mod_lists(scan_installed_mods(d) if d else [], remote_manifest.get("mods") or [])
        self.last_mod_diff = diff
        if diff["synced"]:
            self._set_diff_text(f"✅ Все моды совпадают 1-в-1 с {peer_ip}!")
            self.align_mods_btn.configure(state="disabled")
        else:
            self._set_diff_text("\n".join(diff["differences"]))
            self.align_mods_btn.configure(state="normal" if diff["canAutoAlign"] else "disabled")
        self._refresh_checklist()

    def _run_sync(self):
        host = self._resolve_peer_target("sync")
        if not host:
            return
        port = self._parse_port()
        lm = self._build_local_manifest()
        self._set_status(f"Сверка с {host}:{port}...", INK_SOFT)

        def _worker():
            ok, msg, remote, rtt = sync_with_peer(host, port, lm)
            if not ok or not remote:
                self._set_status(msg, BLOOD_RED)
                return
            self.after(0, lambda: self._apply_peer_manifest(host, remote, rtt))
            self._set_status(msg, MOSS_GREEN)

        threading.Thread(target=_worker, daemon=True).start()

    def _align_mods(self):
        d = self._get_isaac_dir()
        if not d or not self.last_mod_diff or not self.last_mod_diff.get("canAutoAlign"):
            return
        targets = self.last_mod_diff["alignTargets"]
        lines = "\n".join(f"• {k} → {'ВКЛ' if v else 'ВЫКЛ'}" for k, v in targets.items())
        if not messagebox.askyesno("Синхронизация модов", f"Переключить через disable.it?\n\n{lines}", parent=self):
            return
        changed = apply_mod_enable_states(d, targets)
        self._refresh_install_status()
        if self.last_peer_manifest:
            self._apply_peer_manifest(self.last_peer_ip, self.last_peer_manifest, self.last_rtt_ms)
        self._set_status("Моды обновлены: " + (", ".join(changed) or "без изменений"), MOSS_GREEN)

    def _send_mod_to_peer(self):
        d = self._get_isaac_dir()
        if not d:
            messagebox.showwarning("Нет папки", "Сначала выбери папку с isaac-ng.exe.", parent=self)
            return
        mod_dir = d / "mods" / MOD_DIR_NAME
        ml, mx = mod_dir / "main.lua", mod_dir / "metadata.xml"
        if not ml.is_file() or not mx.is_file():
            messagebox.showinfo("Мод не найден", f"Установи Desync Shield v{MOD_VERSION} на вкладке «▶ СЕТЬ И МОД».", parent=self)
            return
        main_bytes = ml.read_bytes()
        main_lua, meta_xml = main_bytes.decode("utf-8"), mx.read_text(encoding="utf-8")
        lua_hash = compute_lua_hash(main_bytes)
        sh = next((m for m in scan_installed_mods(d) if m["folder"] == MOD_DIR_NAME), None)
        ver = (sh.get("version") if sh else MOD_VERSION) or MOD_VERSION
        if not messagebox.askyesno("Отправка Desync Shield", f"Отправить другу v{ver} ({lua_hash})?", parent=self):
            return
        host = self._resolve_peer_target("send_mod")
        if not host:
            return
        port = self._parse_port()
        self._set_status(f"Отправка Desync Shield v{ver} ({lua_hash})...", BLUE_INK)
        threading.Thread(
            target=lambda: self._set_status(
                *(lambda r: (r[1], MOSS_GREEN if r[0] else AMBER_INK))(offer_mod_to_peer(host, port, ver, lua_hash, main_lua, meta_xml))
            ), daemon=True,
        ).start()

    def _send_save_to_peer(self):
        d = self._get_isaac_dir()
        if not d:
            messagebox.showwarning("Нет папки", "Сначала выбери папку с isaac-ng.exe.", parent=self)
            return
        raw, summary, _ = load_active_save(d)
        if not raw or not summary:
            messagebox.showinfo("Нет сейва", "Активный save1.dat не найден.", parent=self)
            return
        if not messagebox.askyesno("Отправка save1.dat", f"Отправить другу?\n\n{format_summary_text(summary)}", parent=self):
            return
        host = self._resolve_peer_target("send_save")
        if not host:
            return
        port = self._parse_port()
        self._set_status(f"Отправка save1.dat [{summary['hash']}] к {host}:{port}...", BLUE_INK)
        threading.Thread(
            target=lambda: self._set_status(
                *(lambda r: (r[1], MOSS_GREEN if r[0] else AMBER_INK))(offer_save_to_peer(host, port, summary, raw))
            ), daemon=True,
        ).start()

    def _request_save_from_peer(self):
        d = self._get_isaac_dir()
        if not d:
            messagebox.showwarning("Нет папки", "Сначала выбери папку с isaac-ng.exe.", parent=self)
            return
        host = self._resolve_peer_target("request_save")
        if not host:
            return
        port = self._parse_port()
        self._set_status(f"Запрос save1.dat у {host}:{port}...", BLUE_INK)

        def _worker():
            ok, msg, summary, raw = request_save_from_peer(host, port)
            if not ok or not raw or not summary:
                self._set_status(msg, AMBER_INK)
                return

            def _confirm():
                txt = f"Друг разрешил передать сейв:\n\n{format_summary_text(summary)}\n\nЗаменить?"
                if not messagebox.askyesno("Подтвердить замену save1.dat", txt, parent=self):
                    self._set_status("Замена сейва отменена.", AMBER_INK)
                    return
                ok_w, wmsg = self.history.activate_snapshot(d, raw, backup_label="До замены от друга")
                self._refresh_all()
                self.editor_view.reload_from_disk()
                self._set_status(wmsg, MOSS_GREEN if ok_w else BLOOD_RED)

            self.after(0, _confirm)

        threading.Thread(target=_worker, daemon=True).start()

    def _activate_snapshot(self, snap_id: str):
        d = self._get_isaac_dir()
        raw = self.history.get_snapshot_raw(snap_id)
        if not d or not raw:
            return
        if not messagebox.askyesno("Активировать чекпоинт", "Сделать этот снимок активным save1.dat?", parent=self):
            return
        ok, msg = self.history.activate_snapshot(d, raw, backup_label="До отката")
        self._refresh_all()
        self.editor_view.reload_from_disk()
        self._set_status(msg, MOSS_GREEN if ok else BLOOD_RED)

    def _toggle_pin(self, snap_id: str, is_pinned: bool):
        if is_pinned:
            self.history.pin_snapshot(snap_id, False, "")
        else:
            label = ctk.CTkInputDialog(text="Имя слота (опционально):", title="Закрепить").get_input()
            if label is None:
                return
            self.history.pin_snapshot(snap_id, True, label)
        self._refresh_saves_tab()

    def _rename_snapshot(self, snap_id: str, current_label: str):
        win = ctk.CTkToplevel(self)
        win.title("Название / заметка снимка")
        win.geometry("380x140")
        win.configure(fg_color=PAPER_BG)
        win.transient(self)
        win.grab_set()

        ctk.CTkLabel(
            win, text="СВОЁ НАЗВАНИЕ (например, «Перед Бистом»):",
            font=ctk.CTkFont(family=FONT_ISAAC, size=10), text_color=INK,
        ).pack(anchor="w", padx=14, pady=(14, 4))
        var = ctk.StringVar(value=current_label)
        ent = ctk.CTkEntry(
            win, textvariable=var, height=28, fg_color=PAPER_INNER,
            border_width=1, border_color=LINE_SOFT, text_color=INK,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
        )
        ent.pack(fill="x", padx=14, pady=(0, 10))
        ent.focus_set()

        def _save(_e=None):
            self.history.rename_snapshot(snap_id, var.get())
            win.destroy()
            self._refresh_saves_tab()
            self._set_status("Название снимка обновлено.", MOSS_GREEN)

        ent.bind("<Return>", _save)
        br = ctk.CTkFrame(win, fg_color="transparent")
        br.pack(fill="x", padx=14, pady=(0, 10))
        SketchButton(br, text="Отмена", width=88, height=28, variant="paper", bg=PAPER_BG,
                     font_family=FONT_ISAAC, font_size=10, command=win.destroy).pack(side="left")
        SketchButton(br, text="Сохранить", width=104, height=28, variant="hero", bg=PAPER_BG,
                     font_family=FONT_ISAAC, font_size=10, command=_save).pack(side="right")

    def _show_snapshot_diff(self, snap_id: str):
        d = self._get_isaac_dir()
        snap_raw = self.history.get_snapshot_raw(snap_id)
        if not d or not snap_raw:
            messagebox.showinfo("Сравнение", "Не удалось загрузить выбранный снимок или папку игры.", parent=self)
            return
        active_raw, active_sum, _ = load_active_save(d)
        if not active_raw or not active_sum:
            messagebox.showinfo("Сравнение", "Активный save1.dat не найден.", parent=self)
            return
        try:
            old_cp = json.loads(snap_raw)
            new_cp = json.loads(active_raw)
        except Exception as exc:
            messagebox.showerror("Сравнение", f"Ошибка разбора JSON: {exc}", parent=self)
            return

        snap_entry = next((e for e in self.history.list_snapshots() if e["id"] == snap_id), {})
        old_title = (snap_entry.get("label") + " " if snap_entry.get("label") else "") + f"[{snap_entry.get('hash', '?')}]"
        new_title = f"Текущий save1.dat [{active_sum.get('hash', '?')}]"
        report = format_diff_text(diff_checkpoints(old_cp, new_cp, self.catalog), old_title, new_title)

        win = ctk.CTkToplevel(self)
        win.title(f"Diff: {old_title} → {new_title}")
        win.geometry("600x440")
        win.configure(fg_color=PAPER_BG)
        win.transient(self)

        ctk.CTkLabel(
            win, text="СРАВНЕНИЕ СНИМКА С ТЕКУЩИМ SAVE1.DAT",
            font=ctk.CTkFont(family=FONT_ISAAC, size=12), text_color=INK,
        ).pack(anchor="w", padx=14, pady=(12, 4))

        tb = ctk.CTkTextbox(
            win, fg_color=PAPER_INNER, text_color=INK, border_width=1, border_color=LINE_SOFT,
            font=ctk.CTkFont(family="Consolas", size=11),
        )
        tb.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        tb.insert("1.0", report)
        tb.configure(state="disabled")

        br = ctk.CTkFrame(win, fg_color="transparent")
        br.pack(fill="x", padx=14, pady=(0, 12))
        SketchButton(br, text="Закрыть", width=100, height=28, variant="ink", bg=PAPER_BG,
                     font_family=FONT_ISAAC, font_size=10, command=win.destroy).pack(side="right")

    def _delete_snapshot(self, snap_id: str):
        self.history.delete_snapshot(snap_id)
        self._refresh_saves_tab()

    def _export_save(self):
        d = self._get_isaac_dir()
        if not d:
            return
        raw, summary, _ = load_active_save(d)
        if not raw or not summary:
            return
        out = filedialog.asksaveasfilename(
            title="Экспорт save1.dat", defaultextension=".dat",
            initialfile=f"save1_{summary['stageName'].replace(' ', '_')}_{summary['hash']}.dat",
            filetypes=[("Isaac checkpoint", "*.dat *.json"), ("All files", "*.*")],
        )
        if out:
            Path(out).write_text(raw, encoding="utf-8", newline="")
            self._set_status(f"Экспортировано: {out}", MOSS_GREEN)

    def _import_save(self):
        d = self._get_isaac_dir()
        if not d:
            return
        inp = filedialog.askopenfilename(title="Импорт save1.dat", filetypes=[("Isaac checkpoint", "*.dat *.json"), ("All files", "*.*")])
        if not inp:
            return
        ok, msg = self.history.activate_snapshot(d, Path(inp).read_text(encoding="utf-8"), backup_label="До импорта")
        self._refresh_all()
        self.editor_view.reload_from_disk()
        self._set_status(msg, MOSS_GREEN if ok else BLOOD_RED)

    def _browse_dir(self):
        chosen = filedialog.askdirectory(title="Выберите папку The Binding of Isaac Rebirth")
        if not chosen:
            return
        p = Path(chosen)
        if not (p / "isaac-ng.exe").is_file():
            messagebox.showwarning("Неверная папка", "Не найден isaac-ng.exe.", parent=self)
            return
        self.isaac_dir_var.set(str(p))
        self._load_existing_ini(p)
        self._refresh_all()
        self.editor_view.reload_from_disk()

    def _load_existing_ini(self, isaac_dir: Path):
        ini = isaac_dir / INI_NAME
        if not ini.is_file():
            return
        cfg = configparser.ConfigParser()
        try:
            cfg.read(ini, encoding="utf-8")
            sec = cfg["Bridge"] if cfg.has_section("Bridge") else {}
            self.enabled_var.set(sec.get("Enabled", "1") == "1")
            self.port_var.set(sec.get("Port", str(DEFAULT_PORT)))
            role, addr = sec.get("Role", "client").lower(), sec.get("HostAddress", "auto")
            if role == "host":
                self.mode_var.set("host")
            elif addr.lower() == "auto":
                self.mode_var.set("client_auto")
            else:
                self.mode_var.set("client_direct")
                self.host_ip_var.set(addr)
            self.fallback_var.set(sec.get("FallbackToEOS", "1") == "1")
            self.debug_log_var.set(sec.get("DebugLog", "1") == "1")
        except Exception:
            pass

    def _on_ip_entry_edit(self, _event=None):
        if self.mode_var.get() == "client_auto":
            self.mode_var.set("client_direct")
            self._update_mode_ui()

    def _paste_into_widget(self, w) -> bool:
        if str(w.cget("state")) == "disabled":
            return False
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return False
        if not isinstance(text, str):
            return False
        if isinstance(w, tk.Entry):
            text = text.replace("\r", "").replace("\n", "").strip()
            try:
                if w.selection_present():
                    w.delete("sel.first", "sel.last")
            except tk.TclError:
                pass
            w.insert("insert", text)
            if hasattr(self, "ip_entry") and w is getattr(self.ip_entry, "_entry", None):
                self._on_ip_entry_edit()
            return True
        if isinstance(w, tk.Text):
            try:
                sel_start = w.index("sel.first")
                sel_end = w.index("sel.last")
                w.delete(sel_start, sel_end)
            except tk.TclError:
                pass
            w.insert("insert", text)
            return True
        return False

    def _on_ctrl_keypress(self, event):
        w = event.widget
        if not isinstance(w, (tk.Entry, tk.Text)):
            return None
        kc = getattr(event, "keycode", 0)
        ks = (getattr(event, "keysym", "") or "").lower()
        if kc == 86:  # V / М
            self._paste_into_widget(w)
            return "break"
        if kc == 67 and ks != "c":  # C / С
            w.event_generate("<<Copy>>")
            return "break"
        if kc == 88 and ks != "x":  # X / Ч
            if str(w.cget("state")) != "disabled":
                w.event_generate("<<Cut>>")
            return "break"
        if kc == 65:  # A / Ф
            if isinstance(w, tk.Entry):
                w.select_range(0, "end")
                w.icursor("end")
            else:
                w.tag_add("sel", "1.0", "end")
            return "break"
        return None

    def _show_entry_context_menu(self, event):
        w = event.widget
        if not isinstance(w, tk.Entry):
            return
        disabled = str(w.cget("state")) == "disabled"
        try:
            w.focus_set()
        except tk.TclError:
            pass
        m = self._entry_menu
        m.delete(0, "end")
        m.add_command(
            label="Вставить (Ctrl+V)",
            state="disabled" if disabled else "normal",
            command=lambda: self._paste_into_widget(w),
        )
        m.add_command(
            label="Копировать (Ctrl+C)",
            command=lambda: w.event_generate("<<Copy>>"),
        )
        m.add_command(
            label="Вырезать (Ctrl+X)",
            state="disabled" if disabled else "normal",
            command=lambda: w.event_generate("<<Cut>>"),
        )
        m.add_separator()
        m.add_command(
            label="Выделить всё (Ctrl+A)",
            command=lambda: (w.select_range(0, "end"), w.icursor("end")),
        )
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    def _update_mode_ui(self):
        mode = self.mode_var.get()
        is_direct = mode == "client_direct"
        ip_editable = mode in ("client_auto", "client_direct")
        self.ip_entry.configure(state="normal" if ip_editable else "disabled")
        self.porthole_btn.configure(state="normal" if is_direct else "disabled")
        if hasattr(self, "sync_hint_lbl"):
            if mode == "host":
                self.sync_hint_lbl.configure(
                    text=f"Режим ХОСТА ({self.local_ip_primary}): открой лобби-сверку и жди — друг нажмёт «Свериться с другом»."
                )
            else:
                self.sync_hint_lbl.configure(
                    text="Wi-Fi, Porthole Virtual LAN и Radmin/Tailscale. При запуске игры порт освобождается сам."
                )
        self._refresh_checklist()

    def _preset_porthole(self):
        self.mode_var.set("client_direct")
        self.host_ip_var.set("127.0.0.1")
        self._update_mode_ui()
        self._set_status(f"Выбран пресет Porthole: 127.0.0.1:{self._parse_port()}", MOSS_GREEN)

    def _copy_ip(self):
        self.clipboard_clear()
        self.clipboard_append(self.local_ip_primary)
        self._set_status(f"IP скопирован: {self.local_ip_primary}", MOSS_GREEN)

    def _apply_and_save(self):
        d = self._get_isaac_dir()
        if not d:
            messagebox.showwarning("Нет папки", "Сначала выберите папку с isaac-ng.exe.", parent=self)
            return
        port = self._parse_port()
        self.port_var.set(str(port))
        mode = self.mode_var.get()
        role, host_addr = ("host", "auto") if mode == "host" else (("client", "auto") if mode == "client_auto" else ("client", self.host_ip_var.get().strip() or "127.0.0.1"))
        src_dll = resource_path("build/winmm.dll")
        if not src_dll.is_file():
            src_dll = resource_path("winmm.dll")
        dst_dll = d / DLL_NAME
        if self.enabled_var.get() or not dst_dll.is_file():
            try:
                shutil.copy2(src_dll, dst_dll)
            except PermissionError:
                messagebox.showerror("Игра запущена", "Закрой Isaac перед заменой winmm.dll!", parent=self)
                return
        (d / INI_NAME).write_text(
            f"[Bridge]\nEnabled={'1' if self.enabled_var.get() else '0'}\nRole={role}\nPort={port}\nHostAddress={host_addr}\n"
            f"FallbackToEOS={'1' if self.fallback_var.get() else '0'}\nDebugLog={'1' if self.debug_log_var.get() else '0'}\n",
            encoding="utf-8",
        )
        self._refresh_all()
        self._set_status(f"Сохранено! Мост {'ВКЛ' if self.enabled_var.get() else 'ВЫКЛ'} | {role} | :{port}", MOSS_GREEN)

    def _uninstall_dll(self):
        d = self._get_isaac_dir()
        if not d or not (d / DLL_NAME).is_file():
            return
        try:
            (d / DLL_NAME).unlink()
        except PermissionError:
            messagebox.showerror("Игра запущена", "Закрой Isaac перед удалением winmm.dll!", parent=self)
            return
        self._refresh_all()
        self._set_status("winmm.dll удалён. Сеть ванильная.", AMBER_INK)

    def _install_mod(self):
        d = self._get_isaac_dir()
        if not d:
            return
        src = resource_path(MOD_DIR_NAME)
        dst = d / "mods" / MOD_DIR_NAME
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("main.lua", "metadata.xml"):
            if (src / name).is_file():
                shutil.copy2(src / name, dst / name)
        self._refresh_all()
        self._set_status(f"Online Desync Shield v{MOD_VERSION} установлен!", MOSS_GREEN)

    def _run_ping(self):
        host = self._resolve_peer_target("ping")
        if not host:
            return
        port = self._parse_port()
        self._set_status(f"Проверка пинга до {host}:{port}...", INK_SOFT)
        threading.Thread(
            target=lambda: self._set_status(*(lambda r: (r[1], MOSS_GREEN if r[0] else BLOOD_RED))(ping_bridge_host(host, port))),
            daemon=True,
        ).start()

    def _open_log(self):
        d = self._get_isaac_dir()
        if d and (d / LOG_NAME).is_file():
            os.startfile(str(d / LOG_NAME))
        else:
            messagebox.showinfo("Лог пуст", "Файл isaac_lan_bridge.log ещё не создан.", parent=self)

    def _open_diagnostics(self):
        res = analyze_local_logs(self._get_isaac_dir())
        sev = res.get("severity", "ok")
        badge_col = BLOOD_RED if sev == "error" else (AMBER_INK if sev == "warn" else MOSS_GREEN)
        badge_txt = "ОШИБКИ" if sev == "error" else ("ВНИМАНИЕ" if sev == "warn" else "НОРМА")

        win = ctk.CTkToplevel(self)
        win.title("Диагностика десинков и сети")
        win.geometry("680x490")
        win.configure(fg_color=PAPER_BG)
        win.transient(self)

        hdr = ctk.CTkFrame(win, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(
            hdr, text="ДИАГНОСТИКА ЛОГОВ (log.txt + LAN-МОСТ)",
            font=ctk.CTkFont(family=FONT_ISAAC, size=12), text_color=INK,
        ).pack(side="left")
        ctk.CTkLabel(
            hdr, text=badge_txt, width=82, height=22, corner_radius=5, fg_color=badge_col,
            text_color="#fffaf0", font=ctk.CTkFont(family="Consolas", size=10, weight="bold"),
        ).pack(side="right")

        ctk.CTkLabel(
            win, text=res.get("headline", ""), anchor="w", text_color=INK_SOFT,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
        ).pack(fill="x", padx=14, pady=(0, 6))

        tb = ctk.CTkTextbox(
            win, fg_color=PAPER_INNER, text_color=INK, border_width=1, border_color=LINE_SOFT,
            font=ctk.CTkFont(family="Consolas", size=11),
        )
        tb.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        tb.insert("1.0", res.get("report_text", ""))
        tb.configure(state="disabled")

        br = ctk.CTkFrame(win, fg_color="transparent")
        br.pack(fill="x", padx=14, pady=(0, 12))

        def _copy():
            self.clipboard_clear()
            self.clipboard_append(res.get("report_text", ""))
            self._set_status("Отчёт диагностики скопирован в буфер обмена.", MOSS_GREEN)

        SketchButton(br, text="Копировать отчёт", width=148, height=28, variant="hero", bg=PAPER_BG,
                     font_family=FONT_ISAAC, font_size=10, command=_copy).pack(side="left")
        SketchButton(br, text="Закрыть", width=98, height=28, variant="ink", bg=PAPER_BG,
                     font_family=FONT_ISAAC, font_size=10, command=win.destroy).pack(side="right")

    def _start_update_check(self):
        def _worker():
            info = check_latest_release(APP_VERSION, timeout=4.0)
            if not info:
                return

            def _show_badge():
                if not self.winfo_exists():
                    return
                self._update_info = info
                self.version_pill.configure(
                    text=f"↑ v{info['version']}",
                    fg_color=GOLD_BG,
                    text_color="#221814",
                    cursor="hand2",
                )
                self.version_pill.bind("<Button-1>", lambda _e: self._prompt_self_update(info))
                self._set_status(
                    f"Доступно обновление Isaac LAN Bridge v{info['version']} — нажми на золотой значок в шапке.",
                    AMBER_INK,
                )

            self.after(0, _show_badge)

        threading.Thread(target=_worker, daemon=True).start()

    def _prompt_self_update(self, info: dict):
        ver = info.get("version", "?")
        notes = (info.get("notes") or "").strip()
        short_notes = (notes[:420] + "...") if len(notes) > 420 else notes
        body = f"Найдена новая версия Isaac LAN Bridge v{ver} (сейчас v{APP_VERSION})."
        if short_notes:
            body += f"\n\n{short_notes}"
        if getattr(sys, "frozen", False) and info.get("exe_url"):
            body += "\n\nСкачать, проверить SHA-256 и перезапустить?"
        else:
            body += "\n\nОткрыть страницу релиза на GitHub?"
        if not messagebox.askyesno(f"Обновление v{ver}", body, parent=self):
            return

        if not getattr(sys, "frozen", False) or not info.get("exe_url"):
            webbrowser.open(info.get("html_url") or "https://github.com/geometrybomb2/Isaac-LAN-Bridge/releases/latest")
            return

        dest = Path(tempfile.gettempdir()) / "IsaacLanBridge_update.exe"
        self._set_status(f"Скачивание обновления v{ver}...", BLUE_INK)

        def _worker():
            ok, msg = download_and_verify_update(
                info.get("exe_url", ""),
                info.get("sha_url") or None,
                dest,
                on_progress=lambda pct: self._set_status(f"Скачивание v{ver}: {pct}%...", BLUE_INK),
            )
            if not ok:
                self._set_status(msg, BLOOD_RED)
                self.after(0, lambda: messagebox.showerror("Ошибка обновления", msg, parent=self))
                return
            ok_apply, amsg = apply_exe_self_update(dest)
            if not ok_apply:
                self._set_status(amsg, BLOOD_RED)
                self.after(0, lambda: messagebox.showerror("Ошибка обновления", amsg, parent=self))
                return
            self._set_status(amsg, MOSS_GREEN)
            self.after(200, self._on_close)

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_isaac(self):
        if self.sync_server and self.sync_server.running:
            self.sync_server.stop()
            self.sync_server = None
            self.srv_btn.configure(text="Открыть лобби-сверку (порт 27055)", variant="ink")
            self._refresh_checklist()
        webbrowser.open(f"steam://rungameid/{STEAM_APP_ID}")
        self._set_status("Порт 27055 освобождён. Запуск Isaac через Steam...", MOSS_GREEN)

    def _on_close(self):
        self.history.stop_watcher()
        if self.sync_server:
            self.sync_server.stop()
        if hasattr(self, "editor_view") and hasattr(self.editor_view, "item_icons"):
            self.editor_view.item_icons.close()
        self.destroy()


def main():
    app = LauncherApp()
    app.mainloop()


if __name__ == "__main__":
    main()
