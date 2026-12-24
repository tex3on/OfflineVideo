package com.offlinevideo.app.ui

import android.graphics.BitmapFactory
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ViewList
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Movie
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.StarBorder
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.offlinevideo.app.model.MediaCollection
import com.offlinevideo.app.model.ProfileStats
import com.offlinevideo.app.model.VideoItem
import com.offlinevideo.app.model.WatchHistoryEntry
import com.offlinevideo.app.model.WatchedFolder
import java.io.File
import java.util.Locale

private val TRAILING_EP_CODE_RE = Regex("^(.*?)(?:\\s+|^)(S\\d{1,2}E\\d{1,3})$", RegexOption.IGNORE_CASE)

fun splitEpisodeTitle(item: VideoItem): Pair<String, String> {
    val raw = item.displayTitle.trim()
    val sNum = item.seasonNumber
    val eNum = item.episodeNumber
    if (item.mediaType == "series" && sNum != null && eNum != null && sNum > 0 && eNum > 0) {
        val epCode = String.format(Locale.US, "S%02dE%02d", sNum, eNum)
        val m = TRAILING_EP_CODE_RE.matchEntire(raw)
        if (m != null) {
            val prefix = m.groupValues[1].trim().ifBlank { item.seriesName.trim() }
            return prefix to epCode
        }
        if (raw.equals(epCode, ignoreCase = true)) {
            return item.seriesName.trim() to epCode
        }
        return raw.ifBlank { item.seriesName.trim() } to epCode
    }
    val m = TRAILING_EP_CODE_RE.matchEntire(raw)
    if (m != null && m.groupValues[1].isNotBlank()) {
        return m.groupValues[1].trim() to m.groupValues[2].uppercase(Locale.US)
    }
    return raw to ""
}

@Composable
fun EpisodeAwareTitleText(
    item: VideoItem,
    fontSize: TextUnit = 14.sp,
    fontWeight: FontWeight = FontWeight.SemiBold,
    modifier: Modifier = Modifier,
) {
    val (prefix, epCode) = remember(
        item.displayTitle,
        item.mediaType,
        item.seriesName,
        item.seasonNumber,
        item.episodeNumber,
    ) {
        splitEpisodeTitle(item)
    }
    if (epCode.isEmpty() || prefix.isEmpty()) {
        Text(
            text = if (epCode.isNotEmpty()) epCode else prefix,
            fontSize = fontSize,
            fontWeight = fontWeight,
            color = KinoColors.TextPrimary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = modifier,
        )
    } else {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = modifier,
        ) {
            Text(
                text = prefix,
                fontSize = fontSize,
                fontWeight = fontWeight,
                color = KinoColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
            Text(
                text = " $epCode",
                fontSize = fontSize,
                fontWeight = fontWeight,
                color = KinoColors.TextPrimary,
                maxLines = 1,
                softWrap = false,
            )
        }
    }
}

