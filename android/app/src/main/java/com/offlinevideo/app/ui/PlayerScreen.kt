package com.offlinevideo.app.ui

import android.app.Activity
import android.content.ContentValues
import android.content.Context
import android.content.pm.ActivityInfo
import android.graphics.Bitmap
import android.graphics.Color as AndroidColor
import android.media.MediaMetadataRetriever
import android.media.audiofx.LoudnessEnhancer
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.TypedValue
import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Audiotrack
import androidx.compose.material.icons.filled.BookmarkAdd
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Forward10
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Replay10
import androidx.compose.material.icons.filled.ScreenRotation
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.Subtitles
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import com.offlinevideo.app.core.LibraryRepository
import com.offlinevideo.app.model.LocalSubtitle
import com.offlinevideo.app.model.SubtitleStyle
import com.offlinevideo.app.model.VideoItem
import com.offlinevideo.app.playback.PlaybackSessionHolder
import com.offlinevideo.app.playback.shouldPauseOnStop
import com.offlinevideo.app.subtitles.SubtitleAutoSync
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

@kotlin.OptIn(ExperimentalMaterial3Api::class)
@OptIn(UnstableApi::class)
@Composable
fun PlayerScreen(
    initialVideoId: Long,
    startPosOverrideSec: Double?,
    repo: LibraryRepository,
    lang: String,
    isTablet: Boolean,
    undoController: UndoToastController? = null,
    onExit: () -> Unit,
) {
    val context = LocalContext.current
    val activity = context as? Activity
    val lifecycleOwner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()

    var currentVideoId by remember { mutableLongStateOf(initialVideoId) }
    var video by remember(currentVideoId) { mutableStateOf(repo.getVideo(currentVideoId)) }
    val item = video ?: run {
        LaunchedEffect(Unit) { onExit() }
        return
    }

    var localSubs by remember(currentVideoId) { mutableStateOf(repo.listLocalSubtitles(currentVideoId)) }
    var bookmarks by remember(currentVideoId) { mutableStateOf(repo.listBookmarks(currentVideoId)) }
    var style by remember { mutableStateOf(repo.getSubtitleStyle()) }
    var nightMode by remember { mutableStateOf(repo.getNightMode()) }
    var backgroundAudio by remember { mutableStateOf(repo.getBackgroundAudio()) }
    val currentBgAudio by rememberUpdatedState(backgroundAudio)
    var subReloadNonce by remember { mutableIntStateOf(0) }

    var isPlaying by remember { mutableStateOf(true) }
    var positionSec by remember { mutableDoubleStateOf(0.0) }
    var durationSec by remember { mutableDoubleStateOf(item.durationSec) }
    var playbackSpeed by remember(currentVideoId) { mutableFloatStateOf(item.playbackSpeed.coerceIn(0.5f, 2.0f)) }

    var hudVisible by remember { mutableStateOf(true) }
    var lastInteractionMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var activeSheet by remember { mutableStateOf("") } // "" | "audio" | "subs" | "style" | "tools" | "info"
    var toastMsg by remember { mutableStateOf("") }

    // A-B loop & Sleep Timer & Up Next
    var abA by remember(currentVideoId) { mutableStateOf<Double?>(null) }
    var abB by remember(currentVideoId) { mutableStateOf<Double?>(null) }
    var sleepRemainingSec by remember { mutableIntStateOf(0) }
    var sleepAtEof by remember { mutableStateOf(false) }
    var nextCandidate by remember { mutableStateOf<VideoItem?>(null) }
    var nextCountdown by remember { mutableIntStateOf(0) }

    fun showToast(msg: String) {
        toastMsg = msg
    }

    LaunchedEffect(toastMsg) {
        if (toastMsg.isNotEmpty()) {
            delay(2000)
            toastMsg = ""
        }
    }

    val exoPlayer = remember {
        PlaybackSessionHolder.acquirePlayer(context)
    }

    var loudnessEnhancer by remember { mutableStateOf<LoudnessEnhancer?>(null) }

    // Immersive fullscreen & keep screen on
    DisposableEffect(activity) {
        val window = activity?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val controller = if (window != null) WindowCompat.getInsetsController(window, window.decorView) else null
        controller?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        controller?.hide(WindowInsetsCompat.Type.systemBars())
        onDispose {
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            controller?.show(WindowInsetsCompat.Type.systemBars())
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    fun buildPreparedMediaItem(v: VideoItem, subs: List<LocalSubtitle>, st: SubtitleStyle): MediaItem {
        val metadata = MediaMetadata.Builder()
            .setTitle(v.displayTitle)
            .setSubtitle(v.seriesName.ifBlank { "OfflineVideo" })
            .setArtist(v.seriesName.ifBlank { "OfflineVideo" })
            .build()
        val builder = MediaItem.Builder()
            .setUri(Uri.parse(v.uriString))
            .setMediaMetadata(metadata)
        val key = v.selectedSubtitleKey
        if (key.startsWith("ext:")) {
            val sid = key.removePrefix("ext:").toLongOrNull()
            val sub = subs.firstOrNull { it.id == sid }
            val rawFile = sub?.let { File(it.filePath) }
            if (sub != null && rawFile != null && rawFile.isFile) {
                val effectiveFile = if (abs(st.delaySec) > 0.01 || abs(st.speed - 1.0) > 1e-4) {
                    runCatching {
                        val rawTxt = rawFile.readText(Charsets.UTF_8)
                        val transformed = SubtitleAutoSync.applySyncToText(rawTxt, st.speed, st.delaySec)
                        val tmp = File(context.cacheDir, "live_sub_${sub.id}.${rawFile.extension.ifBlank { "srt" }}")
                        tmp.writeText(transformed, Charsets.UTF_8)
                        tmp
                    }.getOrDefault(rawFile)
                } else {
                    rawFile
                }
                val mime = when (effectiveFile.extension.lowercase(Locale.ROOT)) {
                    "vtt" -> MimeTypes.TEXT_VTT
                    "ass", "ssa" -> MimeTypes.TEXT_SSA
                    else -> MimeTypes.APPLICATION_SUBRIP
                }
                val subCfg = MediaItem.SubtitleConfiguration.Builder(Uri.fromFile(effectiveFile))
                    .setMimeType(mime)
                    .setLanguage(sub.languageCode)
                    .setLabel(sub.languageLabel)
                    .setSelectionFlags(C.SELECTION_FLAG_DEFAULT)
                    .build()
                builder.setSubtitleConfigurations(listOf(subCfg))
            }
        }
        return builder.build()
    }

    // Load or reload MediaItem when videoId, selected subtitle, live sync offset/speed, or resync nonce changes
    var loadedVideoId by remember { mutableLongStateOf(-1L) }
    LaunchedEffect(currentVideoId, item.selectedSubtitleKey, style.delaySec, style.speed, subReloadNonce) {
        val firstLoadForVid = loadedVideoId != currentVideoId
        val targetPosMs = if (firstLoadForVid) {
            val startSec = if (currentVideoId == initialVideoId && startPosOverrideSec != null) {
                startPosOverrideSec
            } else if (item.isCompleted) {
                0.0
            } else {
                item.playbackPositionSec
            }
            loadedVideoId = currentVideoId
            (startSec * 1000.0).toLong().coerceAtLeast(0L)
        } else {
            exoPlayer.currentPosition.coerceAtLeast(0L)
        }

        val wasPlaying = if (firstLoadForVid) true else exoPlayer.playWhenReady
        val mediaItem = withContext(Dispatchers.IO) { buildPreparedMediaItem(item, localSubs, style) }
        exoPlayer.setMediaItem(mediaItem, targetPosMs)
        val disableText = item.selectedSubtitleKey.isBlank()
        exoPlayer.trackSelectionParameters = exoPlayer.trackSelectionParameters
            .buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, disableText)
            .build()
        exoPlayer.playbackParameters = PlaybackParameters(playbackSpeed)
        exoPlayer.prepare()
        exoPlayer.playWhenReady = wasPlaying
    }

    // Apply Night Mode via LoudnessEnhancer
    LaunchedEffect(nightMode, exoPlayer.audioSessionId) {
        runCatching {
            val sid = exoPlayer.audioSessionId
            if (sid != C.AUDIO_SESSION_ID_UNSET && sid > 0) {
                val le = loudnessEnhancer ?: LoudnessEnhancer(sid).also { loudnessEnhancer = it }
                le.setTargetGain(if (nightMode) 900 else 0)
                le.enabled = nightMode
            }
        }
    }

    fun persistNow(completedOverride: Boolean? = null) {
        val pos = (exoPlayer.currentPosition / 1000.0).coerceAtLeast(0.0)
        val dur = if (exoPlayer.duration > 0) exoPlayer.duration / 1000.0 else durationSec
        val done = completedOverride ?: (dur > 30.0 && pos >= dur - 3.0)
        repo.updatePlaybackState(
            videoId = currentVideoId,
            positionSec = if (done) 0.0 else pos,
            isCompleted = done,
            playbackSpeed = playbackSpeed,
        )
    }

    // Player listener & lifecycle cleanup
    DisposableEffect(exoPlayer) {
        val listener = object : Player.Listener {
            override fun onIsPlayingChanged(playing: Boolean) {
                isPlaying = playing
                if (!playing) persistNow()
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                if (exoPlayer.duration > 0) {
                    durationSec = exoPlayer.duration / 1000.0
                }
                if (playbackState == Player.STATE_ENDED) {
                    persistNow(completedOverride = true)
                    if (sleepAtEof) {
                        sleepAtEof = false
                        exoPlayer.pause()
                    } else {
                        val nxt = repo.getUpNext(currentVideoId)
                        if (nxt != null) {
                            nextCandidate = nxt
                            nextCountdown = 8
                        }
                    }
                }
            }
        }
        exoPlayer.addListener(listener)
        val lifeObs = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_PAUSE -> {
                    persistNow()
                }
                Lifecycle.Event.ON_STOP -> {
                    persistNow()
                    val finishing = activity?.isFinishing == true
                    if (shouldPauseOnStop(currentBgAudio, finishing)) {
                        exoPlayer.pause()
                    } else {
                        exoPlayer.trackSelectionParameters = exoPlayer.trackSelectionParameters
                            .buildUpon()
                            .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, true)
                            .build()
                    }
                }
                Lifecycle.Event.ON_START -> {
                    if (exoPlayer.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_VIDEO)) {
                        exoPlayer.trackSelectionParameters = exoPlayer.trackSelectionParameters
                            .buildUpon()
                            .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, false)
                            .build()
                    }
                }
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(lifeObs)

        onDispose {
            persistNow()
            lifecycleOwner.lifecycle.removeObserver(lifeObs)
            exoPlayer.removeListener(listener)
            runCatching { loudnessEnhancer?.release() }
            PlaybackSessionHolder.releaseAll(context)
        }
    }

    // 250ms position ticker + A-B loop + 2s persistence + sleep timer + HUD auto-hide
    LaunchedEffect(exoPlayer, currentVideoId) {
        var ticks = 0
        var watchedAccum = 0.0
        while (true) {
            delay(250)
            ticks++
            if (exoPlayer.duration > 0) durationSec = exoPlayer.duration / 1000.0
            positionSec = (exoPlayer.currentPosition / 1000.0).coerceAtLeast(0.0)

            val loopA = abA
            val loopB = abB
            if (loopA != null && loopB != null && loopB > loopA + 0.3 && positionSec >= loopB) {
                exoPlayer.seekTo((loopA * 1000.0).toLong())
            }

            if (exoPlayer.isPlaying) {
                watchedAccum += 0.25
            }

            if (ticks % 8 == 0) { // every 2.0s
                persistNow()
                if (watchedAccum >= 2.0) {
                    repo.recordWatchProgress(currentVideoId, positionSec, watchedAccum)
                    watchedAccum = 0.0
                }
            }

            if (ticks % 4 == 0 && sleepRemainingSec > 0) {
                sleepRemainingSec--
                if (sleepRemainingSec == 0) {
                    exoPlayer.pause()
                }
            }

            if (hudVisible && exoPlayer.isPlaying && activeSheet.isEmpty() &&
                System.currentTimeMillis() - lastInteractionMs > 3200L
            ) {
                hudVisible = false
            }
        }
    }

    // Up Next 8s countdown
    LaunchedEffect(nextCandidate, nextCountdown) {
        val nxt = nextCandidate ?: return@LaunchedEffect
        if (nextCountdown <= 0) {
            nextCandidate = null
            currentVideoId = nxt.id
            video = repo.getVideo(nxt.id)
            localSubs = repo.listLocalSubtitles(nxt.id)
            bookmarks = repo.listBookmarks(nxt.id)
        } else {
            delay(1000)
            nextCountdown--
        }
    }

    BackHandler {
        persistNow()
        onExit()
    }

    fun wakeHud() {
        hudVisible = true
        lastInteractionMs = System.currentTimeMillis()
    }

    Box(modifier = Modifier.fillMaxSize().background(Color.Black)) {
        // Video surface + Media3 SubtitleView styled live
        AndroidView(
            factory = { ctx ->
                PlayerView(ctx).apply {
                    useController = false
                    player = exoPlayer
                    keepScreenOn = true
                }
            },
            update = { pv ->
                pv.subtitleView?.let { sv ->
                    val fg = runCatching { AndroidColor.parseColor(style.textColorHex) }.getOrDefault(AndroidColor.WHITE)
                    val alpha = (style.backOpacityPct.coerceIn(0, 100) * 255) / 100
                    val bg = AndroidColor.argb(alpha, 0, 0, 0)
                    val edgeType = if (alpha > 0) CaptionStyleCompat.EDGE_TYPE_NONE else CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW
                    sv.setStyle(
                        CaptionStyleCompat(
                            fg,
                            bg,
                            AndroidColor.TRANSPARENT,
                            edgeType,
                            AndroidColor.BLACK,
                            null,
                        ),
                    )
                    sv.setFixedTextSize(TypedValue.COMPLEX_UNIT_SP, style.fontSizeSp.toFloat())
                    sv.setBottomPaddingFraction(style.bottomMarginPct.coerceIn(2, 30) / 100f)
                }
            },
            modifier = Modifier
                .fillMaxSize()
                .pointerInput(Unit) {
                    detectTapGestures(
                        onTap = {
                            if (hudVisible) hudVisible = false else wakeHud()
                        },
                        onDoubleTap = { offset ->
                            val deltaMs = if (offset.x < size.width / 2f) -10_000L else 10_000L
                            exoPlayer.seekTo((exoPlayer.currentPosition + deltaMs).coerceAtLeast(0L))
                            wakeHud()
                        },
                    )
                },
        )

        // Top & Bottom HUD Overlays
        AnimatedVisibility(
            visible = hudVisible,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.fillMaxSize(),
        ) {
            Box(modifier = Modifier.fillMaxSize()) {
                // Top HUD
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .fillMaxWidth()
                        .background(KinoColors.BgHud)
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                ) {
                    IconButton(onClick = {
                        persistNow()
                        onExit()
                    }) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = null, tint = KinoColors.TextPrimary)
                    }
                    Text(
                        text = item.displayTitle,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = KinoColors.TextPrimary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f).padding(horizontal = 6.dp),
                    )
                    if (abA != null) {
                        val abTxt = if (abB != null) "A-B ${formatDuration(abA!!)}-${formatDuration(abB!!)}" else "A ${formatDuration(abA!!)}"
                        Text(
                            text = abTxt,
                            fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace,
                            color = KinoColors.AccentPrimary,
                            modifier = Modifier.padding(end = 6.dp),
                        )
                    }
                    IconButton(onClick = {
                        wakeHud()
                        repo.addBookmark(currentVideoId, positionSec, "Scene ${formatDuration(positionSec)}")
                        bookmarks = repo.listBookmarks(currentVideoId)
                        showToast(I18n.tr("pl.bookmark_added", lang))
                    }) {
                        Icon(Icons.Default.BookmarkAdd, contentDescription = null, tint = KinoColors.TextPrimary)
                    }
                    IconButton(onClick = {
                        wakeHud()
                        scope.launch(Dispatchers.IO) {
                            val ok = captureFrameToGallery(context, Uri.parse(item.uriString), positionSec, item.displayTitle)
                            withContext(Dispatchers.Main) {
                                if (ok) showToast(I18n.tr("pl.snapshot_saved", lang))
                            }
                        }
                    }) {
                        Icon(Icons.Default.CameraAlt, contentDescription = null, tint = KinoColors.TextPrimary)
                    }
                    IconButton(onClick = {
                        wakeHud()
                        activity?.let { act ->
                            val cur = act.requestedOrientation
                            act.requestedOrientation = if (cur == ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE) {
                                ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                            } else {
                                ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                            }
                        }
                    }) {
                        Icon(Icons.Default.ScreenRotation, contentDescription = null, tint = KinoColors.TextPrimary)
                    }
                    IconButton(onClick = {
                        wakeHud()
                        activeSheet = "info"
                    }) {
                        Icon(Icons.Default.Info, contentDescription = null, tint = KinoColors.TextPrimary)
                    }
                }

                // Bottom HUD
                Column(
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .fillMaxWidth()
                        .background(KinoColors.BgHud)
                        .padding(horizontal = 14.dp, vertical = 10.dp),
                ) {
                    VelocityTiltSeekBar(
                        positionSec = positionSec,
                        durationSec = durationSec,
                        bookmarks = bookmarks.map { it.positionSec },
                        abA = abA,
                        abB = abB,
                        onSeek = { targetSec ->
                            wakeHud()
                            positionSec = targetSec
                            exoPlayer.seekTo((targetSec * 1000.0).toLong())
                        },
                    )
                    Spacer(Modifier.height(4.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    ) {
                        IconButton(onClick = {
                            wakeHud()
                            if (exoPlayer.isPlaying) exoPlayer.pause() else exoPlayer.play()
                        }) {
                            Icon(
                                imageVector = if (isPlaying) Icons.Default.Pause else Icons.Default.PlayArrow,
                                contentDescription = null,
                                tint = KinoColors.AccentPrimary,
                                modifier = Modifier.size(28.dp),
                            )
                        }
                        IconButton(onClick = {
                            wakeHud()
                            exoPlayer.seekTo((exoPlayer.currentPosition - 10_000L).coerceAtLeast(0L))
                        }) {
                            Icon(Icons.Default.Replay10, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                        IconButton(onClick = {
                            wakeHud()
                            exoPlayer.seekTo(exoPlayer.currentPosition + 10_000L)
                        }) {
                            Icon(Icons.Default.Forward10, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                        KinoSecondaryButton(
                            text = I18n.tr("pl.skip_intro", lang),
                            onClick = {
                                wakeHud()
                                exoPlayer.seekTo(exoPlayer.currentPosition + item.skipIntroSec * 1000L)
                            },
                            leading = { Icon(Icons.Default.SkipNext, contentDescription = null, modifier = Modifier.size(16.dp)) },
                        )
                        Spacer(Modifier.width(10.dp))
                        Text(
                            text = "${formatDuration(positionSec)} / ${formatDuration(durationSec)}",
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                            color = KinoColors.TextPrimary,
                        )
                        Spacer(Modifier.width(12.dp))
                        IconButton(onClick = { wakeHud(); activeSheet = "tools" }) {
                            Icon(Icons.Default.Speed, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                        IconButton(onClick = { wakeHud(); activeSheet = "audio" }) {
                            Icon(Icons.Default.Audiotrack, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                        IconButton(onClick = { wakeHud(); activeSheet = "subs" }) {
                            Icon(Icons.Default.Subtitles, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                        IconButton(onClick = { wakeHud(); activeSheet = "style" }) {
                            Icon(Icons.Default.Tune, contentDescription = null, tint = KinoColors.TextPrimary)
                        }
                    }
                }
            }
        }

        // Up Next countdown card
        val nxt = nextCandidate
        if (nxt != null) {
            Column(
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(end = 20.dp, bottom = 92.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(KinoColors.BgElevated)
                    .border(1.dp, KinoColors.AccentPrimary, RoundedCornerShape(10.dp))
                    .padding(14.dp),
            ) {
                Text("${I18n.tr("pl.up_next", lang)} (${nextCountdown}s)", fontSize = 12.sp, color = KinoColors.AccentPrimary, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                Text(nxt.displayTitle, fontSize = 14.sp, color = KinoColors.TextPrimary, fontWeight = FontWeight.Medium)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    KinoPrimaryButton(text = I18n.tr("btn.watch", lang), onClick = { nextCountdown = 0 })
                    KinoSecondaryButton(text = I18n.tr("btn.cancel", lang), onClick = { nextCandidate = null })
                }
            }
        }

        // Toast pill
        if (toastMsg.isNotEmpty()) {
            Box(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .padding(top = 64.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(KinoColors.BgElevated)
                    .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(8.dp))
                    .padding(horizontal = 14.dp, vertical = 8.dp),
            ) {
                Text(toastMsg, fontSize = 13.sp, color = KinoColors.TextPrimary)
            }
        }
    }

    // Bottom Sheets for Audio, Subtitles, Style & Sync, Speed & Tools, and Live Info Drawer
    if (activeSheet.isNotEmpty()) {
        ModalBottomSheet(
            onDismissRequest = { activeSheet = "" },
            containerColor = KinoColors.BgElevated,
            contentColor = KinoColors.TextPrimary,
        ) {
            when (activeSheet) {
                "audio" -> AudioAndNightSheet(
                    tracks = exoPlayer.currentTracks,
                    nightMode = nightMode,
                    backgroundAudio = backgroundAudio,
                    lang = lang,
                    onSelectAudioGroup = { groupIndex ->
                        val audioGroups = exoPlayer.currentTracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
                        val g = audioGroups.getOrNull(groupIndex)
                        if (g != null) {
                            exoPlayer.trackSelectionParameters = exoPlayer.trackSelectionParameters
                                .buildUpon()
                                .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, 0))
                                .build()
                            repo.updatePlaybackState(currentVideoId, selectedAudioIndex = groupIndex)
                        }
                    },
                    onToggleNightMode = { enabled ->
                        nightMode = enabled
                        repo.setNightMode(enabled)
                    },
                    onToggleBackgroundAudio = { enabled ->
                        backgroundAudio = enabled
                        repo.setBackgroundAudio(enabled)
                    },
                )
                "subs" -> SubtitlesPickerSheet(
                    video = item,
                    tracks = exoPlayer.currentTracks,
                    localSubs = localSubs,
                    lang = lang,
                    onSelectKey = { key ->
                        repo.updatePlaybackState(currentVideoId, selectedSubtitleKey = key)
                        video = repo.getVideo(currentVideoId)
                        if (key.startsWith("emb:")) {
                            val idx = key.removePrefix("emb:").toIntOrNull() ?: 0
                            val textGroups = exoPlayer.currentTracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }
                            val g = textGroups.getOrNull(idx)
                            if (g != null) {
                                exoPlayer.trackSelectionParameters = exoPlayer.trackSelectionParameters
                                    .buildUpon()
                                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                                    .setOverrideForType(TrackSelectionOverride(g.mediaTrackGroup, 0))
                                    .build()
                            }
                        }
                    },
                    onOpenSearch = { activeSheet = "info" },
                )
                "style" -> SubtitleStyleAndSyncSheet(
                    style = style,
                    lang = lang,
                    onStyleChange = { updated ->
                        val clamped = updated.clamped()
                        style = clamped
                        repo.saveSubtitleStyle(clamped)
                    },
                )
                "tools" -> SpeedAndToolsSheet(
                    speed = playbackSpeed,
                    abA = abA,
                    abB = abB,
                    sleepRemainingSec = sleepRemainingSec,
                    sleepAtEof = sleepAtEof,
                    lang = lang,
                    onSpeedSelect = { sp ->
                        playbackSpeed = sp
                        exoPlayer.playbackParameters = PlaybackParameters(sp)
                        repo.updatePlaybackState(currentVideoId, playbackSpeed = sp)
                    },
                    onCycleAb = {
                        if (abA == null) {
                            abA = positionSec
                            abB = null
                        } else if (abB == null) {
                            abB = maxOf(abA!! + 1.0, positionSec)
                        } else {
                            abA = null
                            abB = null
                        }
                    },
                    onClearAb = {
                        abA = null
                        abB = null
                    },
                    onSleepMinutes = { mins ->
                        sleepAtEof = mins == -1
                        sleepRemainingSec = if (mins > 0) mins * 60 else 0
                    },
                )
                "info" -> Box(modifier = Modifier.fillMaxHeight(0.88f)) {
                    InfoScreen(
                        videoId = currentVideoId,
                        repo = repo,
                        lang = lang,
                        isTablet = isTablet,
                        compactSheet = true,
                        undoController = undoController,
                        onBack = { activeSheet = "" },
                        onPlay = { _, jumpPos ->
                            if (jumpPos != null) exoPlayer.seekTo((jumpPos * 1000.0).toLong())
                            activeSheet = ""
                        },
                        onDeleted = {
                            activeSheet = ""
                            onExit()
                        },
                        onSubtitlesUpdated = {
                            video = repo.getVideo(currentVideoId)
                            localSubs = repo.listLocalSubtitles(currentVideoId)
                            bookmarks = repo.listBookmarks(currentVideoId)
                            style = repo.getSubtitleStyle()
                            subReloadNonce++
                        },
                        onShowMessage = { showToast(it) },
                    )
                    if (undoController != null) {
                        KinoUndoToastHost(
                            controller = undoController,
                            modifier = Modifier
                                .align(Alignment.BottomCenter)
                                .padding(horizontal = 16.dp, vertical = 14.dp),
                        )
                    }
                }
            }
            Spacer(Modifier.height(18.dp))
        }
    }
}

@Composable
private fun VelocityTiltSeekBar(
    positionSec: Double,
    durationSec: Double,
    bookmarks: List<Double>,
    abA: Double?,
    abB: Double?,
    onSeek: (Double) -> Unit,
) {
    var widthPx by remember { mutableFloatStateOf(1f) }
    var dragging by remember { mutableStateOf(false) }
    var dragRatio by remember { mutableFloatStateOf(0f) }
    var tiltDeg by remember { mutableFloatStateOf(0f) }
    var lastDragTimeMs by remember { mutableLongStateOf(0L) }
    val density = LocalDensity.current

    val activeRatio = if (dragging) {
        dragRatio
    } else if (durationSec > 0.0) {
        (positionSec / durationSec).toFloat().coerceIn(0f, 1f)
    } else {
        0f
    }

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(42.dp)
            .onSizeChanged { widthPx = it.width.toFloat().coerceAtLeast(1f) }
            .pointerInput(durationSec) {
                detectHorizontalDragGestures(
                    onDragStart = { offset ->
                        dragging = true
                        dragRatio = (offset.x / widthPx).coerceIn(0f, 1f)
                        lastDragTimeMs = System.currentTimeMillis()
                    },
                    onHorizontalDrag = { change, dragAmount ->
                        change.consume()
                        val now = System.currentTimeMillis()
                        val dt = (now - lastDragTimeMs).coerceAtLeast(4L)
                        val vel = dragAmount / dt.toFloat()
                        val instTilt = (-vel * 16f).coerceIn(-14f, 14f)
                        tiltDeg = tiltDeg * 0.55f + instTilt * 0.45f
                        lastDragTimeMs = now
                        dragRatio = ((change.position.x) / widthPx).coerceIn(0f, 1f)
                    },
                    onDragEnd = {
                        val target = dragRatio * durationSec
                        dragging = false
                        tiltDeg = 0f
                        onSeek(target)
                    },
                    onDragCancel = {
                        dragging = false
                        tiltDeg = 0f
                    },
                )
            }
            .pointerInput(durationSec) {
                detectTapGestures { offset ->
                    val r = (offset.x / widthPx).coerceIn(0f, 1f)
                    onSeek(r * durationSec)
                }
            },
    ) {
        if (dragging && durationSec > 0.0) {
            val pillX = (activeRatio * widthPx).roundToInt() - with(density) { 28.dp.roundToPx() }
            Box(
                modifier = Modifier
                    .offset { IntOffset(pillX.coerceIn(0, (widthPx.roundToInt() - 100).coerceAtLeast(0)), 0) }
                    .graphicsLayer(rotationZ = tiltDeg)
                    .clip(RoundedCornerShape(5.dp))
                    .background(KinoColors.BgElevated)
                    .border(1.dp, KinoColors.BorderHover, RoundedCornerShape(5.dp))
                    .padding(horizontal = 7.dp, vertical = 2.dp),
            ) {
                Text(
                    text = formatDuration(activeRatio * durationSec),
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                    color = KinoColors.TextPrimary,
                )
            }
        }

        Canvas(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .height(18.dp),
        ) {
            val trackH = if (dragging) 6.dp.toPx() else 4.dp.toPx()
            val cy = size.height / 2f
            val topY = cy - trackH / 2f
            drawRoundRect(
                color = KinoColors.BorderHairline,
                topLeft = Offset(0f, topY),
                size = Size(size.width, trackH),
                cornerRadius = CornerRadius(trackH / 2f, trackH / 2f),
            )

            val fillW = size.width * activeRatio
            if (fillW > 0f) {
                drawRoundRect(
                    color = KinoColors.AccentPrimary,
                    topLeft = Offset(0f, topY),
                    size = Size(fillW, trackH),
                    cornerRadius = CornerRadius(trackH / 2f, trackH / 2f),
                )
            }

            if (durationSec > 0.0 && abA != null) {
                val ax = (abA / durationSec).toFloat().coerceIn(0f, 1f) * size.width
                if (abB != null && abB > abA) {
                    val bx = (abB / durationSec).toFloat().coerceIn(0f, 1f) * size.width
                    drawRect(
                        color = KinoColors.AccentHover.copy(alpha = 0.45f),
                        topLeft = Offset(ax, topY - 2f),
                        size = Size((bx - ax).coerceAtLeast(2f), trackH + 4f),
                    )
                }
                drawRect(color = KinoColors.AccentHover, topLeft = Offset(ax - 1.5f, topY - 4f), size = Size(3f, trackH + 8f))
            }

            if (durationSec > 0.0) {
                for (bm in bookmarks) {
                    val bx = (bm / durationSec).toFloat().coerceIn(0f, 1f) * size.width
                    drawRect(
                        color = KinoColors.TextPrimary,
                        topLeft = Offset(bx - 1f, topY - 2f),
                        size = Size(2f, trackH + 4f),
                    )
                }
            }

            val r = if (dragging) 7.dp.toPx() else 5.dp.toPx()
            drawCircle(color = KinoColors.AccentPrimary, radius = r, center = Offset(fillW, cy))
            drawCircle(color = KinoColors.TextPrimary, radius = r * 0.55f, center = Offset(fillW, cy))
        }
    }
}

@OptIn(UnstableApi::class)
@Composable
private fun AudioAndNightSheet(
    tracks: Tracks,
    nightMode: Boolean,
    backgroundAudio: Boolean,
    lang: String,
    onSelectAudioGroup: (Int) -> Unit,
    onToggleNightMode: (Boolean) -> Unit,
    onToggleBackgroundAudio: (Boolean) -> Unit,
) {
    val audioGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(I18n.tr("pl.audio", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        for ((idx, g) in audioGroups.withIndex()) {
            val fmt = g.getTrackFormat(0)
            val lbl = listOfNotNull(
                fmt.language?.uppercase(Locale.ROOT),
                fmt.label,
                if (fmt.channelCount > 0) "${fmt.channelCount}ch" else null,
            ).joinToString(" - ").ifBlank { "Track ${idx + 1}" }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().clickable { onSelectAudioGroup(idx) },
            ) {
                RadioButton(selected = g.isSelected, onClick = { onSelectAudioGroup(idx) })
                Text(lbl, fontSize = 14.sp)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text(I18n.tr("pl.night_mode", lang), fontSize = 14.sp, modifier = Modifier.weight(1f).padding(end = 12.dp))
            Switch(checked = nightMode, onCheckedChange = onToggleNightMode)
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text(I18n.tr("pl.bg_audio", lang), fontSize = 14.sp, modifier = Modifier.weight(1f).padding(end = 12.dp))
            Switch(checked = backgroundAudio, onCheckedChange = onToggleBackgroundAudio)
        }
    }
}

@OptIn(UnstableApi::class)
@Composable
private fun SubtitlesPickerSheet(
    video: VideoItem,
    tracks: Tracks,
    localSubs: List<LocalSubtitle>,
    lang: String,
    onSelectKey: (String) -> Unit,
    onOpenSearch: () -> Unit,
) {
    val embGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }
    Column(
        modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(I18n.tr("pl.subs", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().clickable { onSelectKey("") }) {
            RadioButton(selected = video.selectedSubtitleKey.isBlank(), onClick = { onSelectKey("") })
            Text(I18n.tr("sub.off", lang), fontSize = 14.sp)
        }
        for ((idx, g) in embGroups.withIndex()) {
            val fmt = g.getTrackFormat(0)
            if (fmt.id?.startsWith("ext") == true) continue
            val key = "emb:$idx"
            val lbl = listOfNotNull(fmt.language?.uppercase(Locale.ROOT), fmt.label).joinToString(" ").ifBlank { "Embedded #${idx + 1}" }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().clickable { onSelectKey(key) }) {
                RadioButton(selected = video.selectedSubtitleKey == key, onClick = { onSelectKey(key) })
                Text(lbl, fontSize = 14.sp)
            }
        }
        for (sub in localSubs) {
            val key = "ext:${sub.id}"
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().clickable { onSelectKey(key) }) {
                RadioButton(selected = video.selectedSubtitleKey == key, onClick = { onSelectKey(key) })
                Text("${sub.languageLabel} (${sub.languageCode}) - ${sub.title}", fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Spacer(Modifier.height(4.dp))
        KinoPrimaryButton(text = I18n.tr("sub.find_title", lang), onClick = onOpenSearch, modifier = Modifier.fillMaxWidth())
    }
}

@Composable
private fun SubtitleStyleAndSyncSheet(
    style: SubtitleStyle,
    lang: String,
    onStyleChange: (SubtitleStyle) -> Unit,
) {
    Column(
        modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text(I18n.tr("pl.style", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)

        Text("${I18n.tr("pl.font_size", lang)}: ${style.fontSizeSp} sp", fontSize = 13.sp, color = KinoColors.TextSecondary)
        Slider(
            value = style.fontSizeSp.toFloat(),
            onValueChange = { onStyleChange(style.copy(fontSizeSp = it.roundToInt())) },
            valueRange = 16f..44f,
        )

        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            for ((hex, col) in listOf("#F2F0EC" to Color(0xFFF2F0EC), "#F4D06F" to Color(0xFFF4D06F), "#B8BEC8" to Color(0xFFB8BEC8))) {
                Box(
                    modifier = Modifier
                        .size(30.dp)
                        .clip(CircleShape)
                        .background(col)
                        .border(2.dp, if (style.textColorHex.equals(hex, true)) KinoColors.AccentPrimary else KinoColors.BorderHairline, CircleShape)
                        .clickable { onStyleChange(style.copy(textColorHex = hex)) },
                )
            }
        }

        Text("${I18n.tr("pl.bg_opacity", lang)}: ${style.backOpacityPct}%", fontSize = 13.sp, color = KinoColors.TextSecondary)
        Slider(
            value = style.backOpacityPct.toFloat(),
            onValueChange = { onStyleChange(style.copy(backOpacityPct = it.roundToInt())) },
            valueRange = 0f..100f,
        )

        Text("${I18n.tr("pl.bottom_pos", lang)}: ${style.bottomMarginPct}%", fontSize = 13.sp, color = KinoColors.TextSecondary)
        Slider(
            value = style.bottomMarginPct.toFloat(),
            onValueChange = { onStyleChange(style.copy(bottomMarginPct = it.roundToInt())) },
            valueRange = 2f..30f,
        )

        // Sync Offset (-5 / -0.5 / +0.5 / +5)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text(I18n.tr("pl.sync_offset", lang), fontSize = 13.sp)
            Text(String.format(Locale.US, "%+.1fs", style.delaySec), fontFamily = FontFamily.Monospace, fontSize = 13.sp, color = KinoColors.AccentPrimary)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            for (d in listOf(-5.0, -0.5, 0.5, 5.0)) {
                val lbl = if (d > 0) "+$d" else "$d"
                KinoSecondaryButton(
                    text = lbl,
                    onClick = { onStyleChange(style.copy(delaySec = ((style.delaySec + d) * 10.0).roundToInt() / 10.0)) },
                    modifier = Modifier.weight(1f),
                )
            }
            KinoSecondaryButton(text = "0", onClick = { onStyleChange(style.copy(delaySec = 0.0)) })
        }

        // Subtitle Speed (0.800x .. 1.250x)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text(I18n.tr("pl.sub_speed", lang), fontSize = 13.sp)
            Text(String.format(Locale.US, "%.3fx", style.speed), fontFamily = FontFamily.Monospace, fontSize = 13.sp, color = KinoColors.AccentPrimary)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            KinoSecondaryButton(
                text = "-0.01",
                onClick = { onStyleChange(style.copy(speed = ((style.speed - 0.01) * 1000.0).roundToInt() / 1000.0)) },
                modifier = Modifier.weight(1f),
            )
            KinoSecondaryButton(
                text = "+0.01",
                onClick = { onStyleChange(style.copy(speed = ((style.speed + 0.01) * 1000.0).roundToInt() / 1000.0)) },
                modifier = Modifier.weight(1f),
            )
            KinoSecondaryButton(
                text = I18n.tr("pl.reset", lang),
                onClick = { onStyleChange(style.copy(speed = 1.0, delaySec = 0.0)) },
            )
        }
    }
}

@Composable
private fun SpeedAndToolsSheet(
    speed: Float,
    abA: Double?,
    abB: Double?,
    sleepRemainingSec: Int,
    sleepAtEof: Boolean,
    lang: String,
    onSpeedSelect: (Float) -> Unit,
    onCycleAb: () -> Unit,
    onClearAb: () -> Unit,
    onSleepMinutes: (Int) -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(I18n.tr("pl.tools", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            for (sp in listOf(0.5f, 0.75f, 1.0f, 1.25f, 1.5f, 1.75f, 2.0f)) {
                if (abs(speed - sp) < 0.02f) {
                    KinoPrimaryButton(text = "${sp}x", onClick = { onSpeedSelect(sp) })
                } else {
                    KinoSecondaryButton(text = "${sp}x", onClick = { onSpeedSelect(sp) })
                }
            }
        }

        Text(I18n.tr("pl.ab_loop", lang), fontSize = 14.sp, color = KinoColors.TextSecondary)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val cycleLabel = when {
                abA == null -> "Set A"
                abB == null -> "Set B (A=${formatDuration(abA)})"
                else -> "${formatDuration(abA)} - ${formatDuration(abB)}"
            }
            KinoPrimaryButton(text = cycleLabel, onClick = onCycleAb)
            if (abA != null) {
                KinoSecondaryButton(text = I18n.tr("pl.reset", lang), onClick = onClearAb)
            }
        }

        val sleepStatus = when {
            sleepAtEof -> "EOF"
            sleepRemainingSec > 0 -> formatDuration(sleepRemainingSec.toDouble())
            else -> I18n.tr("pl.sleep_off", lang)
        }
        Text("${I18n.tr("pl.sleep_timer", lang)}: $sleepStatus", fontSize = 14.sp, color = KinoColors.TextSecondary)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
            for ((mins, lbl) in listOf(0 to I18n.tr("pl.sleep_off", lang), 15 to "15m", 30 to "30m", 45 to "45m", 60 to "60m", -1 to "EOF")) {
                KinoSecondaryButton(text = lbl, onClick = { onSleepMinutes(mins) })
            }
        }
    }
}

private fun captureFrameToGallery(context: Context, videoUri: Uri, posSec: Double, title: String): Boolean {
    val mmr = MediaMetadataRetriever()
    return try {
        mmr.setDataSource(context, videoUri)
        val bmp = mmr.getFrameAtTime((posSec * 1_000_000.0).toLong(), MediaMetadataRetriever.OPTION_CLOSEST)
            ?: return false
        val fileName = "OfflineVideo_${title.replace(Regex("[^A-Za-z0-9_]"), "_").take(24)}_${System.currentTimeMillis()}.jpg"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, fileName)
                put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
                put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/OfflineVideo")
            }
            val outUri = context.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return false
            context.contentResolver.openOutputStream(outUri)?.use { os ->
                bmp.compress(Bitmap.CompressFormat.JPEG, 92, os)
            }
        } else {
            val dir = File(context.getExternalFilesDir(Environment.DIRECTORY_PICTURES), "Snapshots").apply { mkdirs() }
            FileOutputStream(File(dir, fileName)).use { fos ->
                bmp.compress(Bitmap.CompressFormat.JPEG, 92, fos)
            }
        }
        bmp.recycle()
        true
    } catch (_: Throwable) {
        false
    } finally {
        runCatching { mmr.release() }
    }
}
