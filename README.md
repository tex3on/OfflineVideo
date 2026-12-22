<p align="center">
  <img src="docs/banner.png" alt="OfflineVideo Banner" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20macOS%20%7C%20Android%208.0%2B-202329?style=flat-square&labelColor=181A1E&color=E2A84B" alt="Platform: Windows, macOS & Android" />
  <img src="https://img.shields.io/badge/Engine-PySide6%20%2B%20libmpv-202329?style=flat-square&labelColor=181A1E&color=E2A84B" alt="PySide6 + libmpv" />
  <img src="https://img.shields.io/badge/Storage-Local%20SQLite%20WAL-202329?style=flat-square&labelColor=181A1E&color=4EA874" alt="Local SQLite" />
  <img src="https://img.shields.io/badge/License-MIT-202329?style=flat-square&labelColor=181A1E&color=9CA2AC" alt="MIT License" />
</p>

# OfflineVideo

**OfflineVideo** is an offline-first movie and TV series player for **Windows 10/11**, **macOS**, and **Android 8.0+ (phones & tablets)** built around a distraction-free Kino Slate dark interface, hardware-accelerated playback (`libmpv` on desktop, `Media3 ExoPlayer` on Android), exact position resume, and built-in subtitle discovery with automatic speech synchronization.

Drop your downloaded `.mp4`, `.mkv`, `.avi`, or `.mov` files into the library, watch completely offline, and pick up every film or episode at the exact second you left off.

