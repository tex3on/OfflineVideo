# AGENTS.md — OfflineVideo Engineering & UI Rules

## Stack & Architecture
- **Desktop (`src/offline_video/`)**: **PySide6 Qt Widgets + libmpv**. Это **не** web-приложение (никаких Electron/WebEngine/HTML-экранов).
- **Android (`android/`)**: **Kotlin + Jetpack Compose + Media3** (`minSdk = 26`).

## Design Skills & Styling Constraints
- Из design skills (включая `humanized-ui-craft`) брать **только принципы** (`structure pass`, `spacing`, `nested corners`, один редкий акцент, `frequency rule`, forgiveness/Undo).
- **Не использовать** CSS/JS-код из скиллов и **не запускать** `polish-audit.js`.
- **Desktop-стили**: только через QSS и токены/хелперы в `src/offline_video/ui/theme.py`.
- **Desktop-анимации**: только через `src/offline_video/ui/animations.py` (с обязательным учётом `reduced_motion` и `frequency rule` — мгновенный отклик без анимации для хоткеев и частых действий).
- **Android UI**: опираться на раздел **Jetpack Compose** (`references/platforms.md`, `references/motion-tokens.md`) из `humanized-ui-craft`.
- Соблюдать проверки `tests/test_logo_and_aimarks.py`: никаких эмодзи, ` — `, `·`, `→`, фиолетово-циановых градиентов и AI-штампов в строках интерфейса.

## Mandatory Verification After Every UI Change
После **каждой** правки UI обязательно выполнять:
1. Полный прогон тестов:
   ```powershell
   $env:QT_QPA_PLATFORM = "offscreen"
   .\.venv\Scripts\python.exe -m pytest tests -q
   ```
2. Снятие и визуальную проверку скриншотов интерфейса на ширинах **`1024`**, **`1280`** и **`1920`** в обеих локалях — **`RU`** и **`EN`**.
3. При пересъёмке скриншота плеера (`scripts/make_screenshots.py`, `04_player_hud_subtitles.png`) окно должно быть выведено на передний план с проверкой `isActiveWindow()`.