@Composable
fun VideoCard(
    item: VideoItem,
    lang: String,
    onPlay: (VideoItem) -> Unit,
    onInfo: (VideoItem) -> Unit,
    onToggleFavorite: (VideoItem) -> Unit,
    onDismissContinue: ((VideoItem) -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val reducedMotion = rememberReducedMotion()
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.98f else 1f,
        animationSpec = if (reducedMotion) snap() else KinoMotion.PressFloat,
        label = "cardScale",
    )
    val thumbBitmap = remember(item.thumbnailPath) {
        if (item.thumbnailPath.isNotEmpty() && File(item.thumbnailPath).isFile) {
            runCatching { BitmapFactory.decodeFile(item.thumbnailPath)?.asImageBitmap() }.getOrNull()
        } else {
            null
        }
    }

    Column(
        modifier = modifier
            .graphicsLayer(scaleX = scale, scaleY = scale)
            .clip(RoundedCornerShape(8.dp))
            .background(if (pressed) KinoColors.BgCardHover else KinoColors.BgSurface)
            .border(
                1.dp,
                if (pressed) KinoColors.AccentPrimary else KinoColors.BorderHairline,
                RoundedCornerShape(8.dp),
            )
            .clickable(interactionSource = interaction, indication = null) { onPlay(item) }
            .padding(bottom = 10.dp),
    ) {
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(16f / 9f)
                .background(Color0D0E10),
        ) {
            if (thumbBitmap != null) {
                Image(
                    bitmap = thumbBitmap,
                    contentDescription = item.displayTitle,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                Icon(
                    imageVector = Icons.Default.Movie,
                    contentDescription = null,
                    tint = KinoColors.TextMuted,
                    modifier = Modifier.size(32.dp),
                )
            }

            if (item.durationSec > 0.0) {
                Box(
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(6.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(KinoColors.BgHud)
                        .padding(horizontal = 6.dp, vertical = 2.dp),
                ) {
                    Text(
                        text = formatDuration(item.durationSec),
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        color = KinoColors.TextPrimary,
                    )
                }
            }

            if (onDismissContinue != null) {
                Box(
                    contentAlignment = Alignment.Center,
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(6.dp)
                        .size(26.dp)
                        .clip(CircleShape)
                        .background(KinoColors.BgHud)
                        .border(1.dp, KinoColors.BorderHairline, CircleShape)
                        .clickable { onDismissContinue(item) },
                ) {
                    Icon(Icons.Default.Close, contentDescription = null, tint = KinoColors.TextPrimary, modifier = Modifier.size(14.dp))
                }
            }

            if (item.progressFraction > 0.01f && !item.isCompleted) {
                Box(
                    modifier = Modifier
                        .align(Alignment.BottomStart)
                        .fillMaxWidth()
                        .height(3.dp)
                        .background(KinoColors.BgCanvas.copy(alpha = 0.75f)),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth(item.progressFraction)
                            .height(3.dp)
                            .background(KinoColors.AccentPrimary),
                    )
                }
            }
        }

        Spacer(Modifier.height(6.dp))
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp),
        ) {
            EpisodeAwareTitleText(
                item = item,
                fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f),
            )
            IconButton(onClick = { onToggleFavorite(item) }, modifier = Modifier.size(28.dp)) {
                Icon(
                    imageVector = if (item.isFavorite) Icons.Default.Star else Icons.Default.StarBorder,
                    contentDescription = null,
                    tint = if (item.isFavorite) KinoColors.AccentPrimary else KinoColors.TextMuted,
                    modifier = Modifier.size(17.dp),
                )
            }
            IconButton(onClick = { onInfo(item) }, modifier = Modifier.size(28.dp)) {
                Icon(
                    imageVector = Icons.Default.Info,
                    contentDescription = null,
                    tint = KinoColors.TextSecondary,
                    modifier = Modifier.size(17.dp),
                )
            }
        }

        Text(
            text = buildItemMetaLine(item, lang, includeDuration = false),
            fontSize = 12.sp,
            color = KinoColors.TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(horizontal = 10.dp),
        )
    }
}

private val Color0D0E10 = androidx.compose.ui.graphics.Color(0xFF0D0E10)

