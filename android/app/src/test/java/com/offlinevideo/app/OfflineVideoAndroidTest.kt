package com.offlinevideo.app

import com.offlinevideo.app.core.FilenameParser
import com.offlinevideo.app.model.VideoItem
import com.offlinevideo.app.playback.shouldPauseOnStop
import com.offlinevideo.app.subtitles.SubtitleAutoSync
import com.offlinevideo.app.subtitles.SubtitleStorage
import com.offlinevideo.app.ui.KinoMotion
import com.offlinevideo.app.ui.UndoToastController
import com.offlinevideo.app.ui.buildItemMetaLine
import com.offlinevideo.app.ui.formatDuration
import com.offlinevideo.app.ui.splitEpisodeTitle
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.util.Random
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.abs

class OfflineVideoAndroidTest {

    @Test
    fun parserHandlesDashSeriesSxxExxCyrillicAndMovies() {
        val dash = FilenameParser.parseFilename("Suits 1-4.mp4")
        assertEquals("series", dash.mediaType)
        assertEquals("Suits", dash.seriesName)
        assertEquals(1, dash.seasonNumber)
        assertEquals(4, dash.episodeNumber)
        assertEquals("Suits S01E04", dash.displayTitle)

        val sxx = FilenameParser.parseFilename("Severance.S02E03.1080p.WEB-DL.x265.mkv")
        assertEquals("series", sxx.mediaType)
        assertEquals("Severance", sxx.seriesName)
        assertEquals(2, sxx.seasonNumber)
        assertEquals(3, sxx.episodeNumber)

        val ru = FilenameParser.parseFilename("Триггер 1 сезон 4 серия 1080p.mp4")
        assertEquals("series", ru.mediaType)
        assertEquals(1, ru.seasonNumber)
        assertEquals(4, ru.episodeNumber)

        val mov = FilenameParser.parseFilename("Dune.Part.Two.2024.1080p.BluRay.H-264.mp4")
        assertEquals("movie", mov.mediaType)
        assertEquals("Dune Part Two", mov.displayTitle)
        assertEquals(2024, mov.year)
    }

    private fun syntheticSpeech(seed: Long = 3L, count: Int = 400): List<Pair<Double, Double>> {
        val rnd = Random(seed)
        var t = 20.0
        val out = ArrayList<Pair<Double, Double>>(count)
        repeat(count) {
            val d = 0.8 + rnd.nextDouble() * 3.2
            out.add(t to (t + d))
            t += d + 0.4 + rnd.nextDouble() * 5.6
        }
        return out
    }

    private fun toSrt(cues: List<Pair<Double, Double>>): String {
        val sb = StringBuilder()
        for ((idx, pair) in cues.withIndex()) {
            sb.append(idx + 1).append('\n')
            sb.append(SubtitleAutoSync.formatTimestamp(pair.first, ","))
                .append(" --> ")
                .append(SubtitleAutoSync.formatTimestamp(pair.second, ","))
                .append("\nline\n\n")
        }
        return sb.toString()
    }

    @Test
    fun autoSyncRecoversFpsStretchAndOffset() {
        val speech = syntheticSpeech(seed = 3L, count = 400)
        val speed0 = 25.0 / 23.976
        val off0 = 7.3
        val shifted = speech.map { (s, e) -> ((s - off0) / speed0) to ((e - off0) / speed0) }
        val res = SubtitleAutoSync.estimateSyncFromSpeech(
            speech,
            SubtitleAutoSync.parseCues(toSrt(shifted)),
        )
        assertTrue(res.applied)
        assertTrue(abs(res.speed - speed0) < 1e-3)
        assertTrue(abs(res.offsetSec - off0) <= 0.25)
    }

    @Test
    fun autoSyncRecoversPiecewiseCommercialBreakJumps() {
        val speech = syntheticSpeech(seed = 11L, count = 480)
        val trueOffsets = DoubleArray(speech.size)
        val shifted = speech.mapIndexed { idx, (s, e) ->
            val off = when {
                idx < 120 -> 1.0
                idx < 240 -> 2.6
                idx < 360 -> 5.0
                else -> 8.4
            }
            trueOffsets[idx] = off
            (s - off) to (e - off)
        }
        val res = SubtitleAutoSync.estimateSyncFromSpeech(
            speech,
            SubtitleAutoSync.parseCues(toSrt(shifted)),
        )
        assertTrue(res.applied)
        assertTrue(abs(res.speed - 1.0) < 1e-6)
        assertTrue(res.segments >= 4)
        for (idx in listOf(60, 180, 300, 420)) {
            assertTrue(abs(res.cueOffsets[idx] - trueOffsets[idx]) <= 0.25)
        }
    }

    @Test
    fun autoSyncLeavesSyncedUntouchedAndRejectsGarbage() {
        val speech = syntheticSpeech(seed = 5L, count = 400)
        val same = SubtitleAutoSync.estimateSyncFromSpeech(speech, SubtitleAutoSync.parseCues(toSrt(speech)))
        assertFalse(same.applied)

        val garbage = SubtitleAutoSync.estimateSyncFromSpeech(
            syntheticSpeech(seed = 1L, count = 400),
            SubtitleAutoSync.parseCues(toSrt(syntheticSpeech(seed = 99L, count = 400))),
        )
        assertFalse(garbage.applied)
    }

