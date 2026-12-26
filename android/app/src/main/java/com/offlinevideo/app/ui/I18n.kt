package com.offlinevideo.app.ui

object I18n {

    private val STRINGS: Map<String, Pair<String, String>> = mapOf(
        // Navigation
        "nav.home" to ("Главная" to "Home"),
        "nav.library" to ("Сохранённые" to "Saved Files"),
        "nav.collections" to ("Очередь" to "Queue"),
        "nav.profile" to ("Профиль" to "Profile"),
        "nav.folders" to ("Папки" to "Folders"),
        "nav.favorites" to ("Избранное" to "Favorites"),
        "nav.in_progress" to ("В процессе" to "In Progress"),
        "nav.language" to ("Язык" to "Language"),

        // Actions & Home
        "btn.add_files" to ("Добавить файлы" to "Add Files"),
        "btn.connect_folder" to ("Подключить папку" to "Connect Folder"),
        "btn.watch" to ("Смотреть" to "Watch"),
        "btn.resume" to ("Продолжить" to "Resume"),
        "btn.info" to ("О видео" to "Info"),
        "btn.save" to ("Сохранить" to "Save"),
        "btn.delete" to ("Удалить" to "Delete"),
        "btn.cancel" to ("Отмена" to "Cancel"),
        "btn.back" to ("Назад" to "Back"),

        "toast.undo" to ("Отменить" to "Undo"),
        "toast.video_deleted" to ("Видео удалено из библиотеки" to "Removed from library"),
        "toast.sub_deleted" to ("Субтитры удалены" to "Subtitle removed"),
        "toast.bookmark_deleted" to ("Закладка удалена" to "Bookmark removed"),
        "toast.queue_cleared" to ("Очередь очищена" to "Watch queue cleared"),

        "home.continue" to ("Продолжить просмотр" to "Continue Watching"),
        "home.recent" to ("Недавно добавленные" to "Recently Added"),
        "home.empty_title" to ("Библиотека пока пуста" to "Your offline library is empty"),
        "home.empty_sub" to ("Выберите видеофайлы с устройства или подключите папку с фильмами и сериалами." to "Pick video files from your device or connect a folder with movies and series."),

        // Library
        "search.placeholder" to ("Поиск в библиотеке..." to "Search library..."),
        "filter.all" to ("Все" to "All"),
        "filter.favorites" to ("Избранное" to "Favorites"),
        "filter.in_progress" to ("Недосмотренные" to "In Progress"),
        "filter.movies" to ("Фильмы" to "Movies"),
        "filter.series" to ("Сериалы" to "Series"),
        "sort.recent" to ("По недавним" to "Recent"),
        "sort.title" to ("По названию" to "Title"),
        "sort.duration" to ("По длительности" to "Duration"),
        "sort.rating" to ("По оценке" to "Rating"),
        "item.watched" to ("Просмотрено" to "Watched"),

        // Queue & Collections
        "queue.title" to ("Очередь просмотра" to "Up Next Queue"),
        "queue.empty" to ("Очередь пуста. Добавляйте серии и фильмы из карточки или окна Info." to "Queue is empty. Add episodes or movies from any card or Info screen."),
        "queue.clear" to ("Очистить очередь" to "Clear Queue"),
        "col.title" to ("Коллекции" to "Collections"),
        "col.create" to ("Новая коллекция" to "New Collection"),
        "col.name_hint" to ("Название коллекции" to "Collection name"),

        // Profile
        "prof.title" to ("Профиль и история" to "Profile & Watch History"),
        "prof.total" to ("Всего файлов" to "Saved Files"),
        "prof.completed" to ("Досмотрено" to "Completed"),
        "prof.in_progress" to ("В процессе" to "In Progress"),
        "prof.hours" to ("Часов просмотра" to "Hours Watched"),
        "prof.history" to ("Недавняя активность" to "Recent Activity"),
        "prof.history_empty" to ("История появится после начала просмотра." to "Watch history will appear once you start watching."),

        // Folders
        "fold.title" to ("Подключённые папки" to "Watched Folders"),
        "fold.sub" to ("Папки сканируются офлайн и сохраняют доступ после перезагрузки." to "Folders are scanned offline with persistent storage access across reboots."),
        "fold.rescan" to ("Сканировать" to "Rescan"),

        // Info & Subtitles
        "info.favorite" to ("В избранное" to "Favorite"),
        "info.in_favorites" to ("В избранном" to "Favorited"),
        "info.queue" to ("В очередь" to "Queue"),
        "info.in_queue" to ("В очереди" to "Queued"),
        "info.rating" to ("Личная оценка" to "Personal Rating"),
        "info.unrated" to ("Без оценки" to "Unrated"),
        "info.meta_title" to ("Название и метаданные" to "Title & Metadata"),
        "info.type_movie" to ("Фильм" to "Movie"),
        "info.type_series" to ("Сериал" to "Series"),
        "info.series_name" to ("Сериал" to "Series"),
        "info.skip_intro" to ("Пропуск заставки (сек)" to "Skip Intro (sec)"),
        "info.note" to ("Личная заметка" to "Personal Note"),
        "info.start_over" to ("Сначала" to "Start Over"),
        "info.mark_watched" to ("Просмотрено" to "Mark Watched"),

        "sub.local_title" to ("Локальные субтитры" to "Local Subtitles"),
        "sub.import" to ("Импорт файла" to "Import File"),
        "sub.off" to ("Субтитры выключены" to "Subtitles Off"),
        "sub.active" to ("Активны" to "Active"),
        "sub.select" to ("Выбрать" to "Select"),
        "sub.resync" to ("Синхронизировать" to "Re-sync"),
        "sub.resync_busy" to ("Анализ звука" to "Analyzing"),
        "sub.resync_ok" to ("Синхронизировано" to "Synced"),
        "sub.resync_same" to ("Уже совпадает" to "Already in sync"),
        "sub.resync_fail" to ("Не уверен" to "Not sure"),

        "sub.find_title" to ("Поиск субтитров онлайн" to "Find Subtitles Online"),
        "sub.find_sub" to ("Скачивание без API-ключей с автоматической синхронизацией под речь." to "Keyless download with automatic speech synchronization for offline playback."),
        "sub.search_btn" to ("Найти субтитры" to "Search Subtitles"),
        "sub.season_btn" to ("Скачать на сезон" to "Download Season"),
        "sub.save_offline" to ("Сохранить офлайн" to "Save Offline"),
        "sub.best_match" to ("Лучший матч" to "Best Match"),
        "sub.good_match" to ("Подходит" to "Match"),

        "bm.title" to ("Закладки по сценам" to "Scene Bookmarks"),
        "bm.add" to ("Добавить закладку" to "Add Bookmark"),
        "bm.empty" to ("Закладок пока нет." to "No scene bookmarks yet."),

        // Player
        "pl.skip_intro" to ("Заставка" to "Skip Intro"),
        "pl.audio" to ("Аудио" to "Audio"),
        "pl.subs" to ("Субтитры" to "Subtitles"),
        "pl.style" to ("Стиль и синхрон" to "Style & Sync"),
        "pl.tools" to ("Скорость и утилиты" to "Speed & Tools"),
        "pl.night_mode" to ("Ночной режим (выравнивание речи)" to "Night Mode (dialogue leveling)"),
        "pl.bg_audio" to ("Звук при выключенном экране" to "Play audio with screen off"),
        "pl.font_size" to ("Размер шрифта" to "Font Size"),
        "pl.bg_opacity" to ("Фон подложки" to "Box Opacity"),
        "pl.bottom_pos" to ("Отступ снизу" to "Bottom Margin"),
        "pl.sync_offset" to ("Сдвиг субтитров" to "Sync Offset"),
        "pl.sub_speed" to ("Скорость субтитров" to "Subtitle Speed"),
        "pl.reset" to ("Сброс" to "Reset"),
        "pl.ab_loop" to ("Петля отрезка A-B" to "A-B Segment Loop"),
        "pl.sleep_timer" to ("Таймер сна" to "Sleep Timer"),
        "pl.sleep_off" to ("Выкл" to "Off"),
        "pl.snapshot_saved" to ("Кадр сохранён в Галерею" to "Snapshot saved to Gallery"),
        "pl.bookmark_added" to ("Закладка сохранена" to "Bookmark saved"),
        "pl.up_next" to ("Далее" to "Up Next"),
    )

    fun tr(key: String, lang: String): String {
        val pair = STRINGS[key] ?: return key
        return if (lang == "en") pair.second else pair.first
    }
}
