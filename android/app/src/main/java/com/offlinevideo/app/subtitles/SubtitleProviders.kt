package com.offlinevideo.app.subtitles

import android.content.ContentResolver
import android.net.Uri
import com.offlinevideo.app.core.FilenameParser
import com.offlinevideo.app.model.ImdbMatch
import com.offlinevideo.app.model.SubtitleCandidate
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream
import java.net.URLEncoder
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.math.abs
import kotlin.math.min

object SubtitleProviders {

    private const val OPENSUBTITLES_UA = "TemporaryUserAgent"
    private const val DEFAULT_UA = "OfflineVideo/1.2"
    private const val HASH_CHUNK = 65536

    // English first, plus common non-Russian languages matching desktop (Russian excluded per user preference)
    val DESIRED_SUBTITLE_LANGUAGES = listOf(
        "en" to mapOf("ru" to "Английский", "en" to "English"),
        "es" to mapOf("ru" to "Испанский", "en" to "Spanish"),
        "de" to mapOf("ru" to "Немецкий", "en" to "German"),
        "fr" to mapOf("ru" to "Французский", "en" to "French"),
    )

    private val ISO_2B = mapOf(
        "en" to "eng", "eng" to "eng",
        "es" to "spa", "spa" to "spa",
        "de" to "ger", "deu" to "ger", "ger" to "ger",
        "fr" to "fre", "fra" to "fre", "fre" to "fre",
        "it" to "ita", "ita" to "ita",
    )

    private val SERIES_KINDS = setOf("tv series", "tv mini series", "tv short")
    private val MOVIE_KINDS = setOf("feature", "tv movie", "video", "short", "tv special")
    private val STOPWORDS = setOf("the", "a", "an", "of", "and", "in", "on", "at", "to", "for", "series", "season", "episode")
    private val WORD_RE = Regex("""[a-z0-9а-яё]+""", RegexOption.IGNORE_CASE)

