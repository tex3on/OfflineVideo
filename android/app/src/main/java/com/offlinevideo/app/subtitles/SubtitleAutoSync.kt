package com.offlinevideo.app.subtitles

import android.content.Context
import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import java.io.File
import java.nio.ByteOrder
import java.util.Locale
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * Automatic piecewise subtitle synchronisation (alass-style O(M * W) L1-penalized DP).
 *
 * Mirrors desktop `autosync.py`:
 * - Decodes dialogue-band audio directly on-device via Android MediaExtractor + MediaCodec
 *   (zero external FFmpeg native binary required).
 * - Uses 0.05s sub-frames, 3-8 Hz syllabic modulation weighting, and a 30s local rolling
 *   baseline so quiet dialogue right after loud 3-5s music transitions stays sharp.
 * - Solves constant offsets, standard FPS ratios (23.976 / 24 / 25), and commercial-break
 *   step jumps while rejecting wrong-episode subtitles via local peak sharpness.
 */
object SubtitleAutoSync {

    const val RES: Double = 0.1
    const val MAX_OFFSET_SEC: Double = 150.0
    const val DP_RADIUS_SEC: Double = 30.0

    val SPEED_CANDIDATES: DoubleArray = run {
        val fps = doubleArrayOf(23.976, 24.0, 25.0)
        val set = sortedSetOf(1.0)
        for (a in fps) {
            for (b in fps) {
                if (a != b) set.add(a / b)
            }
        }
        set.toDoubleArray()
    }

    private const val TS = """(?:(\d+):)?(\d{1,2}):(\d{2})([.,])(\d{2,3})"""
    private val TIME_LINE_RE = Regex("""($TS)(\s*-->\s*)($TS)""")

    data class Cue(val startSec: Double, val endSec: Double)

    data class SyncResult(
        val applied: Boolean,
        val speed: Double = 1.0,
        val offsetSec: Double = 0.0,
        val score: Double = 0.0,
        val reason: String = "",
        val margin: Double = 0.0,
        val segments: Int = 1,
        val cueOffsets: DoubleArray = DoubleArray(0),
    )

    private fun toSec(h: String?, m: String, s: String, frac: String): Double {
        val f = frac.toInt() / if (frac.length == 3) 1000.0 else 100.0
        return (h?.toIntOrNull() ?: 0) * 3600.0 + m.toInt() * 60.0 + s.toInt() + f
    }

    fun formatTimestamp(secRaw: Double, sep: String): String {
        val sec = max(0.0, secRaw)
        val totalMs = (sec * 1000.0).roundToInt()
        val h = totalMs / 3_600_000
        val rem1 = totalMs % 3_600_000
        val m = rem1 / 60_000
        val rem2 = rem1 % 60_000
        val s = rem2 / 1000
        val ms = rem2 % 1000
        return String.format(Locale.US, "%02d:%02d:%02d%s%03d", h, m, s, sep, ms)
    }

    fun parseCues(text: String): List<Cue> {
        val out = ArrayList<Cue>()
        for (m in TIME_LINE_RE.findAll(text)) {
            val g = m.groupValues
            val start = toSec(g[2].ifEmpty { null }, g[3], g[4], g[6])
            val end = toSec(g[9].ifEmpty { null }, g[10], g[11], g[13])
            if (end > start) out.add(Cue(start, end))
        }
        return out
    }

    fun applySyncToText(text: String, speed: Double, offsetSec: Double): String {
        return TIME_LINE_RE.replace(text) { m ->
            val g = m.groupValues
            val a = toSec(g[2].ifEmpty { null }, g[3], g[4], g[6]) * speed + offsetSec
            val b = toSec(g[9].ifEmpty { null }, g[10], g[11], g[13]) * speed + offsetSec
            "${formatTimestamp(a, g[5])}${g[7]}${formatTimestamp(b, g[12])}"
        }
    }

