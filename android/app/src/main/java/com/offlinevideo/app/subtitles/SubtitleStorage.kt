package com.offlinevideo.app.subtitles

import com.offlinevideo.app.core.FilenameParser
import com.offlinevideo.app.model.VideoItem
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.charset.Charset
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.GZIPInputStream
import java.util.zip.ZipInputStream

object SubtitleStorage {

    val SUPPORTED_SUBTITLE_EXTS = setOf(".srt", ".vtt", ".ass", ".ssa")

    private val HTML_PREFIXES = listOf("<!doctype", "<html", "<head", "<body", "<script")
    private val CHALLENGE_MARKERS = listOf(
        "cf-browser-verification",
        "attention required! | cloudflare",
        "checking your browser before accessing",
        "just a moment...",
        "/cdn-cgi/challenge-platform",
        "g-recaptcha",
        "hcaptcha",
    )
    private val TIMING_CUE_RE = Regex(
        """\d{1,2}:\d{2}(?::\d{2})?[.,]\d{2,3}\s*-->\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{2,3}""",
    )
    private val ASS_DIALOGUE_RE = Regex("""(?im)^dialogue\s*:""")
    private val SAFE_SLUG_RE = Regex("""[<>:"/\\|?*\x00-\x1f\s]+""")

    data class UnpackedEntry(
        val fileName: String,
        val payload: ByteArray,
        val ext: String,
    )

    data class DistributedSubtitle(
        val videoId: Long,
        val file: File,
        val title: String,
    )

    fun slugify(raw: String): String {
        val cleaned = SAFE_SLUG_RE.replace(raw.trim(), "_")
            .trim('.', '_')
            .replace(Regex("_+"), "_")
        val clipped = if (cleaned.length > 48) cleaned.take(48).trimEnd('.', '_') else cleaned
        return clipped.ifEmpty { "subtitle" }
    }

    fun unpackSingle(rawBytes: ByteArray, extHint: String = ".srt"): Pair<ByteArray, String> {
        if (rawBytes.size >= 2 && rawBytes[0] == 0x1F.toByte() && rawBytes[1] == 0x8B.toByte()) {
            GZIPInputStream(ByteArrayInputStream(rawBytes)).use { gz ->
                return gz.readBytes() to normalizeExt(extHint)
            }
        }
        if (rawBytes.size >= 4 && rawBytes[0] == 0x50.toByte() && rawBytes[1] == 0x4B.toByte()) {
            val entries = extractZipEntries(rawBytes)
            val best = entries.firstOrNull { it.ext == ".srt" } ?: entries.firstOrNull()
                ?: throw IllegalArgumentException("ZIP archive contains no supported subtitle files")
            return best.payload to best.ext
        }
        return rawBytes to normalizeExt(extHint)
    }

    fun extractZipEntries(rawBytes: ByteArray): List<UnpackedEntry> {
        if (rawBytes.size < 4 || rawBytes[0] != 0x50.toByte() || rawBytes[1] != 0x4B.toByte()) {
            return emptyList()
        }
        val out = mutableListOf<UnpackedEntry>()
        ZipInputStream(ByteArrayInputStream(rawBytes)).use { zis ->
            var entry = zis.nextEntry
            while (entry != null) {
                if (!entry.isDirectory) {
                    val baseName = entry.name.substringAfterLast('/').substringAfterLast('\\')
                    val dot = baseName.lastIndexOf('.')
                    val ext = if (dot >= 0) baseName.substring(dot).lowercase(Locale.ROOT) else ""
                    if (ext in SUPPORTED_SUBTITLE_EXTS) {
                        val buf = ByteArrayOutputStream()
                        val chunk = ByteArray(8192)
                        var total = 0
                        while (true) {
                            val r = zis.read(chunk)
                            if (r <= 0) break
                            total += r
                            if (total > 8 * 1024 * 1024) break
                            buf.write(chunk, 0, r)
                        }
                        if (buf.size() > 16) {
                            out.add(UnpackedEntry(baseName, buf.toByteArray(), ext))
                        }
                    }
                }
                zis.closeEntry()
                entry = zis.nextEntry
            }
        }
        return out
    }

