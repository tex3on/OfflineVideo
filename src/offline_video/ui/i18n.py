from __future__ import annotations

_CURRENT_LANG: str = "ru"


def get_lang() -> str:
    return _CURRENT_LANG


def set_lang(lang: str) -> str:
    global _CURRENT_LANG
    norm = (lang or "ru").strip().lower()
    _CURRENT_LANG = "en" if norm == "en" else "ru"
    return _CURRENT_LANG


STRINGS: dict[str, dict[str, str]] = {
    # Navigation & Topbar
    "nav.home": {"ru": "Главная", "en": "Home"},
    "nav.library": {"ru": "Сохранённые файлы", "en": "Saved Files"},
    "nav.collections": {"ru": "Очередь и коллекции", "en": "Queue & Collections"},
    "nav.profile": {"ru": "Профиль и история", "en": "Profile & History"},
    "nav.folders": {"ru": "Папки", "en": "Folders"},
    "nav.quick_filters": {"ru": "Быстрые фильтры", "en": "Quick Filters"},
    "nav.favorites": {"ru": "Избранное", "en": "Favorites"},
    "nav.in_progress": {"ru": "Недосмотренные", "en": "In Progress"},
    "nav.help": {"ru": "Справка и клавиши", "en": "Help & Shortcuts"},
    "nav.language": {"ru": "Язык", "en": "Language"},
    "search.placeholder": {"ru": "Поиск по библиотеке...", "en": "Search library..."},
    "btn.add_files": {"ru": "Добавить файлы", "en": "Add Files"},
    "status.scanning": {"ru": "Сканирование файлов...", "en": "Scanning files..."},
    "status.adding": {"ru": "Добавление {idx}/{total}: {name}", "en": "Adding {idx}/{total}: {name}"},
    "toast.added_count": {"ru": "Добавлено или обновлено видео: {count}", "en": "Added or updated videos: {count}"},
    "toast.deleted": {"ru": "Видео удалено из библиотеки", "en": "Removed from library"},
    "toast.undo": {"ru": "Отменить", "en": "Undo"},
    "toast.sub_deleted": {"ru": "Субтитры удалены", "en": "Subtitle removed"},
    "toast.bookmark_deleted": {"ru": "Закладка удалена", "en": "Bookmark removed"},
    "toast.queue_cleared": {"ru": "Очередь очищена", "en": "Watch queue cleared"},

    # Home & Library
    "home.empty_title": {"ru": "Добавьте видео или папку с фильмами", "en": "Add videos or a movie folder"},
    "home.empty_sub": {
        "ru": "Перетащите видеофайлы или папки в это окно либо выберите их с компьютера.",
        "en": "Drop video files or folders into this window, or pick them from your computer.",
    },
    "home.connect_folder": {"ru": "Подключить папку", "en": "Connect Folder"},
    "home.no_matches_title": {"ru": "Ничего не найдено", "en": "Nothing found"},
    "home.no_matches_sub": {"ru": "По запросу «{q}» совпадений нет.", "en": "No matches for \"{q}\"."},
    "home.continue": {"ru": "Продолжить просмотр", "en": "Continue Watching"},
    "home.queue": {"ru": "Очередь просмотра", "en": "Watch Queue"},
    "home.recent": {"ru": "Недавно добавленные", "en": "Recently Added"},
    "btn.watch": {"ru": "Смотреть", "en": "Watch"},
    "btn.resume_from": {"ru": "Продолжить с {time}", "en": "Resume at {time}"},
    "btn.about_video": {"ru": "О видео", "en": "Video Info"},
    "btn.about_video_full": {"ru": "О видео и субтитры", "en": "Video Info & Subtitles"},
    "lib.header": {"ru": "Сохранённые файлы ({count})", "en": "Saved Files ({count})"},
    "lib.sort_label": {"ru": "Сортировка:", "en": "Sort:"},
    "sort.last_watched": {"ru": "По дате просмотра", "en": "Recently Watched"},
    "sort.title_asc": {"ru": "По названию (А–Я)", "en": "Title (A-Z)"},
    "sort.added_desc": {"ru": "По дате добавления", "en": "Date Added"},
    "sort.duration_desc": {"ru": "По длительности", "en": "Duration"},
    "sort.unfinished_first": {"ru": "Сначала недосмотренные", "en": "Unfinished First"},
    "sort.rating_desc": {"ru": "По оценке", "en": "Rating"},
    "tip.grid": {"ru": "Сетка", "en": "Grid"},
    "tip.list": {"ru": "Список", "en": "List"},
    "filter.all": {"ru": "Все", "en": "All"},
    "filter.movies": {"ru": "Фильмы", "en": "Movies"},
    "filter.series": {"ru": "Сериалы", "en": "Series"},
    "filter.all_status": {"ru": "Все статусы", "en": "All Statuses"},
    "filter.in_progress": {"ru": "Недосмотренные", "en": "In Progress"},
    "filter.unwatched": {"ru": "Непросмотренные", "en": "Unwatched"},
    "filter.favorites": {"ru": "Избранное", "en": "Favorites"},
    "filter.hide_watched": {"ru": "Скрыть просмотренные", "en": "Hide Watched"},
    "lib.empty_title": {"ru": "В библиотеке пока нет видео", "en": "No videos in library yet"},
    "lib.empty_sub": {"ru": "Добавьте локальные файлы фильмов или сериалов с компьютера.", "en": "Add local movie or series files from your computer."},
    "series.meta": {"ru": "Сезонов: {seasons} | Эпизодов: {episodes}", "en": "Seasons: {seasons} | Episodes: {episodes}"},
    "series.open": {"ru": "Открыть сериал", "en": "Open Series"},
    "series.all": {"ru": "Все сериалы", "en": "All Series"},
    "series.shuffle": {"ru": "Случайный эпизод", "en": "Shuffle Episode"},
    "series.season": {"ru": "Сезон {num}", "en": "Season {num}"},
    "item.missing": {"ru": "Файл не найден", "en": "File not found"},
    "item.relink": {"ru": "Указать файл", "en": "Locate File"},
    "item.watched": {"ru": "Просмотрено", "en": "Watched"},
    "item.rating": {"ru": "Оценка {r}/5", "en": "Rated {r}/5"},
    "item.season_ep": {"ru": "Сезон {s}, Серия {e}", "en": "Season {s}, Episode {e}"},
    "menu.restart": {"ru": "Начать сначала", "en": "Start Over"},
    "menu.add_queue": {"ru": "Добавить в очередь", "en": "Add to Queue"},
    "menu.fav_add": {"ru": "В избранное", "en": "Add to Favorites"},
    "menu.fav_remove": {"ru": "Убрать из избранного", "en": "Remove from Favorites"},
    "menu.mark_watched": {"ru": "Отметить просмотренным", "en": "Mark Watched"},
    "menu.mark_unwatched": {"ru": "Сбросить отметку просмотра", "en": "Mark Unwatched"},
    "menu.rename": {"ru": "Переименовать (F2)", "en": "Rename (F2)"},
    "menu.delete": {"ru": "Убрать из библиотеки", "en": "Remove from Library"},
    "tip.hide_continue": {"ru": "Скрыть из продолжения", "en": "Hide from Continue Watching"},
    "dlg.rename_title": {"ru": "Переименовать видео", "en": "Rename Video"},
    "dlg.rename_prompt": {"ru": "Новое название:", "en": "New title:"},
    "dlg.locate_title": {"ru": "Укажите видеофайл", "en": "Locate Video File"},
    "dlg.pick_videos": {"ru": "Выберите видеофайлы", "en": "Select Video Files"},
    "dlg.video_filter": {"ru": "Видеофайлы ({exts});;Все файлы (*.*)", "en": "Video files ({exts});;All files (*.*)"},

    # Queue & Collections
    "qc.title": {"ru": "Очередь и коллекции", "en": "Queue & Collections"},
    "qc.clear": {"ru": "Очистить очередь", "en": "Clear Queue"},
    "qc.empty": {"ru": "Очередь пуста. Добавляйте фильмы или серии через меню «В очередь».", "en": "Queue is empty. Add items via the Add to Queue action."},
    "qc.fav_empty": {"ru": "В избранном пока нет видео.", "en": "No favorites yet."},
    "qc.collections": {"ru": "Коллекции", "en": "Collections"},
    "qc.create_col": {"ru": "Создать коллекцию", "en": "Create Collection"},
    "qc.col_empty": {"ru": "Создайте коллекцию для трилогий, подборок или выходного просмотра.", "en": "Create a collection to group trilogies or themed watchlists."},
    "qc.del_col": {"ru": "Удалить коллекцию", "en": "Delete Collection"},
    "qc.col_items_empty": {"ru": "В этой коллекции пока нет видео. Добавьте их через «О видео».", "en": "No items in this collection yet. Add them from Video Info."},
    "qc.new_col_title": {"ru": "Новая коллекция", "en": "New Collection"},
    "qc.new_col_prompt": {"ru": "Название коллекции:", "en": "Collection name:"},

    # Profile & History
    "prof.title": {"ru": "Профиль и история", "en": "Profile & History"},
    "prof.watch_time": {"ru": "Просмотрено времени", "en": "Time Watched"},
    "prof.completed_movies": {"ru": "Завершено фильмов", "en": "Completed Movies"},
    "prof.completed_eps": {"ru": "Завершено серий", "en": "Completed Episodes"},
    "prof.bookmarks": {"ru": "Закладки по сценам", "en": "Scene Bookmarks"},
    "prof.rated": {"ru": "Оценено", "en": "Rated"},
    "prof.tab_all": {"ru": "Все разделы", "en": "Overview"},
    "prof.tab_history": {"ru": "История просмотров", "en": "Watch History"},
    "prof.tab_bookmarks": {"ru": "Закладки по сценам", "en": "Scene Bookmarks"},
    "prof.tab_ratings": {"ru": "Оценки и заметки", "en": "Ratings & Notes"},
    "prof.hist_empty": {"ru": "История просмотров пока пуста.", "en": "Watch history is empty."},
    "prof.bm_empty": {"ru": "Сохранённых закладок по сценам пока нет.", "en": "No saved scene bookmarks yet."},
    "prof.rat_empty": {"ru": "Оценённых фильмов или заметок пока нет.", "en": "No ratings or notes yet."},
    "prof.pos_prefix": {"ru": "Позиция: {pos}", "en": "Position: {pos}"},
    "prof.continue_btn": {"ru": "Продолжить", "en": "Resume"},
    "prof.rating_prefix": {"ru": "Оценка: {r}/5", "en": "Rating: {r}/5"},

    # Watched Folders
    "folders.title": {"ru": "Подключённые папки", "en": "Watched Folders"},
    "folders.rescan_all": {"ru": "Обновить сейчас", "en": "Rescan Now"},
    "folders.add": {"ru": "Добавить папку", "en": "Add Folder"},
    "folders.auto_scan": {"ru": "Автоматически сканировать папки при запуске", "en": "Scan folders automatically on startup"},
    "folders.empty_title": {"ru": "Папки ещё не подключены", "en": "No folders connected yet"},
    "folders.empty_sub": {"ru": "Подключите локальную папку с фильмами или сериалами для быстрого обновления библиотеки.", "en": "Connect a local movie or series folder to keep your library updated."},
    "folders.missing": {"ru": "Папка не найдена", "en": "Folder not found"},
    "folders.scan": {"ru": "Сканировать", "en": "Scan"},
    "folders.pick_title": {"ru": "Выберите папку с видео", "en": "Select Video Folder"},

    # Info View & Drawer
    "info.back": {"ru": "К библиотеке", "en": "Back to Library"},
    "info.close_tip": {"ru": "Закрыть панель", "en": "Close drawer"},
    "info.missing_disk": {"ru": "Файл не найден на диске", "en": "File not found on disk"},
    "info.in_fav": {"ru": "В избранном", "en": "Favorited"},
    "info.add_fav": {"ru": "В избранное", "en": "Favorite"},
    "info.in_queue": {"ru": "В очереди", "en": "In Queue"},
    "info.add_queue": {"ru": "В очередь", "en": "Queue"},
    "info.add_col": {"ru": "В коллекцию", "en": "Collection"},
    "info.rating_lbl": {"ru": "Личная оценка", "en": "Personal Rating"},
    "info.star_tip": {"ru": "Оценка {idx} из 5", "en": "Rate {idx} out of 5"},
    "info.no_rating": {"ru": "Без оценки", "en": "Unrated"},
    "info.title_lbl": {"ru": "Название в библиотеке", "en": "Library Title"},
    "info.title_ph": {"ru": "Название видео", "en": "Video title"},
    "info.save": {"ru": "Сохранить", "en": "Save"},
    "info.type": {"ru": "Тип", "en": "Type"},
    "info.type_movie": {"ru": "Фильм", "en": "Movie"},
    "info.type_series": {"ru": "Сериал", "en": "Series"},
    "info.series": {"ru": "Сериал", "en": "Series"},
    "info.series_ph": {"ru": "Название сериала", "en": "Series title"},
    "info.season": {"ru": "Сезон", "en": "Season"},
    "info.episode": {"ru": "Эпизод", "en": "Episode"},
    "info.note_lbl": {"ru": "Заметка к фильму или серии", "en": "Personal Note"},
    "info.note_ph": {"ru": "Личные заметки о фильме или серии", "en": "Write a personal note about this video"},
    "info.save_meta": {"ru": "Сохранить метаданные и заметку", "en": "Save Metadata & Note"},
    "info.meta_head": {"ru": "Файл и метаданные", "en": "File & Metadata"},
    "info.format": {"ru": "Формат", "en": "Format"},
    "info.duration": {"ru": "Длительность", "en": "Duration"},
    "info.position": {"ru": "Позиция", "en": "Position"},
    "info.size": {"ru": "Размер", "en": "Size"},
    "info.path": {"ru": "Путь", "en": "Path"},
    "info.audio_head": {"ru": "Аудиодорожки", "en": "Audio Tracks"},
    "info.audio_empty": {"ru": "Дорожки определятся при первом запуске или проверке файла", "en": "Tracks will appear after playback or file scan"},
    "info.series_pref": {"ru": "Предпочтения для сериала", "en": "Series Defaults"},
    "info.sp_audio": {"ru": "Аудио по умолчанию", "en": "Default Audio"},
    "info.sp_sub": {"ru": "Субтитры по умолчанию", "en": "Default Subtitles"},
    "info.sp_intro": {"ru": "Пропуск заставки (с)", "en": "Skip Intro (s)"},
    "info.sp_save": {"ru": "Сохранить для сериала", "en": "Save Series Defaults"},
    "info.local_subs": {"ru": "Локальные субтитры", "en": "Local Subtitles"},
    "info.import_sub": {"ru": "Загрузить файл субтитров", "en": "Import Subtitle File"},
    "info.sub_off": {"ru": "Без субтитров", "en": "Subtitles Off"},
    "info.sub_local_badge": {"ru": "Локально", "en": "Local"},
    "info.sub_missing_badge": {"ru": "Файл отсутствует", "en": "Missing"},
    "info.sub_active": {"ru": "Активны", "en": "Active"},
    "info.sub_resync": {"ru": "Синхронизировать", "en": "Re-sync"},
    "info.sub_resync_busy": {"ru": "Анализ звука", "en": "Analyzing"},
    "info.sub_resync_ok": {"ru": "Синхронизировано", "en": "Synced"},
    "info.sub_resync_same": {"ru": "Уже совпадает", "en": "Already in sync"},
    "info.sub_resync_fail": {"ru": "Не уверен", "en": "Not sure"},
    "info.sub_pick": {"ru": "Выбрать", "en": "Select"},
    "info.search_head": {"ru": "Поиск субтитров", "en": "Find Subtitles"},
    "info.search_desc": {
        "ru": "Поиск и сохранение субтитров из открытых источников без API-ключей для офлайн-просмотра.",
        "en": "Search and save subtitles locally from open sources without API keys for offline playback.",
    },
    "info.search_title": {"ru": "Название", "en": "Title"},
    "info.search_title_ph": {"ru": "Название фильма или сериала (можно Suits 1-1)", "en": "Movie or series title (e.g. Suits or Suits 1-1)"},
    "info.search_se": {"ru": "Серия для поиска", "en": "Episode Target"},
    "info.search_s_prefix": {"ru": "Сез. ", "en": "S "},
    "info.search_e_prefix": {"ru": "Эп. ", "en": "E "},
    "info.show_match": {"ru": "Сериал / фильм", "en": "IMDb Match"},
    "info.show_auto": {"ru": "Автовыбор лучшего совпадения", "en": "Auto-select top match"},
    "info.need_se_warn": {
        "ru": "Укажите номер сезона и серии (например, Сез. 1, Эп. 1) или выберите тип «Фильм».",
        "en": "Enter Season and Episode numbers (e.g. S 1, E 1) or switch Type to Movie.",
    },
    "info.audio_track": {"ru": "Аудиодорожка", "en": "Audio Track"},
    "info.audio_track_ph": {
        "ru": "Язык аудиодорожки (например: English, Japanese)",
        "en": "Audio language (e.g. English, Japanese)",
    },
    "info.bilingual_track": {"ru": "дорожка (рус-англ)", "en": "Bilingual (RU-EN)"},
    "info.wanted_subs": {"ru": "Нужные субтитры", "en": "Desired Subtitles"},
    "info.btn_find_subs": {"ru": "Найти субтитры", "en": "Search Subtitles"},
    "info.btn_download_best": {"ru": "Скачать лучший вариант", "en": "Download Best Match"},
    "info.best_match_badge": {"ru": "Лучшее совпадение ({pct}%)", "en": "Best Match ({pct}%)"},
    "info.strong_match_badge": {"ru": "Подходит ({pct}%)", "en": "Good Match ({pct}%)"},
    "info.searching": {"ru": "Идёт поиск субтитров...", "en": "Searching subtitles..."},
    "info.found_count": {"ru": "Найдено вариантов: {count}", "en": "Found results: {count}"},
    "info.none_found": {
        "ru": "Субтитры по этому запросу не найдены. Уточните название, сезон или серию.",
        "en": "No matching subtitles found. Refine title, season, or episode.",
    },
    "info.offline_err": {
        "ru": "Нет подключения к интернету. Поиск онлайн недоступен, но сохранённые субтитры работают без сети.",
        "en": "No internet connection. Online search is unavailable, while saved subtitles work offline.",
    },
    "info.server_err": {
        "ru": "Серверы субтитров временно недоступны. Попробуйте чуть позже.",
        "en": "Subtitle providers are temporarily unavailable. Please try again later.",
    },
    "info.btn_download": {"ru": "Скачать локально", "en": "Save Offline"},
    "info.btn_download_season": {"ru": "Скачать на сезон", "en": "Download Season"},
    "info.season_searching": {
        "ru": "Загрузка субтитров сезона: {idx} из {total} ({name})...",
        "en": "Downloading season subtitles: {idx} of {total} ({name})...",
    },
    "info.season_saved_count": {
        "ru": "Субтитры сохранены для серий сезона: {done} из {total}",
        "en": "Saved subtitles for season episodes: {done} of {total}",
    },
    "info.zip_season_saved": {
        "ru": "Из архива распределены субтитры для серий: {count}",
        "en": "Extracted subtitles from archive for episodes: {count}",
    },
    "info.saved_for_ep": {"ru": "Сохранено для {title}", "en": "Saved for {title}"},
    "info.saving_sub": {"ru": "Сохранение...", "en": "Saving..."},
    "info.saved_local": {"ru": "Сохранено локально", "en": "Saved Locally"},
    "info.saved_offline": {"ru": "Сохранено для офлайн-просмотра", "en": "Saved for offline playback"},
    "info.timing_warn": {
        "ru": "Сохранено, но длительность субтитров ({sub_dur}) отличается от видео ({vid_dur}). Проверьте синхронизацию.",
        "en": "Saved, but subtitle span ({sub_dur}) differs from video ({vid_dur}). Check sync if needed.",
    },
    "info.bm_head": {"ru": "Закладки по сценам", "en": "Scene Bookmarks"},
    "info.bm_add_here": {"ru": "Добавить на текущей позиции", "en": "Add at Current Position"},
    "info.bm_empty": {
        "ru": "Закладок пока нет. Нажмите B во время просмотра или кнопку выше.",
        "en": "No bookmarks yet. Press B during playback or use the button above.",
    },
    "info.hint_bilingual": {
        "ru": "По умолчанию поиск выполняется на английском.",
        "en": "Searches English subtitles by default.",
    },
    "info.hint_en": {
        "ru": "По умолчанию поиск выполняется на английском.",
        "en": "Searches English subtitles by default.",
    },
    "info.hint_other": {
        "ru": "Для неанглийской дорожки ({lang}): язык оригинала и английские субтитры.",
        "en": "Non-English audio ({lang}): original language and English subtitles selected.",
    },
    "info.hint_default": {
        "ru": "По умолчанию поиск выполняется на английском.",
        "en": "Searches English subtitles by default.",
    },
    "info.hint_checked": {
        "ru": "Выбрано для поиска: {langs}.",
        "en": "Selected for search: {langs}.",
    },

    # Player HUD & Popovers
    "hud.back": {"ru": "Сохранённые файлы", "en": "Saved Files"},
    "hud.saved": {"ru": "Сохранено: {time}", "en": "Saved: {time}"},
    "hud.bookmark": {"ru": "Закладка", "en": "Bookmark"},
    "hud.snapshot": {"ru": "Снимок", "en": "Snapshot"},
    "hud.info": {"ru": "Инфо", "en": "Info"},
    "hud.skip_intro": {"ru": "Заставка", "en": "Skip Intro"},
    "hud.audio": {"ru": "Аудио", "en": "Audio"},
    "hud.subtitles": {"ru": "Субтитры", "en": "Subtitles"},
    "hud.back10": {"ru": "-10 с", "en": "-10 s"},
    "hud.fwd10": {"ru": "+10 с", "en": "+10 s"},
    "pop.speed": {"ru": "Скорость воспроизведения", "en": "Playback Speed"},
    "pop.ab_loop": {"ru": "Петля отрезка A-B (L)", "en": "A-B Segment Loop (L)"},
    "pop.ab_set_a": {"ru": "Задать точку A", "en": "Set Point A"},
    "pop.ab_set_b": {"ru": "Задать точку B (A={t})", "en": "Set Point B (A={t})"},
    "pop.ab_clear": {"ru": "Сбросить", "en": "Reset"},
    "pop.sleep": {"ru": "Таймер сна", "en": "Sleep Timer"},
    "pop.sleep_end": {"ru": "Конец", "en": "End"},
    "pop.sleep_off": {"ru": "Выкл", "en": "Off"},
    "pop.audio_head": {"ru": "Аудиодорожка", "en": "Audio Track"},
    "pop.audio_empty": {"ru": "Встроенные аудиодорожки не найдены", "en": "No embedded audio tracks found"},
    "pop.night_mode": {"ru": "Ночной режим звука (ровная громкость речи)", "en": "Night mode audio (clear dialogue)"},
    "pop.subs_primary": {"ru": "Основные субтитры", "en": "Primary Subtitles"},
    "pop.subs_secondary": {"ru": "Вторые субтитры (сверху экрана)", "en": "Secondary Subtitles (top)"},
    "pop.subs_find": {"ru": "Найти и скачать субтитры", "en": "Find & Download Subtitles"},
    "pop.style_head": {"ru": "Вид субтитров", "en": "Subtitle Style"},
    "pop.font_size": {"ru": "Размер шрифта", "en": "Font Size"},
    "pop.text_color": {"ru": "Цвет текста", "en": "Text Color"},
    "pop.color_white": {"ru": "Белый", "en": "White"},
    "pop.color_yellow": {"ru": "Жёлтый", "en": "Yellow"},
    "pop.color_gray": {"ru": "Серый", "en": "Gray"},
    "pop.back_opacity": {"ru": "Фон подложки", "en": "Backdrop Opacity"},
    "pop.bottom_margin": {"ru": "Отступ снизу", "en": "Bottom Margin"},
    "pop.sync_offset": {"ru": "Смещение (синхр.)", "en": "Sync Offset"},
    "pop.sub_speed": {"ru": "Скорость субтитров", "en": "Subtitle Speed"},
    "pop.reset_short": {"ru": "Сброс", "en": "Reset"},
    "next.countdown": {"ru": "Следующее через {sec} с", "en": "Up next in {sec} s"},
    "next.watch_now": {"ru": "Смотреть сейчас", "en": "Watch Now"},
    "next.cancel": {"ru": "Отмена", "en": "Cancel"},
    "bm.title_at": {"ru": "Закладка на {t}", "en": "Bookmark at {t}"},
    "bm.ph": {"ru": "Название сцены (необязательно)", "en": "Scene label (optional)"},

    # About Dialog
    "about.title": {"ru": "О программе OfflineVideo", "en": "About OfflineVideo"},
    "about.version": {"ru": "Версия 1.2.0", "en": "Version 1.2.0"},
    "about.desc": {
        "ru": "Локальный офлайн-проигрыватель фильмов и сериалов для Windows и macOS с сохранением позиции, закладками и субтитрами.",
        "en": "Standalone offline movie and series player for Windows and macOS with position memory, bookmarks, and subtitles.",
    },
    "about.shortcuts": {"ru": "Горячие клавиши", "en": "Keyboard Shortcuts"},
    "about.reduced_motion": {"ru": "Уменьшить анимации интерфейса", "en": "Reduce interface animations"},
    "about.close": {"ru": "Закрыть", "en": "Close"},
}