    fun applyPiecewiseSyncToText(text: String, speed: Double, cueOffsets: DoubleArray): String {
        var idx = 0
        var prevEnd = 0.0
        val nOff = cueOffsets.size
        return TIME_LINE_RE.replace(text) { m ->
            val g = m.groupValues
            val origA = toSec(g[2].ifEmpty { null }, g[3], g[4], g[6])
            val origB = toSec(g[9].ifEmpty { null }, g[10], g[11], g[13])
            val off = if (origB > origA && idx < nOff) {
                cueOffsets[idx++]
            } else if (idx > 0 && nOff > 0) {
                cueOffsets[idx - 1]
            } else {
                0.0
            }
            var a = max(0.0, origA * speed + off)
            var b = max(a + 0.1, origB * speed + off)
            if (a < prevEnd) {
                val dur = b - a
                a = prevEnd
                b = a + max(0.1, dur)
            }
            prevEnd = b
            "${formatTimestamp(a, g[5])}${g[7]}${formatTimestamp(b, g[12])}"
        }
    }

    private fun normalizeSignal(signal: DoubleArray): DoubleArray {
        val n = signal.size
        if (n == 0) return DoubleArray(0)
        var sum = 0.0
        for (v in signal) sum += v
        val mean = sum / n
        var varSum = 0.0
        for (v in signal) {
            val d = v - mean
            varSum += d * d
        }
        val sd = sqrt(varSum / n)
        if (sd < 1e-9) return DoubleArray(n)
        return DoubleArray(n) { (signal[it] - mean) / sd }
    }

    private fun pearson(c: Int, na: Int, nb: Int, n: Int): Double {
        if (na <= 0 || na >= n || nb <= 0 || nb >= n) return 0.0
        val den = sqrt(na.toDouble() * (n - na).toDouble() * nb.toDouble() * (n - nb).toDouble())
        return if (den > 0.0) (c.toDouble() * n.toDouble() - na.toDouble() * nb.toDouble()) / den else 0.0
    }

    private class BitVec(val nbins: Int) {
        val words = LongArray((nbins + 63) ushr 6)
        var popCount: Int = 0
            private set

        fun setRange(fromBin: Int, toBin: Int) {
            val lo = max(0, fromBin)
            val hi = min(nbins, toBin)
            for (b in lo until hi) {
                val w = b ushr 6
                val mask = 1L shl (b and 63)
                if ((words[w] and mask) == 0L) {
                    words[w] = words[w] or mask
                    popCount++
                }
            }
        }

        fun setBit(b: Int) {
            if (b in 0 until nbins) {
                val w = b ushr 6
                val mask = 1L shl (b and 63)
                if ((words[w] and mask) == 0L) {
                    words[w] = words[w] or mask
                    popCount++
                }
            }
        }

        fun intersectShiftedCount(other: BitVec, shiftRightBins: Int): Int {
            val wordShift = shiftRightBins shr 6
            val bitShift = shiftRightBins and 63
            var count = 0
            val oWords = other.words
            val oLen = oWords.size
            for (i in words.indices) {
                val srcIdx = i + wordShift
                if (srcIdx < 0 || srcIdx >= oLen) continue
                var v = oWords[srcIdx] ushr bitShift
                if (bitShift != 0 && srcIdx + 1 < oLen) {
                    v = v or (oWords[srcIdx + 1] shl (64 - bitShift))
                }
                count += java.lang.Long.bitCount(words[i] and v)
            }
            return count
        }
    }

    private fun buildCueBitVec(cues: List<Cue>, speed: Double, offset: Double, nbins: Int): BitVec {
        val bv = BitVec(nbins)
        for (c in cues) {
            val i = ((c.startSec * speed + offset) / RES).roundToInt()
            val j = ((c.endSec * speed + offset) / RES).roundToInt()
            if (j > i) bv.setRange(i, j)
        }
        return bv
    }

    private data class CoarseHit(val r: Double, val speed: Double, val kBin: Int)

    private fun coarseGlobalSearch(
        audioBits: BitVec,
        nEff: Int,
        nbins: Int,
        cues: List<Cue>,
        maxOffset: Double,
    ): Pair<CoarseHit, CoarseHit> {
        val kmax = (maxOffset / RES).toInt()
        val pad = kmax + 200
        var bestAll = CoarseHit(-2.0, 1.0, 0)
        var bestS1 = CoarseHit(-2.0, 1.0, 0)
        val audioN = audioBits.popCount

        for (sp in SPEED_CANDIDATES) {
            val base = buildCueBitVec(cues, sp, pad * RES, nbins + 2 * pad)
            val baseN = base.popCount
            if (baseN == 0) continue
            var spBestSc = -2.0
            var spBestK = 0
            for (k in -kmax..kmax) {
                val inter = audioBits.intersectShiftedCount(base, pad - k)
                val sc = pearson(inter, audioN, baseN, nEff)
                if (sc > spBestSc) {
                    spBestSc = sc
                    spBestK = k
                }
            }
            val cand = CoarseHit(spBestSc, sp, spBestK)
            if (cand.r > bestAll.r) bestAll = cand
            if (abs(sp - 1.0) < 1e-9) bestS1 = cand
        }
        return bestAll to bestS1
    }

