# Isaac LAN Bridge v3.1.1 + Online Desync Shield v2.4

> **Created with Google Antigravity**
>
> **Всё в этом проекте** — C++ LAN/Porthole прокси-мост (`winmm.dll` v2.0), Lua-мод `Online Desync Shield v2.3`, графический лаунчер на Python/CustomTkinter, визуальный редактор сейвов, автообновление, система диагностики, автотесты, CI/CD и оформление — **создано с помощью [Google Antigravity](https://antigravity.google/)**.
>
> *Everything in this repository — the C++ LAN/Porthole proxy DLL (`winmm.dll` v2.0), the `Online Desync Shield v2.3` Lua companion mod, the Python GUI launcher, the visual save editor, auto-updater, diagnostics, tests, GitHub Actions CI/CD, and assets — was built with Google Antigravity.*

---

## Скачать готовый `.exe` / Download

Готовая сборка для Windows (`IsaacLanBridge.exe`, архив `Isaac-LAN-Bridge-Pack.zip` с инструкцией для друга и `SHA256SUMS.txt`) доступна в разделе **[Releases → v3.1.1](https://github.com/geometrybomb2/Isaac-LAN-Bridge/releases/tag/v3.1.1)**.

*(В репозитории хранится только чистый исходный код — бинарники собираются и прикрепляются к релизам через GitHub Actions.)*

---

## Скриншоты / Screenshots

| Кооп и Старт | Редактор сейва (10-марковый Post-it) |
| :---: | :---: |
| ![Кооп и Старт](docs/screenshots/tab1_coop.png) | ![Редактор сейва](docs/screenshots/tab2_editor.png) |

| История чекпоинтов | Сеть и Мод |
| :---: | :---: |
| ![История чекпоинтов](docs/screenshots/tab3_history.png) | ![Сеть и Мод](docs/screenshots/tab4_net.png) |

---

## Что нового в v3.1.1 / v3.1 / v3.0.3 / v3.0.2 / v3.0.1 / v3.0 / v2.4

> **Фикс v3.1.1:** нормализация LF/CRLF для хэша `main.lua` (убирает ложное расхождение `31eff07d` vs `40cc8f9f`), `.gitattributes` (`eol=lf`), быстрый таймаут подключения `5 с` и однострочные сообщения об ошибках `WinError 10060/10061` без обрезки в статус-баре.

> **Новое в v3.1 + Desync Shield v2.4:** сохранение и восстановление реального времени забега (`Game().TimeCounter`) в `save1.dat` (до повтора марок и после телепорта на этаж) — скоростные ачивки (например, *Zip!*) больше не выпадают случайно при откате, а таймер отображается в сводке сейва (`⏱ MM:SS`). Хэш `save1.dat` при этом не зависит от `TimeCounter`, чтобы не было ложных расхождений P1/P2.

> **Фикс v3.0.3:** исправлена ошибка `Failed to load Python DLL ...\_MEI...\python312.dll` при автообновлении (очистка `_MEI*`/`_PYI_*`/`TCL_LIBRARY`/`TK_LIBRARY` и цикл повтора `copy /Y`).

> **КРИТИЧЕСКИЙ ФИКС v3.0.2:** в сборке `winmm.dll` через GitHub Actions MSYS2 MINGW32 статически вшита `libwinpthread-1.dll` (исправляет незапуск `isaac-ng.exe` из-за `STATUS_DLL_NOT_FOUND`), плюс добавлена строгая проверка таблицы импорта PE32 в CI/Release (только системные DLL Windows). После обновления нажмите **«Сохранить и применить»** во вкладке **«▶ СЕТЬ И МОД»**.

> **Хотфикс v3.0.1:** убрана самосверка у Хоста (`127.0.0.1`), добавлен приоритет виртуальных LAN IP (**Porthole `10.x`**, Radmin `26.x`, Tailscale `100.64–127.x`) в кнопке «Копировать IP» и статусе лобби, фильтр собственных IP в UDP-автопоиске, фикс `Ctrl+V / C / X / A` на русской раскладке + меню ПКМ «Вставить» (поле `IP хоста` само переключается на «Прямой IP» при вставке).

### 1. GUI-лаунчер `Isaac LAN Bridge v3.0.1` (`launcher/`)
- **Оформление в стиле меню Repentance+:** шрифт `IsaacTeamMeat.ttf`, рваные кнопки `SketchButton`, портреты 41 персонажа, пиксельные марки боссов, питомцы под листочком и **909 иконок** предметов/тринкетов (`item_icons.zip`, ленивый рендер без `PIL`).
- **10-марковый Post-it в редакторе сейва (`save_editor.py`):** добавлены кликабельные марки **Delirium** и **Mega Satan** (`3 / 4 / 3`), этажи **Home (Day)** и **Home (Night)**, переключатель **Ascent (Home / The Beast)**, счётчик **Планетария** (`0..6`), мешок **T. Cain (`Bag of Crafting`, до 8 пикапов)**, чёрные сердца + живой пиксельный HUD сердец, режимы **«Плитки»** / **«Список»**, заряды активок, карты/руны/пилюли (`×2` Horse Pill) и тринкеты.
- **Тихое автообновление (`updater.py`):** при запуске в фоне проверяет `releases/latest` на GitHub → при выходе новой версии подсвечивает золотой кликабельный значок **`↑ vX.Y`** в шапке → скачивает `.exe`, сверяет **SHA-256** по `SHA256SUMS.txt` и безопасно перезапускает приложение.
- **Кооп и Старт:** чеклист готовности, мульти-интерфейсный автопоиск (Wi-Fi / Porthole Virtual LAN / Radmin / Tailscale), сверка модов и хэша `save1.dat`, безопасный обмен сейвами и обновление мода с подтверждением получателя.
- **История чекпоинтов (`history_manager.py`):** до 20 авто-снимков + закреплённые слоты + `prevFloor`, свои названия/заметки (`✎`) и сравнение с текущим `save1.dat` (`Diff`).
- **Локальная диагностика (`diagnostics.py`):** разбор `log.txt` Айзека (статус патчей, ошибки Lua, последние скрытые `[SYNC:XXXX]`, чекпоинты) и `isaac_lan_bridge.log` — включая телеметрию **`LinkQuality:` (RTT, jitter, LAN vs EOS)**.

### 2. Мод `Online Desync Shield v2.3` (`mod/zzz_online_desync_shield/`)
- **100% ванильный Repentance+ (БЕЗ REPENTOGON)** — полная поддержка всех **17 Tainted-персонажей**, Jacob & Esau и Forgotten:
  - **T. Lazarus (`Flip`):** сохранение обеих форм, авто-Flip при восстановлении, игнорирование sub-players в зоне восстановления.
  - **T. Cain:** трекинг мешка `Bag of Crafting` при подборе пикапов и ванильный спавн копий у ног.
  - **T. Lost:** сохранение заряда `Holy Card` mantle.
  - **T. ???:** сохранение `poopMana`.
  - **Keeper / T. Keeper:** защита coin-hearts; **Forgotten:** сердца костяной формы; **T. Jacob:** состояние призрака.
  - **Умное сопоставление P1/P2 по `playerType`.**
- **Фиксы боссов:**
  - **Delirium** (2×2 комната `Shape == 8` на `The Void 12.0`).
  - **Mother** (`Corpse II 8.4` арена + fallback-спавн).
  - **Mega Satan** (`Chest / Dark Room` комната `-7`).
- **Полный путь до The Beast:** повторное открытие `Strange Door` на `Depths II`, `Ascent` (включая `Ascent Basement I`), `Home (Day)` (`13.0`) и `Home (Night)` (`13.1`), тихий одиночный авто-сейв в спальне Home, защита от перезаписи сейва посреди боя с Dogma/Beast, сохранение `Cracked Key` / `Red Key`.
- **Фиксы онлайн-десинков (для `Isaac-Online-Modded`):** патч `Stats+` (`computeTearCap` → read-only, без спавна Donation Machine probe), блок `Mod Config Menu` / `EID Bag of Crafting` / случайного `Hold R`, детерминированный `math.random` на базе seed забега, скрытые хэши **`[SYNC:XXXX]`** (только в `log.txt`).

### 3. C++ LAN/Porthole прокси-мост `winmm.dll` v2.0 (`dll/`)
- Ротация лога **2 МБ** (`.old`).
- TCP keepalive **`SIO_KEEPALIVE_VALS` (`3s / 1s`)**.
- Клиентский heartbeat **`MSG_PING` / `MSG_PONG`** каждые `5 с` и watchdog переподключения `12 с`.
- Логирование **`LinkQuality:`** (RTT, jitter, LAN vs EOS) каждые 12 сэмплов и при разрыве связи.

---

## Быстрый старт / Quick Start

1. Скачай `Isaac-LAN-Bridge-Pack.zip` (или `IsaacLanBridge.exe`) из [Releases v3.1.1](https://github.com/geometrybomb2/Isaac-LAN-Bridge/releases/tag/v3.1.1).
2. Запусти `IsaacLanBridge.exe` — папка с `isaac-ng.exe` определится автоматически.
3. Открой вкладку **«▶ СЕТЬ И МОД»** → нажми **«Установить / обновить Desync Shield v2.3»** и **«Сохранить и применить»**.
4. Для игры через **Porthole** / Wi-Fi / Radmin:
   - Хост выбирает режим **«Хост»**, друг — **«Клиент — Автопоиск»** (или **«Прямой IP» → `Porthole (127.0.0.1)`** для проброса портов).
5. На вкладке **«▶ КООП И СТАРТ»** сверьтесь с другом через порт `27055` и жмите **«▶ ЗАПУСТИТЬ ISAAC (STEAM)»**.
6. Мод `Online Desync Shield v2.3` должен быть установлен и включён у **обоих** игроков.

---

## Тесты и сборка из исходников / Tests & Build from Source

```powershell
# 1. Зависимости Python
pip install -r requirements.txt

# 2. Автотесты (Lua, zero-PIL, hash compat, history diff, diagnostics LinkQuality, updater)
python tests/test_suite.py

# 3. Сборка 32-битного winmm.dll (MinGW32 / llvm-mingw)
i686-w64-mingw32-g++ -shared -O2 -std=c++17 -static-libgcc -static-libstdc++ "-Wl,--enable-stdcall-fixup" dll/winmm_bridge.cpp dll/winmm.def -o build/winmm.dll -lws2_32 -lwinmm

# 4. Упаковка лаунчера в single-file .exe
python -m PyInstaller --noconfirm --clean --distpath dist_v30 pyi_build/IsaacLanBridge.spec
```

> Запуск из исходников без упаковки: `python launcher/launcher.py`

---

## Структура проекта / Layout

```text
Isaac-LAN-Bridge/
├── .github/workflows/           # GitHub Actions CI & Release (MSYS2 MINGW32 + PyInstaller + SHA256SUMS)
├── dll/                         # C++ LAN/Porthole proxy DLL v2.0 (winmm.dll)
├── mod/zzz_online_desync_shield/# Lua-мод Online Desync Shield v2.3
├── launcher/                    # GUI-лаунчер, 10-марковый редактор, updater, диагностика, ассеты
├── tests/                       # Автотесты (tests/test_suite.py)
├── pyi_build/                   # Портативный PyInstaller spec
├── docs/                        # Инструкция для друга и скриншоты всех 4 вкладок v3.0
└── requirements.txt
```

---

## Attribution

Создано с помощью **Google Antigravity**.

> [!NOTE]
> *The Binding of Isaac: Repentance+* и оригинальные игровые спрайты/шрифты принадлежат их правообладателям (Edmund McMillen / Nicalis). Проект является фанатским инструментом для стабильного коопа с модами.
