package com.offlinevideo.app.core

import com.offlinevideo.app.model.ParsedFilename
import java.util.Locale

object FilenameParser {

    val SUPPORTED_VIDEO_EXTS = setOf(".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts")

    private val SEASON_EP_PATTERNS = listOf(
        Regex("""(?i)(?:^|[\s._\-\[\(])s(\d{1,2})[\s._\-]*e(\d{1,3})(?:[\s._\-]*e\d{1,3})?(?=$|[\s._\-\]\)])"""),
        Regex("""(?i)(?:^|[\s._\-\[\(])(\d{1,2})x(\d{1,3})(?=$|[\s._\-\]\)])"""),
        Regex("""(?i)(?:^|[\s._\-\[\(])season[\s._\-]*(\d{1,2})[\s._\-,]*(?:episode|ep)[\s._\-]*(\d{1,3})(?=$|[\s._\-\]\)])"""),
        Regex("""(?iu)(?:^|[\s._\-\[\(])сезон[\s._\-]*(\d{1,2})[\s._\-,]*(?:серия|эпизод)[\s._\-]*(\d{1,3})(?=$|[\s._\-\]\)])"""),
        Regex("""(?iu)(?:^|[\s._\-\[\(])(\d{1,2})[\s._\-]*сезон[\s._\-,]*(\d{1,3})[\s._\-]*(?:серия|эпизод)(?=$|[\s._\-\]\)])"""),
    )

    private val YEAR_PATTERN = Regex("""(?:^|[\s._\-\(\[])((?:19[2-9]\d|20[0-4]\d))(?=$|[\s._\-\)\]])""")

    private val NOISE_REGEX = Regex(
        """(?iu)(?:^|[\s._\-\[\(])(""" +
            """2160p|1080p|1080i|720p|576p|480p|4k|8k|uhd|fhd|qhd|""" +
            """blu[\s._\-]?ray|bd[\s._\-]?rip|br[\s._\-]?rip|bdremux|remux|""" +
            """web[\s._\-]?dl|webdl|web[\s._\-]?rip|webrip|hd[\s._\-]?rip|dvd[\s._\-]?rip|""" +
            """hdtv|tvrip|satrip|camrip|hdcam|telesync|""" +
            """x264|x265|h[\s._]?264|h[\s._]?265|hevc|avc|av1|vp9|xvid|divx|mpeg2|""" +
            """aac|ac3|eac3|e[\s._\-]?ac3|ddp(?:5\.1|7\.1|2\.0)?|dd(?:5\.1|2\.0)?|""" +
            """dts(?:[\s._\-]?hd(?:[\s._\-]?ma)?)?|truehd|atmos|flac|mp3|opus|lpcm|""" +
            """10bit|8bit|hdr10\+?|hdr|dolby[\s._\-]?vision|dovi|sdr|""" +
            """rus|eng|jpn|kor|fra|fre|ger|deu|spa|ita|ukr|sub|subs|dub|multi|dual|""" +
            """repack|proper|extended|unrated|directors[\s._\-]?cut|theatrical|remastered|""" +
            """criterion|amzn|nf|netflix|dsnp|hmax|atvp|itunes|lostfilm|novafilm|baibako|""" +
            """hdrezka|newstudio|coldfilm|jaskier|alexfilm|anilibria|anidub""" +
            """)(?=$|[\s._\-\)\]])""",
    )

    private val BRACKET_BLOCK_RE = Regex("""\[[^\]]*\]|\([^)]*\)""")
    private val LEADING_SERIES_TAG_RE = Regex("""^(?iu)(?:\((?:series|сериал)\)|\[(?:series|сериал)\])\s*""")
    private val MULTI_SPACE_RE = Regex("""\s+""")
    private val HAS_ALPHA_RE = Regex("""[A-Za-zА-Яа-яЁё]""")
    private val DASH_SEASON_EP_RE = Regex("""(?:^|[\s._\[\(\-])(\d{1,2})-(\d{1,3})(?:-\d{1,3})?(?=$|[\s._\]\)\-])""")
    private val TECH_PREFIX_WORDS = setOf("h", "x", "dd", "ddp", "dts", "aac", "ac3", "eac3", "audio", "ch")
    private val TECH_SUFFIX_WORDS = setOf("ch", "bit", "fps", "hz", "khz")
    private val AMBIGUOUS_DASH_PAIRS = setOf(9 to 11)

