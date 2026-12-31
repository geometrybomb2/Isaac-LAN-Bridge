#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Portable test suite for Isaac LAN Bridge v3.0 + Online Desync Shield v2.3.
Runs cleanly on both local Windows dev machines and GitHub Actions (no Steam dir required).
"""

from __future__ import annotations

import copy
import json
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_DIR = REPO_ROOT / "mod" / "zzz_online_desync_shield"
LAUNCHER_DIR = REPO_ROOT / "launcher"
ASSETS_DIR = LAUNCHER_DIR / "assets"

sys.path.insert(0, str(LAUNCHER_DIR))
import diagnostics as diag  # noqa: E402
import history_manager as hm  # noqa: E402
import sync_protocol as sp  # noqa: E402
import updater  # noqa: E402


def _strip_lua_comments_and_strings(text: str) -> str:
    i = 0
    n = len(text)
    cleaned: list[str] = []
    while i < n:
        ch = text[i]
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            if text[i + 2 : i + 4] == "[[":
                end = text.find("]]", i + 4)
                i = n if end == -1 else end + 2
            else:
                end = text.find("\n", i + 2)
                i = n if end == -1 else end
            cleaned.append(" ")
            continue
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                i += 1
            cleaned.append('""')
            continue
        if ch == "[" and i + 1 < n and text[i + 1] == "[":
            end = text.find("]]", i + 2)
            i = n if end == -1 else end + 2
            cleaned.append('""')
            continue
        cleaned.append(ch)
        i += 1
    return "".join(cleaned)


def test_mod_metadata_and_lua() -> None:
    meta = ET.parse(MOD_DIR / "metadata.xml").getroot()
    ver = (meta.findtext("version") or "").strip()
    assert ver == "2.4", f"Expected metadata version 2.4, got {ver}"

    lua_path = MOD_DIR / "main.lua"
    text = lua_path.read_text(encoding="utf-8")

    # [SYNC:XXXX] must NEVER be shown on screen via RenderText
    for lineno, ln in enumerate(text.splitlines(), 1):
        if "RenderText" in ln and "[SYNC" in ln.upper():
            raise AssertionError(f"Line {lineno} leaks [SYNC] to RenderText: {ln}")

    # Key v2.3 features must be present in main.lua
    for marker in (
        "Home (Day)",
        "Home (Night)",
        "delirium",
        "megaSatan",
        "isActiveDogmaOrBeastFight",
        "tryOpenStrangeDoor",
        "holyCardMantle",
        "poopMana",
        "tLazarusForms",
        "onPrePickupCollision",
        "homeBedroomSaved",
        "timeCounter",
        "applySavedTimeCounter",
        "v2.4",
    ):
        assert marker in text, f"Missing expected v2.3 marker in main.lua: {marker}"

    code = _strip_lua_comments_and_strings(text)

    # Bracket balance
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    for ch in code:
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            assert stack and stack[-1] == pairs[ch], f"Unbalanced bracket '{ch}', tail={stack[-5:]}"
            stack.pop()
    assert not stack, f"Unclosed brackets: {stack}"

    # Block keyword balance: function / if / do vs end; repeat vs until
    tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", code)
    opens = sum(1 for t in tokens if t in ("function", "if", "do"))
    closes = sum(1 for t in tokens if t == "end")
    repeats = sum(1 for t in tokens if t == "repeat")
    untils = sum(1 for t in tokens if t == "until")
    assert opens == closes, f"Lua block mismatch: opens={opens} != closes={closes}"
    assert repeats == untils, f"Lua repeat/until mismatch: repeats={repeats} != untils={untils}"
    print(f"[PASS] Mod metadata v{ver} & Lua balance (opens={opens}, closes={closes}, repeat={repeats})")


def test_zero_pil_and_assets() -> None:
    for pyf in LAUNCHER_DIR.glob("*.py"):
        src = pyf.read_text(encoding="utf-8")
        if re.search(r"^\s*(?:import|from)\s+PIL\b", src, re.MULTILINE) or "CTkImage" in src:
            raise AssertionError(f"Forbidden PIL/CTkImage in {pyf.name}")

    for name in (
        "bg_isaac_menu.png",
        "app_icon.ico",
        "mark_delirium_on.png",
        "mark_delirium_off.png",
        "mark_delirium_mini.png",
        "mark_megaSatan_on.png",
        "mark_megaSatan_off.png",
        "mark_megaSatan_mini.png",
    ):
        p = ASSETS_DIR / name
        assert p.is_file() and p.stat().st_size > 0, f"Missing asset: {p}"
    print("[PASS] Zero-PIL & required v3.0 assets OK")


def _sample_v21_checkpoint() -> dict:
    return {
        "schemaVersion": 2,
        "runSeed": 123456789,
        "runState": {
            "stage": 11,
            "stageType": 0,
            "difficulty": 1,
            "megaSatanDoorOpen": True,
        },
        "killedMarks": {
            "momsHeart": True,
            "isaac": True,
        },
        "players": [
            {
                "playerType": 24,
                "maxHearts": 0,
                "hearts": 0,
                "soulHearts": 8,
                "blackHearts": 4,
                "coins": 12,
                "bombs": 3,
                "keys": 5,
                "passives": [{"id": 1, "n": 1}, {"id": 118, "n": 1}],
                "actives": [{"id": 704, "charge": 2, "slot": 2}],
                "trinkets": [],
                "smeltedTrinkets": [],
                "cards": [],
                "pills": [],
            }
        ],
    }


def test_stages_marks_and_hash_compat() -> None:
    mark_keys = [k for k, _ in hm.MARK_LABELS]
    assert len(mark_keys) == 10, f"Expected 10 marks, got {len(mark_keys)}: {mark_keys}"
    assert "delirium" in mark_keys and "megaSatan" in mark_keys

    stage_names = [name for _, _, name in hm.STAGE_LIST]
    assert "Home (Day)" in stage_names and "Home (Night)" in stage_names

    base = _sample_v21_checkpoint()
    h_base = hm.compute_checkpoint_hash(base)
    assert re.fullmatch(r"[0-9A-F]{4}", h_base), f"Unexpected hash format: {h_base}"

    # Adding empty/false v2.2/v2.3 optional fields must NOT break backward hash compatibility
    compat = copy.deepcopy(base)
    compat["players"][0]["bagOfCrafting"] = []
    compat["players"][0]["holyCardMantle"] = False
    compat["players"][0]["poopMana"] = 0
    compat["runState"]["ascent"] = False
    compat["runState"]["treasureRoomsSkipped"] = 0
    compat["runState"]["strangeDoorOpen"] = False
    compat["killedMarks"]["delirium"] = False
    compat["killedMarks"]["megaSatan"] = False
    assert hm.compute_checkpoint_hash(compat) == h_base, "Empty/false v2.3 fields must not alter v2.1 hash!"

    # timeCounter MUST NOT alter checkpoint hash (avoids false P1/P2 mismatches & snapshot spam)
    with_tc = copy.deepcopy(base)
    with_tc["runState"]["timeCounter"] = 36900  # 20:30 at 30 ticks/s
    assert hm.compute_checkpoint_hash(with_tc) == h_base, "timeCounter must not alter checkpoint hash!"
    tc_summary = hm.parse_checkpoint_summary(with_tc)
    assert tc_summary["timeCounter"] == 36900
    assert "20:30" in hm.format_summary_text(tc_summary)

    # Non-default v2.2/v2.3 fields MUST change the hash
    mutations = []
    for label, fn in (
        ("bagOfCrafting", lambda c: c["players"][0].__setitem__("bagOfCrafting", [1, 8, 12])),
        ("twin", lambda c: c["players"][0].__setitem__("twin", {"playerType": 38, "passives": [{"id": 1, "n": 1}]})),
        ("ascent", lambda c: c["runState"].__setitem__("ascent", True)),
        ("treasureRoomsSkipped", lambda c: c["runState"].__setitem__("treasureRoomsSkipped", 2)),
        ("holyCardMantle", lambda c: c["players"][0].__setitem__("holyCardMantle", True)),
        ("poopMana", lambda c: c["players"][0].__setitem__("poopMana", 14)),
        ("strangeDoorOpen", lambda c: c["runState"].__setitem__("strangeDoorOpen", True)),
        ("delirium", lambda c: c["killedMarks"].__setitem__("delirium", True)),
        ("megaSatan", lambda c: c["killedMarks"].__setitem__("megaSatan", True)),
    ):
        m = copy.deepcopy(base)
        fn(m)
        hm_val = hm.compute_checkpoint_hash(m)
        assert hm_val != h_base, f"Hash did not change for mutation '{label}'!"
        mutations.append(label)

    print(f"[PASS] 10 marks, Home stages, hash compat & {len(mutations)} field sensitivities OK (base={h_base})")


def test_history_manager() -> None:
    cat = hm.ItemCatalog()
    base = _sample_v21_checkpoint()
    nxt = copy.deepcopy(base)
    nxt["runState"]["ascent"] = True
    nxt["players"][0]["passives"].append({"id": 331, "n": 1})
    nxt["players"][0]["coins"] += 15

    with tempfile.TemporaryDirectory() as td:
        mgr = hm.HistoryManager(Path(td))
        e = mgr.record_snapshot(json.dumps(base), source="auto")
        assert e is not None
        assert mgr.rename_snapshot(e["id"], "Перед Бистом")
        listed = mgr.list_snapshots()
        assert listed[0]["label"] == "Перед Бистом"

    diff = hm.diff_checkpoints(base, nxt, cat)
    txt = hm.format_diff_text(diff, "old", "new")
    assert "Ascent (Beast): НЕТ → ДА" in txt
    assert "#331" in txt and "+15" in txt
    print("[PASS] HistoryManager rename & diff OK")


def test_diagnostics_link_quality() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        fake_log = tdir / "log.txt"
        fake_log.write_text(
            "[DesyncShield] Loaded v2.3 | StatsCap=OK StatsSpawn=OK\n"
            "[DesyncShield] [SYNC:A1B2] trigger=new_room stage=13.1 room=84 seed=12345 players=2\n"
            "Lua stack traceback: test boom\n",
            encoding="utf-8",
        )
        fake_bridge = tdir / "isaac_lan_bridge.log"
        fake_bridge.write_text(
            "Isaac LAN Bridge v2.0 loaded\n"
            "LinkQuality: rtt_avg=4.2ms rtt_max=9.5ms jitter=1.1ms samples=12 tx_lan=100 rx_lan=95 tx_eos=3 rx_eos=2\n",
            encoding="utf-8",
        )
        orig_find = diag.find_isaac_log
        diag.find_isaac_log = lambda: fake_log
        try:
            res = diag.analyze_local_logs(tdir)
            assert res["severity"] == "error"
            assert any("A1B2" in s for s in res["sync_lines"])
            assert len(res["lua_errors"]) == 1
            lq = res["link_quality"]
            assert lq is not None
            assert abs(lq["rttAvgMs"] - 4.2) < 1e-6
            assert abs(lq["jitterMs"] - 1.1) < 1e-6
            assert abs(lq["lanPct"] - 97.5) < 1e-6
            assert "Качество LAN-связи" in res["report_text"]
        finally:
            diag.find_isaac_log = orig_find
    print("[PASS] Diagnostics + LinkQuality parsing OK")


def test_updater_helpers() -> None:
    assert updater.parse_version("v3.0") == (3, 0)
    assert updater.parse_version("v2.8.1") == (2, 8, 1)
    assert updater.is_newer_version("v3.0", "2.8")
    assert updater.is_newer_version("v3.0.1", "3.0")
    assert not updater.is_newer_version("v3.0", "3.0")
    assert not updater.is_newer_version("v2.9", "3.0")

    sample_sums = (
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa  Isaac-LAN-Bridge-Pack.zip\n"
        "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB *IsaacLanBridge.exe\n"
    )
    got = updater.parse_sha256_for_file(sample_sums, "IsaacLanBridge.exe")
    assert got == "b" * 64
    assert updater.parse_sha256_for_file(sample_sums, "missing.exe") is None

    dirty_env = {
        "PATH": r"C:\Windows\System32",
        "SYSTEMROOT": r"C:\Windows",
        "_MEIPASS2": r"C:\Temp\_MEI123",
        "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI123",
        "_PYI_PARENT_PROCESS_LEVEL": "2",
        "_PYI_ARCHIVE_FILE": r"C:\App\IsaacLanBridge.exe",
        "TCL_LIBRARY": r"C:\Temp\_MEI123\_tcl_data",
        "TK_LIBRARY": r"C:\Temp\_MEI123\_tk_data",
    }
    cleaned = updater.clean_pyinstaller_env(dirty_env)
    assert cleaned == {"PATH": r"C:\Windows\System32", "SYSTEMROOT": r"C:\Windows"}, f"Unexpected cleaned env: {cleaned}"
    print("[PASS] Updater version, SHA-256 & PyInstaller env cleanup helpers OK")


def test_dll_source_markers() -> None:
    import struct

    cpp = (REPO_ROOT / "dll" / "winmm_bridge.cpp").read_text(encoding="utf-8")
    for marker in ("SIO_KEEPALIVE_VALS", "MSG_PING", "MSG_PONG", "LinkQuality:", "v2.0"):
        assert marker in cpp, f"Missing marker in winmm_bridge.cpp: {marker}"

    dll_path = REPO_ROOT / "build" / "winmm.dll"
    if dll_path.is_file():
        b = dll_path.read_bytes()
        assert b[:2] == b"MZ"
        pe = struct.unpack_from("<I", b, 0x3C)[0]
        mach, nsec = struct.unpack_from("<HH", b, pe + 4)
        opt_sz = struct.unpack_from("<H", b, pe + 20)[0]
        opt = pe + 24
        imp_rva = struct.unpack_from("<I", b, opt + 96 + 8)[0]
        secs = []
        for i in range(nsec):
            vsz, vrva, rsz, rptr = struct.unpack_from("<IIII", b, opt + opt_sz + i * 40 + 8)
            secs.append((vrva, max(vsz, rsz), rptr))

        def r2o(r: int) -> int | None:
            for vr, sz, rp in secs:
                if vr <= r < vr + sz:
                    return rp + (r - vr)
            return None

        off = r2o(imp_rva)
        dlls: list[str] = []
        while off is not None:
            _, _, _, name_rva, _ = struct.unpack_from("<IIIII", b, off)
            if not name_rva:
                break
            noff = r2o(name_rva)
            assert noff is not None
            dlls.append(b[noff : b.find(b"\x00", noff)].decode("ascii", "replace"))
            off += 20
        allowed = {"kernel32.dll", "ws2_32.dll", "msvcrt.dll", "winmm.dll", "ucrtbase.dll", "advapi32.dll", "user32.dll"}
        bad = [d for d in dlls if d.lower() not in allowed and not d.lower().startswith("api-ms-win-crt-")]
        assert mach == 0x14C, f"Expected PE32 0x14c, got {hex(mach)}"
        assert not bad, f"Forbidden non-system DLL imports in build/winmm.dll: {bad}"
        print(f"[PASS] winmm_bridge.cpp v2.0 markers & PE32 imports OK ({dlls})")
    else:
        print("[PASS] winmm_bridge.cpp v2.0 markers OK")


def test_ip_priority_and_no_host_self_sync() -> None:
    assert sp.prioritize_display_ips(["192.168.0.108", "10.99.53.239"]) == [
        "10.99.53.239",
        "192.168.0.108",
    ]
    assert sp.prioritize_display_ips([
        "169.254.1.2",
        "192.168.1.5",
        "100.80.1.9",
        "26.10.2.3",
        "10.99.53.239",
        "127.0.0.1",
        "10.99.53.239",
    ]) == [
        "10.99.53.239",
        "26.10.2.3",
        "100.80.1.9",
        "192.168.1.5",
        "169.254.1.2",
    ]

    launcher_src = (LAUNCHER_DIR / "launcher.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "3.1.1"' in launcher_src
    assert 'def _target_host(self)' not in launcher_src
    assert 'def _resolve_peer_target(' in launcher_src

    assert 'def _on_ctrl_keypress(' in launcher_src
    assert 'def _show_entry_context_menu(' in launcher_src
    assert 'def _paste_into_widget(' in launcher_src

    # Verify host mode returns None instead of 127.0.0.1 when no remote peer connected
    class _DummyVar:
        def __init__(self, v):
            self._v = v

        def get(self):
            return self._v

    class _DummySrv:
        running = True

    import launcher as lmod

    dummy = object.__new__(lmod.LauncherApp)
    dummy.mode_var = _DummyVar("host")
    dummy.host_ip_var = _DummyVar("127.0.0.1")
    dummy.local_ips = ["10.99.53.239", "192.168.0.108"]
    dummy.local_ip_primary = "10.99.53.239"
    dummy.last_peer_ip = ""
    dummy.sync_server = _DummySrv()
    assert dummy._resolve_peer_target("sync", silent=True) is None
    dummy.last_peer_ip = "10.99.53.239"
    assert dummy._resolve_peer_target("sync", silent=True) is None
    dummy.last_peer_ip = "127.0.0.1"
    assert dummy._resolve_peer_target("sync", silent=True) is None
    dummy.last_peer_ip = "10.99.53.49"
    assert dummy._resolve_peer_target("sync", silent=True) == "10.99.53.49"
    # client_direct blocks self-loop when local server is running, allows Porthole loopback when not
    dummy.mode_var = _DummyVar("client_direct")
    dummy.host_ip_var = _DummyVar("127.0.0.1")
    assert dummy._resolve_peer_target("sync", silent=True) is None
    dummy.sync_server.running = False
    assert dummy._resolve_peer_target("sync", silent=True) == "127.0.0.1"

    # LF vs CRLF luaHash normalization (fixes false 31eff07d vs 40cc8f9f mismatch)
    assert hm.compute_lua_hash(b"a\nb\n") == hm.compute_lua_hash(b"a\r\nb\r\n")
    raw_lua = (MOD_DIR / "main.lua").read_bytes()
    lf_lua = raw_lua.replace(b"\r\n", b"\n")
    crlf_lua = lf_lua.replace(b"\n", b"\r\n")
    assert hm.compute_lua_hash(lf_lua) == hm.compute_lua_hash(crlf_lua)

    # Concise single-line error formatting for WinError 10060 / 10061
    e10060 = OSError("timeout")
    e10060.winerror = 10060
    m60 = sp._format_net_error("Ошибка передачи мода", "10.99.53.49", 27055, e10060)
    assert "\n" not in m60 and "Лобби-сверка" in m60
    e10061 = OSError("refused")
    e10061.winerror = 10061
    m61 = sp._format_net_error("Нет связи", "10.99.53.49", 27055, e10061)
    assert "\n" not in m61 and "закрыт" in m61
    print("[PASS] IP priority, host self-sync, LF/CRLF luaHash & concise net errors OK")


def main() -> None:
    test_mod_metadata_and_lua()
    test_zero_pil_and_assets()
    test_stages_marks_and_hash_compat()
    test_history_manager()
    test_diagnostics_link_quality()
    test_updater_helpers()
    test_dll_source_markers()
    test_ip_priority_and_no_host_self_sync()
    print("ALL PORTABLE TESTS PASSED!")


if __name__ == "__main__":
    main()