    fun decodeAndValidate(rawBytes: ByteArray, extHint: String = ".srt"): Pair<String, String> {
        val (payload, ext) = unpackSingle(rawBytes, extHint)
        val text = decodeText(payload).replace("\r\n", "\n").replace('\r', '\n').trimStart('\uFEFF')
        val head = text.trimStart().take(512).lowercase(Locale.ROOT)
        if (HTML_PREFIXES.any { head.startsWith(it) } || CHALLENGE_MARKERS.any { it in head }) {
            throw IllegalArgumentException("Subtitle response returned an HTML page instead of cues")
        }
        val hasCues = TIMING_CUE_RE.containsMatchIn(text) || ASS_DIALOGUE_RE.containsMatchIn(text)
        if (!hasCues) {
            throw IllegalArgumentException("File does not contain valid subtitle timestamps")
        }
        val resolvedExt = when {
            ext in SUPPORTED_SUBTITLE_EXTS -> ext
            text.trimStart().startsWith("WEBVTT", ignoreCase = true) -> ".vtt"
            ASS_DIALOGUE_RE.containsMatchIn(text) -> ".ass"
            else -> ".srt"
        }
        return text to resolvedExt
    }

    fun saveSubtitleBytes(
        subtitlesDir: File,
        videoId: Long,
        languageCode: String,
        titleHint: String,
        rawBytes: ByteArray,
        extHint: String = ".srt",
    ): File {
        val (text, ext) = decodeAndValidate(rawBytes, extHint)
        val vidDir = File(subtitlesDir, videoId.toString()).apply { mkdirs() }
        val hash = sha1Short(text.toByteArray(Charsets.UTF_8))
        val lang = languageCode.trim().lowercase(Locale.ROOT).ifEmpty { "en" }
        val fileName = "${lang}_${slugify(titleHint)}_$hash$ext"
        val outFile = File(vidDir, fileName)
        outFile.writeText(text, Charsets.UTF_8)
        return outFile
    }

    fun distributeSeasonZip(
        rawBytes: ByteArray,
        seriesVideos: List<VideoItem>,
        subtitlesDir: File,
        languageCode: String,
    ): List<DistributedSubtitle> {
        val entries = extractZipEntries(rawBytes)
        if (entries.size < 2) return emptyList()

        val bySeasonEp = seriesVideos
            .filter { it.seasonNumber != null && it.episodeNumber != null }
            .associateBy { it.seasonNumber!! to it.episodeNumber!! }
        if (bySeasonEp.isEmpty()) return emptyList()

        val results = mutableListOf<DistributedSubtitle>()
        val usedVideos = mutableSetOf<Long>()
        for (entry in entries.sortedBy { if (it.ext == ".srt") 0 else 1 }) {
            val parsed = FilenameParser.parseFilename(entry.fileName)
            val s = parsed.seasonNumber ?: continue
            val e = parsed.episodeNumber ?: continue
            val target = bySeasonEp[s to e] ?: continue
            if (!usedVideos.add(target.id)) continue
            runCatching {
                val saved = saveSubtitleBytes(
                    subtitlesDir = subtitlesDir,
                    videoId = target.id,
                    languageCode = languageCode,
                    titleHint = FilenameParser.stripExtension(entry.fileName),
                    rawBytes = entry.payload,
                    extHint = entry.ext,
                )
                results.add(DistributedSubtitle(target.id, saved, FilenameParser.stripExtension(entry.fileName)))
            }
        }
        return results
    }

    private fun decodeText(bytes: ByteArray): String {
        if (bytes.size >= 3 &&
            bytes[0] == 0xEF.toByte() &&
            bytes[1] == 0xBB.toByte() &&
            bytes[2] == 0xBF.toByte()
        ) {
            return String(bytes, 3, bytes.size - 3, Charsets.UTF_8)
        }
        val utf8 = String(bytes, Charsets.UTF_8)
        if ('\uFFFD' !in utf8) return utf8
        for (csName in listOf("windows-1251", "windows-1252", "ISO-8859-1")) {
            val cs = runCatching { Charset.forName(csName) }.getOrNull() ?: continue
            val s = String(bytes, cs)
            if ('\uFFFD' !in s) return s
        }
        return utf8
    }

    private fun normalizeExt(extHint: String): String {
        val clean = "." + extHint.trim().lowercase(Locale.ROOT).trimStart('.')
        return if (clean in SUPPORTED_SUBTITLE_EXTS) clean else ".srt"
    }

    private fun sha1Short(bytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-1").digest(bytes)
        return digest.take(4).joinToString("") { "%02x".format(it) }
    }
}