    private val client: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(14, TimeUnit.SECONDS)
            .readTimeout(18, TimeUnit.SECONDS)
            .followRedirects(true)
            .build()
    }

    fun languageDisplayName(code: String, uiLang: String): String {
        val norm = normalizeLanguageCode(code)
        val entry = DESIRED_SUBTITLE_LANGUAGES.firstOrNull { it.first == norm }
        return entry?.second?.get(uiLang) ?: norm.uppercase(Locale.ROOT)
    }

    fun normalizeLanguageCode(raw: String): String {
        return when (raw.trim().lowercase(Locale.ROOT)) {
            "en", "eng", "english" -> "en"
            "es", "spa", "spanish" -> "es"
            "de", "deu", "ger", "german" -> "de"
            "fr", "fra", "fre", "french" -> "fr"
            "it", "ita", "italian" -> "it"
            else -> raw.trim().lowercase(Locale.ROOT).take(2).ifEmpty { "en" }
        }
    }

    fun computeOpenSubtitlesHash(resolver: ContentResolver, uri: Uri): Pair<String, Long>? {
        return try {
            resolver.openFileDescriptor(uri, "r")?.use { pfd ->
                val size = pfd.statSize
                if (size < HASH_CHUNK * 2L) return null
                FileInputStream(pfd.fileDescriptor).channel.use { ch ->
                    var total = size
                    val head = ByteBuffer.allocate(HASH_CHUNK).order(ByteOrder.LITTLE_ENDIAN)
                    var read = 0
                    while (read < HASH_CHUNK) {
                        val n = ch.read(head, read.toLong())
                        if (n <= 0) return null
                        read += n
                    }
                    head.flip()
                    val headLongs = head.asLongBuffer()
                    while (headLongs.hasRemaining()) {
                        total += headLongs.get()
                    }

                    val tail = ByteBuffer.allocate(HASH_CHUNK).order(ByteOrder.LITTLE_ENDIAN)
                    read = 0
                    val tailStart = size - HASH_CHUNK
                    while (read < HASH_CHUNK) {
                        val n = ch.read(tail, tailStart + read)
                        if (n <= 0) return null
                        read += n
                    }
                    tail.flip()
                    val tailLongs = tail.asLongBuffer()
                    while (tailLongs.hasRemaining()) {
                        total += tailLongs.get()
                    }
                    java.lang.Long.toUnsignedString(total, 16).padStart(16, '0') to size
                }
            }
        } catch (_: Throwable) {
            null
        }
    }

    fun resolveImdbCandidates(
        title: String,
        mediaType: String,
        year: Int? = null,
        limit: Int = 5,
    ): List<ImdbMatch> {
        val clean = title.trim()
        if (clean.isEmpty()) return emptyList()
        val enc = URLEncoder.encode(clean, "UTF-8").replace("+", "%20")
        val url = "https://v3.sg.media-imdb.com/suggestion/x/$enc.json"
        val body = getString(url, DEFAULT_UA) ?: return emptyList()
        val json = runCatching { JSONObject(body) }.getOrNull() ?: return emptyList()
        val arr = json.optJSONArray("d") ?: return emptyList()

        val allowed = if (mediaType == "series") SERIES_KINDS else MOVIE_KINDS
        val normQuery = clean.lowercase(Locale.ROOT)
        val scored = mutableListOf<Pair<Double, ImdbMatch>>()

        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val ttId = obj.optString("id").trim()
            if (!ttId.startsWith("tt") || ttId.drop(2).any { !it.isDigit() }) continue
            val kind = obj.optString("q").trim()
            if (kind.isNotEmpty() && kind.lowercase(Locale.ROOT) !in allowed) continue
            val imdbNum = ttId.drop(2).trimStart('0').ifEmpty { "0" }
            val entryTitle = obj.optString("l").trim()
            val entryYear = if (obj.has("y")) obj.optInt("y", 0).takeIf { it > 0 } else null

            var score = 0.0
            val el = entryTitle.lowercase(Locale.ROOT)
            when {
                el == normQuery -> score += 100.0
                el.startsWith(normQuery) -> score += 50.0
                normQuery in el -> score += 20.0
            }
            if (year != null && entryYear != null) {
                if (year == entryYear) score += 40.0 else if (abs(year - entryYear) <= 1) score += 10.0
            }
            val rank = obj.optDouble("rank", -1.0)
            score += if (rank > 0) min(15.0, 5000.0 / (rank + 100.0)) else (10.0 - i).coerceAtLeast(0.0)
            scored.add(score to ImdbMatch(ttId, imdbNum, entryTitle, kind, entryYear))
        }
        return scored.sortedByDescending { it.first }.take(limit).map { it.second }
    }

    fun searchSubtitles(
        queryTitle: String,
        mediaType: String,
        season: Int?,
        episode: Int?,
        languages: List<String>,
        uiLang: String,
        osHashPair: Pair<String, Long>? = null,
        selectedImdbId: String = "",
        videoFileName: String = "",
        videoFps: Double = 0.0,
    ): Pair<List<SubtitleCandidate>, List<ImdbMatch>> {
        val cleanTitle = queryTitle.trim()
        val langs = languages.map { normalizeLanguageCode(it) }.distinct().ifEmpty { listOf("en") }
        val imdbList = resolveImdbCandidates(cleanTitle, mediaType)
        val orderedImdb = if (selectedImdbId.startsWith("tt")) {
            val num = selectedImdbId.drop(2).trimStart('0').ifEmpty { "0" }
            listOf(ImdbMatch(selectedImdbId, num, cleanTitle, "", null)) +
                imdbList.filter { it.ttId != selectedImdbId }
        } else {
            imdbList
        }

        val all = mutableListOf<SubtitleCandidate>()
        all += searchOpenSubtitles(cleanTitle, langs, orderedImdb, mediaType, season, episode, osHashPair, selectedImdbId.isNotBlank(), uiLang)
        all += searchStremio(cleanTitle, langs.toSet(), orderedImdb, mediaType, season, episode, uiLang)
        if (mediaType == "series" && season != null && episode != null) {
            all += searchGestdown(cleanTitle, langs, season, episode, uiLang)
        }

        val ranked = all
            .distinctBy { it.downloadUrl }
            .map { scoreCandidate(it, cleanTitle, mediaType, season, episode, orderedImdb.firstOrNull()?.ttId.orEmpty(), videoFileName, videoFps) }
            .sortedWith(
                compareByDescending<SubtitleCandidate> { it.matchScore }
                    .thenByDescending { if (it.fileFormat == "srt") 1 else 0 }
                    .thenByDescending { it.rating },
            )
        return ranked.take(40) to imdbList
    }

    fun fetchSubtitleBytes(url: String): ByteArray {
        val ua = if ("opensubtitles.org" in url) OPENSUBTITLES_UA else DEFAULT_UA
        val req = Request.Builder().url(url).header("User-Agent", ua).build()
        client.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
            return resp.body?.bytes() ?: throw IllegalStateException("Empty subtitle body")
        }
    }

    private fun searchOpenSubtitles(
        cleanTitle: String,
        langs: List<String>,
        orderedImdb: List<ImdbMatch>,
        mediaType: String,
        season: Int?,
        episode: Int?,
        osHashPair: Pair<String, Long>?,
        hasExplicitImdb: Boolean,
        uiLang: String,
    ): List<SubtitleCandidate> {
        val out = mutableListOf<SubtitleCandidate>()
        for (lang in langs) {
            val lang2b = ISO_2B[lang] ?: continue
            val hits = mutableListOf<SubtitleCandidate>()

            if (osHashPair != null) {
                val (hash, size) = osHashPair
                val url = "https://rest.opensubtitles.org/search/moviebytesize-$size/moviehash-$hash/sublanguageid-$lang2b"
                getString(url, OPENSUBTITLES_UA)?.let { body ->
                    hits += parseOpenSubtitlesArray(body, lang, cleanTitle, uiLang, forceHash = true)
                }
            }

            val maxImdb = if (hasExplicitImdb) 1 else 3
            for (imdb in orderedImdb.take(maxImdb)) {
                val url = if (mediaType == "series" && season != null && episode != null) {
                    "https://rest.opensubtitles.org/search/episode-$episode/imdbid-${imdb.imdbNum}/season-$season/sublanguageid-$lang2b"
                } else {
                    "https://rest.opensubtitles.org/search/imdbid-${imdb.imdbNum}/sublanguageid-$lang2b"
                }
                val body = getString(url, OPENSUBTITLES_UA) ?: continue
                val parsed = parseOpenSubtitlesArray(body, lang, cleanTitle, uiLang, forceHash = false)
                    .filter { matchesTarget(it, cleanTitle, mediaType, season, episode, requireOverlap = false) }
                    .map { it.copy(imdbId = imdb.ttId) }
                if (parsed.isNotEmpty()) {
                    hits += parsed
                    break
                }
            }

            if (hits.isEmpty() && cleanTitle.isNotEmpty() && !hasExplicitImdb) {
                val enc = URLEncoder.encode(cleanTitle, "UTF-8").replace("+", "%20")
                val url = if (mediaType == "series" && season != null && episode != null) {
                    "https://rest.opensubtitles.org/search/episode-$episode/query-$enc/season-$season/sublanguageid-$lang2b"
                } else {
                    "https://rest.opensubtitles.org/search/query-$enc/sublanguageid-$lang2b"
                }
                getString(url, OPENSUBTITLES_UA)?.let { body ->
                    hits += parseOpenSubtitlesArray(body, lang, cleanTitle, uiLang, forceHash = false)
                        .filter { matchesTarget(it, cleanTitle, mediaType, season, episode, requireOverlap = true) }
                }
            }
            out += hits
        }
        return out
    }

    private fun parseOpenSubtitlesArray(
        rawJson: String,
        fallbackLang: String,
        fallbackTitle: String,
        uiLang: String,
        forceHash: Boolean,
    ): List<SubtitleCandidate> {
        val arr = runCatching { JSONArray(rawJson) }.getOrNull() ?: return emptyList()
        val list = mutableListOf<SubtitleCandidate>()
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            val bad = item.optString("SubBad", "0").trim()
            if (bad !in listOf("", "0", "false", "False")) continue
            val dl = item.optString("SubDownloadLink").trim()
            if (dl.isEmpty()) continue
            val lang = normalizeLanguageCode(item.optString("ISO639").ifBlank { fallbackLang })
            val fmt = item.optString("SubFormat", "srt").trim().lowercase(Locale.ROOT).trimStart('.')
            val title = item.optString("MovieName")
                .ifBlank { item.optString("MovieReleaseName") }
                .ifBlank { item.optString("SubFileName") }
                .ifBlank { fallbackTitle }
                .trim()
            val rel = item.optString("MovieReleaseName").ifBlank { item.optString("SubFileName") }.trim()
            val rating = item.optString("SubRating").toDoubleOrNull() ?: 0.0
            val s = item.optString("SeriesSeason").toIntOrNull()?.takeIf { it > 0 }
            val e = item.optString("SeriesEpisode").toIntOrNull()?.takeIf { it > 0 }
            val sePair = if (s != null && e != null) (s to e) else extractSe(rel) ?: extractSe(title)
            val fps = item.optString("MovieFPS").toDoubleOrNull()?.takeIf { it > 0.0 }
            val hashMatched = forceHash || item.optString("MatchedBy").equals("moviehash", ignoreCase = true)

            list.add(
                SubtitleCandidate(
                    provider = "opensubtitles",
                    languageCode = lang,
                    languageLabel = languageDisplayName(lang, uiLang),
                    title = title,
                    downloadUrl = dl,
                    fileFormat = if (".$fmt" in SubtitleStorage.SUPPORTED_SUBTITLE_EXTS) fmt else "srt",
                    releaseInfo = rel,
                    rating = rating,
                    matchedSeason = sePair?.first,
                    matchedEpisode = sePair?.second,
                    fps = fps,
                    hashMatched = hashMatched,
                ),
            )
        }
        return list
    }

    private fun searchStremio(
        cleanTitle: String,
        targetLangs: Set<String>,
        orderedImdb: List<ImdbMatch>,
        mediaType: String,
        season: Int?,
        episode: Int?,
        uiLang: String,
    ): List<SubtitleCandidate> {
        val isSeries = mediaType == "series" && season != null && episode != null
        for (imdb in orderedImdb.take(2)) {
            val url = if (isSeries) {
                "https://opensubtitles-v3.strem.io/subtitles/series/${imdb.ttId}:$season:$episode.json"
            } else {
                "https://opensubtitles-v3.strem.io/subtitles/movie/${imdb.ttId}.json"
            }
            val body = getString(url, DEFAULT_UA) ?: continue
            val arr = runCatching { JSONObject(body).optJSONArray("subtitles") }.getOrNull() ?: continue
            val hits = mutableListOf<SubtitleCandidate>()
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val dl = obj.optString("url").trim()
                if (dl.isEmpty()) continue
                val lang = normalizeLanguageCode(obj.optString("lang"))
                if (lang !in targetLangs) continue
                hits.add(
                    SubtitleCandidate(
                        provider = "stremio",
                        languageCode = lang,
                        languageLabel = languageDisplayName(lang, uiLang),
                        title = imdb.title.ifBlank { cleanTitle },
                        downloadUrl = dl,
                        fileFormat = "srt",
                        releaseInfo = obj.optString("id"),
                        imdbId = imdb.ttId,
                        matchedSeason = if (isSeries) season else null,
                        matchedEpisode = if (isSeries) episode else null,
                    ),
                )
            }
            if (hits.isNotEmpty()) return hits
        }
        return emptyList()
    }

    private fun searchGestdown(
        cleanTitle: String,
        langs: List<String>,
        season: Int,
        episode: Int,
        uiLang: String,
    ): List<SubtitleCandidate> {
        if (cleanTitle.isEmpty()) return emptyList()
        val enc = URLEncoder.encode(cleanTitle, "UTF-8").replace("+", "%20")
        val showsBody = getString("https://api.gestdown.info/shows/search/$enc", DEFAULT_UA) ?: return emptyList()
        val shows = runCatching { JSONObject(showsBody).optJSONArray("shows") }.getOrNull() ?: return emptyList()
        var bestId = ""
        var bestName = cleanTitle
        var bestOverlap = -1.0
        for (i in 0 until shows.length()) {
            val sh = shows.optJSONObject(i) ?: continue
            val name = sh.optString("name").trim()
            val ov = titleOverlap(cleanTitle, name) + if (name.equals(cleanTitle, ignoreCase = true)) 2.0 else 0.0
            if (ov > bestOverlap) {
                bestOverlap = ov
                bestId = sh.optString("id")
                bestName = name
            }
        }
        if (bestId.isEmpty() || titleOverlap(cleanTitle, bestName) < 0.5) return emptyList()

        val out = mutableListOf<SubtitleCandidate>()
        for (lang in langs) {
            val url = "https://api.gestdown.info/subtitles/get/$bestId/$season/$episode/$lang"
            val body = getString(url, DEFAULT_UA) ?: continue
            val subs = runCatching { JSONObject(body).optJSONArray("matchingSubtitles") }.getOrNull() ?: continue
            for (i in 0 until subs.length()) {
                val sub = subs.optJSONObject(i) ?: continue
                val subId = sub.optString("subtitleId").trim()
                val dlPath = sub.optString("downloadUri").trim()
                val dl = when {
                    dlPath.startsWith("http") -> dlPath
                    dlPath.isNotEmpty() -> "https://api.gestdown.info$dlPath"
                    subId.isNotEmpty() -> "https://api.gestdown.info/subtitles/download/$subId"
                    else -> continue
                }
                out.add(
                    SubtitleCandidate(
                        provider = "gestdown",
                        languageCode = lang,
                        languageLabel = languageDisplayName(lang, uiLang),
                        title = String.format(Locale.US, "%s S%02dE%02d", bestName, season, episode),
                        downloadUrl = dl,
                        fileFormat = "srt",
                        releaseInfo = sub.optString("version"),
                        matchedSeason = season,
                        matchedEpisode = episode,
                    ),
                )
            }
        }
        return out
    }

    private fun scoreCandidate(
        c: SubtitleCandidate,
        cleanTitle: String,
        mediaType: String,
        season: Int?,
        episode: Int?,
        topImdb: String,
        videoFileName: String,
        videoFps: Double,
    ): SubtitleCandidate {
        var score = 45
        if (c.hashMatched) score += 45
        if (topImdb.isNotEmpty() && c.imdbId == topImdb) score += 18
        if (mediaType == "series" && season != null && episode != null) {
            if (c.matchedSeason == season && c.matchedEpisode == episode) score += 18
        }
        score += (titleOverlap(cleanTitle, c.title) * 10.0).toInt()
        if (c.fileFormat == "srt") score += 4
        if (videoFps > 1.0 && c.fps != null && abs(videoFps - c.fps) < 0.06) score += 6
        val vLow = videoFileName.lowercase(Locale.ROOT)
        val rLow = c.releaseInfo.lowercase(Locale.ROOT)
        for (tok in listOf("web-dl", "webdl", "webrip", "bluray", "hdtv", "1080p", "720p")) {
            if (tok in vLow && tok in rLow) score += 5
        }
        return c.copy(matchScore = score.coerceIn(1, 100))
    }

    private fun matchesTarget(
        c: SubtitleCandidate,
        cleanTitle: String,
        mediaType: String,
        season: Int?,
        episode: Int?,
        requireOverlap: Boolean,
    ): Boolean {
        if (c.hashMatched) return true
        if (mediaType == "series" && season != null && episode != null) {
            if (c.matchedSeason != null && c.matchedEpisode != null &&
                (c.matchedSeason != season || c.matchedEpisode != episode)
            ) {
                return false
            }
            val relSe = extractSe(c.releaseInfo)
            if (relSe != null && relSe != (season to episode)) return false
            if (requireOverlap) {
                val ov = maxOf(titleOverlap(cleanTitle, c.title), titleOverlap(cleanTitle, c.releaseInfo))
                if (ov < 0.55) return false
            }
        } else if (requireOverlap) {
            val ov = maxOf(titleOverlap(cleanTitle, c.title), titleOverlap(cleanTitle, c.releaseInfo))
            if (ov < 0.5) return false
        }
        return true
    }

    private fun extractSe(text: String): Pair<Int, Int>? {
        if (text.isBlank()) return null
        val p = FilenameParser.parseSearchQuery(text)
        return if (p.mediaType == "series" && p.seasonNumber != null && p.episodeNumber != null) {
            p.seasonNumber to p.episodeNumber
        } else {
            null
        }
    }

    private fun titleOverlap(query: String, candidate: String): Double {
        val qt = WORD_RE.findAll(query).map { it.value.lowercase(Locale.ROOT) }
            .filter { it !in STOPWORDS && (it.length > 1 || it.all(Char::isDigit)) }.toSet()
        val ct = WORD_RE.findAll(candidate).map { it.value.lowercase(Locale.ROOT) }
            .filter { it !in STOPWORDS && (it.length > 1 || it.all(Char::isDigit)) }.toSet()
        if (qt.isEmpty()) return if (query.isNotBlank() && candidate.contains(query, ignoreCase = true)) 1.0 else 0.0
        if (ct.isEmpty()) return 0.0
        return qt.intersect(ct).size.toDouble() / qt.size.toDouble()
    }

    private fun getString(url: String, ua: String): String? {
        return try {
            val req = Request.Builder()
                .url(url)
                .header("User-Agent", ua)
                .header("Accept", "application/json")
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) null else resp.body?.string()
            }
        } catch (_: Throwable) {
            null
        }
    }
}