fun buildItemMetaLine(
    item: VideoItem,
    lang: String,
    includeDuration: Boolean = true,
): String {
    val parts = mutableListOf<String>()
    if (item.mediaType == "series" && item.seasonNumber != null && item.episodeNumber != null) {
        parts += if (lang == "en") {
            "Season ${item.seasonNumber}, Ep ${item.episodeNumber}"
        } else {
            "Сезон ${item.seasonNumber}, Серия ${item.episodeNumber}"
        }
    }
    if (item.playbackPositionSec > 1.0 && !item.isCompleted && item.durationSec > item.playbackPositionSec) {
        val remMin = ((item.durationSec - item.playbackPositionSec) / 60.0).toInt().coerceAtLeast(1)
        parts += if (lang == "en") "${remMin}m left" else "осталось $remMin мин"
    } else if (item.isCompleted) {
        parts += I18n.tr("item.watched", lang)
    } else if (includeDuration && item.durationSec > 0.0) {
        parts += formatDuration(item.durationSec)
    }
    if (item.userRating != null) {
        parts += "${item.userRating}/5"
    }
    return if (parts.isEmpty()) item.container else parts.joinToString(" | ")
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HomeScreen(
    continueWatching: List<VideoItem>,
    allVideos: List<VideoItem>,
    lang: String,
    isTablet: Boolean,
    onPlay: (VideoItem) -> Unit,
    onInfo: (VideoItem) -> Unit,
    onToggleFavorite: (VideoItem) -> Unit,
    onDismissContinue: (VideoItem) -> Unit,
    onAddFiles: () -> Unit,
    onConnectFolder: () -> Unit,
) {
    if (allVideos.isEmpty()) {
        Box(contentAlignment = Alignment.Center, modifier = Modifier.fillMaxSize().padding(28.dp)) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.fillMaxWidth(0.92f),
            ) {
                SuspendedFrameLogo(size = 54.dp, monoColor = KinoColors.TextMuted)
                Spacer(Modifier.height(14.dp))
                Text(
                    text = I18n.tr("home.empty_title", lang),
                    fontSize = 19.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = KinoColors.TextPrimary,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = I18n.tr("home.empty_sub", lang),
                    fontSize = 13.sp,
                    color = KinoColors.TextSecondary,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(18.dp))
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    KinoPrimaryButton(
                        text = I18n.tr("btn.add_files", lang),
                        onClick = onAddFiles,
                        leading = { Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(16.dp)) },
                    )
                    KinoSecondaryButton(
                        text = I18n.tr("btn.connect_folder", lang),
                        onClick = onConnectFolder,
                        leading = { Icon(Icons.Default.CreateNewFolder, contentDescription = null, modifier = Modifier.size(16.dp)) },
                    )
                }
            }
        }
        return
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val availGridWidth = (maxWidth - 36.dp).coerceAtLeast(180.dp)
        val minCardWidth = if (isTablet) 232.dp else 168.dp
        val cols = ((availGridWidth + 12.dp) / (minCardWidth + 12.dp)).toInt().coerceIn(1, 6)

        LazyColumn(
            contentPadding = PaddingValues(18.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp),
            modifier = Modifier.fillMaxSize(),
        ) {
            if (continueWatching.isNotEmpty()) {
                item {
                    Text(I18n.tr("home.continue", lang), fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
                    Spacer(Modifier.height(10.dp))
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        items(continueWatching, key = { "cont_${it.id}" }) { vid ->
                            VideoCard(
                                item = vid,
                                lang = lang,
                                onPlay = onPlay,
                                onInfo = onInfo,
                                onToggleFavorite = onToggleFavorite,
                                onDismissContinue = onDismissContinue,
                                modifier = Modifier.width(if (isTablet) 268.dp else 236.dp),
                            )
                        }
                    }
                }
            }

            item {
                Text(I18n.tr("home.recent", lang), fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
            }

            val rows = allVideos.take(24).chunked(cols)
            items(rows) { rowItems ->
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxWidth()) {
                    for (vid in rowItems) {
                        VideoCard(
                            item = vid,
                            lang = lang,
                            onPlay = onPlay,
                            onInfo = onInfo,
                            onToggleFavorite = onToggleFavorite,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    repeat(cols - rowItems.size) {
                        Spacer(Modifier.weight(1f))
                    }
                }
            }
        }
    }
}