    @Test
    fun seasonZipDistributesAcrossMatchingEpisodes() {
        val zipBytes = ByteArrayOutputStream().use { baos ->
            ZipOutputStream(baos).use { zos ->
                for (ep in 1..2) {
                    zos.putNextEntry(ZipEntry("Suits.S01E0$ep.WEB-DL.srt"))
                    val srt = "1\n00:00:05,000 --> 00:00:07,000\nEpisode $ep\n"
                    zos.write(srt.toByteArray(Charsets.UTF_8))
                    zos.closeEntry()
                }
            }
            baos.toByteArray()
        }
        val tmpDir = Files.createTempDirectory("ov_subs_test").toFile()
        try {
            val vids = listOf(
                VideoItem(id = 10L, uriString = "content://v/1", fileName = "Suits 1-1.mp4", displayTitle = "Suits S01E01", mediaType = "series", seriesName = "Suits", seasonNumber = 1, episodeNumber = 1),
                VideoItem(id = 11L, uriString = "content://v/2", fileName = "Suits 1-2.mp4", displayTitle = "Suits S01E02", mediaType = "series", seriesName = "Suits", seasonNumber = 1, episodeNumber = 2),
            )
            val dist = SubtitleStorage.distributeSeasonZip(zipBytes, vids, tmpDir, "en")
            assertEquals(2, dist.size)
            assertEquals(setOf(10L, 11L), dist.map { it.videoId }.toSet())
        } finally {
            tmpDir.deleteRecursively()
        }
    }

    @Test
    fun episodeTitleSplitPreservesCodeAndDeduplicatesDuration() {
        val longEn = VideoItem(
            id = 1L,
            uriString = "content://v/1",
            fileName = "The Chronicles of the Midnight Lighthouse Observatory 1-4.mp4",
            displayTitle = "The Chronicles of the Midnight Lighthouse Observatory S01E04",
            mediaType = "series",
            seriesName = "The Chronicles of the Midnight Lighthouse Observatory",
            seasonNumber = 1,
            episodeNumber = 4,
            durationSec = 3045.0,
        )
        val (enPrefix, enCode) = splitEpisodeTitle(longEn)
        assertEquals("The Chronicles of the Midnight Lighthouse Observatory", enPrefix)
        assertEquals("S01E04", enCode)

        val metaNoDur = buildItemMetaLine(longEn, lang = "en", includeDuration = false)
        assertFalse(metaNoDur.contains(formatDuration(longEn.durationSec)))
        assertTrue(metaNoDur.contains("Season 1, Ep 4"))

        val longRu = VideoItem(
            id = 2L,
            uriString = "content://v/2",
            fileName = "Хроники полуночной обсерватории на северном маяке 2-12.mp4",
            displayTitle = "Хроники полуночной обсерватории на северном маяке",
            mediaType = "series",
            seriesName = "Хроники полуночной обсерватории на северном маяке",
            seasonNumber = 2,
            episodeNumber = 12,
            durationSec = 2800.0,
        )
        val (ruPrefix, ruCode) = splitEpisodeTitle(longRu)
        assertEquals("Хроники полуночной обсерватории на северном маяке", ruPrefix)
        assertEquals("S02E12", ruCode)

        val movie = VideoItem(
            id = 3L,
            uriString = "content://v/3",
            fileName = "Dune.mp4",
            displayTitle = "Dune Part Two",
            mediaType = "movie",
            durationSec = 5460.0,
        )
        val (movPrefix, movCode) = splitEpisodeTitle(movie)
        assertEquals("Dune Part Two", movPrefix)
        assertEquals("", movCode)
    }

    @Test
    fun undoToastControllerDefersFileDeletionFor6SecondsAndRestoresOnUndo() {
        assertEquals(6000L, KinoMotion.UNDO_DURATION_MS)
        val tmpSub = Files.createTempFile("ov_undo_sub", ".srt").toFile()
        tmpSub.writeText("1\n00:00:01,000 --> 00:00:02,000\nHello\n", Charsets.UTF_8)
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined)
        try {
            val controller = UndoToastController(scope)
            var undone = false

            val tok1 = controller.schedule(
                message = "Subtitle removed",
                actionLabel = "Undo",
                onCommit = { tmpSub.delete() },
                onUndo = { undone = true },
            )
            assertNotNull(controller.activeBanner)
            assertTrue("File must still exist during 6s Undo window", tmpSub.exists())

            assertTrue(controller.undo(tok1))
            assertTrue(undone)
            assertNull(controller.activeBanner)
            assertTrue("File must remain intact after Undo", tmpSub.exists())

            val tok2 = controller.schedule(
                message = "Subtitle removed",
                actionLabel = "Undo",
                onCommit = { tmpSub.delete() },
                onUndo = {},
            )
            assertTrue(tmpSub.exists())
            assertTrue(controller.commit(tok2))
            assertFalse("File must be deleted once 6s Undo window commits", tmpSub.exists())
        } finally {
            scope.cancel()
            tmpSub.delete()
        }
    }

    @Test
    fun screenOffBackgroundAudioPolicyKeepsPlayingWhenEnabled() {
        // Screen locked / app backgrounded with background audio ON (default) -> do NOT pause
        assertFalse(shouldPauseOnStop(backgroundAudioEnabled = true, isActivityFinishing = false))
        // Activity explicitly finishing -> pause/stop
        assertTrue(shouldPauseOnStop(backgroundAudioEnabled = true, isActivityFinishing = true))
        // User turned toggle OFF in Audio sheet -> pause on screen off
        assertTrue(shouldPauseOnStop(backgroundAudioEnabled = false, isActivityFinishing = false))
    }
}
