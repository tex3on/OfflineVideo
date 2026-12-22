package com.offlinevideo.app.model

data class ParsedFilename(
    val displayTitle: String,
    val mediaType: String = "movie", // "movie" | "series"
    val seriesName: String = "",
    val seasonNumber: Int? = null,
    val episodeNumber: Int? = null,
    val year: Int? = null,
)

data class SubtitleStyle(
    val fontSizeSp: Int = 24,            // 16..44
    val textColorHex: String = "#F2F0EC", // #F2F0EC | #F4D06F | #B8BEC8
    val backOpacityPct: Int = 25,        // 0..100
    val bottomMarginPct: Int = 6,        // 2..30
    val delaySec: Double = 0.0,          // -300..+300
    val speed: Double = 1.0,             // 0.80..1.25
) {
    fun clamped(): SubtitleStyle = copy(
        fontSizeSp = fontSizeSp.coerceIn(16, 44),
        textColorHex = textColorHex.ifBlank { "#F2F0EC" },
        backOpacityPct = backOpacityPct.coerceIn(0, 100),
        bottomMarginPct = bottomMarginPct.coerceIn(2, 30),
        delaySec = delaySec.coerceIn(-300.0, 300.0),
        speed = speed.coerceIn(0.80, 1.25),
    )
}

data class VideoItem(
    val id: Long,
    val uriString: String,
    val fileName: String,
    val displayTitle: String,
    val mediaType: String = "movie",
    val seriesName: String = "",
    val seasonNumber: Int? = null,
    val episodeNumber: Int? = null,
    val durationSec: Double = 0.0,
    val fileSizeBytes: Long = 0L,
    val width: Int = 0,
    val height: Int = 0,
    val fps: Double = 0.0,
    val container: String = "MP4",
    val thumbnailPath: String = "",
    val playbackPositionSec: Double = 0.0,
    val isCompleted: Boolean = false,
    val playbackSpeed: Float = 1.0f,
    val selectedAudioIndex: Int = -1,
    val selectedSubtitleKey: String = "", // "" | "emb:<idx>" | "ext:<subId>"
    val isFavorite: Boolean = false,
    val userRating: Int? = null,
    val userNote: String = "",
    val skipIntroSec: Int = 85,
    val hideFromContinue: Boolean = false,
    val dateAddedMs: Long = 0L,
    val lastWatchedMs: Long = 0L,
) {
    val progressFraction: Float
        get() = if (durationSec > 1.0) {
            (playbackPositionSec / durationSec).toFloat().coerceIn(0f, 1f)
        } else {
            0f
        }
}

data class LocalSubtitle(
    val id: Long,
    val videoId: Long,
    val languageCode: String,
    val languageLabel: String,
    val title: String,
    val filePath: String,
    val sourceProvider: String,
    val createdAtMs: Long,
)

data class SubtitleCandidate(
    val provider: String,
    val languageCode: String,
    val languageLabel: String,
    val title: String,
    val downloadUrl: String,
    val fileFormat: String = "srt",
    val releaseInfo: String = "",
    val rating: Double = 0.0,
    val imdbId: String = "",
    val matchedSeason: Int? = null,
    val matchedEpisode: Int? = null,
    val fps: Double? = null,
    val hashMatched: Boolean = false,
    val matchScore: Int = 0,
)

data class ImdbMatch(
    val ttId: String,
    val imdbNum: String,
    val title: String,
    val kind: String,
    val year: Int?,
)

data class BookmarkItem(
    val id: Long,
    val videoId: Long,
    val positionSec: Double,
    val label: String,
    val createdAtMs: Long,
)

data class MediaCollection(
    val id: Long,
    val name: String,
    val itemIds: List<Long>,
)

data class WatchedFolder(
    val id: Long,
    val treeUriString: String,
    val displayName: String,
    val autoScan: Boolean = true,
    val lastScannedMs: Long = 0L,
)

data class WatchHistoryEntry(
    val id: Long,
    val videoId: Long,
    val videoTitle: String,
    val watchedSeconds: Double,
    val positionSec: Double,
    val timestampMs: Long,
)

data class ProfileStats(
    val totalVideos: Int,
    val completedCount: Int,
    val inProgressCount: Int,
    val favoritesCount: Int,
    val totalWatchedHours: Double,
)