@Composable
fun SavedFilesScreen(
    videos: List<VideoItem>,
    searchQuery: String,
    activeFilter: String,
    sortBy: String,
    gridMode: Boolean,
    lang: String,
    onSearchChange: (String) -> Unit,
    onFilterChange: (String) -> Unit,
    onSortChange: (String) -> Unit,
    onToggleGrid: () -> Unit,
    onPlay: (VideoItem) -> Unit,
    onInfo: (VideoItem) -> Unit,
    onToggleFavorite: (VideoItem) -> Unit,
    onAddFiles: () -> Unit,
) {
    var sortMenuOpen by remember { mutableStateOf(false) }

    Column(modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = onSearchChange,
                singleLine = true,
                placeholder = { Text(I18n.tr("search.placeholder", lang), fontSize = 13.sp, color = KinoColors.TextMuted) },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null, tint = KinoColors.TextMuted) },
                trailingIcon = {
                    if (searchQuery.isNotEmpty()) {
                        IconButton(onClick = { onSearchChange("") }) {
                            Icon(Icons.Default.Close, contentDescription = null, tint = KinoColors.TextSecondary)
                        }
                    }
                },
                modifier = Modifier.weight(1f),
            )
            Box {
                KinoSecondaryButton(
                    text = I18n.tr("sort.$sortBy", lang),
                    onClick = { sortMenuOpen = true },
                )
                DropdownMenu(expanded = sortMenuOpen, onDismissRequest = { sortMenuOpen = false }) {
                    for (sKey in listOf("recent", "title", "duration", "rating")) {
                        DropdownMenuItem(
                            text = { Text(I18n.tr("sort.$sKey", lang)) },
                            onClick = {
                                onSortChange(sKey)
                                sortMenuOpen = false
                            },
                        )
                    }
                }
            }
            IconButton(onClick = onToggleGrid) {
                Icon(
                    imageVector = if (gridMode) Icons.AutoMirrored.Filled.ViewList else Icons.Default.GridView,
                    contentDescription = null,
                    tint = KinoColors.TextPrimary,
                )
            }
        }

        Spacer(Modifier.height(8.dp))
        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        ) {
            for (fKey in listOf("all", "favorites", "in_progress", "series", "movies")) {
                val selected = activeFilter == fKey
                FilterChip(
                    selected = selected,
                    onClick = { onFilterChange(fKey) },
                    label = {
                        Text(
                            text = I18n.tr("filter.$fKey", lang),
                            fontSize = 12.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                        )
                    },
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = KinoColors.BgElevatedHover,
                        selectedLabelColor = KinoColors.TextPrimary,
                        containerColor = KinoColors.BgSurface,
                        labelColor = KinoColors.TextSecondary,
                    ),
                )
            }
        }

        Spacer(Modifier.height(10.dp))
        if (videos.isEmpty()) {
            Box(contentAlignment = Alignment.Center, modifier = Modifier.fillMaxSize()) {
                KinoPrimaryButton(
                    text = I18n.tr("btn.add_files", lang),
                    onClick = onAddFiles,
                    leading = { Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(16.dp)) },
                )
            }
        } else if (gridMode) {
            LazyVerticalGrid(
                columns = GridCells.Adaptive(minSize = 210.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                items(videos, key = { it.id }) { vid ->
                    VideoCard(
                        item = vid,
                        lang = lang,
                        onPlay = onPlay,
                        onInfo = onInfo,
                        onToggleFavorite = onToggleFavorite,
                        modifier = Modifier.animateItem(),
                    )
                }
            }
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxSize()) {
                items(videos, key = { it.id }) { vid ->
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .animateItem()
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(7.dp))
                            .background(KinoColors.BgSurface)
                            .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                            .clickable { onPlay(vid) }
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                    ) {
                        Icon(Icons.Default.PlayArrow, contentDescription = null, tint = KinoColors.TextSecondary)
                        Spacer(Modifier.width(10.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            EpisodeAwareTitleText(item = vid, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                            Text(buildItemMetaLine(vid, lang, includeDuration = false), fontSize = 12.sp, color = KinoColors.TextSecondary)
                        }
                        if (vid.durationSec > 0.0) {
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = formatDuration(vid.durationSec),
                                fontSize = 12.sp,
                                fontFamily = FontFamily.Monospace,
                                color = KinoColors.TextSecondary,
                            )
                        }
                        IconButton(onClick = { onToggleFavorite(vid) }) {
                            Icon(
                                imageVector = if (vid.isFavorite) Icons.Default.Star else Icons.Default.StarBorder,
                                contentDescription = null,
                                tint = if (vid.isFavorite) KinoColors.AccentPrimary else KinoColors.TextMuted,
                            )
                        }
                        KinoSecondaryButton(text = I18n.tr("btn.info", lang), onClick = { onInfo(vid) })
                    }
                }
            }
        }
    }
}

