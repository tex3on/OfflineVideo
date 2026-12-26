package com.offlinevideo.app.core

import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.provider.OpenableColumns
import androidx.documentfile.provider.DocumentFile
import com.offlinevideo.app.model.BookmarkItem
import com.offlinevideo.app.model.LocalSubtitle
import com.offlinevideo.app.model.MediaCollection
import com.offlinevideo.app.model.ProfileStats
import com.offlinevideo.app.model.SubtitleStyle
import com.offlinevideo.app.model.VideoItem
import com.offlinevideo.app.model.WatchHistoryEntry
import com.offlinevideo.app.model.WatchedFolder
import com.offlinevideo.app.subtitles.SubtitleAutoSync
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.util.Collections
import java.util.Locale

class LibraryRepository(context: Context) {

    val appContext: Context = context.applicationContext
    private val dbHelper = OfflineDatabase(appContext)
    private val bgScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    val subtitlesDir: File = File(appContext.filesDir, "subtitles").apply { mkdirs() }
    val thumbnailsDir: File = File(appContext.filesDir, "thumbnails").apply { mkdirs() }

    private val pendingDeletedVideos: MutableSet<Long> = Collections.synchronizedSet(HashSet())
    private val pendingDeletedSubtitles: MutableSet<Long> = Collections.synchronizedSet(HashSet())
    private val pendingDeletedBookmarks: MutableSet<Long> = Collections.synchronizedSet(HashSet())
    private val pendingClearedQueueIds: MutableSet<Long> = Collections.synchronizedSet(HashSet())

    // ------------------------------------------------------------------
    // Video Library Import & Queries
    // ------------------------------------------------------------------

