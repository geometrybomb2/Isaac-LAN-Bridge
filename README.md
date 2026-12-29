# Isaac LAN Bridge v2.8 + Online Desync Shield v2.2

> **Created with Google Antigravity**
>
> **Всё в этом проекте** — C++ LAN/Porthole прокси-мост (`winmm.dll`), Lua-мод `Online Desync Shield v2.2`, графический лаунчер на Python/CustomTkinter, визуальный редактор сейвов, система диагностики и оформление — **создано с помощью [Google Antigravity](https://antigravity.google/)**.
>
> *Everything in this repository — the C++ LAN/Porthole proxy DLL, the `Online Desync Shield v2.2` Lua companion mod, the Python GUI launcher, the visual save editor, diagnostics, and assets — was built with Google Antigravity.*

---

## Скачать готовый `.exe` / Download

Готовая сборка для Windows (`IsaacLanBridge.exe` и архив `Isaac-LAN-Bridge-Pack.zip` с инструкцией для друга) доступна в разделе **[Releases → v2.8](https://github.com/geometrybomb2/Isaac-LAN-Bridge/releases/tag/v2.8)**.

*(В репозитории хранится только чистый исходный код — бинарники прикрепляются к релизам.)*

---

## Скриншоты / Screenshots

| Кооп и Старт | Редактор сейва (плитки) |
| :---: | :---: |
| ![Кооп и Старт](docs/screenshots/tab1_coop.png) | ![Редактор сейва](docs/screenshots/tab2_editor.png) |

| История чекпоинтов | Сеть и Мод |
| :---: | :---: |
| ![История чекпоинтов](docs/screenshots/tab3_history.png) | ![Сеть и Мод](docs/screenshots/tab4_net.png) |

---

## Что внутри / Features

### 1. GUI-лаунчер `Isaac LAN Bridge v2.8` (`launcher/`)
- **Оформление в стиле меню Repentance+:** шрифт `IsaacTeamMeat.ttf`, кастомные рваные кнопки `SketchButton`, портреты 41 персонажа, пиксельные марки боссов и **909 иконок** предметов/тринкетов (`item_icons.zip`, ленивый рендер без `PIL` — `.exe` весит ~14.5 МБ).
- **Кооп и Старт:** чеклист готовности, мульти-интерфейсный автопоиск (Wi-Fi / Porthole Virtual LAN / Radmin / Tailscale), сверка модов и хэша `save1.dat`, безопасный обмен сейвами и обновление мода с подтверждением получателя.
- **Редактор сейва (`save_editor.py`):**
  - Режимы **«Плитки»** (4 колонки, ЛКМ `+1` / ПКМ `−1`) и **«Список»**.
  - Кликабельный стикер марок боссов (`Post-it`), дверь Мега Сатаны, выбор этажа.
  - Чёрные сердца + живой пиксельный HUD сердец, золотые ключи/бомбы, редактирование зарядов активок.
  - Выбор карты/руны/пилюли (включая `×2` Horse Pill) и тринкетов (в руку / вплавить).
  - Поля `v2.2`: переключатель **Ascent (Home / The Beast)**, счётчик **Планетария** (пропущенные сокровищницы `0..6` с процентом) и редактор **мешка Tainted Cain (`Bag of Crafting`, до 8 пикапов)**.
- **История чекпоинтов (`history_manager.py`):** до 20 авто-снимков + закреплённые слоты + откат на прошлый этаж `prevFloor`, свои названия/заметки (`✎`) и сравнение с текущим `save1.dat` (`Diff`).
- **Локальная диагностика (`diagnostics.py`):** разбор `log.txt` Айзека (статус патчей, ошибки Lua, последние скрытые `[SYNC:XXXX]`, чекпоинты) и `isaac_lan_bridge.log` с копируемым отчётом.

### 2. Мод `Online Desync Shield v2.2` (`mod/zzz_online_desync_shield/`)
- **Фиксы онлайн-десинков (для `Isaac-Online-Modded`):**
  - Патчит `Stats+` (`computeTearCap` → read-only, убирает спавн Donation Machine probe).
  - Блокирует `Mod Config Menu`, поиск `EID Bag of Crafting` и случайный `Hold R` в коопе.
  - Детерминированный `math.random` / `math.randomseed` на базе seed забега.
- **Синхронное сохранение и восстановление забега (Co-op Checkpoints):**
  - Предметы, удаление из `ItemPool`, трансформации и потроганные книги/активки, поглощения `Void`, скрытые дельты статов со стартов этажей, пилюли размера / `Pretty Fly`, синие мухи/пауки, виспы/клоты/локусты, пул пилюль, сделки Ангела/Дьявола, дверь Мега Сатаны и повтор марок боссов.
  - **Новое в v2.2:** мешок **T. Cain**, двойные формы (**T. Lazarus `Flip`** и **Jacob & Esau**), трекинг **Планетария**, путь **Ascent / Home (`The Beast`)**, тихий авто-сейв прямо перед входом к финальным боссам (`pre_final_boss`) и скрытые хэши синхронизации **`[SYNC:XXXX]`** (пишутся только в `log.txt`, не выводятся на экран).

### 3. C++ LAN/Porthole прокси-мост (`dll/`)
- `winmm_bridge.cpp` / `winmm.def` — перехват и перенаправление сетевого трафика Repentance+ через локальную сеть Wi-Fi, **Porthole Virtual LAN**, Radmin VPN или Tailscale с опциональным откатом на EOS.

---

## Быстрый старт / Quick Start

1. Скачай `Isaac-LAN-Bridge-Pack.zip` (или `IsaacLanBridge.exe`) из [Releases v2.8](https://github.com/geometrybomb2/Isaac-LAN-Bridge/releases/tag/v2.8).
2. Запусти `IsaacLanBridge.exe` — папка с `isaac-ng.exe` определится автоматически.
3. Открой вкладку **«▶ СЕТЬ И МОД»** → нажми **«Установить / обновить Desync Shield v2.2»** и **«Сохранить и применить»**.
4. Для игры через **Porthole** / Wi-Fi / Radmin:
   - Хост выбирает режим **«Хост»**, друг — **«Клиент — Автопоиск»** (или **«Прямой IP» → `Porthole (127.0.0.1)`** для проброса портов).
5. На вкладке **«▶ КООП И СТАРТ»** сверьтесь с другом через порт `27055` и жмите **«▶ ЗАПУСТИТЬ ISAAC (STEAM)»**.
6. Мод `Online Desync Shield v2.2` должен быть установлен и включён у **обоих** игроков.

---

## Сборка из исходников / Build from Source

```powershell
# 1. Зависимости Python
pip install -r requirements.txt

# 2. (Опционально) Соберите winmm.dll (32-bit PE32) из dll/winmm_bridge.cpp и dll/winmm.def
#    с помощью llvm-mingw (i686-w64-mingw32-g++) и положите в build/winmm.dll

# 3. Упаковка лаунчера в single-file .exe
python -m PyInstaller --noconfirm --clean --distpath dist_v28 pyi_build/IsaacLanBridge.spec
```

> Запуск из исходников без упаковки: `python launcher/launcher.py`

---

## Структура проекта / Layout

```text
Isaac-LAN-Bridge/
├── dll/                         # C++ LAN/Porthole proxy DLL (winmm.dll)
├── mod/zzz_online_desync_shield/# Lua-мод Online Desync Shield v2.2
├── launcher/                    # GUI-лаунчер, редактор сейва, диагностика, ассеты
├── pyi_build/                   # Портативный PyInstaller spec
├── docs/screenshots/            # Скриншоты всех 4 вкладок v2.8
└── requirements.txt
```

---

## Attribution

Создано с помощью **Google Antigravity**.

> [!NOTE]
> *The Binding of Isaac: Repentance+* и оригинальные игровые спрайты/шрифты принадлежат их правообладателям (Edmund McMillen / Nicalis). Проект является фанатским инструментом для стабильного коопа с модами.