@Composable
fun QueueCollectionsScreen(
    queue: List<VideoItem>,
    collections: List<MediaCollection>,
    allVideos: List<VideoItem>,
    lang: String,
    onPlay: (VideoItem) -> Unit,
    onInfo: (VideoItem) -> Unit,
    onClearQueue: () -> Unit,
    onCreateCollection: (String) -> Unit,
    onDeleteCollection: (Long) -> Unit,
) {
    var showCreateDialog by remember { mutableStateOf(false) }
    var newName by remember { mutableStateOf("") }
    val byId = remember(allVideos) { allVideos.associateBy { it.id } }

    if (showCreateDialog) {
        AlertDialog(
            onDismissRequest = { showCreateDialog = false },
            title = { Text(I18n.tr("col.create", lang)) },
            text = {
                OutlinedTextField(
                    value = newName,
                    onValueChange = { newName = it },
                    singleLine = true,
                    placeholder = { Text(I18n.tr("col.name_hint", lang)) },
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    if (newName.isNotBlank()) onCreateCollection(newName.trim())
                    newName = ""
                    showCreateDialog = false
                }) { Text(I18n.tr("btn.save", lang)) }
            },
            dismissButton = {
                TextButton(onClick = { showCreateDialog = false }) { Text(I18n.tr("btn.cancel", lang)) }
            },
        )
    }

    LazyColumn(
        contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                Text(I18n.tr("queue.title", lang), fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
                if (queue.isNotEmpty()) {
                    KinoSecondaryButton(text = I18n.tr("queue.clear", lang), onClick = onClearQueue)
                }
            }
        }
        if (queue.isEmpty()) {
            item { Text(I18n.tr("queue.empty", lang), fontSize = 13.sp, color = KinoColors.TextSecondary) }
        } else {
            items(queue, key = { "q_${it.id}" }) { vid ->
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .animateItem()
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(7.dp))
                        .background(KinoColors.BgSurface)
                        .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                        .clickable { onPlay(vid) }
                        .padding(12.dp),
                ) {
                    Icon(Icons.Default.PlayArrow, contentDescription = null, tint = KinoColors.TextSecondary)
                    Spacer(Modifier.width(10.dp))
                    EpisodeAwareTitleText(
                        item = vid,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier.weight(1f),
                    )
                    if (vid.durationSec > 0.0) {
                        Spacer(Modifier.width(10.dp))
                        Text(
                            text = formatDuration(vid.durationSec),
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                            color = KinoColors.TextSecondary,
                        )
                    }
                    Spacer(Modifier.width(10.dp))
                    KinoSecondaryButton(text = I18n.tr("btn.info", lang), onClick = { onInfo(vid) })
                }
            }
        }

        item {
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                Text(I18n.tr("col.title", lang), fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
                KinoPrimaryButton(
                    text = I18n.tr("col.create", lang),
                    onClick = { showCreateDialog = true },
                    leading = { Icon(Icons.Default.Add, contentDescription = null, modifier = Modifier.size(16.dp)) },
                )
            }
        }

        items(collections, key = { "col_${it.id}" }) { col ->
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(8.dp))
                    .background(KinoColors.BgSurface)
                    .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(8.dp))
                    .padding(14.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${col.name} (${col.itemIds.size})", fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary, modifier = Modifier.weight(1f))
                    IconButton(onClick = { onDeleteCollection(col.id) }) {
                        Icon(Icons.Default.Delete, contentDescription = null, tint = KinoColors.StatusError)
                    }
                }
                for (vidId in col.itemIds) {
                    val v = byId[vidId] ?: continue
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 6.dp)
                            .clickable { onPlay(v) }
                            .padding(vertical = 4.dp),
                    ) {
                        Icon(Icons.Default.PlayArrow, contentDescription = null, tint = KinoColors.TextSecondary, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(8.dp))
                        EpisodeAwareTitleText(item = v, fontSize = 13.sp, fontWeight = FontWeight.Normal, modifier = Modifier.weight(1f))
                    }
                }
            }
        }
    }
}