[Русское описание ниже](#описание-на-русском)

---

## Highlights

- **Exact Playback Resume**: Automatically remembers playback position, completion status, preferred audio/subtitle tracks, and playback speed per video in a local SQLite WAL database.
- **Best-Match & Full-Season Subtitles**:
  - Parses `<Series> <Season>-<Episode>` (`Show 1-1.mp4`) and `S01E01` filenames automatically.
  - Matches subtitles by 64-bit file hash, IMDb ID, episode number, and frame rate without API keys.
  - **Automatic Piecewise Speech Sync (`alass`-style)**: Aligns `.srt` and `.vtt` subtitles directly to the video's spoken dialogue (using a 30s local rolling loudness baseline + 3-8 Hz syllabic modulation), solving constant offsets, FPS mismatches (`23.976 / 24 / 25`), and commercial-break step jumps automatically on save or via one-click **Re-sync**.
  - **One-click `Download Season`** fetches, activates, and auto-syncs matching subtitles for every downloaded episode of the season in your library.
  - **Season `.zip` pack import** automatically distributes `SxxExx` subtitle files across all matching episodes.
- **Live Subtitle & Playback Utilities**:
  - Real-time subtitle font size, text color, background box opacity, vertical offset, sync delay adjustment (`±300s` in `±0.5s` / `±5s` steps or `Z` / `X` hotkeys), and subtitle speed (`0.800x–1.250x`, `±0.01` steps).
  - Playback speed (`0.5x` to `2.0x`), `A-B` segment loop, scene bookmarks, frame snapshots, Skip Intro, Sleep Timer, and Night Mode dialogue leveling.
- **Tactile Motion & Adaptive Layouts**:
  - Spring-driven gliding navigation pills, origin-aware popovers, velocity-tilted timeline scrubbing, and adaptive phone + two-pane tablet layouts on Android.
- **Smart Disk Refresh**: Replacing a media file at the same path (for example, swapping a dubbed file for an original-audio encode) automatically re-probes tracks, FPS, duration, and file hash on open.
- **Bilingual Interface**: Instant live switching between **English (`EN`)** and **Russian (`RU`)** UI.

---

## Screenshots

| Home & Continue Watching | Saved Files Library |
| :---: | :---: |
| ![Home](docs/screenshots/01_home.png) | ![Library](docs/screenshots/02_library.png) |

| Episode Info & Season Subtitle Search | Cinema Player & Live Info Drawer |
| :---: | :---: |
| ![Info & Subtitles](docs/screenshots/03_info_tab.png) | ![Player HUD](docs/screenshots/04_player_hud_subtitles.png) |

| Profile & Watch History | Keyboard Shortcuts |
| :---: | :---: |
| ![Profile](docs/screenshots/05_profile_history.png) | ![About](docs/screenshots/06_about_logo.png) |

---

## Download (Prebuilt Releases)

Grab the latest packaged archive from the [**Releases**](../../releases/latest) page:

### Windows 10 / 11 (64-bit)
1. Download **`OfflineVideo-Windows-x64.zip`** from the latest Release.
2. Extract the `OfflineVideo` folder to any permanent location.
3. Launch **`OfflineVideo.exe`**. Desktop and Start Menu shortcuts are created automatically on first launch.

### macOS (Intel Core i5 / i7 / i9 & Apple Silicon M1–M4, Retina HiDPI)
1. Download the `.dmg` matching your Mac from the latest Release:
   - **Intel Mac (e.g. MacBook / MacBook Pro 2017 Retina i7)**: **`OfflineVideo-macOS-Intel-x64.dmg`**
   - **Apple Silicon Mac (M1 / M2 / M3 / M4)**: **`OfflineVideo-macOS-AppleSilicon.dmg`**
2. Open the `.dmg` and drag **`OfflineVideo.app`** to **`Applications`**.
3. Because the open-source build is ad-hoc signed without a paid Apple Developer certificate, open it the first time via **Right-Click -> Open** (or run once in Terminal):
   ```bash
   xattr -dr com.apple.quarantine /Applications/OfflineVideo.app
   ```
   *(Note: If your 2017 Intel Mac runs macOS 12 Monterey or macOS 13 Ventura and a cloud-built dylib asks for a newer macOS SDK, run natively via `./install.sh` below — `requirements.txt` automatically selects a Monterey/Ventura-compatible `PySide6` universal wheel with full 2x Retina sharpness.)*

### Android 8.0+ (Phones & Tablets)
1. Download **`OfflineVideo-Android.apk`** from the latest Release.
2. Open the `.apk` on your Android 8.0+ phone or tablet and allow installation from your browser/files app.
3. Tap **Add Files** or **Connect Folder** to grant persistent offline access to your movies and series.

---

## Run from Source

### Windows
```powershell
# Double-click Install.bat or run in PowerShell:
powershell -ExecutionPolicy Bypass -File .\install.ps1
```
`install.ps1` creates `.venv`, installs dependencies, downloads `libmpv-2.dll` into `bin/`, and places an `OfflineVideo` shortcut on your Desktop and Start Menu. Launch anytime via `OfflineVideo.bat`.

### macOS
Requires [Homebrew](https://brew.sh):
```bash
chmod +x install.sh OfflineVideo.command
./install.sh
./OfflineVideo.command
```

---

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `Space` | Play / Pause |
| `Left` / `Right` | Seek `-10s` / `+10s` |
| `Up` / `Down` | Volume `+5%` / `-5%` |
| `[` / `]` | Decrease / Increase playback speed |
| `S` | Cycle subtitle track |
| `Z` / `X` | Nudge subtitle sync `-0.5s` / `+0.5s` |
| `A` | Cycle audio track |
| `N` | Toggle Night Mode audio leveling |
| `L` | Cycle `A-B` segment loop (`A`, `B`, clear) |
| `K` | Skip Intro |
| `I` | Toggle Video Info & Subtitles drawer |
| `B` | Add scene bookmark at current timestamp |
| `Ctrl+S` | Save frame snapshot |
| `M` | Mute / Unmute |
| `F` / `Esc` | Toggle or exit Fullscreen |
| `F2` | Rename selected library item |

---

## Описание на русском

**OfflineVideo** — офлайн-плеер фильмов и сериалов для **Windows 10/11**, **macOS** и **Android 8.0+ (телефоны и планшеты)** в эстетике Kino Slate (`PySide6 + libmpv` на ПК и `Kotlin + Jetpack Compose + Media3` на Android).

### Основные возможности
- **Точное запоминание позиции**: автоматическое сохранение секунды остановки, статуса просмотра, выбранной аудиодорожки, субтитров и скорости для каждого файла.
- **Автоматическая синхронизация субтитров по речи (`alass`-алгоритм)**:
  - Выравнивает `.srt` и `.vtt` прямо по голосу актёров (локальное окно громкости `30 с` + детектор слоговой модуляции `3–8 Гц`), автоматически убирая как сдвиги и разницу FPS (`23.976 / 24 / 25`), так и ступенчатые скачки на рекламных паузах и переходах сцен.
  - Кнопка **«Синхронизировать» (`Re-sync`)** в один клик пересобирает тайминги из резервной копии `.orig` и мгновенно обновляет их в плеере.
- **Умный поиск субтитров и загрузка на весь сезон**:
  - Распознавание названий вида `Название 1-1.mp4` и `S01E01`, ранжирование по 64-битному хешу файла, IMDb ID и FPS без API-ключей.
  - Кнопка **«Скачать на сезон»** в один клик находит, скачивает и синхронизирует английские субтитры для всех серий сезона в вашей библиотеке.
  - Импорт сезонных `.zip`-архивов автоматически распределяет файлы субтитров по соответствующим сериям.
- **Настройка субтитров без задержек**: живое изменение размера шрифта, цвета текста, прозрачности подложки, отступа снизу, сдвига (`±300 с` или клавиши `Z` / `X`) и скорости субтитров (`0.800x–1.250x`).
- **Инструменты просмотра**: скорость `0.5x..2.0x`, петля отрезка `A-B`, закладки по сценам, снимки кадра, пропуск заставки, таймер сна, ночной режим речи, очередь просмотра, коллекции и история в профиле.
- **Автообновление заменённых файлов**: если вы перекачали видеофайл в лучшее качество или с оригинальной озвучкой по тому же пути, приложение само обновит метаданные, дорожки и превью.

### Установка готовой сборки
Перейдите в раздел [**Releases**](../../releases/latest):
- **Windows 10 / 11**: скачайте `OfflineVideo-Windows-x64.zip`, распакуйте папку и запустите `OfflineVideo.exe` (ярлыки на Рабочем столе и в меню «Пуск» появятся автоматически).
- **macOS Intel (Core i5 / i7 / i9, включая MacBook Retina 2017)**: скачайте `OfflineVideo-macOS-Intel-x64.dmg`, перетащите `OfflineVideo.app` в `Applications`.
- **macOS Apple Silicon (M1–M4)**: скачайте `OfflineVideo-macOS-AppleSilicon.dmg`, перетащите `OfflineVideo.app` в `Applications`.
  При первом открытии нажмите **ПКМ -> Открыть** (или выполните `xattr -dr com.apple.quarantine /Applications/OfflineVideo.app` в Терминале). На старых версиях macOS (Monterey 12 / Ventura 13) также работает нативный запуск через `./install.sh` и `./OfflineVideo.command`.
- **Android 8.0+ (телефоны и планшеты)**: скачайте `OfflineVideo-Android.apk` и установите напрямую на устройство (адаптивный интерфейс автоматически подстраивается под экран телефона и двухпанельный режим планшета).

---

## Privacy & Local Storage

OfflineVideo contains zero telemetry or cloud accounts. Your library database (`library.db`), saved subtitles, thumbnails, and frame snapshots stay strictly on your machine (`%LOCALAPPDATA%\OfflineVideo` on packaged Windows builds, `~/Library/Application Support/OfflineVideo` on packaged macOS builds, or `./data` when running from source). Network requests occur only when you explicitly click **Search Subtitles** or **Download Season**.

## License

Released under the [MIT License](LICENSE). Note that bundled `libmpv` binaries in packaged releases are distributed under their respective GPLv2+/LGPLv2.1+ terms from the upstream mpv project.