    fun stripExtension(fileName: String): String {
        val clean = fileName.trim().substringAfterLast('/').substringAfterLast('\\')
        val dot = clean.lastIndexOf('.')
        return if (dot > 0) clean.substring(0, dot).trim() else clean
    }

    fun parseFilename(fileName: String, siblingNames: Iterable<String>? = null): ParsedFilename {
        return parseStem(stripExtension(fileName), siblingNames)
    }

    fun parseSearchQuery(rawQuery: String): ParsedFilename {
        var text = rawQuery.trim()
        if (text.isEmpty()) return ParsedFilename(displayTitle = "")
        val low = text.lowercase(Locale.ROOT)
        for (ext in SUPPORTED_VIDEO_EXTS) {
            if (low.endsWith(ext)) {
                text = text.dropLast(ext.length).trim()
                break
            }
        }
        return parseStem(text, null)
    }

    private fun cleanTitleFragment(raw: String): String {
        var text = LEADING_SERIES_TAG_RE.replace(raw, "").trim().ifEmpty { raw }
        text = BRACKET_BLOCK_RE.replace(text) { m ->
            val inner = m.value.substring(1, m.value.length - 1).trim()
            if (inner.isEmpty()) {
                " "
            } else if (NOISE_REGEX.containsMatchIn(" $inner ") || Regex("""^(?:19[2-9]\d|20[0-4]\d)$""").matches(inner)) {
                " "
            } else {
                " $inner "
            }
        }

        val firstNoise = NOISE_REGEX.find(text)
        text = if (firstNoise != null && firstNoise.range.first > 1) {
            val prefix = text.substring(0, firstNoise.range.first).trim(' ', '.', '_', '-')
            prefix.ifEmpty { NOISE_REGEX.replace(text, " ") }
        } else {
            NOISE_REGEX.replace(text, " ")
        }

        text = text.replace('_', ' ').replace('.', ' ')
        text = Regex("""(?:\s+-\s+|\s+-$|^-\s+)""").replace(text, " ")
        return MULTI_SPACE_RE.replace(text, " ").trim(' ', '.', '_', '-')
    }

    private fun extractYear(text: String): Pair<String, Int?> {
        val matches = YEAR_PATTERN.findAll(text).toList()
        if (matches.isEmpty()) return text to null
        for (m in matches.asReversed()) {
            val before = text.substring(0, m.range.first).trim(' ', '.', '_', '-', '(', '[')
            if (before.isNotEmpty()) {
                val year = m.groupValues[1].toIntOrNull()
                val cleaned = (text.substring(0, m.range.first) + " " + text.substring(m.range.last + 1)).trim()
                return cleaned to year
            }
        }
        return text to null
    }

    private fun isValidDashEpisodeMatch(
        stem: String,
        match: MatchResult,
        hasSeriesTag: Boolean,
        siblingNames: Iterable<String>?,
    ): Pair<Int, Int>? {
        val season = match.groupValues[1].toIntOrNull() ?: return null
        val episode = match.groupValues[2].toIntOrNull() ?: return null
        if (season !in 1..40 || episode !in 1..999) return null

        val g1 = match.groups[1] ?: return null
        val g2 = match.groups[2] ?: return null
        val prefix = stem.substring(0, g1.range.first)
        val suffix = stem.substring(g2.range.last + 1)

        if (Regex("""(?:^|[\s._\[\(\-])\d{1,4}-$""").containsMatchIn(prefix)) return null
        if (Regex("""^-\d{2,4}(?=$|[\s._\]\)\-])""").containsMatchIn(suffix)) return null

        val prevWord = Regex("""([A-Za-z0-9]+)[-\s._]*$""").find(prefix)?.groupValues?.get(1)?.lowercase(Locale.ROOT)
        if (prevWord != null && prevWord in TECH_PREFIX_WORDS) return null

        val nextWord = Regex("""^[\s._\-]*([A-Za-z]+)""").find(suffix)?.groupValues?.get(1)?.lowercase(Locale.ROOT)
        if (nextWord != null && nextWord in TECH_SUFFIX_WORDS) return null

        if ((season to episode) in AMBIGUOUS_DASH_PAIRS && !hasSeriesTag) {
            val siblings = siblingNames?.toList().orEmpty()
            val hasOther = siblings.any { sName ->
                val m2 = DASH_SEASON_EP_RE.find(stripExtension(sName))
                val s2 = m2?.groupValues?.get(1)?.toIntOrNull()
                val e2 = m2?.groupValues?.get(2)?.toIntOrNull()
                s2 != null && e2 != null && (s2 to e2) != (season to episode)
            }
            if (!hasOther) return null
        }

        return season to episode
    }