    private fun alassDpL1(
        signal: DoubleArray,
        cues: List<Cue>,
        speed: Double,
        centerK: Int,
        radiusBins: Int,
        splitPenalty: Double = 135.0,
        distPenaltyPerSec: Double = 18.0,
    ): Pair<Double, IntArray> {
        val n = signal.size
        val pref = DoubleArray(n + 1)
        var acc = 0.0
        for (i in 0 until n) {
            acc += signal[i]
            pref[i + 1] = acc
        }

        val kLo = centerK - radiusBins
        val kHi = centerK + radiusBins
        val w = kHi - kLo + 1
        val alpha = distPenaltyPerSec * RES

        val m = cues.size
        val cueA = IntArray(m)
        val cueB = IntArray(m)
        for (i in 0 until m) {
            val ai = ((cues[i].startSec * speed) / RES).roundToInt()
            val bi = max(ai + 1, ((cues[i].endSec * speed) / RES).roundToInt())
            cueA[i] = ai
            cueB[i] = bi
        }

        var dpPrev = DoubleArray(w)
        val backPtr = Array(m) { ShortArray(w) { (-1).toShort() } }

        val a0 = cueA[0]
        val b0 = cueB[0]
        val dur0 = b0 - a0
        for (j in 0 until w) {
            val k = kLo + j
            val ca = a0 + k
            val cb = b0 + k
            dpPrev[j] = if (cb <= 0 || ca >= n) {
                -0.25 * dur0
            } else {
                pref[min(n, cb)] - pref[max(0, ca)]
            }
        }

        val fwdVal = DoubleArray(w)
        val fwdIdx = IntArray(w)
        val bwdVal = DoubleArray(w)
        val bwdIdx = IntArray(w)

        for (i in 1 until m) {
            val ai = cueA[i]
            val bi = cueB[i]
            val gapBins = max(0, ai - cueB[i - 1])
            val gapSec = gapBins * RES
            val pen = when {
                gapSec >= 8.0 -> splitPenalty * 0.50
                gapSec >= 4.0 -> splitPenalty * 0.75
                gapSec >= 2.0 -> splitPenalty
                else -> splitPenalty * 1.60
            }

            var fv = dpPrev[0]
            var fi = 0
            fwdVal[0] = fv
            fwdIdx[0] = 0
            for (j in 1 until w) {
                val cand = fv - alpha
                if (dpPrev[j] >= cand) {
                    fv = dpPrev[j]
                    fi = j
                } else {
                    fv = cand
                }
                fwdVal[j] = fv
                fwdIdx[j] = fi
            }

            bwdVal.fill(-1e18)
            if (gapBins > 0) {
                val dqIdx = kotlin.collections.ArrayDeque<Int>()
                val dqKey = kotlin.collections.ArrayDeque<Double>()
                for (j in w - 1 downTo 0) {
                    val keyV = dpPrev[j] - alpha * j
                    while (dqKey.isNotEmpty() && dqKey.last() <= keyV) {
                        dqIdx.removeLast()
                        dqKey.removeLast()
                    }
                    dqIdx.addLast(j)
                    dqKey.addLast(keyV)
                    while (dqIdx.first() > j + gapBins) {
                        dqIdx.removeFirst()
                        dqKey.removeFirst()
                    }
                    bwdIdx[j] = dqIdx.first()
                    bwdVal[j] = dqKey.first() + alpha * j
                }
            }

            val dpCur = DoubleArray(w)
            val bp = backPtr[i]
            val dur = bi - ai
            for (j in 0 until w) {
                val k = kLo + j
                val ca = ai + k
                val cb = bi + k
                val sc = if (cb <= 0 || ca >= n) {
                    -0.25 * dur
                } else {
                    pref[min(n, cb)] - pref[max(0, ca)]
                }

                var bestJump = fwdVal[j]
                var bestSrc = fwdIdx[j]
                if (bwdVal[j] > bestJump) {
                    bestJump = bwdVal[j]
                    bestSrc = bwdIdx[j]
                }
                val jumpV = bestJump - pen
                val stayV = dpPrev[j]
                if (stayV >= jumpV) {
                    dpCur[j] = stayV + sc
                    bp[j] = (-1).toShort()
                } else {
                    dpCur[j] = jumpV + sc
                    bp[j] = bestSrc.toShort()
                }
            }
            dpPrev = dpCur
        }

        var bestJ = 0
        for (j in 1 until w) {
            if (dpPrev[j] > dpPrev[bestJ]) bestJ = j
        }
        val bestTotal = dpPrev[bestJ]
        val ks = IntArray(m)
        var j = bestJ
        for (i in m - 1 downTo 0) {
            ks[i] = kLo + j
            if (i > 0 && backPtr[i][j] >= 0) {
                j = backPtr[i][j].toInt()
            }
        }
        return bestTotal to ks
    }

