package com.offlinevideo.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.VideoLibrary
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.offlinevideo.app.core.LibraryRepository
import com.offlinevideo.app.ui.FoldersScreen
import com.offlinevideo.app.ui.HomeScreen
import com.offlinevideo.app.ui.I18n
import com.offlinevideo.app.ui.InfoScreen
import com.offlinevideo.app.ui.KinoColors
import com.offlinevideo.app.ui.KinoMotion
import com.offlinevideo.app.ui.KinoPrimaryButton
import com.offlinevideo.app.ui.KinoSlateTheme
import com.offlinevideo.app.ui.KinoUndoToastHost
import com.offlinevideo.app.ui.LanguageGlidePill
import com.offlinevideo.app.ui.PlayerScreen
import com.offlinevideo.app.ui.ProfileHistoryScreen
import com.offlinevideo.app.ui.QueueCollectionsScreen
import com.offlinevideo.app.ui.SavedFilesScreen
import com.offlinevideo.app.ui.SuspendedFrameLogo
import com.offlinevideo.app.ui.rememberReducedMotion
import com.offlinevideo.app.ui.rememberUndoToastController
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {

    private lateinit var repo: LibraryRepository

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        repo = LibraryRepository(applicationContext)

        val incomingVideoUri: Uri? = if (intent?.action == Intent.ACTION_VIEW) intent?.data else null

        setContent {
            KinoSlateTheme {
                OfflineVideoAdaptiveApp(
                    repo = repo,
                    incomingVideoUri = incomingVideoUri,
                )
            }
        }
    }

    override fun onDestroy() {
        if (isFinishing && ::repo.isInitialized) {
            repo.flushPendingDeletions()
        }
        super.onDestroy()
    }
}

private data class NavSection(val key: String, val i18nKey: String, val icon: ImageVector)