    private fun parseStem(stem: String, siblingNames: Iterable<String>?): ParsedFilename {
        val cleanedStem = stem.trim()
        if (cleanedStem.isEmpty()) return ParsedFilename(displayTitle = "Untitled Video")

        for (pattern in SEASON_EP_PATTERNS) {
            val m = pattern.find(cleanedStem)
            if (m != null) {
                val season = m.groupValues[1].toInt()
                val episode = m.groupValues[2].toInt()
                val rawSeries = cleanedStem.substring(0, m.range.first)
                val (noYear, year) = extractYear(rawSeries)
                var seriesName = cleanTitleFragment(noYear)
                if (seriesName.isEmpty()) {
                    seriesName = cleanTitleFragment(cleanedStem.substring(m.range.last + 1)).ifEmpty { cleanedStem }
                }
                val display = String.format(Locale.US, "%s S%02dE%02d", seriesName, season, episode)
                return ParsedFilename(
                    displayTitle = display,
                    mediaType = "series",
                    seriesName = seriesName,
                    seasonNumber = season,
                    episodeNumber = episode,
                    year = year,
                )
            }
        }

        val hasSeriesTag = LEADING_SERIES_TAG_RE.containsMatchIn(cleanedStem)
        for (m in DASH_SEASON_EP_RE.findAll(cleanedStem)) {
            val pair = isValidDashEpisodeMatch(cleanedStem, m, hasSeriesTag, siblingNames) ?: continue
            val (season, episode) = pair
            val g1 = m.groups[1] ?: continue
            val rawSeries = cleanedStem.substring(0, g1.range.first)
            val (noYear, year) = extractYear(rawSeries)
            var seriesName = cleanTitleFragment(noYear)
            if (seriesName.isEmpty() && hasSeriesTag) seriesName = "Series"
            if (seriesName.isEmpty() || !HAS_ALPHA_RE.containsMatchIn(seriesName)) continue
            val display = String.format(Locale.US, "%s S%02dE%02d", seriesName, season, episode)
            return ParsedFilename(
                displayTitle = display,
                mediaType = "series",
                seriesName = seriesName,
                seasonNumber = season,
                episodeNumber = episode,
                year = year,
            )
        }

        val firstNoise = NOISE_REGEX.find(cleanedStem)
        val core = if (firstNoise != null && firstNoise.range.first > 1) {
            cleanedStem.substring(0, firstNoise.range.first)
        } else {
            cleanedStem
        }
        val (coreNoYear, year) = extractYear(core)
        var title = cleanTitleFragment(coreNoYear)
        if (title.isEmpty()) title = cleanTitleFragment(cleanedStem)
        if (title.isEmpty()) {
            title = MULTI_SPACE_RE.replace(cleanedStem.replace('_', ' ').replace('.', ' '), " ").trim()
                .ifEmpty { cleanedStem }
        }
        return ParsedFilename(
            displayTitle = title,
            mediaType = "movie",
            seriesName = "",
            seasonNumber = null,
            episodeNumber = null,
            year = year,
        )
    }
}