    private fun peakSharpness(signal: DoubleArray, aligned: List<Cue>): Double {
        val n = signal.size
        val pref = DoubleArray(n + 1)
        var acc = 0.0
        for (i in 0 until n) {
            acc += signal[i]
            pref[i + 1] = acc
        }
        val aBins = IntArray(aligned.size)
        val bBins = IntArray(aligned.size)
        var tot = 0
        for (i in aligned.indices) {
            val ai = (aligned[i].startSec / RES).roundToInt()
            val bi = max(ai + 1, (aligned[i].endSec / RES).roundToInt())
            aBins[i] = ai
            bBins[i] = bi
            tot += bi - ai
        }
        val denom = max(1, tot).toDouble()

        fun scoreShift(dk: Int): Double {
            var s = 0.0
            for (i in aligned.indices) {
                val ca = aBins[i] + dk
                val cb = bBins[i] + dk
                if (cb <= 0 || ca >= n) continue
                s += pref[min(n, cb)] - pref[max(0, ca)]
            }
            return s / denom
        }

        val s0 = scoreShift(0)
        var flankMax = -1e18
        for (dk in -50..50) {
            if (abs(dk) >= 15) {
                val v = scoreShift(dk)
                if (v > flankMax) flankMax = v
            }
        }
        return s0 - flankMax
    }