@Composable
fun ProfileHistoryScreen(
    stats: ProfileStats,
    history: List<WatchHistoryEntry>,
    lang: String,
    onOpenVideoId: (Long) -> Unit,
) {
    LazyColumn(
        contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item {
            Text(I18n.tr("prof.title", lang), fontSize = 19.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                StatCard(I18n.tr("prof.total", lang), stats.totalVideos.toString(), Modifier.weight(1f))
                StatCard(I18n.tr("prof.completed", lang), stats.completedCount.toString(), Modifier.weight(1f))
            }
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                StatCard(I18n.tr("prof.in_progress", lang), stats.inProgressCount.toString(), Modifier.weight(1f))
                StatCard(I18n.tr("prof.hours", lang), String.format(Locale.US, "%.1f", stats.totalWatchedHours), Modifier.weight(1f))
            }
        }

        item {
            Text(I18n.tr("prof.history", lang), fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
        }

        if (history.isEmpty()) {
            item { Text(I18n.tr("prof.history_empty", lang), fontSize = 13.sp, color = KinoColors.TextSecondary) }
        } else {
            items(history, key = { it.id }) { h ->
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .animateItem()
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(7.dp))
                        .background(KinoColors.BgSurface)
                        .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                        .clickable { onOpenVideoId(h.videoId) }
                        .padding(12.dp),
                ) {
                    Icon(Icons.Default.PlayArrow, contentDescription = null, tint = KinoColors.TextSecondary)
                    Spacer(Modifier.width(10.dp))
                    Text(h.videoTitle, fontSize = 14.sp, color = KinoColors.TextPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    Spacer(Modifier.width(10.dp))
                    Text(formatDuration(h.positionSec), fontSize = 12.sp, fontFamily = FontFamily.Monospace, color = KinoColors.TextSecondary)
                }
            }
        }
    }
}

@Composable
private fun StatCard(label: String, value: String, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(KinoColors.BgSurface)
            .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(8.dp))
            .padding(14.dp),
    ) {
        Text(value, fontSize = 22.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace, color = KinoColors.TextPrimary)
        Spacer(Modifier.height(4.dp))
        Text(label, fontSize = 12.sp, color = KinoColors.TextSecondary)
    }
}

@Composable
fun FoldersScreen(
    folders: List<WatchedFolder>,
    lang: String,
    onConnectFolder: () -> Unit,
    onRescanFolder: (WatchedFolder) -> Unit,
    onRemoveFolder: (WatchedFolder) -> Unit,
) {
    LazyColumn(
        contentPadding = PaddingValues(18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(I18n.tr("fold.title", lang), fontSize = 19.sp, fontWeight = FontWeight.SemiBold, color = KinoColors.TextPrimary)
                    Text(I18n.tr("fold.sub", lang), fontSize = 12.sp, color = KinoColors.TextSecondary)
                }
                Spacer(Modifier.width(10.dp))
                KinoPrimaryButton(
                    text = I18n.tr("btn.connect_folder", lang),
                    onClick = onConnectFolder,
                    leading = { Icon(Icons.Default.CreateNewFolder, contentDescription = null, modifier = Modifier.size(16.dp)) },
                )
            }
        }
        items(folders, key = { it.id }) { wf ->
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(7.dp))
                    .background(KinoColors.BgSurface)
                    .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
                    .padding(12.dp),
            ) {
                Text(wf.displayName, fontSize = 14.sp, fontWeight = FontWeight.Medium, color = KinoColors.TextPrimary, modifier = Modifier.weight(1f))
                KinoSecondaryButton(
                    text = I18n.tr("fold.rescan", lang),
                    onClick = { onRescanFolder(wf) },
                    leading = { Icon(Icons.Default.Refresh, contentDescription = null, modifier = Modifier.size(15.dp)) },
                )
                IconButton(onClick = { onRemoveFolder(wf) }) {
                    Icon(Icons.Default.Delete, contentDescription = null, tint = KinoColors.StatusError)
                }
            }
        }
    }
}