@Composable
private fun OfflineVideoAdaptiveApp(
    repo: LibraryRepository,
    incomingVideoUri: Uri?,
) {
    val scope = rememberCoroutineScope()
    var lang by remember { mutableStateOf(repo.getUiLanguage()) }
    var activeSection by remember { mutableStateOf("home") }
    var infoVideoId by remember { mutableStateOf<Long?>(null) }
    var playingState by remember { mutableStateOf<Pair<Long, Double?>?>(null) }

    var searchQuery by remember { mutableStateOf("") }
    var activeFilter by remember { mutableStateOf("all") }
    var sortBy by remember { mutableStateOf("recent") }
    var gridMode by remember { mutableStateOf(true) }
    var refreshTick by remember { mutableIntStateOf(0) }
    val reducedMotion = rememberReducedMotion()
    val undoController = rememberUndoToastController { repo.flushPendingDeletions() }

    fun bumpRefresh() {
        refreshTick++
    }

    // Handle external ACTION_VIEW video intent
    LaunchedEffect(incomingVideoUri) {
        if (incomingVideoUri != null) {
            val imported = withContext(Dispatchers.IO) { repo.importVideoUri(incomingVideoUri) }
            if (imported != null) {
                bumpRefresh()
                playingState = imported.id to null
            }
        }
    }

    // Auto-rescan persistent watched folders on startup
    LaunchedEffect(Unit) {
        withContext(Dispatchers.IO) {
            for (wf in repo.listWatchedFolders()) {
                if (wf.autoScan) {
                    runCatching { repo.scanFolderTreeUri(Uri.parse(wf.treeUriString)) }
                }
            }
        }
        bumpRefresh()
    }

    val pickVideosLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments(),
    ) { uris ->
        if (uris.isNotEmpty()) {
            scope.launch(Dispatchers.IO) {
                for (u in uris) repo.importVideoUri(u)
                withContext(Dispatchers.Main) {
                    bumpRefresh()
                    activeSection = "library"
                }
            }
        }
    }

    val pickFolderLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocumentTree(),
    ) { treeUri ->
        if (treeUri != null) {
            scope.launch(Dispatchers.IO) {
                repo.addWatchedFolder(treeUri)
                withContext(Dispatchers.Main) {
                    bumpRefresh()
                    activeSection = "library"
                }
            }
        }
    }

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .background(KinoColors.BgCanvas),
    ) {
        val isTablet = maxWidth >= 700.dp

        val activePlayer = playingState
        if (activePlayer != null) {
            Box(modifier = Modifier.fillMaxSize()) {
                PlayerScreen(
                    initialVideoId = activePlayer.first,
                    startPosOverrideSec = activePlayer.second,
                    repo = repo,
                    lang = lang,
                    isTablet = isTablet,
                    undoController = undoController,
                    onExit = {
                        playingState = null
                        bumpRefresh()
                    },
                )
                KinoUndoToastHost(
                    controller = undoController,
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .padding(horizontal = 16.dp, vertical = 78.dp),
                )
            }
            return@BoxWithConstraints
        }

        val allVideos = remember(refreshTick) { repo.listVideos() }
        val filteredVideos = remember(refreshTick, searchQuery, activeFilter, sortBy) {
            repo.listVideos(searchQuery = searchQuery, filter = activeFilter, sortBy = sortBy)
        }
        val continueWatching = remember(refreshTick) { repo.listContinueWatching() }
        val queue = remember(refreshTick) { repo.listQueue() }
        val collections = remember(refreshTick) { repo.listCollections() }
        val stats = remember(refreshTick) { repo.getProfileStats() }
        val history = remember(refreshTick) { repo.listRecentHistory() }
        val folders = remember(refreshTick) { repo.listWatchedFolders() }

        val sections = remember {
            listOf(
                NavSection("home", "nav.home", Icons.Default.Home),
                NavSection("library", "nav.library", Icons.Default.VideoLibrary),
                NavSection("collections", "nav.collections", Icons.Default.Layers),
                NavSection("profile", "nav.profile", Icons.Default.Person),
                NavSection("folders", "nav.folders", Icons.Default.Folder),
            )
        }

        @Composable
        fun RenderBody() {
            val targetState = infoVideoId?.let { "info_$it" } ?: activeSection
            AnimatedContent(
                targetState = targetState,
                transitionSpec = {
                    if (reducedMotion) {
                        EnterTransition.None togetherWith ExitTransition.None
                    } else if (targetState.startsWith("info_")) {
                        (fadeIn(tween(KinoMotion.SMALL_MS)) + slideInHorizontally(KinoMotion.SnappyIntOffset) { it / 12 }) togetherWith
                            fadeOut(tween(KinoMotion.EXIT_MS))
                    } else if (initialState.startsWith("info_")) {
                        (fadeIn(tween(KinoMotion.SMALL_MS)) + slideInHorizontally(KinoMotion.SnappyIntOffset) { -it / 14 }) togetherWith
                            (slideOutHorizontally(tween(KinoMotion.EXIT_MS)) { it / 12 } + fadeOut(tween(KinoMotion.EXIT_MS)))
                    } else {
                        // Frequency rule: top-level section switching is high-frequency -> instant
                        EnterTransition.None togetherWith ExitTransition.None
                    }
                },
                label = "mainBodyTransition",
                modifier = Modifier.fillMaxSize(),
            ) { state ->
                if (state.startsWith("info_")) {
                    val vidId = state.removePrefix("info_").toLongOrNull() ?: return@AnimatedContent
                    InfoScreen(
                        videoId = vidId,
                        repo = repo,
                        lang = lang,
                        isTablet = isTablet,
                        undoController = undoController,
                        onBack = {
                            infoVideoId = null
                            bumpRefresh()
                        },
                        onPlay = { id, pos -> playingState = id to pos },
                        onDeleted = {
                            infoVideoId = null
                            bumpRefresh()
                        },
                        onSubtitlesUpdated = { bumpRefresh() },
                    )
                } else {
                    when (state) {
                        "home" -> HomeScreen(
                            continueWatching = continueWatching,
                            allVideos = allVideos,
                            lang = lang,
                            isTablet = isTablet,
                            onPlay = { playingState = it.id to null },
                            onInfo = { infoVideoId = it.id },
                            onToggleFavorite = { repo.toggleFavorite(it.id); bumpRefresh() },
                            onDismissContinue = { repo.updatePlaybackState(it.id, hideFromContinue = true); bumpRefresh() },
                            onAddFiles = { pickVideosLauncher.launch(arrayOf("video/*")) },
                            onConnectFolder = { pickFolderLauncher.launch(null) },
                        )
                        "library" -> SavedFilesScreen(
                            videos = filteredVideos,
                            searchQuery = searchQuery,
                            activeFilter = activeFilter,
                            sortBy = sortBy,
                            gridMode = gridMode,
                            lang = lang,
                            onSearchChange = { searchQuery = it },
                            onFilterChange = { activeFilter = it },
                            onSortChange = { sortBy = it },
                            onToggleGrid = { gridMode = !gridMode },
                            onPlay = { playingState = it.id to null },
                            onInfo = { infoVideoId = it.id },
                            onToggleFavorite = { repo.toggleFavorite(it.id); bumpRefresh() },
                            onAddFiles = { pickVideosLauncher.launch(arrayOf("video/*")) },
                        )
                        "collections" -> QueueCollectionsScreen(
                            queue = queue,
                            collections = collections,
                            allVideos = allVideos,
                            lang = lang,
                            onPlay = { playingState = it.id to null },
                            onInfo = { infoVideoId = it.id },
                            onClearQueue = {
                                val clearedIds = repo.stageClearQueue()
                                if (clearedIds.isNotEmpty()) {
                                    bumpRefresh()
                                    undoController.schedule(
                                        message = I18n.tr("toast.queue_cleared", lang),
                                        actionLabel = I18n.tr("toast.undo", lang),
                                        onCommit = { repo.commitClearQueue(clearedIds) },
                                        onUndo = {
                                            repo.undoClearQueue(clearedIds)
                                            bumpRefresh()
                                        },
                                    )
                                }
                            },
                            onCreateCollection = { repo.createCollection(it); bumpRefresh() },
                            onDeleteCollection = { repo.deleteCollection(it); bumpRefresh() },
                        )
                        "profile" -> ProfileHistoryScreen(
                            stats = stats,
                            history = history,
                            lang = lang,
                            onOpenVideoId = { playingState = it to null },
                        )
                        "folders" -> FoldersScreen(
                            folders = folders,
                            lang = lang,
                            onConnectFolder = { pickFolderLauncher.launch(null) },
                            onRescanFolder = { wf ->
                                scope.launch(Dispatchers.IO) {
                                    repo.scanFolderTreeUri(Uri.parse(wf.treeUriString))
                                    withContext(Dispatchers.Main) { bumpRefresh() }
                                }
                            },
                            onRemoveFolder = { wf -> repo.removeWatchedFolder(wf.id); bumpRefresh() },
                        )
                    }
                }
            }
        }

        if (isTablet) {
            // Tablet / Landscape layout: Left Kino Slate Navigation Rail + Top Bar + Content
            Row(modifier = Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
                Column(
                    modifier = Modifier
                        .width(222.dp)
                        .fillMaxHeight()
                        .background(KinoColors.BgSurface)
                        .padding(12.dp),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 6.dp, horizontal = 4.dp)
                            .clickable { infoVideoId = null; activeSection = "home" },
                    ) {
                        SuspendedFrameLogo(size = 24.dp)
                        Spacer(Modifier.width(10.dp))
                        Text("OfflineVideo", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
                    }
                    Spacer(Modifier.height(8.dp))
                    HorizontalDivider(color = KinoColors.BorderHairline)
                    Spacer(Modifier.height(8.dp))

                    for (sec in sections) {
                        val selected = infoVideoId == null && activeSection == sec.key
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 3.dp)
                                .clip(RoundedCornerShape(6.dp))
                                .background(if (selected) KinoColors.BgElevated else KinoColors.BgSurface)
                                .border(1.dp, if (selected) KinoColors.BorderHairline else KinoColors.BgSurface, RoundedCornerShape(6.dp))
                                .clickable {
                                    infoVideoId = null
                                    activeSection = sec.key
                                }
                                .padding(horizontal = 10.dp, vertical = 9.dp),
                        ) {
                            if (selected) {
                                Box(
                                    modifier = Modifier
                                        .width(3.dp)
                                        .height(16.dp)
                                        .clip(RoundedCornerShape(2.dp))
                                        .background(KinoColors.AccentPrimary),
                                )
                                Spacer(Modifier.width(8.dp))
                            }
                            Icon(
                                imageVector = sec.icon,
                                contentDescription = null,
                                tint = if (selected) KinoColors.AccentPrimary else KinoColors.TextSecondary,
                                modifier = Modifier.size(18.dp),
                            )
                            Spacer(Modifier.width(10.dp))
                            Text(
                                text = I18n.tr(sec.i18nKey, lang),
                                fontSize = 13.sp,
                                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                color = if (selected) KinoColors.TextPrimary else KinoColors.TextSecondary,
                            )
                        }
                    }

                    Spacer(Modifier.weight(1f))
                    KinoPrimaryButton(
                        text = I18n.tr("btn.add_files", lang),
                        onClick = { pickVideosLauncher.launch(arrayOf("video/*")) },
                        leading = { Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(16.dp)) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(12.dp))
                    HorizontalDivider(color = KinoColors.BorderHairline)
                    Spacer(Modifier.height(10.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(I18n.tr("nav.language", lang), fontSize = 12.sp, color = KinoColors.TextSecondary)
                        LanguageGlidePill(
                            currentLang = lang,
                            onSelect = {
                                lang = it
                                repo.setUiLanguage(it)
                            },
                        )
                    }
                }

                VerticalDivider(color = KinoColors.BorderHairline)
                Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                    RenderBody()
                    KinoUndoToastHost(
                        controller = undoController,
                        modifier = Modifier
                            .align(Alignment.BottomStart)
                            .padding(horizontal = 20.dp, vertical = 20.dp),
                    )
                }
            }
        } else {
            // Phone Portrait layout: Top Bar + Content + Bottom Navigation Bar
            Column(modifier = Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
                if (infoVideoId == null) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(KinoColors.BgSurface)
                            .padding(horizontal = 14.dp, vertical = 10.dp),
                    ) {
                        SuspendedFrameLogo(size = 24.dp)
                        Spacer(Modifier.width(8.dp))
                        Text("OfflineVideo", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary, modifier = Modifier.weight(1f))
                        LanguageGlidePill(
                            currentLang = lang,
                            onSelect = {
                                lang = it
                                repo.setUiLanguage(it)
                            },
                        )
                        Spacer(Modifier.width(8.dp))
                        KinoPrimaryButton(
                            text = "+",
                            onClick = { pickVideosLauncher.launch(arrayOf("video/*")) },
                        )
                    }
                    HorizontalDivider(color = KinoColors.BorderHairline)
                }

                Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                    RenderBody()
                    KinoUndoToastHost(
                        controller = undoController,
                        modifier = Modifier
                            .align(Alignment.BottomCenter)
                            .padding(horizontal = 16.dp, vertical = 16.dp),
                    )
                }

                if (infoVideoId == null) {
                    HorizontalDivider(color = KinoColors.BorderHairline)
                    NavigationBar(
                        containerColor = KinoColors.BgSurface,
                        contentColor = KinoColors.TextPrimary,
                    ) {
                        for (sec in sections) {
                            val selected = activeSection == sec.key
                            NavigationBarItem(
                                selected = selected,
                                onClick = { activeSection = sec.key },
                                icon = { Icon(sec.icon, contentDescription = null) },
                                label = { Text(I18n.tr(sec.i18nKey, lang), fontSize = 11.sp, maxLines = 1) },
                                colors = NavigationBarItemDefaults.colors(
                                    selectedIconColor = KinoColors.AccentPrimary,
                                    selectedTextColor = KinoColors.TextPrimary,
                                    indicatorColor = KinoColors.BgElevated,
                                    unselectedIconColor = KinoColors.TextSecondary,
                                    unselectedTextColor = KinoColors.TextSecondary,
                                ),
                            )
                        }
                    }
                }
            }
        }
    }
}
