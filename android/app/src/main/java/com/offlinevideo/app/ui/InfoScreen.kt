package com.offlinevideo.app.ui

import android.graphics.BitmapFactory
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.CloudDownload
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.StarBorder
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.offlinevideo.app.core.LibraryRepository
import com.offlinevideo.app.model.BookmarkItem
import com.offlinevideo.app.model.ImdbMatch
import com.offlinevideo.app.model.LocalSubtitle
import com.offlinevideo.app.model.SubtitleCandidate
import com.offlinevideo.app.model.VideoItem
import com.offlinevideo.app.subtitles.SubtitleProviders
import com.offlinevideo.app.subtitles.SubtitleStorage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun InfoScreen(
    videoId: Long,
    repo: LibraryRepository,
    lang: String,
    isTablet: Boolean,
    compactSheet: Boolean = false,
    undoController: UndoToastController? = null,
    onBack: () -> Unit,
    onPlay: (Long, Double?) -> Unit,
    onDeleted: () -> Unit,
    onSubtitlesUpdated: (Long) -> Unit = {},
    onShowMessage: (String) -> Unit = {},
) {
    val scope = rememberCoroutineScope()
    var video by remember(videoId) { mutableStateOf(repo.getVideo(videoId)) }
    val current = video ?: return

    LaunchedEffect(videoId) {
        repo.dedupeLocalSubtitles(videoId)
        video = repo.getVideo(videoId)
    }

    var localSubs by remember(videoId) { mutableStateOf(repo.listLocalSubtitles(videoId)) }
    var bookmarks by remember(videoId) { mutableStateOf(repo.listBookmarks(videoId)) }
    var inQueue by remember(videoId) { mutableStateOf(repo.listQueue().any { it.id == videoId }) }

    var editTitle by remember(current.id) { mutableStateOf(current.displayTitle) }
    var editType by remember(current.id) { mutableStateOf(current.mediaType) }
    var editSeries by remember(current.id) { mutableStateOf(current.seriesName.ifBlank { current.displayTitle }) }
    var editSeason by remember(current.id) { mutableIntStateOf(current.seasonNumber ?: 1) }
    var editEpisode by remember(current.id) { mutableIntStateOf(current.episodeNumber ?: 1) }
    var editSkipIntro by remember(current.id) { mutableIntStateOf(current.skipIntroSec) }
    var editNote by remember(current.id) { mutableStateOf(current.userNote) }

    // Subtitle search state
    var searchTitle by remember(current.id) {
        mutableStateOf(if (current.mediaType == "series" && current.seriesName.isNotBlank()) current.seriesName else current.displayTitle)
    }
    var targetType by remember(current.id) { mutableStateOf(current.mediaType) }
    var targetSeason by remember(current.id) { mutableIntStateOf(current.seasonNumber ?: 1) }
    var targetEpisode by remember(current.id) { mutableIntStateOf(current.episodeNumber ?: 1) }
    val checkedLangs = remember { mutableStateMapOf<String, Boolean>() } // unchecked initially -> defaults to English
    var imdbMatches by remember { mutableStateOf<List<ImdbMatch>>(emptyList()) }
    var selectedImdbId by remember { mutableStateOf("") }
    var imdbMenuOpen by remember { mutableStateOf(false) }
    var searching by remember { mutableStateOf(false) }
    var downloadingUrl by remember { mutableStateOf("") }
    var seasonDownloading by remember { mutableStateOf(false) }
    var candidates by remember { mutableStateOf<List<SubtitleCandidate>>(emptyList()) }
    val resyncStates = remember { mutableStateMapOf<Long, String>() }

    fun reloadState() {
        repo.dedupeLocalSubtitles(videoId)
        video = repo.getVideo(videoId)
        localSubs = repo.listLocalSubtitles(videoId)
        bookmarks = repo.listBookmarks(videoId)
        inQueue = repo.listQueue().any { it.id == videoId }
    }

    val subImportLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri != null) {
            scope.launch(Dispatchers.IO) {
                runCatching {
                    val raw = repo.appContext.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?: return@runCatching
                    val name = uri.lastPathSegment?.substringAfterLast('/') ?: "imported.srt"
                    val ext = if ('.' in name) "." + name.substringAfterLast('.') else ".srt"
                    val savedFile = SubtitleStorage.saveSubtitleBytes(
                        subtitlesDir = repo.subtitlesDir,
                        videoId = current.id,
                        languageCode = "en",
                        titleHint = name.substringBeforeLast('.'),
                        rawBytes = raw,
                        extHint = ext,
                    )
                    repo.addLocalSubtitle(
                        videoId = current.id,
                        languageCode = "en",
                        languageLabel = SubtitleProviders.languageDisplayName("en", lang),
                        title = name.substringBeforeLast('.'),
                        file = savedFile,
                        sourceProvider = "local_file",
                        onAutoSyncDone = {
                            scope.launch(Dispatchers.Main) { onSubtitlesUpdated(current.id) }
                        },
                    )
                }.onSuccess {
                    withContext(Dispatchers.Main) {
                        reloadState()
                        onSubtitlesUpdated(current.id)
                    }
                }.onFailure { err ->
                    withContext(Dispatchers.Main) { onShowMessage(err.message ?: "Import failed") }
                }
            }
        }
    }

    Column(modifier = Modifier.fillMaxSize().background(KinoColors.BgCanvas)) {
        // Top header bar
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .background(KinoColors.BgSurface)
                .padding(horizontal = 14.dp, vertical = 10.dp),
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = I18n.tr("btn.back", lang), tint = KinoColors.TextPrimary)
            }
            EpisodeAwareTitleText(
                item = current,
                fontSize = 16.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f).padding(horizontal = 8.dp),
            )
            if (!compactSheet) {
                val resumeLabel = if (current.playbackPositionSec > 2.0 && !current.isCompleted) {
                    "${I18n.tr("btn.resume", lang)} ${formatDuration(current.playbackPositionSec)}"
                } else {
                    I18n.tr("btn.watch", lang)
                }
                KinoPrimaryButton(
                    text = resumeLabel,
                    onClick = { onPlay(current.id, null) },
                    leading = { Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp)) },
                )
            }
        }
        HorizontalDivider(color = KinoColors.BorderHairline)

    fun handleDeleteVideo() {
        val vid = current.id
        if (undoController != null) {
            repo.stageDeleteVideo(vid)
            onDeleted()
            undoController.schedule(
                message = I18n.tr("toast.video_deleted", lang),
                actionLabel = I18n.tr("toast.undo", lang),
                onCommit = { repo.commitDeleteVideo(vid) },
                onUndo = {
                    repo.undoDeleteVideo(vid)
                    onSubtitlesUpdated(vid)
                },
            )
        } else {
            repo.deleteVideo(vid)
            onDeleted()
        }
    }

    fun handleRemoveSub(sub: LocalSubtitle) {
        val vid = current.id
        if (undoController != null) {
            val staged = repo.stageRemoveLocalSubtitle(sub.id)
            reloadState()
            onSubtitlesUpdated(vid)
            undoController.schedule(
                message = I18n.tr("toast.sub_deleted", lang),
                actionLabel = I18n.tr("toast.undo", lang),
                onCommit = { repo.commitRemoveLocalSubtitle(sub.id) },
                onUndo = {
                    repo.undoRemoveLocalSubtitle(
                        subtitleId = sub.id,
                        videoId = staged?.first ?: vid,
                        restoreActive = staged?.second == true,
                    )
                    reloadState()
                    onSubtitlesUpdated(vid)
                },
            )
        } else {
            repo.removeLocalSubtitle(sub.id)
            reloadState()
            onSubtitlesUpdated(vid)
        }
    }

    fun handleDeleteBookmark(bm: BookmarkItem) {
        val vid = current.id
        if (undoController != null) {
            repo.stageDeleteBookmark(bm.id)
            reloadState()
            undoController.schedule(
                message = I18n.tr("toast.bookmark_deleted", lang),
                actionLabel = I18n.tr("toast.undo", lang),
                onCommit = { repo.commitDeleteBookmark(bm.id) },
                onUndo = {
                    repo.undoDeleteBookmark(bm.id)
                    reloadState()
                    onSubtitlesUpdated(vid)
                },
            )
        } else {
            repo.deleteBookmark(bm.id)
            reloadState()
        }
    }

        val scrollState = rememberScrollState()
        if (isTablet && !compactSheet) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(20.dp),
                modifier = Modifier.fillMaxSize().verticalScroll(scrollState).padding(20.dp),
            ) {
                Column(modifier = Modifier.weight(0.42f), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    MetadataPane(
                        current = current,
                        lang = lang,
                        inQueue = inQueue,
                        editTitle = editTitle,
                        editType = editType,
                        editSeries = editSeries,
                        editSeason = editSeason,
                        editEpisode = editEpisode,
                        editSkipIntro = editSkipIntro,
                        editNote = editNote,
                        onTitleChange = { editTitle = it },
                        onTypeChange = { editType = it },
                        onSeriesChange = { editSeries = it },
                        onSeasonChange = { editSeason = it },
                        onEpisodeChange = { editEpisode = it },
                        onSkipIntroChange = { editSkipIntro = it },
                        onNoteChange = { editNote = it },
                        onToggleFavorite = {
                            repo.toggleFavorite(current.id)
                            reloadState()
                        },
                        onToggleQueue = {
                            inQueue = repo.toggleQueue(current.id)
                        },
                        onRate = { r ->
                            repo.setRating(current.id, if (current.userRating == r) null else r)
                            reloadState()
                        },
                        onSaveMetadata = {
                            repo.updateMetadata(
                                videoId = current.id,
                                displayTitle = editTitle,
                                mediaType = editType,
                                seriesName = editSeries,
                                seasonNumber = editSeason,
                                episodeNumber = editEpisode,
                                userNote = editNote,
                                skipIntroSec = editSkipIntro,
                            )
                            reloadState()
                        },
                        onStartOver = {
                            repo.updatePlaybackState(current.id, positionSec = 0.0, isCompleted = false)
                            reloadState()
                        },
                        onMarkWatched = {
                            repo.updatePlaybackState(current.id, positionSec = 0.0, isCompleted = true)
                            reloadState()
                        },
                        onDelete = { handleDeleteVideo() },
                    )
                }
                Column(modifier = Modifier.weight(0.58f), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                    SubtitlesAndBookmarksPane(
                        current = current,
                        repo = repo,
                        lang = lang,
                        localSubs = localSubs,
                        bookmarks = bookmarks,
                        resyncStates = resyncStates,
                        searchTitle = searchTitle,
                        targetType = targetType,
                        targetSeason = targetSeason,
                        targetEpisode = targetEpisode,
                        checkedLangs = checkedLangs,
                        imdbMatches = imdbMatches,
                        selectedImdbId = selectedImdbId,
                        imdbMenuOpen = imdbMenuOpen,
                        searching = searching,
                        downloadingUrl = downloadingUrl,
                        seasonDownloading = seasonDownloading,
                        candidates = candidates,
                        onImportClick = { subImportLauncher.launch(arrayOf("*/*")) },
                        onSelectSubKey = { key ->
                            repo.updatePlaybackState(current.id, selectedSubtitleKey = key)
                            reloadState()
                            onSubtitlesUpdated(current.id)
                        },
                        onResyncSub = { sub ->
                            resyncStates[sub.id] = "busy"
                            scope.launch(Dispatchers.IO) {
                                val res = repo.resyncSubtitle(sub.id)
                                val stateKey = when {
                                    res.applied -> "ok"
                                    res.reason.startsWith("already in sync") -> "same"
                                    else -> "fail"
                                }
                                withContext(Dispatchers.Main) {
                                    resyncStates[sub.id] = stateKey
                                    reloadState()
                                    onSubtitlesUpdated(current.id)
                                }
                            }
                        },
                        onRemoveSub = { sub -> handleRemoveSub(sub) },
                        onSearchTitleChange = { searchTitle = it },
                        onTargetTypeChange = { targetType = it },
                        onTargetSeasonChange = { targetSeason = it },
                        onTargetEpisodeChange = { targetEpisode = it },
                        onImdbMenuToggle = { imdbMenuOpen = it },
                        onSelectImdb = { selectedImdbId = it },
                        onSearchClick = {
                            searching = true
                            val langs = checkedLangs.filterValues { it }.keys.toList().ifEmpty { listOf("en") }
                            scope.launch(Dispatchers.IO) {
                                val hashPair = SubtitleProviders.computeOpenSubtitlesHash(
                                    repo.appContext.contentResolver,
                                    Uri.parse(current.uriString),
                                )
                                val (found, imdbs) = SubtitleProviders.searchSubtitles(
                                    queryTitle = searchTitle,
                                    mediaType = targetType,
                                    season = if (targetType == "series") targetSeason else null,
                                    episode = if (targetType == "series") targetEpisode else null,
                                    languages = langs,
                                    uiLang = lang,
                                    osHashPair = hashPair,
                                    selectedImdbId = selectedImdbId,
                                    videoFileName = current.fileName,
                                    videoFps = current.fps,
                                )
                                withContext(Dispatchers.Main) {
                                    candidates = found
                                    imdbMatches = imdbs
                                    searching = false
                                }
                            }
                        },
                        onDownloadSeasonClick = {
                            seasonDownloading = true
                            val langs = checkedLangs.filterValues { it }.keys.toList().ifEmpty { listOf("en") }
                            scope.launch(Dispatchers.IO) {
                                val eps = repo.listSeriesEpisodes(searchTitle, targetSeason)
                                    .ifEmpty { listOf(current) }
                                var savedCount = 0
                                for (epVid in eps) {
                                    val epNum = epVid.episodeNumber ?: targetEpisode
                                    val (found, _) = SubtitleProviders.searchSubtitles(
                                        queryTitle = searchTitle,
                                        mediaType = "series",
                                        season = targetSeason,
                                        episode = epNum,
                                        languages = langs,
                                        uiLang = lang,
                                        selectedImdbId = selectedImdbId,
                                        videoFileName = epVid.fileName,
                                        videoFps = epVid.fps,
                                    )
                                    val best = found.firstOrNull() ?: continue
                                    runCatching {
                                        val raw = SubtitleProviders.fetchSubtitleBytes(best.downloadUrl)
                                        val f = SubtitleStorage.saveSubtitleBytes(
                                            subtitlesDir = repo.subtitlesDir,
                                            videoId = epVid.id,
                                            languageCode = best.languageCode,
                                            titleHint = best.title.ifBlank { best.releaseInfo },
                                            rawBytes = raw,
                                            extHint = ".${best.fileFormat}",
                                        )
                                        repo.addLocalSubtitle(
                                            videoId = epVid.id,
                                            languageCode = best.languageCode,
                                            languageLabel = best.languageLabel,
                                            title = best.title,
                                            file = f,
                                            sourceProvider = best.provider,
                                        )
                                        savedCount++
                                    }
                                }
                                withContext(Dispatchers.Main) {
                                    seasonDownloading = false
                                    reloadState()
                                    onSubtitlesUpdated(current.id)
                                    onShowMessage("Saved: $savedCount")
                                }
                            }
                        },
                        onDownloadCandidate = { cand ->
                            downloadingUrl = cand.downloadUrl
                            scope.launch(Dispatchers.IO) {
                                runCatching {
                                    val raw = SubtitleProviders.fetchSubtitleBytes(cand.downloadUrl)
                                    val seriesVids = if (targetType == "series") {
                                        repo.listSeriesEpisodes(searchTitle, targetSeason)
                                    } else {
                                        emptyList()
                                    }
                                    val distributed = if (seriesVids.size > 1) {
                                        SubtitleStorage.distributeSeasonZip(raw, seriesVids, repo.subtitlesDir, cand.languageCode)
                                    } else {
                                        emptyList()
                                    }
                                    if (distributed.isNotEmpty()) {
                                        for (d in distributed) {
                                            repo.addLocalSubtitle(
                                                videoId = d.videoId,
                                                languageCode = cand.languageCode,
                                                languageLabel = cand.languageLabel,
                                                title = d.title,
                                                file = d.file,
                                                sourceProvider = cand.provider,
                                            )
                                        }
                                    } else {
                                        // Route to matching episode if user searched E2 from E1
                                        val destVid = if (targetType == "series") {
                                            seriesVids.firstOrNull {
                                                it.seasonNumber == targetSeason && it.episodeNumber == targetEpisode
                                            } ?: current
                                        } else {
                                            current
                                        }
                                        val f = SubtitleStorage.saveSubtitleBytes(
                                            subtitlesDir = repo.subtitlesDir,
                                            videoId = destVid.id,
                                            languageCode = cand.languageCode,
                                            titleHint = cand.title.ifBlank { cand.releaseInfo },
                                            rawBytes = raw,
                                            extHint = ".${cand.fileFormat}",
                                        )
                                        repo.addLocalSubtitle(
                                            videoId = destVid.id,
                                            languageCode = cand.languageCode,
                                            languageLabel = cand.languageLabel,
                                            title = cand.title,
                                            file = f,
                                            sourceProvider = cand.provider,
                                            onAutoSyncDone = {
                                                scope.launch(Dispatchers.Main) { onSubtitlesUpdated(destVid.id) }
                                            },
                                        )
                                    }
                                }.onSuccess {
                                    withContext(Dispatchers.Main) {
                                        downloadingUrl = ""
                                        reloadState()
                                        onSubtitlesUpdated(current.id)
                                    }
                                }.onFailure { err ->
                                    withContext(Dispatchers.Main) {
                                        downloadingUrl = ""
                                        onShowMessage(err.message ?: "Download failed")
                                    }
                                }
                            }
                        },
                        onJumpBookmark = { bm -> onPlay(current.id, bm.positionSec) },
                        onDeleteBookmark = { bm -> handleDeleteBookmark(bm) },
                    )
                }
            }
        } else {
            Column(
                verticalArrangement = Arrangement.spacedBy(16.dp),
                modifier = Modifier.fillMaxSize().verticalScroll(scrollState).padding(16.dp),
            ) {
                SubtitlesAndBookmarksPane(
                    current = current,
                    repo = repo,
                    lang = lang,
                    localSubs = localSubs,
                    bookmarks = bookmarks,
                    resyncStates = resyncStates,
                    searchTitle = searchTitle,
                    targetType = targetType,
                    targetSeason = targetSeason,
                    targetEpisode = targetEpisode,
                    checkedLangs = checkedLangs,
                    imdbMatches = imdbMatches,
                    selectedImdbId = selectedImdbId,
                    imdbMenuOpen = imdbMenuOpen,
                    searching = searching,
                    downloadingUrl = downloadingUrl,
                    seasonDownloading = seasonDownloading,
                    candidates = candidates,
                    onImportClick = { subImportLauncher.launch(arrayOf("*/*")) },
                    onSelectSubKey = { key ->
                        repo.updatePlaybackState(current.id, selectedSubtitleKey = key)
                        reloadState()
                        onSubtitlesUpdated(current.id)
                    },
                    onResyncSub = { sub ->
                        resyncStates[sub.id] = "busy"
                        scope.launch(Dispatchers.IO) {
                            val res = repo.resyncSubtitle(sub.id)
                            val stateKey = when {
                                res.applied -> "ok"
                                res.reason.startsWith("already in sync") -> "same"
                                else -> "fail"
                            }
                            withContext(Dispatchers.Main) {
                                resyncStates[sub.id] = stateKey
                                reloadState()
                                onSubtitlesUpdated(current.id)
                            }
                        }
                    },
                    onRemoveSub = { sub -> handleRemoveSub(sub) },
                    onSearchTitleChange = { searchTitle = it },
                    onTargetTypeChange = { targetType = it },
                    onTargetSeasonChange = { targetSeason = it },
                    onTargetEpisodeChange = { targetEpisode = it },
                    onImdbMenuToggle = { imdbMenuOpen = it },
                    onSelectImdb = { selectedImdbId = it },
                    onSearchClick = {
                        searching = true
                        val langs = checkedLangs.filterValues { it }.keys.toList().ifEmpty { listOf("en") }
                        scope.launch(Dispatchers.IO) {
                            val hashPair = SubtitleProviders.computeOpenSubtitlesHash(
                                repo.appContext.contentResolver,
                                Uri.parse(current.uriString),
                            )
                            val (found, imdbs) = SubtitleProviders.searchSubtitles(
                                queryTitle = searchTitle,
                                mediaType = targetType,
                                season = if (targetType == "series") targetSeason else null,
                                episode = if (targetType == "series") targetEpisode else null,
                                languages = langs,
                                uiLang = lang,
                                osHashPair = hashPair,
                                selectedImdbId = selectedImdbId,
                                videoFileName = current.fileName,
                                videoFps = current.fps,
                            )
                            withContext(Dispatchers.Main) {
                                candidates = found
                                imdbMatches = imdbs
                                searching = false
                            }
                        }
                    },
                    onDownloadSeasonClick = {
                        seasonDownloading = true
                        val langs = checkedLangs.filterValues { it }.keys.toList().ifEmpty { listOf("en") }
                        scope.launch(Dispatchers.IO) {
                            val eps = repo.listSeriesEpisodes(searchTitle, targetSeason)
                                .ifEmpty { listOf(current) }
                            var savedCount = 0
                            for (epVid in eps) {
                                val epNum = epVid.episodeNumber ?: targetEpisode
                                val (found, _) = SubtitleProviders.searchSubtitles(
                                    queryTitle = searchTitle,
                                    mediaType = "series",
                                    season = targetSeason,
                                    episode = epNum,
                                    languages = langs,
                                    uiLang = lang,
                                    selectedImdbId = selectedImdbId,
                                    videoFileName = epVid.fileName,
                                    videoFps = epVid.fps,
                                )
                                val best = found.firstOrNull() ?: continue
                                runCatching {
                                    val raw = SubtitleProviders.fetchSubtitleBytes(best.downloadUrl)
                                    val f = SubtitleStorage.saveSubtitleBytes(
                                        subtitlesDir = repo.subtitlesDir,
                                        videoId = epVid.id,
                                        languageCode = best.languageCode,
                                        titleHint = best.title.ifBlank { best.releaseInfo },
                                        rawBytes = raw,
                                        extHint = ".${best.fileFormat}",
                                    )
                                    repo.addLocalSubtitle(
                                        videoId = epVid.id,
                                        languageCode = best.languageCode,
                                        languageLabel = best.languageLabel,
                                        title = best.title,
                                        file = f,
                                        sourceProvider = best.provider,
                                    )
                                    savedCount++
                                }
                            }
                            withContext(Dispatchers.Main) {
                                seasonDownloading = false
                                reloadState()
                                onSubtitlesUpdated(current.id)
                                onShowMessage("Saved: $savedCount")
                            }
                        }
                    },
                    onDownloadCandidate = { cand ->
                        downloadingUrl = cand.downloadUrl
                        scope.launch(Dispatchers.IO) {
                            runCatching {
                                val raw = SubtitleProviders.fetchSubtitleBytes(cand.downloadUrl)
                                val seriesVids = if (targetType == "series") {
                                    repo.listSeriesEpisodes(searchTitle, targetSeason)
                                } else {
                                    emptyList()
                                }
                                val distributed = if (seriesVids.size > 1) {
                                    SubtitleStorage.distributeSeasonZip(raw, seriesVids, repo.subtitlesDir, cand.languageCode)
                                } else {
                                    emptyList()
                                }
                                if (distributed.isNotEmpty()) {
                                    for (d in distributed) {
                                        repo.addLocalSubtitle(
                                            videoId = d.videoId,
                                            languageCode = cand.languageCode,
                                            languageLabel = cand.languageLabel,
                                            title = d.title,
                                            file = d.file,
                                            sourceProvider = cand.provider,
                                        )
                                    }
                                } else {
                                    val destVid = if (targetType == "series") {
                                        seriesVids.firstOrNull {
                                            it.seasonNumber == targetSeason && it.episodeNumber == targetEpisode
                                        } ?: current
                                    } else {
                                        current
                                    }
                                    val f = SubtitleStorage.saveSubtitleBytes(
                                        subtitlesDir = repo.subtitlesDir,
                                        videoId = destVid.id,
                                        languageCode = cand.languageCode,
                                        titleHint = cand.title.ifBlank { cand.releaseInfo },
                                        rawBytes = raw,
                                        extHint = ".${cand.fileFormat}",
                                    )
                                    repo.addLocalSubtitle(
                                        videoId = destVid.id,
                                        languageCode = cand.languageCode,
                                        languageLabel = cand.languageLabel,
                                        title = cand.title,
                                        file = f,
                                        sourceProvider = cand.provider,
                                        onAutoSyncDone = {
                                            scope.launch(Dispatchers.Main) { onSubtitlesUpdated(destVid.id) }
                                        },
                                    )
                                }
                            }.onSuccess {
                                withContext(Dispatchers.Main) {
                                    downloadingUrl = ""
                                    reloadState()
                                    onSubtitlesUpdated(current.id)
                                }
                            }.onFailure { err ->
                                withContext(Dispatchers.Main) {
                                    downloadingUrl = ""
                                    onShowMessage(err.message ?: "Download failed")
                                }
                            }
                        }
                    },
                    onJumpBookmark = { bm -> onPlay(current.id, bm.positionSec) },
                    onDeleteBookmark = { bm -> handleDeleteBookmark(bm) },
                )

                if (!compactSheet) {
                    HorizontalDivider(color = KinoColors.BorderHairline)
                    MetadataPane(
                        current = current,
                        lang = lang,
                        inQueue = inQueue,
                        editTitle = editTitle,
                        editType = editType,
                        editSeries = editSeries,
                        editSeason = editSeason,
                        editEpisode = editEpisode,
                        editSkipIntro = editSkipIntro,
                        editNote = editNote,
                        onTitleChange = { editTitle = it },
                        onTypeChange = { editType = it },
                        onSeriesChange = { editSeries = it },
                        onSeasonChange = { editSeason = it },
                        onEpisodeChange = { editEpisode = it },
                        onSkipIntroChange = { editSkipIntro = it },
                        onNoteChange = { editNote = it },
                        onToggleFavorite = {
                            repo.toggleFavorite(current.id)
                            reloadState()
                        },
                        onToggleQueue = {
                            inQueue = repo.toggleQueue(current.id)
                        },
                        onRate = { r ->
                            repo.setRating(current.id, if (current.userRating == r) null else r)
                            reloadState()
                        },
                        onSaveMetadata = {
                            repo.updateMetadata(
                                videoId = current.id,
                                displayTitle = editTitle,
                                mediaType = editType,
                                seriesName = editSeries,
                                seasonNumber = editSeason,
                                episodeNumber = editEpisode,
                                userNote = editNote,
                                skipIntroSec = editSkipIntro,
                            )
                            reloadState()
                        },
                        onStartOver = {
                            repo.updatePlaybackState(current.id, positionSec = 0.0, isCompleted = false)
                            reloadState()
                        },
                        onMarkWatched = {
                            repo.updatePlaybackState(current.id, positionSec = 0.0, isCompleted = true)
                            reloadState()
                        },
                        onDelete = { handleDeleteVideo() },
                    )
                }
            }
        }
    }
}

