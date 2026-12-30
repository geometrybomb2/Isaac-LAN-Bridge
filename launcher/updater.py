#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тихая проверка обновлений Isaac LAN Bridge через GitHub Releases (чистый stdlib, без PIL).
Проверяет SHA-256 по SHA256SUMS.txt перед подменой .exe.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

GITHUB_REPO = "geometrybomb2/Isaac-LAN-Bridge"
LATEST_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = "IsaacLanBridge-Updater/3.0"


def parse_version(tag: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(tag or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_tag: str, current_version: str) -> bool:
    r = list(parse_version(remote_tag))
    c = list(parse_version(current_version))
    n = max(len(r), len(c))
    r.extend([0] * (n - len(r)))
    c.extend([0] * (n - len(c)))
    return tuple(r) > tuple(c)


def check_latest_release(current_version: str, timeout: float = 4.0) -> dict | None:
    """Возвращает info-dict нового релиза или None (ошибки сети тихо гасятся)."""
    req = urllib.request.Request(
        LATEST_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return None

    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None

    tag = str(data.get("tag_name") or "").strip()
    if not tag or not is_newer_version(tag, current_version):
        return None

    exe_url = ""
    sha_url = ""
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        dl = str(asset.get("browser_download_url") or "")
        if name.lower() == "isaaclanbridge.exe" and dl:
            exe_url = dl
        elif name.upper() == "SHA256SUMS.TXT" and dl:
            sha_url = dl

    return {
        "tag": tag,
        "version": tag.lstrip("vV"),
        "html_url": str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/latest"),
        "notes": str(data.get("body") or "").strip()[:1200],
        "exe_url": exe_url,
        "sha_url": sha_url,
    }


def parse_sha256_for_file(sums_text: str, filename: str) -> str | None:
    target = filename.lower()
    for raw in (sums_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if m:
            digest = m.group(1).lower()
            name = Path(m.group(2).strip()).name.lower()
            if name == target:
                return digest
    return None


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def download_and_verify_update(
    exe_url: str,
    sha_url: str | None,
    dest_path: Path,
    on_progress=None,
    timeout: float = 30.0,
) -> tuple[bool, str]:
    """Скачивает новый .exe и сверяет SHA-256 по SHA256SUMS.txt (если доступен)."""
    if not exe_url:
        return False, "В релизе не найден IsaacLanBridge.exe."
    try:
        req = urllib.request.Request(exe_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with dest_path.open("wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if on_progress and total > 0:
                        on_progress(min(100, int(downloaded * 100 / total)))
    except Exception as exc:
        try:
            if dest_path.is_file():
                dest_path.unlink()
        except OSError:
            pass
        return False, f"Ошибка скачивания: {exc}"

    if sha_url:
        try:
            sreq = urllib.request.Request(sha_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(sreq, timeout=10.0) as sresp:
                sums_text = sresp.read().decode("utf-8", errors="replace")
            expected = parse_sha256_for_file(sums_text, "IsaacLanBridge.exe")
            if expected:
                actual = file_sha256(dest_path)
                if actual != expected:
                    try:
                        dest_path.unlink()
                    except OSError:
                        pass
                    return False, f"Не совпал SHA-256! Ожидался {expected[:10]}, получен {actual[:10]}."
        except Exception as exc:
            try:
                dest_path.unlink()
            except OSError:
                pass
            return False, f"Не удалось проверить SHA256SUMS.txt: {exc}"

    return True, "OK"


def clean_pyinstaller_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Удаляет переменные окружения PyInstaller onefile (_MEI*, _PYI_*, TCL/TK),
    чтобы перезапущенный .exe распаковался в собственную свежую папку."""
    src = dict(os.environ if env is None else env)
    drop_exact = {"TCL_LIBRARY", "TK_LIBRARY"}
    for key in list(src.keys()):
        uk = key.upper()
        if uk.startswith("_MEI") or uk.startswith("_PYI_") or uk in drop_exact:
            src.pop(key, None)
    return src


def apply_exe_self_update(new_exe: Path) -> tuple[bool, str]:
    """Подменяет текущий frozen .exe через временный self-deleting .bat и перезапускает."""
    if not getattr(sys, "frozen", False):
        return False, "source_mode"
    target = Path(sys.executable).resolve()
    pid = os.getpid()
    bat_path = Path(tempfile.gettempdir()) / f"isaac_lan_update_{pid}.bat"
    script = (
        "@echo off\r\n"
        "set _MEIPASS2=\r\n"
        "set _PYI_APPLICATION_HOME_DIR=\r\n"
        "set _PYI_PARENT_PROCESS_LEVEL=\r\n"
        "set _PYI_ARCHIVE_FILE=\r\n"
        "set _PYI_SPLASH_IPC=\r\n"
        "set TCL_LIBRARY=\r\n"
        "set TK_LIBRARY=\r\n"
        f":wait\r\n"
        f"tasklist /FI \"PID eq {pid}\" 2>NUL | find /I \"{pid}\" >NUL\r\n"
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >NUL\r\n"
        "  goto wait\r\n"
        ")\r\n"
        "set /a retries=0\r\n"
        ":copy_loop\r\n"
        f"copy /Y \"{new_exe}\" \"{target}\" >NUL 2>&1\r\n"
        "if errorlevel 1 (\r\n"
        "  set /a retries+=1\r\n"
        "  if %retries% LSS 15 (\r\n"
        "    timeout /t 1 /nobreak >NUL\r\n"
        "    goto copy_loop\r\n"
        "  )\r\n"
        "  goto done\r\n"
        ")\r\n"
        f"del /F /Q \"{new_exe}\" >NUL 2>&1\r\n"
        f"start \"\" \"{target}\"\r\n"
        ":done\r\n"
        "del /F /Q \"%~f0\" >NUL 2>&1\r\n"
    )
    try:
        bat_path.write_text(script, encoding="utf-8")
        subprocess.Popen(
            ["cmd.exe", "/c", str(bat_path)],
            env=clean_pyinstaller_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True, "Обновление запущено, перезапуск..."
    except OSError as exc:
        return False, f"Не удалось запустить обновление: {exc}"