    fun estimatePiecewiseSync(
        signal: DoubleArray,
        cues: List<Cue>,
        maxOffset: Double = MAX_OFFSET_SEC,
    ): SyncResult {
        if (signal.size < 200 || cues.size < 20) {
            return SyncResult(false, reason = "not enough data")
        }
        val normSig = normalizeSignal(signal)
        val nEff = normSig.size
        val span = max(normSig.size * RES, cues.last().endSec)
        val nbins = (span / RES).toInt() + (maxOffset / RES).toInt() + 200

        val audioBits = BitVec(nbins)
        for (i in 0 until min(normSig.size, nbins)) {
            if (normSig[i] > 0.0) audioBits.setBit(i)
        }
        if (audioBits.popCount == 0) {
            return SyncResult(false, reason = "no speech")
        }

        val (bestAll, bestS1) = coarseGlobalSearch(audioBits, nEff, nbins, cues, maxOffset)
        val radiusBins = (DP_RADIUS_SEC / RES).toInt()

        val (dpS1, ksS1) = alassDpL1(normSig, cues, 1.0, bestS1.kBin, radiusBins)
        var chosenSpeed = 1.0
        var chosenDp = dpS1
        var chosenKs = ksS1

        if (abs(bestAll.speed - 1.0) > 1e-6) {
            val (dpFps, ksFps) = alassDpL1(normSig, cues, bestAll.speed, bestAll.kBin, radiusBins)
            if (dpFps > dpS1 * 1.10) {
                chosenSpeed = bestAll.speed
                chosenDp = dpFps
                chosenKs = ksFps
            }
        }

        val nSig = normSig.size
        var k0Score = 0.0
        var totCueBins = 0
        for (c in cues) {
            val ai = (c.startSec / RES).roundToInt()
            val bi = max(ai + 1, (c.endSec / RES).roundToInt())
            totCueBins += bi - ai
            if (bi <= 0 || ai >= nSig) {
                k0Score += -0.25 * (bi - ai)
            } else {
                for (t in max(0, ai) until min(nSig, bi)) k0Score += normSig[t]
            }
        }

        val alignedCues = ArrayList<Cue>(cues.size)
        val alignedBits = BitVec(nEff)
        for (i in cues.indices) {
            val off = chosenKs[i] * RES
            val a = cues[i].startSec * chosenSpeed + off
            val b = cues[i].endSec * chosenSpeed + off
            alignedCues.add(Cue(a, b))
            val bi0 = (a / RES).roundToInt()
            val bi1 = (b / RES).roundToInt()
            if (bi1 > bi0) alignedBits.setRange(bi0, bi1)
        }
        val audioActiveBits = BitVec(nEff)
        for (i in 0 until nEff) {
            if (normSig[i] > 0.0) audioActiveBits.setBit(i)
        }
        val alignedR = pearson(
            audioActiveBits.intersectShiftedCount(alignedBits, 0),
            audioActiveBits.popCount,
            alignedBits.popCount,
            nEff,
        )
        var acSum = 0.0
        for (i in 5 until nEff) acSum += normSig[i] * normSig[i - 5]
        val rho5 = (acSum / max(1, nEff - 5)).coerceIn(0.0, 0.90)
        val minR = 0.12 + 0.40 * max(0.0, rho5 - 0.35)

        val peakDrop = peakSharpness(normSig, alignedCues)
        val avgPerBin = chosenDp / max(1, totCueBins).toDouble()
        var segs = 1
        for (i in 1 until chosenKs.size) {
            if (chosenKs[i] != chosenKs[i - 1]) segs++
        }
        val offsets = DoubleArray(chosenKs.size) { (chosenKs[it] * RES * 1000.0).roundToInt() / 1000.0 }
        val sortedOff = offsets.sortedArray()
        val medianOff = sortedOff[sortedOff.size / 2]
        val maxAbsOff = offsets.maxOf { abs(it) }
        val note = String.format(Locale.US, "segs=%d r=%.2f drop=%.3f avg=%.3f", segs, alignedR, peakDrop, avgPerBin)

        if (peakDrop < 0.015 || avgPerBin < 0.015 || alignedR < minR) {
            return SyncResult(false, chosenSpeed, medianOff, alignedR, "low confidence $note", peakDrop, segs)
        }
        if (abs(chosenSpeed - 1.0) < 1e-6 && maxAbsOff <= 0.25) {
            return SyncResult(false, 1.0, 0.0, alignedR, "already in sync $note", peakDrop, segs)
        }
        if (chosenDp < k0Score + 40.0) {
            return SyncResult(false, chosenSpeed, medianOff, alignedR, "no clear gain $note", peakDrop, segs)
        }
        return SyncResult(true, chosenSpeed, medianOff, alignedR, "ok $note", peakDrop, segs, offsets)
    }

    fun estimateSyncFromSpeech(
        speech: List<Pair<Double, Double>>,
        cues: List<Cue>,
        maxOffset: Double = MAX_OFFSET_SEC,
    ): SyncResult {
        if (speech.size < 20 || cues.size < 20) return SyncResult(false, reason = "not enough data")
        val span = max(speech.last().second, cues.last().endSec * 1.1) + 5.0
        val n = (span / RES).toInt() + 1
        val prob = DoubleArray(n)
        for ((a, b) in speech) {
            val i = max(0, (a / RES).roundToInt())
            val j = min(n, (b / RES).roundToInt())
            for (t in i until j) prob[t] = 1.0
        }
        val mean = prob.average()
        return estimatePiecewiseSync(DoubleArray(n) { prob[it] - mean }, cues, maxOffset)
    }