    fun importVideoUri(uri: Uri, displayNameOverride: String? = null, siblingNames: List<String>? = null): VideoItem? {
        runCatching {
            appContext.contentResolver.takePersistableUriPermission(
                uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION,
            )
        }
        val uriStr = uri.toString()
        val (resolvedName, resolvedSize) = queryDisplayNameAndSize(uri, displayNameOverride)
        val parsed = FilenameParser.parseFilename(resolvedName, siblingNames)
        val probed = probeVideoUri(uri)
        val skipIntro = if (parsed.mediaType == "series" && parsed.seriesName.isNotBlank()) {
            getSeriesSkipIntro(parsed.seriesName)
        } else {
            85
        }

        val db = dbHelper.writableDatabase
        val existingId = db.rawQuery("SELECT id FROM videos WHERE uri_string = ?", arrayOf(uriStr)).use { c ->
            if (c.moveToFirst()) c.getLong(0) else null
        }

        val now = System.currentTimeMillis()
        val cv = ContentValues().apply {
            put("uri_string", uriStr)
            put("file_name", resolvedName)
            put("duration_sec", probed.durationSec)
            put("file_size_bytes", if (resolvedSize > 0) resolvedSize else probed.sizeBytes)
            put("width", probed.width)
            put("height", probed.height)
            put("fps", probed.fps)
            put("container", resolvedName.substringAfterLast('.', "mp4").uppercase(Locale.ROOT))
            if (probed.thumbPath.isNotEmpty()) put("thumbnail_path", probed.thumbPath)
        }

        val id = if (existingId != null) {
            db.update("videos", cv, "id = ?", arrayOf(existingId.toString()))
            existingId
        } else {
            cv.put("display_title", parsed.displayTitle)
            cv.put("media_type", parsed.mediaType)
            cv.put("series_name", parsed.seriesName)
            if (parsed.seasonNumber != null) cv.put("season_number", parsed.seasonNumber)
            if (parsed.episodeNumber != null) cv.put("episode_number", parsed.episodeNumber)
            cv.put("skip_intro_sec", skipIntro)
            cv.put("date_added_ms", now)
            db.insertWithOnConflict("videos", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
        }
        return getVideo(id)
    }

    fun addWatchedFolder(treeUri: Uri): Int {
        runCatching {
            appContext.contentResolver.takePersistableUriPermission(
                treeUri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION,
            )
        }
        val root = DocumentFile.fromTreeUri(appContext, treeUri) ?: return 0
        val name = root.name?.ifBlank { null } ?: treeUri.lastPathSegment ?: "Folder"
        val now = System.currentTimeMillis()
        val cv = ContentValues().apply {
            put("tree_uri", treeUri.toString())
            put("display_name", name)
            put("auto_scan", 1)
            put("last_scanned_ms", now)
        }
        dbHelper.writableDatabase.insertWithOnConflict(
            "watched_folders",
            null,
            cv,
            SQLiteDatabase.CONFLICT_REPLACE,
        )
        return scanFolderTreeUri(treeUri)
    }

    fun scanFolderTreeUri(treeUri: Uri): Int {
        val root = DocumentFile.fromTreeUri(appContext, treeUri) ?: return 0
        val videoDocs = mutableListOf<DocumentFile>()
        fun walk(dir: DocumentFile, depth: Int) {
            if (depth > 4) return
            for (child in dir.listFiles()) {
                if (child.isDirectory) {
                    walk(child, depth + 1)
                } else if (child.isFile) {
                    val n = child.name.orEmpty().lowercase(Locale.ROOT)
                    if (FilenameParser.SUPPORTED_VIDEO_EXTS.any { n.endsWith(it) }) {
                        videoDocs.add(child)
                    }
                }
            }
        }
        walk(root, 0)
        val siblings = videoDocs.mapNotNull { it.name }
        var imported = 0
        for (doc in videoDocs) {
            if (importVideoUri(doc.uri, doc.name, siblings) != null) imported++
        }
        val cv = ContentValues().apply { put("last_scanned_ms", System.currentTimeMillis()) }
        dbHelper.writableDatabase.update("watched_folders", cv, "tree_uri = ?", arrayOf(treeUri.toString()))
        return imported
    }

    fun listWatchedFolders(): List<WatchedFolder> {
        val out = mutableListOf<WatchedFolder>()
        dbHelper.readableDatabase.rawQuery(
            "SELECT id, tree_uri, display_name, auto_scan, last_scanned_ms FROM watched_folders ORDER BY id DESC",
            null,
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    WatchedFolder(
                        id = c.getLong(0),
                        treeUriString = c.getString(1),
                        displayName = c.getString(2),
                        autoScan = c.getInt(3) != 0,
                        lastScannedMs = c.getLong(4),
                    ),
                )
            }
        }
        return out
    }

    fun removeWatchedFolder(folderId: Long) {
        dbHelper.writableDatabase.delete("watched_folders", "id = ?", arrayOf(folderId.toString()))
    }

    fun listVideos(
        searchQuery: String = "",
        filter: String = "all", // all | favorites | in_progress | movies | series
        sortBy: String = "recent", // recent | title | duration | rating
    ): List<VideoItem> {
        val all = mutableListOf<VideoItem>()
        dbHelper.readableDatabase.rawQuery("SELECT * FROM videos", null).use { c ->
            while (c.moveToNext()) {
                val item = rowToVideo(c)
                if (item.id !in pendingDeletedVideos) {
                    all.add(item)
                }
            }
        }
        val q = searchQuery.trim().lowercase(Locale.ROOT)
        val filtered = all.filter { v ->
            val matchQ = q.isEmpty() ||
                v.displayTitle.lowercase(Locale.ROOT).contains(q) ||
                v.seriesName.lowercase(Locale.ROOT).contains(q) ||
                v.fileName.lowercase(Locale.ROOT).contains(q) ||
                v.userNote.lowercase(Locale.ROOT).contains(q)
            val matchF = when (filter) {
                "favorites" -> v.isFavorite
                "in_progress" -> v.playbackPositionSec > 1.0 && !v.isCompleted
                "movies" -> v.mediaType == "movie"
                "series" -> v.mediaType == "series"
                else -> true
            }
            matchQ && matchF
        }
        return when (sortBy) {
            "title" -> filtered.sortedWith(
                compareBy<VideoItem> { it.displayTitle.lowercase(Locale.ROOT) }
                    .thenBy { it.seasonNumber ?: 0 }
                    .thenBy { it.episodeNumber ?: 0 },
            )
            "duration" -> filtered.sortedByDescending { it.durationSec }
            "rating" -> filtered.sortedByDescending { it.userRating ?: 0 }
            else -> filtered.sortedByDescending { maxOf(it.lastWatchedMs, it.dateAddedMs) }
        }
    }

    fun listContinueWatching(): List<VideoItem> {
        return listVideos()
            .filter { it.playbackPositionSec > 1.0 && !it.isCompleted && !it.hideFromContinue }
            .sortedByDescending { maxOf(it.lastWatchedMs, it.dateAddedMs) }
    }

    fun listSeriesEpisodes(seriesName: String, seasonNumber: Int? = null): List<VideoItem> {
        if (seriesName.isBlank()) return emptyList()
        return listVideos().filter {
            it.mediaType == "series" &&
                it.seriesName.equals(seriesName, ignoreCase = true) &&
                (seasonNumber == null || it.seasonNumber == seasonNumber)
        }.sortedWith(compareBy<VideoItem> { it.seasonNumber ?: 0 }.thenBy { it.episodeNumber ?: 0 })
    }

    fun getVideo(videoId: Long): VideoItem? {
        if (videoId in pendingDeletedVideos) return null
        dbHelper.readableDatabase.rawQuery(
            "SELECT * FROM videos WHERE id = ?",
            arrayOf(videoId.toString()),
        ).use { c ->
            return if (c.moveToFirst()) rowToVideo(c) else null
        }
    }

    fun updatePlaybackState(
        videoId: Long,
        positionSec: Double? = null,
        isCompleted: Boolean? = null,
        playbackSpeed: Float? = null,
        selectedAudioIndex: Int? = null,
        selectedSubtitleKey: String? = null,
        hideFromContinue: Boolean? = null,
    ) {
        val cv = ContentValues()
        if (positionSec != null) {
            cv.put("playback_position_sec", positionSec.coerceAtLeast(0.0))
            cv.put("last_watched_ms", System.currentTimeMillis())
            if (positionSec > 1.0) cv.put("hide_from_continue", 0)
        }
        if (isCompleted != null) cv.put("is_completed", if (isCompleted) 1 else 0)
        if (playbackSpeed != null) cv.put("playback_speed", playbackSpeed.toDouble())
        if (selectedAudioIndex != null) cv.put("selected_audio_index", selectedAudioIndex)
        if (selectedSubtitleKey != null) cv.put("selected_subtitle_key", selectedSubtitleKey)
        if (hideFromContinue != null) cv.put("hide_from_continue", if (hideFromContinue) 1 else 0)
        if (cv.size() > 0) {
            dbHelper.writableDatabase.update("videos", cv, "id = ?", arrayOf(videoId.toString()))
        }
    }

    fun updateMetadata(
        videoId: Long,
        displayTitle: String,
        mediaType: String,
        seriesName: String,
        seasonNumber: Int?,
        episodeNumber: Int?,
        userNote: String,
        skipIntroSec: Int,
    ) {
        val cv = ContentValues().apply {
            put("display_title", displayTitle.trim().ifEmpty { "Untitled" })
            put("media_type", mediaType)
            put("series_name", if (mediaType == "series") seriesName.trim() else "")
            if (mediaType == "series" && seasonNumber != null && seasonNumber > 0) {
                put("season_number", seasonNumber)
            } else {
                putNull("season_number")
            }
            if (mediaType == "series" && episodeNumber != null && episodeNumber > 0) {
                put("episode_number", episodeNumber)
            } else {
                putNull("episode_number")
            }
            put("user_note", userNote.trim())
            put("skip_intro_sec", skipIntroSec.coerceIn(5, 600))
        }
        dbHelper.writableDatabase.update("videos", cv, "id = ?", arrayOf(videoId.toString()))
        if (mediaType == "series" && seriesName.isNotBlank()) {
            setSeriesSkipIntro(seriesName.trim(), skipIntroSec.coerceIn(5, 600))
        }
    }

    fun toggleFavorite(videoId: Long): Boolean {
        val v = getVideo(videoId) ?: return false
        val next = !v.isFavorite
        val cv = ContentValues().apply { put("is_favorite", if (next) 1 else 0) }
        dbHelper.writableDatabase.update("videos", cv, "id = ?", arrayOf(videoId.toString()))
        return next
    }

    fun setRating(videoId: Long, rating: Int?) {
        val cv = ContentValues()
        if (rating != null && rating in 1..5) cv.put("user_rating", rating) else cv.putNull("user_rating")
        dbHelper.writableDatabase.update("videos", cv, "id = ?", arrayOf(videoId.toString()))
    }

    fun stageDeleteVideo(videoId: Long) {
        pendingDeletedVideos.add(videoId)
    }

    fun undoDeleteVideo(videoId: Long) {
        pendingDeletedVideos.remove(videoId)
    }

    fun commitDeleteVideo(videoId: Long) {
        if (pendingDeletedVideos.remove(videoId)) {
            deleteVideo(videoId)
        }
    }

    fun deleteVideo(videoId: Long) {
        pendingDeletedVideos.remove(videoId)
        val subPaths = mutableListOf<Pair<Long, String>>()
        dbHelper.readableDatabase.rawQuery(
            "SELECT id, file_path FROM local_subtitles WHERE video_id = ?",
            arrayOf(videoId.toString()),
        ).use { c ->
            while (c.moveToNext()) {
                subPaths.add(c.getLong(0) to c.getString(1))
            }
        }
        val thumbPath = dbHelper.readableDatabase.rawQuery(
            "SELECT thumbnail_path FROM videos WHERE id = ?",
            arrayOf(videoId.toString()),
        ).use { c ->
            if (c.moveToFirst() && !c.isNull(0)) c.getString(0) else ""
        }
        for ((sid, sp) in subPaths) {
            pendingDeletedSubtitles.remove(sid)
            runCatching { File(sp).delete() }
            runCatching { File("$sp.orig").delete() }
        }
        if (thumbPath.isNotEmpty()) {
            runCatching { File(thumbPath).delete() }
        }
        dbHelper.writableDatabase.delete("videos", "id = ?", arrayOf(videoId.toString()))
    }

    fun getUpNext(currentVideoId: Long): VideoItem? {
        val queue = listQueue()
        val idxInQueue = queue.indexOfFirst { it.id == currentVideoId }
        if (idxInQueue >= 0 && idxInQueue + 1 < queue.size) return queue[idxInQueue + 1]
        if (idxInQueue < 0 && queue.isNotEmpty()) return queue.first()

        val cur = getVideo(currentVideoId) ?: return null
        if (cur.mediaType == "series" && cur.seriesName.isNotBlank()) {
            val eps = listSeriesEpisodes(cur.seriesName)
            val i = eps.indexOfFirst { it.id == currentVideoId }
            if (i >= 0 && i + 1 < eps.size) return eps[i + 1]
        }
        return null
    }

    // ------------------------------------------------------------------
    // Local Subtitles, Deduplication & Piecewise Auto-Sync
    // ------------------------------------------------------------------

    fun listLocalSubtitles(videoId: Long): List<LocalSubtitle> {
        val out = mutableListOf<LocalSubtitle>()
        dbHelper.readableDatabase.rawQuery(
            "SELECT id, video_id, language_code, language_label, title, file_path, source_provider, created_at_ms " +
                "FROM local_subtitles WHERE video_id = ? ORDER BY id ASC",
            arrayOf(videoId.toString()),
        ).use { c ->
            while (c.moveToNext()) {
                val sid = c.getLong(0)
                if (sid in pendingDeletedSubtitles) continue
                out.add(
                    LocalSubtitle(
                        id = sid,
                        videoId = c.getLong(1),
                        languageCode = c.getString(2),
                        languageLabel = c.getString(3),
                        title = c.getString(4),
                        filePath = c.getString(5),
                        sourceProvider = c.getString(6),
                        createdAtMs = c.getLong(7),
                    ),
                )
            }
        }
        return out
    }

    fun addLocalSubtitle(
        videoId: Long,
        languageCode: String,
        languageLabel: String,
        title: String,
        file: File,
        sourceProvider: String,
        autoActivate: Boolean = true,
        onAutoSyncDone: ((SubtitleAutoSync.SyncResult) -> Unit)? = null,
    ): LocalSubtitle {
        val cv = ContentValues().apply {
            put("video_id", videoId)
            put("language_code", languageCode.lowercase(Locale.ROOT).ifBlank { "en" })
            put("language_label", languageLabel)
            put("title", title)
            put("file_path", file.absolutePath)
            put("source_provider", sourceProvider)
            put("created_at_ms", System.currentTimeMillis())
        }
        val id = dbHelper.writableDatabase.insert("local_subtitles", null, cv)
        if (autoActivate) {
            updatePlaybackState(videoId, selectedSubtitleKey = "ext:$id")
        }
        dedupeLocalSubtitles(videoId, preferId = id)
        val saved = listLocalSubtitles(videoId).first { it.id == id }

        val video = getVideo(videoId)
        if (video != null && file.extension.lowercase(Locale.ROOT) in setOf("srt", "vtt")) {
            bgScope.launch {
                val res = SubtitleAutoSync.autoSyncSubtitleFile(appContext, Uri.parse(video.uriString), file)
                onAutoSyncDone?.invoke(res)
            }
        }
        return saved
    }

    fun dedupeLocalSubtitles(videoId: Long, preferId: Long? = null): Int {
        val subs = listLocalSubtitles(videoId)
        val groups = subs.groupBy { it.languageCode.lowercase(Locale.ROOT) to it.title.trim().lowercase(Locale.ROOT) }
        var selected = getVideo(videoId)?.selectedSubtitleKey.orEmpty()
        var removed = 0
        for (items in groups.values) {
            if (items.size < 2) continue
            val keep = items.firstOrNull { preferId != null && it.id == preferId }
                ?: items.firstOrNull { "ext:${it.id}" == selected }
                ?: items.maxBy { it.id }
            for (s in items) {
                if (s.id == keep.id) continue
                if ("ext:${s.id}" == selected) {
                    selected = "ext:${keep.id}"
                    updatePlaybackState(videoId, selectedSubtitleKey = selected)
                }
                removeLocalSubtitle(s.id)
                removed++
            }
        }
        return removed
    }

    fun resyncSubtitle(subtitleId: Long): SubtitleAutoSync.SyncResult {
        val pair = dbHelper.readableDatabase.rawQuery(
            "SELECT s.file_path, v.uri_string, v.id FROM local_subtitles s " +
                "JOIN videos v ON v.id = s.video_id WHERE s.id = ?",
            arrayOf(subtitleId.toString()),
        ).use { c ->
            if (c.moveToFirst()) Triple(c.getString(0), c.getString(1), c.getLong(2)) else null
        } ?: return SubtitleAutoSync.SyncResult(false, reason = "not found")

        val res = SubtitleAutoSync.autoSyncSubtitleFile(appContext, Uri.parse(pair.second), File(pair.first))
        if (res.applied) {
            val style = getSubtitleStyle().copy(delaySec = 0.0, speed = 1.0)
            saveSubtitleStyle(style)
            updatePlaybackState(pair.third, selectedSubtitleKey = "ext:$subtitleId")
        }
        return res
    }

    fun stageRemoveLocalSubtitle(subtitleId: Long): Pair<Long, Boolean>? {
        val vid = dbHelper.readableDatabase.rawQuery(
            "SELECT video_id FROM local_subtitles WHERE id = ?",
            arrayOf(subtitleId.toString()),
        ).use { c ->
            if (c.moveToFirst()) c.getLong(0) else null
        } ?: return null
        val wasActive = getVideo(vid)?.selectedSubtitleKey == "ext:$subtitleId"
        pendingDeletedSubtitles.add(subtitleId)
        if (wasActive) {
            updatePlaybackState(vid, selectedSubtitleKey = "")
        }
        return vid to wasActive
    }

    fun undoRemoveLocalSubtitle(subtitleId: Long, videoId: Long, restoreActive: Boolean) {
        pendingDeletedSubtitles.remove(subtitleId)
        if (restoreActive) {
            val cur = getVideo(videoId)
            if (cur != null && cur.selectedSubtitleKey.isBlank()) {
                updatePlaybackState(videoId, selectedSubtitleKey = "ext:$subtitleId")
            }
        }
    }

    fun commitRemoveLocalSubtitle(subtitleId: Long) {
        if (pendingDeletedSubtitles.remove(subtitleId)) {
            removeLocalSubtitle(subtitleId)
        }
    }

    fun removeLocalSubtitle(subtitleId: Long) {
        pendingDeletedSubtitles.remove(subtitleId)
        val path = dbHelper.readableDatabase.rawQuery(
            "SELECT file_path, video_id FROM local_subtitles WHERE id = ?",
            arrayOf(subtitleId.toString()),
        ).use { c ->
            if (c.moveToFirst()) c.getString(0) to c.getLong(1) else null
        }
        dbHelper.writableDatabase.delete("local_subtitles", "id = ?", arrayOf(subtitleId.toString()))
        if (path != null) {
            runCatching { File(path.first).delete() }
            runCatching { File(path.first + ".orig").delete() }
            val v = getVideo(path.second)
            if (v?.selectedSubtitleKey == "ext:$subtitleId") {
                updatePlaybackState(path.second, selectedSubtitleKey = "")
            }
        }
    }

    // ------------------------------------------------------------------
    // Bookmarks, Queue, Collections & Watch History
    // ------------------------------------------------------------------

    fun listBookmarks(videoId: Long): List<BookmarkItem> {
        if (videoId in pendingDeletedVideos) return emptyList()
        val out = mutableListOf<BookmarkItem>()
        dbHelper.readableDatabase.rawQuery(
            "SELECT id, video_id, position_sec, label, created_at_ms FROM video_bookmarks " +
                "WHERE video_id = ? ORDER BY position_sec ASC",
            arrayOf(videoId.toString()),
        ).use { c ->
            while (c.moveToNext()) {
                val bid = c.getLong(0)
                if (bid in pendingDeletedBookmarks) continue
                out.add(BookmarkItem(bid, c.getLong(1), c.getDouble(2), c.getString(3), c.getLong(4)))
            }
        }
        return out
    }

    fun addBookmark(videoId: Long, positionSec: Double, label: String): BookmarkItem {
        val now = System.currentTimeMillis()
        val cv = ContentValues().apply {
            put("video_id", videoId)
            put("position_sec", positionSec.coerceAtLeast(0.0))
            put("label", label.trim())
            put("created_at_ms", now)
        }
        val id = dbHelper.writableDatabase.insert("video_bookmarks", null, cv)
        return BookmarkItem(id, videoId, positionSec, label.trim(), now)
    }

    fun stageDeleteBookmark(bookmarkId: Long) {
        pendingDeletedBookmarks.add(bookmarkId)
    }

    fun undoDeleteBookmark(bookmarkId: Long) {
        pendingDeletedBookmarks.remove(bookmarkId)
    }

    fun commitDeleteBookmark(bookmarkId: Long) {
        if (pendingDeletedBookmarks.remove(bookmarkId)) {
            deleteBookmark(bookmarkId)
        }
    }

    fun deleteBookmark(bookmarkId: Long) {
        pendingDeletedBookmarks.remove(bookmarkId)
        dbHelper.writableDatabase.delete("video_bookmarks", "id = ?", arrayOf(bookmarkId.toString()))
    }

    fun listQueue(): List<VideoItem> {
        val ids = mutableListOf<Long>()
        dbHelper.readableDatabase.rawQuery("SELECT video_id FROM watch_queue ORDER BY sort_order ASC, added_at_ms ASC", null)
            .use { c -> while (c.moveToNext()) ids.add(c.getLong(0)) }
        return ids
            .filter { it !in pendingClearedQueueIds && it !in pendingDeletedVideos }
            .mapNotNull { getVideo(it) }
    }

    fun toggleQueue(videoId: Long): Boolean {
        if (pendingClearedQueueIds.remove(videoId)) {
            return true
        }
        val exists = dbHelper.readableDatabase.rawQuery(
            "SELECT 1 FROM watch_queue WHERE video_id = ?",
            arrayOf(videoId.toString()),
        ).use { it.moveToFirst() }
        return if (exists) {
            dbHelper.writableDatabase.delete("watch_queue", "video_id = ?", arrayOf(videoId.toString()))
            false
        } else {
            val now = System.currentTimeMillis()
            val cv = ContentValues().apply {
                put("video_id", videoId)
                put("sort_order", (now / 1000L).toInt())
                put("added_at_ms", now)
            }
            dbHelper.writableDatabase.insertWithOnConflict("watch_queue", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
            true
        }
    }

    fun stageClearQueue(): List<Long> {
        val currentIds = listQueue().map { it.id }
        pendingClearedQueueIds.addAll(currentIds)
        return currentIds
    }

    fun undoClearQueue(videoIds: Collection<Long> = emptyList()) {
        if (videoIds.isEmpty()) {
            pendingClearedQueueIds.clear()
        } else {
            pendingClearedQueueIds.removeAll(videoIds.toSet())
        }
    }

    fun commitClearQueue(videoIds: Collection<Long> = emptyList()) {
        val targets = if (videoIds.isEmpty()) {
            pendingClearedQueueIds.toList()
        } else {
            videoIds.filter { it in pendingClearedQueueIds }
        }
        val db = dbHelper.writableDatabase
        for (vid in targets) {
            pendingClearedQueueIds.remove(vid)
            db.delete("watch_queue", "video_id = ?", arrayOf(vid.toString()))
        }
    }

    fun clearQueue() {
        pendingClearedQueueIds.clear()
        dbHelper.writableDatabase.delete("watch_queue", null, null)
    }

    fun flushPendingDeletions() {
        if (pendingClearedQueueIds.isNotEmpty()) {
            commitClearQueue()
        }
        for (bid in pendingDeletedBookmarks.toList()) {
            commitDeleteBookmark(bid)
        }
        for (sid in pendingDeletedSubtitles.toList()) {
            commitRemoveLocalSubtitle(sid)
        }
        for (vid in pendingDeletedVideos.toList()) {
            commitDeleteVideo(vid)
        }
    }

    fun listCollections(): List<MediaCollection> {
        val cols = mutableListOf<Pair<Long, String>>()
        dbHelper.readableDatabase.rawQuery("SELECT id, name FROM collections ORDER BY name ASC", null)
            .use { c -> while (c.moveToNext()) cols.add(c.getLong(0) to c.getString(1)) }
        return cols.map { (cid, name) ->
            val vids = mutableListOf<Long>()
            dbHelper.readableDatabase.rawQuery(
                "SELECT video_id FROM collection_items WHERE collection_id = ? ORDER BY sort_order ASC",
                arrayOf(cid.toString()),
            ).use { c ->
                while (c.moveToNext()) {
                    val vid = c.getLong(0)
                    if (vid !in pendingDeletedVideos) vids.add(vid)
                }
            }
            MediaCollection(cid, name, vids)
        }
    }

    fun createCollection(name: String): Long? {
        val clean = name.trim()
        if (clean.isEmpty()) return null
        val cv = ContentValues().apply {
            put("name", clean)
            put("created_at_ms", System.currentTimeMillis())
        }
        val id = dbHelper.writableDatabase.insertWithOnConflict("collections", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
        return id.takeIf { it > 0 }
    }

    fun deleteCollection(collectionId: Long) {
        dbHelper.writableDatabase.delete("collections", "id = ?", arrayOf(collectionId.toString()))
    }

    fun toggleVideoInCollection(collectionId: Long, videoId: Long): Boolean {
        val exists = dbHelper.readableDatabase.rawQuery(
            "SELECT 1 FROM collection_items WHERE collection_id = ? AND video_id = ?",
            arrayOf(collectionId.toString(), videoId.toString()),
        ).use { it.moveToFirst() }
        return if (exists) {
            dbHelper.writableDatabase.delete(
                "collection_items",
                "collection_id = ? AND video_id = ?",
                arrayOf(collectionId.toString(), videoId.toString()),
            )
            false
        } else {
            val cv = ContentValues().apply {
                put("collection_id", collectionId)
                put("video_id", videoId)
                put("sort_order", (System.currentTimeMillis() / 1000L).toInt())
            }
            dbHelper.writableDatabase.insert("collection_items", null, cv)
            true
        }
    }

    fun recordWatchProgress(videoId: Long, positionSec: Double, deltaSeconds: Double) {
        if (deltaSeconds < 1.0) return
        val cv = ContentValues().apply {
            put("video_id", videoId)
            put("watched_seconds", deltaSeconds)
            put("position_sec", positionSec)
            put("timestamp_ms", System.currentTimeMillis())
        }
        dbHelper.writableDatabase.insert("watch_history", null, cv)
    }

    fun getProfileStats(): ProfileStats {
        val vids = listVideos()
        var totalSec = 0.0
        dbHelper.readableDatabase.rawQuery(
            "SELECT video_id, watched_seconds FROM watch_history",
            null,
        ).use { c ->
            while (c.moveToNext()) {
                val vid = c.getLong(0)
                if (vid !in pendingDeletedVideos) {
                    totalSec += c.getDouble(1)
                }
            }
        }
        return ProfileStats(
            totalVideos = vids.size,
            completedCount = vids.count { it.isCompleted },
            inProgressCount = vids.count { it.playbackPositionSec > 1.0 && !it.isCompleted },
            favoritesCount = vids.count { it.isFavorite },
            totalWatchedHours = totalSec / 3600.0,
        )
    }

    fun listRecentHistory(limit: Int = 30): List<WatchHistoryEntry> {
        val out = mutableListOf<WatchHistoryEntry>()
        dbHelper.readableDatabase.rawQuery(
            "SELECT h.id, h.video_id, v.display_title, h.watched_seconds, h.position_sec, h.timestamp_ms " +
                "FROM watch_history h JOIN videos v ON v.id = h.video_id " +
                "ORDER BY h.timestamp_ms DESC LIMIT ?",
            arrayOf(limit.toString()),
        ).use { c ->
            while (c.moveToNext()) {
                val vid = c.getLong(1)
                if (vid in pendingDeletedVideos) continue
                out.add(
                    WatchHistoryEntry(
                        id = c.getLong(0),
                        videoId = vid,
                        videoTitle = c.getString(2),
                        watchedSeconds = c.getDouble(3),
                        positionSec = c.getDouble(4),
                        timestampMs = c.getLong(5),
                    ),
                )
            }
        }
        return out
    }

    // ------------------------------------------------------------------
    // App Settings & Subtitle Style
    // ------------------------------------------------------------------

    fun getUiLanguage(): String = getSettingString("ui_language", "ru")
    fun setUiLanguage(lang: String) = setSettingString("ui_language", if (lang == "en") "en" else "ru")

    fun getNightMode(): Boolean = getSettingString("night_mode", "false") == "true"
    fun setNightMode(enabled: Boolean) = setSettingString("night_mode", enabled.toString())

    fun getBackgroundAudio(): Boolean = getSettingString("background_audio", "true") != "false"
    fun setBackgroundAudio(enabled: Boolean) = setSettingString("background_audio", enabled.toString())

    fun getSubtitleStyle(): SubtitleStyle {
        val raw = getSettingString("subtitle_style", "")
        if (raw.isBlank()) return SubtitleStyle()
        return runCatching {
            val o = JSONObject(raw)
            SubtitleStyle(
                fontSizeSp = o.optInt("fontSizeSp", 24),
                textColorHex = o.optString("textColorHex", "#F2F0EC"),
                backOpacityPct = o.optInt("backOpacityPct", 25),
                bottomMarginPct = o.optInt("bottomMarginPct", 6),
                delaySec = o.optDouble("delaySec", 0.0),
                speed = o.optDouble("speed", 1.0),
            ).clamped()
        }.getOrDefault(SubtitleStyle())
    }

    fun saveSubtitleStyle(style: SubtitleStyle) {
        val c = style.clamped()
        val o = JSONObject().apply {
            put("fontSizeSp", c.fontSizeSp)
            put("textColorHex", c.textColorHex)
            put("backOpacityPct", c.backOpacityPct)
            put("bottomMarginPct", c.bottomMarginPct)
            put("delaySec", c.delaySec)
            put("speed", c.speed)
        }
        setSettingString("subtitle_style", o.toString())
    }

    private fun getSeriesSkipIntro(seriesName: String): Int {
        dbHelper.readableDatabase.rawQuery(
            "SELECT skip_intro_sec FROM series_preferences WHERE LOWER(series_name) = LOWER(?)",
            arrayOf(seriesName),
        ).use { c -> return if (c.moveToFirst()) c.getInt(0) else 85 }
    }

    private fun setSeriesSkipIntro(seriesName: String, sec: Int) {
        val cv = ContentValues().apply {
            put("series_name", seriesName)
            put("skip_intro_sec", sec)
        }
        dbHelper.writableDatabase.insertWithOnConflict("series_preferences", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    private fun getSettingString(key: String, default: String): String {
        dbHelper.readableDatabase.rawQuery("SELECT value_json FROM app_settings WHERE key = ?", arrayOf(key)).use { c ->
            return if (c.moveToFirst()) c.getString(0) else default
        }
    }

    private fun setSettingString(key: String, value: String) {
        val cv = ContentValues().apply {
            put("key", key)
            put("value_json", value)
        }
        dbHelper.writableDatabase.insertWithOnConflict("app_settings", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    private data class ProbeData(
        val durationSec: Double,
        val width: Int,
        val height: Int,
        val fps: Double,
        val sizeBytes: Long,
        val thumbPath: String,
    )

    private fun queryDisplayNameAndSize(uri: Uri, overrideName: String?): Pair<String, Long> {
        var name = overrideName.orEmpty()
        var size = 0L
        runCatching {
            appContext.contentResolver.query(uri, null, null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val nIdx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    val sIdx = c.getColumnIndex(OpenableColumns.SIZE)
                    if (name.isBlank() && nIdx >= 0 && !c.isNull(nIdx)) name = c.getString(nIdx)
                    if (sIdx >= 0 && !c.isNull(sIdx)) size = c.getLong(sIdx)
                }
            }
        }
        if (name.isBlank()) {
            name = uri.lastPathSegment?.substringAfterLast('/')?.substringAfterLast(':') ?: "video.mp4"
        }
        return name to size
    }

    private fun probeVideoUri(uri: Uri): ProbeData {
        val mmr = MediaMetadataRetriever()
        return try {
            mmr.setDataSource(appContext, uri)
            val durMs = mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
            val w = mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: 0
            val h = mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull() ?: 0
            val fps = mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_CAPTURE_FRAMERATE)?.toDoubleOrNull() ?: 0.0

            var thumbPath = ""
            runCatching {
                val sampleUs = if (durMs > 20_000L) (durMs * 150L) else 1_000_000L
                val bmp = mmr.getFrameAtTime(sampleUs, MediaMetadataRetriever.OPTION_CLOSEST_SYNC)
                if (bmp != null) {
                    val scaled = Bitmap.createScaledBitmap(bmp, 480, (480 * 9 / 16).coerceAtLeast(180), true)
                    val out = File(thumbnailsDir, "thumb_${uri.toString().hashCode().toUInt()}.jpg")
                    FileOutputStream(out).use { fos -> scaled.compress(Bitmap.CompressFormat.JPEG, 82, fos) }
                    if (scaled !== bmp) scaled.recycle()
                    bmp.recycle()
                    thumbPath = out.absolutePath
                }
            }
            ProbeData(durMs / 1000.0, w, h, fps, 0L, thumbPath)
        } catch (_: Throwable) {
            ProbeData(0.0, 0, 0, 0.0, 0L, "")
        } finally {
            runCatching { mmr.release() }
        }
    }

    private fun rowToVideo(c: Cursor): VideoItem {
        fun idx(col: String) = c.getColumnIndexOrThrow(col)
        val sIdx = idx("season_number")
        val eIdx = idx("episode_number")
        val rIdx = idx("user_rating")
        return VideoItem(
            id = c.getLong(idx("id")),
            uriString = c.getString(idx("uri_string")),
            fileName = c.getString(idx("file_name")),
            displayTitle = c.getString(idx("display_title")),
            mediaType = c.getString(idx("media_type")),
            seriesName = c.getString(idx("series_name")),
            seasonNumber = if (c.isNull(sIdx)) null else c.getInt(sIdx),
            episodeNumber = if (c.isNull(eIdx)) null else c.getInt(eIdx),
            durationSec = c.getDouble(idx("duration_sec")),
            fileSizeBytes = c.getLong(idx("file_size_bytes")),
            width = c.getInt(idx("width")),
            height = c.getInt(idx("height")),
            fps = c.getDouble(idx("fps")),
            container = c.getString(idx("container")),
            thumbnailPath = c.getString(idx("thumbnail_path")),
            playbackPositionSec = c.getDouble(idx("playback_position_sec")),
            isCompleted = c.getInt(idx("is_completed")) != 0,
            playbackSpeed = c.getDouble(idx("playback_speed")).toFloat(),
            selectedAudioIndex = c.getInt(idx("selected_audio_index")),
            selectedSubtitleKey = c.getString(idx("selected_subtitle_key")),
            isFavorite = c.getInt(idx("is_favorite")) != 0,
            userRating = if (c.isNull(rIdx)) null else c.getInt(rIdx),
            userNote = c.getString(idx("user_note")),
            skipIntroSec = c.getInt(idx("skip_intro_sec")),
            hideFromContinue = c.getInt(idx("hide_from_continue")) != 0,
            dateAddedMs = c.getLong(idx("date_added_ms")),
            lastWatchedMs = c.getLong(idx("last_watched_ms")),
        )
    }
}