def escape_mnemonic(text: str) -> str:
    """Escape ampersands so Qt buttons/actions render literal '&' without mnemonic underlines."""
    return (text or "").replace("&", "&&")


def tr(key: str, **kwargs) -> str:
    entry = STRINGS.get(key)
    if entry is None:
        return key
    text = entry.get(_CURRENT_LANG) or entry.get("ru") or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def format_remaining(remaining_sec: float) -> str:
    total = max(0, int(round(remaining_sec)))
    if _CURRENT_LANG == "en":
        if total < 60:
            return "Under 1 min left"
        minutes = total // 60
        hours, mins = divmod(minutes, 60)
        if hours > 0:
            return f"{hours} h {mins} min left" if mins > 0 else f"{hours} h left"
        return f"{mins} min left"
    if total < 60:
        return "Осталось менее 1 мин"
    minutes = total // 60
    hours, mins = divmod(minutes, 60)
    if hours > 0:
        return f"Осталось {hours} ч {mins} мин" if mins > 0 else f"Осталось {hours} ч"
    return f"Осталось {mins} мин"


def format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "0 MB" if _CURRENT_LANG == "en" else "0 МБ"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1024:
        unit = "GB" if _CURRENT_LANG == "en" else "ГБ"
        return f"{mb / 1024:.2f} {unit}"
    unit = "MB" if _CURRENT_LANG == "en" else "МБ"
    return f"{mb:.1f} {unit}"