@Composable
private fun MetadataPane(
    current: VideoItem,
    lang: String,
    inQueue: Boolean,
    editTitle: String,
    editType: String,
    editSeries: String,
    editSeason: Int,
    editEpisode: Int,
    editSkipIntro: Int,
    editNote: String,
    onTitleChange: (String) -> Unit,
    onTypeChange: (String) -> Unit,
    onSeriesChange: (String) -> Unit,
    onSeasonChange: (Int) -> Unit,
    onEpisodeChange: (Int) -> Unit,
    onSkipIntroChange: (Int) -> Unit,
    onNoteChange: (String) -> Unit,
    onToggleFavorite: () -> Unit,
    onToggleQueue: () -> Unit,
    onRate: (Int) -> Unit,
    onSaveMetadata: () -> Unit,
    onStartOver: () -> Unit,
    onMarkWatched: () -> Unit,
    onDelete: () -> Unit,
) {
    val thumb = remember(current.thumbnailPath) {
        if (current.thumbnailPath.isNotEmpty() && File(current.thumbnailPath).isFile) {
            runCatching { BitmapFactory.decodeFile(current.thumbnailPath)?.asImageBitmap() }.getOrNull()
        } else {
            null
        }
    }

    Box(
        contentAlignment = Alignment.Center,
        modifier = Modifier
            .fillMaxWidth()
            .aspectRatio(16f / 9f)
            .clip(RoundedCornerShape(8.dp))
            .background(KinoColors.BgSurface)
            .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(8.dp)),
    ) {
        if (thumb != null) {
            Image(thumb, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        } else {
            Icon(Icons.Default.Movie, contentDescription = null, tint = KinoColors.TextMuted, modifier = Modifier.size(40.dp))
        }
    }

    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        KinoSecondaryButton(
            text = if (current.isFavorite) I18n.tr("info.in_favorites", lang) else I18n.tr("info.favorite", lang),
            onClick = onToggleFavorite,
            modifier = Modifier.weight(1f),
        )
        KinoSecondaryButton(
            text = if (inQueue) I18n.tr("info.in_queue", lang) else I18n.tr("info.queue", lang),
            onClick = onToggleQueue,
            modifier = Modifier.weight(1f),
        )
    }

    Text(I18n.tr("info.rating", lang), fontSize = 12.sp, color = KinoColors.TextSecondary)
    Row(verticalAlignment = Alignment.CenterVertically) {
        for (i in 1..5) {
            val filled = (current.userRating ?: 0) >= i
            IconButton(onClick = { onRate(i) }, modifier = Modifier.size(32.dp)) {
                Icon(
                    imageVector = if (filled) Icons.Default.Star else Icons.Default.StarBorder,
                    contentDescription = null,
                    tint = if (filled) KinoColors.AccentPrimary else KinoColors.TextMuted,
                )
            }
        }
        Spacer(Modifier.width(6.dp))
        Text(
            text = if (current.userRating != null) "${current.userRating}/5" else I18n.tr("info.unrated", lang),
            fontSize = 12.sp,
            fontFamily = FontFamily.Monospace,
            color = KinoColors.TextSecondary,
        )
    }

    Text(I18n.tr("info.meta_title", lang), fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
    OutlinedTextField(
        value = editTitle,
        onValueChange = onTitleChange,
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
    )

    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        KinoSecondaryButton(
            text = if (editType == "series") I18n.tr("info.type_series", lang) else I18n.tr("info.type_movie", lang),
            onClick = { onTypeChange(if (editType == "series") "movie" else "series") },
        )
        if (editType == "series") {
            KinoStepper(prefix = "S ", value = editSeason, range = 1..40, onValueChange = onSeasonChange)
            KinoStepper(prefix = "E ", value = editEpisode, range = 1..999, onValueChange = onEpisodeChange)
        }
    }

    if (editType == "series") {
        OutlinedTextField(
            value = editSeries,
            onValueChange = onSeriesChange,
            singleLine = true,
            label = { Text(I18n.tr("info.series_name", lang)) },
            modifier = Modifier.fillMaxWidth(),
        )
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text(I18n.tr("info.skip_intro", lang), fontSize = 13.sp, color = KinoColors.TextSecondary)
            KinoStepper(prefix = "", value = editSkipIntro, range = 5..300, onValueChange = onSkipIntroChange)
        }
    }

    OutlinedTextField(
        value = editNote,
        onValueChange = onNoteChange,
        label = { Text(I18n.tr("info.note", lang)) },
        modifier = Modifier.fillMaxWidth(),
    )

    KinoPrimaryButton(text = I18n.tr("btn.save", lang), onClick = onSaveMetadata, modifier = Modifier.fillMaxWidth())

    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        KinoSecondaryButton(text = I18n.tr("info.start_over", lang), onClick = onStartOver, modifier = Modifier.weight(1f))
        KinoSecondaryButton(
            text = I18n.tr("info.mark_watched", lang),
            onClick = onMarkWatched,
            leading = { Icon(Icons.Default.Check, contentDescription = null, modifier = Modifier.size(15.dp)) },
            modifier = Modifier.weight(1f),
        )
    }

    val resStr = if (current.width > 0) "${current.width}x${current.height}" else current.container
    val mbStr = if (current.fileSizeBytes > 0) String.format(Locale.US, "%.1f MB", current.fileSizeBytes / 1_048_576.0) else ""
    Text(
        text = listOf(current.container, resStr, formatDuration(current.durationSec), mbStr).filter { it.isNotEmpty() }.joinToString(" | "),
        fontSize = 12.sp,
        fontFamily = FontFamily.Monospace,
        color = KinoColors.TextMuted,
    )

    KinoSecondaryButton(
        text = I18n.tr("btn.delete", lang),
        onClick = onDelete,
        danger = true,
        leading = { Icon(Icons.Default.Delete, contentDescription = null, modifier = Modifier.size(15.dp)) },
        modifier = Modifier.fillMaxWidth(),
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SubtitlesAndBookmarksPane(
    current: VideoItem,
    repo: LibraryRepository,
    lang: String,
    localSubs: List<LocalSubtitle>,
    bookmarks: List<BookmarkItem>,
    resyncStates: Map<Long, String>,
    searchTitle: String,
    targetType: String,
    targetSeason: Int,
    targetEpisode: Int,
    checkedLangs: MutableMap<String, Boolean>,
    imdbMatches: List<ImdbMatch>,
    selectedImdbId: String,
    imdbMenuOpen: Boolean,
    searching: Boolean,
    downloadingUrl: String,
    seasonDownloading: Boolean,
    candidates: List<SubtitleCandidate>,
    onImportClick: () -> Unit,
    onSelectSubKey: (String) -> Unit,
    onResyncSub: (LocalSubtitle) -> Unit,
    onRemoveSub: (LocalSubtitle) -> Unit,
    onSearchTitleChange: (String) -> Unit,
    onTargetTypeChange: (String) -> Unit,
    onTargetSeasonChange: (Int) -> Unit,
    onTargetEpisodeChange: (Int) -> Unit,
    onImdbMenuToggle: (Boolean) -> Unit,
    onSelectImdb: (String) -> Unit,
    onSearchClick: () -> Unit,
    onDownloadSeasonClick: () -> Unit,
    onDownloadCandidate: (SubtitleCandidate) -> Unit,
    onJumpBookmark: (BookmarkItem) -> Unit,
    onDeleteBookmark: (BookmarkItem) -> Unit,
) {
    // Local subtitles header
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
        Text(I18n.tr("sub.local_title", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
        KinoSecondaryButton(
            text = I18n.tr("sub.import", lang),
            onClick = onImportClick,
            leading = { Icon(Icons.Default.UploadFile, contentDescription = null, modifier = Modifier.size(16.dp)) },
        )
    }

    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.clickable { onSelectSubKey("") },
    ) {
        RadioButton(selected = current.selectedSubtitleKey.isEmpty(), onClick = { onSelectSubKey("") })
        Text(I18n.tr("sub.off", lang), fontSize = 13.sp, color = KinoColors.TextPrimary)
    }

    for (sub in localSubs) {
        val key = "ext:${sub.id}"
        val active = current.selectedSubtitleKey == key
        val ext = File(sub.filePath).extension.lowercase(Locale.ROOT)
        val canResync = ext == "srt" || ext == "vtt"
        val rState = resyncStates[sub.id]
        val resyncLabel = when (rState) {
            "busy" -> I18n.tr("sub.resync_busy", lang)
            "ok" -> I18n.tr("sub.resync_ok", lang)
            "same" -> I18n.tr("sub.resync_same", lang)
            "fail" -> I18n.tr("sub.resync_fail", lang)
            else -> I18n.tr("sub.resync", lang)
        }

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(7.dp))
                .background(KinoColors.BgSurface)
                .border(1.dp, if (active) KinoColors.AccentPrimary else KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                .padding(horizontal = 10.dp, vertical = 8.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                RadioButton(selected = active, onClick = { onSelectSubKey(key) })
                Text(
                    text = "${SubtitleProviders.languageDisplayName(sub.languageCode, lang)} (${sub.languageCode})",
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                    color = KinoColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                IconButton(onClick = { onRemoveSub(sub) }, modifier = Modifier.size(28.dp)) {
                    Icon(Icons.Default.Close, contentDescription = null, tint = KinoColors.TextMuted, modifier = Modifier.size(16.dp))
                }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (active) {
                    KinoPrimaryButton(text = I18n.tr("sub.active", lang), onClick = { onSelectSubKey(key) })
                } else {
                    KinoSecondaryButton(text = I18n.tr("sub.select", lang), onClick = { onSelectSubKey(key) })
                }
                if (canResync) {
                    KinoSecondaryButton(
                        text = resyncLabel,
                        enabled = rState != "busy",
                        onClick = { onResyncSub(sub) },
                    )
                }
            }
        }
    }

    HorizontalDivider(color = KinoColors.BorderHairline)

    // Online subtitle search & full-season download
    Text(I18n.tr("sub.find_title", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
    Text(I18n.tr("sub.find_sub", lang), fontSize = 12.sp, color = KinoColors.TextSecondary)

    OutlinedTextField(
        value = searchTitle,
        onValueChange = onSearchTitleChange,
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
    )

    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        KinoSecondaryButton(
            text = if (targetType == "series") I18n.tr("info.type_series", lang) else I18n.tr("info.type_movie", lang),
            onClick = { onTargetTypeChange(if (targetType == "series") "movie" else "series") },
        )
        if (targetType == "series") {
            KinoStepper(prefix = "S ", value = targetSeason, range = 1..40, onValueChange = onTargetSeasonChange)
            KinoStepper(prefix = "E ", value = targetEpisode, range = 1..999, onValueChange = onTargetEpisodeChange)
        }
    }

    if (imdbMatches.isNotEmpty()) {
        Box {
            val currentImdbLabel = imdbMatches.firstOrNull { it.ttId == selectedImdbId }
                ?.let { "${it.title} (${it.year ?: ""})" }
                ?: "IMDb: Auto"
            KinoSecondaryButton(text = currentImdbLabel, onClick = { onImdbMenuToggle(true) })
            DropdownMenu(expanded = imdbMenuOpen, onDismissRequest = { onImdbMenuToggle(false) }) {
                DropdownMenuItem(
                    text = { Text("IMDb: Auto") },
                    onClick = {
                        onSelectImdb("")
                        onImdbMenuToggle(false)
                    },
                )
                for (m in imdbMatches) {
                    DropdownMenuItem(
                        text = { Text("${m.title} (${m.year ?: ""}) [${m.kind}]") },
                        onClick = {
                            onSelectImdb(m.ttId)
                            onImdbMenuToggle(false)
                        },
                    )
                }
            }
        }
    }

    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for ((code, labels) in SubtitleProviders.DESIRED_SUBTITLE_LANGUAGES) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(
                    checked = checkedLangs[code] == true,
                    onCheckedChange = { checkedLangs[code] = it },
                )
                Text(labels[lang] ?: code, fontSize = 13.sp, color = KinoColors.TextPrimary)
            }
        }
    }

    FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        KinoPrimaryButton(
            text = I18n.tr("sub.search_btn", lang),
            enabled = !searching,
            onClick = onSearchClick,
            leading = {
                if (searching) {
                    CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp, color = KinoColors.OnAccent)
                } else {
                    Icon(Icons.Default.Search, contentDescription = null, modifier = Modifier.size(16.dp))
                }
            },
        )
        if (targetType == "series") {
            KinoSecondaryButton(
                text = I18n.tr("sub.season_btn", lang),
                enabled = !seasonDownloading,
                onClick = onDownloadSeasonClick,
                leading = {
                    if (seasonDownloading) {
                        CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp, color = KinoColors.AccentPrimary)
                    } else {
                        Icon(Icons.Default.CloudDownload, contentDescription = null, modifier = Modifier.size(16.dp))
                    }
                },
            )
        }
    }

    for ((idx, cand) in candidates.take(15).withIndex()) {
        val isBusy = downloadingUrl == cand.downloadUrl
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(7.dp))
                .background(KinoColors.BgSurface)
                .border(1.dp, if (idx == 0) KinoColors.AccentPrimary.copy(alpha = 0.65f) else KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                .padding(10.dp),
        ) {
            Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(cand.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                    val badgeLabel = if (idx == 0) "${I18n.tr("sub.best_match", lang)} (${cand.matchScore}%)" else "${cand.matchScore}%"
                    Text(
                        text = badgeLabel,
                        fontSize = 11.sp,
                        color = if (idx == 0) KinoColors.AccentPrimary else KinoColors.TextSecondary,
                    )
                }
                Text(
                    text = listOf(cand.languageLabel, cand.fileFormat.uppercase(Locale.ROOT), cand.provider, cand.releaseInfo).filter { it.isNotBlank() }.joinToString(" / "),
                    fontSize = 11.sp,
                    color = KinoColors.TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (idx == 0) {
                KinoPrimaryButton(
                    text = I18n.tr("sub.save_offline", lang),
                    enabled = !isBusy,
                    onClick = { onDownloadCandidate(cand) },
                )
            } else {
                KinoSecondaryButton(
                    text = I18n.tr("sub.save_offline", lang),
                    enabled = !isBusy,
                    onClick = { onDownloadCandidate(cand) },
                )
            }
        }
    }

    HorizontalDivider(color = KinoColors.BorderHairline)
    Text(I18n.tr("bm.title", lang), fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
    if (bookmarks.isEmpty()) {
        Text(I18n.tr("bm.empty", lang), fontSize = 12.sp, color = KinoColors.TextSecondary)
    } else {
        for (bm in bookmarks) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(7.dp))
                    .background(KinoColors.BgSurface)
                    .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                    .clickable { onJumpBookmark(bm) }
                    .padding(horizontal = 10.dp, vertical = 8.dp),
            ) {
                Text(
                    text = formatDuration(bm.positionSec),
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                    color = KinoColors.AccentPrimary,
                )
                Spacer(Modifier.width(10.dp))
                Text(bm.label.ifBlank { formatDuration(bm.positionSec) }, fontSize = 13.sp, color = KinoColors.TextPrimary, modifier = Modifier.weight(1f))
                IconButton(onClick = { onDeleteBookmark(bm) }, modifier = Modifier.size(28.dp)) {
                    Icon(Icons.Default.Close, contentDescription = null, tint = KinoColors.TextMuted, modifier = Modifier.size(15.dp))
                }
            }
        }
    }
}