    /**
     * Decode the video's audio track directly via Android MediaExtractor + MediaCodec into
     * 0.05s dialogue-band RMS sub-frames, then compute 30s local contrast + syllabic modulation.
     */
    fun extractSpeechSignal(context: Context, videoUri: Uri): DoubleArray {
        val extractor = MediaExtractor()
        try {
            extractor.setDataSource(context, videoUri, null)
            var audioTrack = -1
            var format: MediaFormat? = null
            for (i in 0 until extractor.trackCount) {
                val f = extractor.getTrackFormat(i)
                val mime = f.getString(MediaFormat.KEY_MIME).orEmpty()
                if (mime.startsWith("audio/")) {
                    audioTrack = i
                    format = f
                    break
                }
            }
            if (audioTrack < 0 || format == null) return DoubleArray(0)
            extractor.selectTrack(audioTrack)

            val mime = format.getString(MediaFormat.KEY_MIME) ?: return DoubleArray(0)
            var sampleRate = if (format.containsKey(MediaFormat.KEY_SAMPLE_RATE)) {
                format.getInteger(MediaFormat.KEY_SAMPLE_RATE)
            } else {
                48000
            }
            var channels = if (format.containsKey(MediaFormat.KEY_CHANNEL_COUNT)) {
                max(1, format.getInteger(MediaFormat.KEY_CHANNEL_COUNT))
            } else {
                2
            }

            val codec = MediaCodec.createDecoderByType(mime)
            val subDb = ArrayList<Double>(60_000)
            try {
                codec.configure(format, null, null, 0)
                codec.start()

                val info = MediaCodec.BufferInfo()
                var inputDone = false
                var outputDone = false

                // 1st-order high-pass (280 Hz) + low-pass (3200 Hz) speech formant filter
                var hpPrevX = 0.0
                var hpPrevY = 0.0
                var lpPrevY = 0.0
                var subSamplesTarget = max(100, (sampleRate * 0.05).roundToInt())
                var accSq = 0.0
                var countInSub = 0

                fun updateFilterRates(sr: Int) {
                    sampleRate = sr
                    subSamplesTarget = max(100, (sampleRate * 0.05).roundToInt())
                }

                while (!outputDone) {
                    if (!inputDone) {
                        val inIdx = codec.dequeueInputBuffer(10_000)
                        if (inIdx >= 0) {
                            val inBuf = codec.getInputBuffer(inIdx)!!
                            val sampleSize = extractor.readSampleData(inBuf, 0)
                            if (sampleSize < 0) {
                                codec.queueInputBuffer(inIdx, 0, 0, 0L, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                                inputDone = true
                            } else {
                                val pts = extractor.sampleTime
                                codec.queueInputBuffer(inIdx, 0, sampleSize, pts, 0)
                                extractor.advance()
                            }
                        }
                    }

                    val outIdx = codec.dequeueOutputBuffer(info, 10_000)
                    when {
                        outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                            val of = codec.outputFormat
                            if (of.containsKey(MediaFormat.KEY_SAMPLE_RATE)) {
                                updateFilterRates(of.getInteger(MediaFormat.KEY_SAMPLE_RATE))
                            }
                            if (of.containsKey(MediaFormat.KEY_CHANNEL_COUNT)) {
                                channels = max(1, of.getInteger(MediaFormat.KEY_CHANNEL_COUNT))
                            }
                        }
                        outIdx >= 0 -> {
                            if (info.size > 0) {
                                val outBuf = codec.getOutputBuffer(outIdx)!!
                                outBuf.position(info.offset)
                                outBuf.limit(info.offset + info.size)
                                outBuf.order(ByteOrder.LITTLE_ENDIAN)
                                val shortBuf = outBuf.asShortBuffer()
                                val nShorts = shortBuf.remaining()
                                val frames = nShorts / channels

                                val dt = 1.0 / sampleRate.toDouble()
                                val rcHp = 1.0 / (2.0 * Math.PI * 280.0)
                                val aHp = rcHp / (rcHp + dt)
                                val rcLp = 1.0 / (2.0 * Math.PI * 3200.0)
                                val aLp = dt / (rcLp + dt)

                                var pos = 0
                                for (f in 0 until frames) {
                                    var mono = 0.0
                                    for (c in 0 until channels) {
                                        mono += shortBuf.get(pos + c).toDouble()
                                    }
                                    pos += channels
                                    val x = (mono / channels) / 32768.0
                                    val hp = aHp * (hpPrevY + x - hpPrevX)
                                    hpPrevX = x
                                    hpPrevY = hp
                                    val bp = lpPrevY + aLp * (hp - lpPrevY)
                                    lpPrevY = bp

                                    accSq += bp * bp
                                    countInSub++
                                    if (countInSub >= subSamplesTarget) {
                                        val rms = sqrt(accSq / countInSub)
                                        subDb.add(max(-70.0, 20.0 * log10(rms + 1e-6)))
                                        accSq = 0.0
                                        countInSub = 0
                                    }
                                }
                            }
                            codec.releaseOutputBuffer(outIdx, false)
                            if ((info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                                outputDone = true
                            }
                        }
                    }
                }
            } finally {
                runCatching { codec.stop() }
                runCatching { codec.release() }
            }

            val nSub = subDb.size
            val nFrames = nSub / 2
            if (nFrames < 100) return DoubleArray(0)

            val rmsDb = DoubleArray(nFrames) { 0.5 * (subDb[2 * it] + subDb[2 * it + 1]) }
            val mod = DoubleArray(nFrames) { f ->
                val s0 = max(1, 2 * f - 4)
                val s1 = min(nSub, 2 * f + 6)
                if (s1 > s0) {
                    var sumD = 0.0
                    for (j in s0 until s1) sumD += abs(subDb[j] - subDb[j - 1])
                    sumD / (s1 - s0)
                } else {
                    0.0
                }
            }

            val sDb = rmsDb.sortedArray()
            val p15 = sDb[(nFrames * 0.15).toInt()]
            val p85 = sDb[(nFrames * 0.85).toInt()]
            val gSpan = max(6.0, p85 - p15)
            val gMid = p15 + 0.40 * gSpan
            val gScale = max(2.5, 0.22 * gSpan)

            val pref = DoubleArray(nFrames + 1)
            for (i in 0 until nFrames) pref[i + 1] = pref[i] + rmsDb[i]

            val sMod = mod.sortedArray()
            val modRef = max(1.5, sMod[(nFrames * 0.65).toInt()])
            val winHalf = 150

            val prob = DoubleArray(nFrames) { f ->
                val lo = max(0, f - winHalf)
                val hi = min(nFrames, f + winHalf + 1)
                val locMean = (pref[hi] - pref[lo]) / (hi - lo)
                val locP = 1.0 / (1.0 + exp(-((rmsDb[f] - (locMean - 1.0)) / 3.8).coerceIn(-8.0, 8.0)))
                val globP = 1.0 / (1.0 + exp(-((rmsDb[f] - gMid) / gScale).coerceIn(-8.0, 8.0)))
                val modW = 0.72 + 0.28 * min(1.5, mod[f] / modRef)
                (0.62 * locP + 0.38 * globP) * modW
            }
            val meanP = prob.average()
            return DoubleArray(nFrames) { prob[it] - meanP }
        } catch (_: Throwable) {
            return DoubleArray(0)
        } finally {
            runCatching { extractor.release() }
        }
    }

    @Synchronized
    fun autoSyncSubtitleFile(context: Context, videoUri: Uri, subFile: File): SyncResult {
        val ext = subFile.extension.lowercase(Locale.ROOT)
        if (ext != "srt" && ext != "vtt") return SyncResult(false, reason = "unsupported format")
        if (!subFile.isFile) return SyncResult(false, reason = "file missing")

        val backup = File(subFile.parentFile, subFile.name + ".orig")
        if (backup.isFile) {
            subFile.writeText(backup.readText(Charsets.UTF_8), Charsets.UTF_8)
        }
        val text = subFile.readText(Charsets.UTF_8)
        val cues = parseCues(text)
        if (cues.size < 20) return SyncResult(false, reason = "not enough cues")

        val signal = extractSpeechSignal(context, videoUri)
        val res = estimatePiecewiseSync(signal, cues)
        if (res.applied) {
            if (!backup.exists()) backup.writeText(text, Charsets.UTF_8)
            val updated = if (res.cueOffsets.size == cues.size) {
                applyPiecewiseSyncToText(text, res.speed, res.cueOffsets)
            } else {
                applySyncToText(text, res.speed, res.offsetSec)
            }
            subFile.writeText(updated, Charsets.UTF_8)
        }
        return res
    }
}
