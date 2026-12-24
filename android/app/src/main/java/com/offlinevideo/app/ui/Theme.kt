package com.offlinevideo.app.ui

import android.provider.Settings
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.VisibilityThreshold
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale
import kotlin.math.roundToInt

object KinoColors {
    val BgCanvas = Color(0xFF111214)
    val BgSurface = Color(0xFF181A1E)
    val BgCardHover = Color(0xFF1D2026)
    val BgElevated = Color(0xFF202329)
    val BgElevatedHover = Color(0xFF262A31)
    val BgHud = Color(0xE0111214)

    val BorderHairline = Color(0xFF2A2E35)
    val BorderHover = Color(0xFF404652)
    val AccentPrimary = Color(0xFFE2A84B)
    val AccentHover = Color(0xFFECBA68)
    val OnAccent = Color(0xFF111214)

    val TextPrimary = Color(0xFFF2F0EC)
    val TextSecondary = Color(0xFF9CA2AC)
    val TextMuted = Color(0xFF848B96)

    val StatusSuccess = Color(0xFF4EA874)
    val StatusWarning = Color(0xFFD99B38)
    val StatusError = Color(0xFFDF5F5A)
}

object KinoMotion {
    const val MICRO_MS = 120
    const val SMALL_MS = 200
    const val EXIT_MS = 140
    const val MED_MS = 320
    const val UNDO_DURATION_MS = 6000L

    // humanized-ui-craft Jetpack Compose snappy spring (zeta = 0.75, k = 305)
    val SnappyFloat = spring<Float>(dampingRatio = 0.75f, stiffness = 305f)
    val SnappyDp = spring<Dp>(
        dampingRatio = 0.75f,
        stiffness = 305f,
        visibilityThreshold = Dp.VisibilityThreshold,
    )
    val SnappyIntOffset = spring<IntOffset>(
        dampingRatio = 0.75f,
        stiffness = 305f,
        visibilityThreshold = IntOffset.VisibilityThreshold,
    )
    val PressFloat = spring<Float>(dampingRatio = 0.78f, stiffness = 550f)
}

@Composable
fun rememberReducedMotion(): Boolean {
    val context = LocalContext.current
    return remember(context) {
        runCatching {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f,
            ) == 0f
        }.getOrDefault(false)
    }
}

private val KinoColorScheme = darkColorScheme(
    primary = KinoColors.AccentPrimary,
    onPrimary = KinoColors.OnAccent,
    secondary = KinoColors.AccentHover,
    onSecondary = KinoColors.OnAccent,
    background = KinoColors.BgCanvas,
    onBackground = KinoColors.TextPrimary,
    surface = KinoColors.BgSurface,
    onSurface = KinoColors.TextPrimary,
    surfaceVariant = KinoColors.BgElevated,
    onSurfaceVariant = KinoColors.TextSecondary,
    outline = KinoColors.BorderHairline,
    error = KinoColors.StatusError,
)

@Composable
fun KinoSlateTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = KinoColorScheme,
        content = content,
    )
}

fun formatDuration(secondsRaw: Double): String {
    if (secondsRaw <= 0.0 || secondsRaw.isNaN()) return "00:00"
    val total = secondsRaw.roundToInt()
    val h = total / 3600
    val m = (total % 3600) / 60
    val s = total % 60
    return if (h > 0) {
        String.format(Locale.US, "%d:%02d:%02d", h, m, s)
    } else {
        String.format(Locale.US, "%02d:%02d", m, s)
    }
}

@Composable
fun SuspendedFrameLogo(
    size: Dp = 26.dp,
    monoColor: Color? = null,
) {
    val frameColor = monoColor ?: KinoColors.TextPrimary
    val accentColor = monoColor ?: KinoColors.AccentPrimary
    Canvas(modifier = Modifier.size(size)) {
        val sx = this.size.width / 64f
        val sy = this.size.height / 64f

        // Cinema frame body
        drawRoundRect(
            color = frameColor,
            topLeft = Offset(11.2f * sx, 26.2f * sy),
            size = Size(41.6f * sx, 24.6f * sy),
            cornerRadius = CornerRadius(4.2f * sx, 4.2f * sy),
            style = Stroke(width = 4.4f * sx),
        )

        // Clapper top slats (left, amber center, right)
        fun slat(x1: Float, y1: Float, x2: Float, y2: Float, x3: Float, y3: Float, x4: Float, y4: Float, col: Color) {
            val p = Path().apply {
                moveTo(x1 * sx, y1 * sy)
                lineTo(x2 * sx, y2 * sy)
                lineTo(x3 * sx, y3 * sy)
                lineTo(x4 * sx, y4 * sy)
                close()
            }
            drawPath(p, color = col)
        }
        slat(11.16f, 14.53f, 22.51f, 12.63f, 20.24f, 20.31f, 8.90f, 22.21f, frameColor)
        slat(26.95f, 11.89f, 38.29f, 9.99f, 36.02f, 17.67f, 24.68f, 19.57f, accentColor)
        slat(42.73f, 9.25f, 54.07f, 7.35f, 51.80f, 15.03f, 40.46f, 16.93f, frameColor)

        // Center play triangle
        val play = Path().apply {
            moveTo(27.0f * sx, 32.2f * sy)
            lineTo(38.8f * sx, 38.5f * sy)
            lineTo(27.0f * sx, 44.8f * sy)
            close()
        }
        drawPath(play, color = accentColor)
    }
}

@Composable
fun KinoPrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    leading: (@Composable () -> Unit)? = null,
) {
    val reducedMotion = rememberReducedMotion()
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.97f else 1f,
        animationSpec = if (reducedMotion) snap() else KinoMotion.PressFloat,
        label = "btnPress",
    )
    Button(
        onClick = onClick,
        enabled = enabled,
        interactionSource = interaction,
        shape = RoundedCornerShape(7.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = KinoColors.AccentPrimary,
            contentColor = KinoColors.OnAccent,
            disabledContainerColor = KinoColors.BgElevated,
            disabledContentColor = KinoColors.TextMuted,
        ),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 9.dp),
        modifier = modifier.graphicsLayer(scaleX = scale, scaleY = scale),
    ) {
        if (leading != null) {
            leading()
            Box(Modifier.width(6.dp))
        }
        Text(
            text = text,
            fontSize = 13.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            softWrap = false,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun KinoSecondaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    danger: Boolean = false,
    leading: (@Composable () -> Unit)? = null,
) {
    val reducedMotion = rememberReducedMotion()
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed) 0.97f else 1f,
        animationSpec = if (reducedMotion) snap() else KinoMotion.PressFloat,
        label = "secBtnPress",
    )
    OutlinedButton(
        onClick = onClick,
        enabled = enabled,
        interactionSource = interaction,
        shape = RoundedCornerShape(7.dp),
        border = BorderStroke(1.dp, if (danger) KinoColors.StatusError.copy(alpha = 0.55f) else KinoColors.BorderHairline),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = KinoColors.BgElevated,
            contentColor = if (danger) KinoColors.StatusError else KinoColors.TextPrimary,
            disabledContentColor = KinoColors.TextMuted,
        ),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 8.dp),
        modifier = modifier.graphicsLayer(scaleX = scale, scaleY = scale),
    ) {
        if (leading != null) {
            leading()
            Box(Modifier.width(6.dp))
        }
        Text(
            text = text,
            fontSize = 13.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            softWrap = false,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun LanguageGlidePill(
    currentLang: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val reducedMotion = rememberReducedMotion()
    val isEn = currentLang == "en"
    val pillOffset by animateDpAsState(
        targetValue = if (isEn) 39.dp else 2.dp,
        animationSpec = if (reducedMotion) snap() else KinoMotion.SnappyDp,
        label = "langGlide",
    )
    Box(
        modifier = modifier
            .width(78.dp)
            .height(28.dp)
            .clip(RoundedCornerShape(7.dp))
            .background(KinoColors.BgCanvas)
            .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp)),
    ) {
        Box(
            modifier = Modifier
                .offset(x = pillOffset, y = 2.dp)
                .width(37.dp)
                .height(24.dp)
                .clip(RoundedCornerShape(5.dp))
                .background(KinoColors.BgElevatedHover)
                .border(1.dp, KinoColors.BorderHover, RoundedCornerShape(5.dp)),
        )
        Row(
            modifier = Modifier.matchParentSize().padding(horizontal = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            for (code in listOf("ru", "en")) {
                val active = (code == "en") == isEn
                Box(
                    contentAlignment = Alignment.Center,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxHeight()
                        .clickable { onSelect(code) },
                ) {
                    Text(
                        text = code.uppercase(Locale.ROOT),
                        fontSize = 11.sp,
                        fontWeight = if (active) FontWeight.SemiBold else FontWeight.Medium,
                        color = if (active) KinoColors.TextPrimary else KinoColors.TextMuted,
                    )
                }
            }
        }
    }
}

@Composable
fun KinoStepper(
    prefix: String,
    value: Int,
    range: IntRange,
    onValueChange: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
        modifier = modifier
            .height(34.dp)
            .clip(RoundedCornerShape(7.dp))
            .background(KinoColors.BgElevated)
            .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(7.dp))
            .padding(horizontal = 4.dp),
    ) {
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier
                .size(26.dp)
                .clip(RoundedCornerShape(5.dp))
                .clickable(enabled = value > range.first) { onValueChange((value - 1).coerceAtLeast(range.first)) },
        ) {
            Text(
                "-",
                color = if (value > range.first) KinoColors.TextPrimary else KinoColors.TextMuted,
                fontWeight = FontWeight.Bold,
            )
        }
        Text(
            text = "$prefix$value",
            fontSize = 13.sp,
            fontWeight = FontWeight.SemiBold,
            fontFamily = FontFamily.Monospace,
            color = KinoColors.TextPrimary,
            modifier = Modifier.padding(horizontal = 8.dp),
        )
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier
                .size(26.dp)
                .clip(RoundedCornerShape(5.dp))
                .clickable(enabled = value < range.last) { onValueChange((value + 1).coerceAtMost(range.last)) },
        ) {
            Text(
                "+",
                color = if (value < range.last) KinoColors.TextPrimary else KinoColors.TextMuted,
                fontWeight = FontWeight.Bold,
            )
        }
    }
}

data class UndoToastBannerData(
    val token: Long,
    val message: String,
    val actionLabel: String,
)

@Stable
class UndoToastController(private val scope: CoroutineScope) {
    private data class PendingEntry(
        val job: Job,
        val onCommit: () -> Unit,
        val onUndo: () -> Unit,
    )

    private var nextToken = 1L
    private val pending = LinkedHashMap<Long, PendingEntry>()
    var activeBanner by mutableStateOf<UndoToastBannerData?>(null)
        private set

    fun schedule(
        message: String,
        actionLabel: String,
        durationMs: Long = KinoMotion.UNDO_DURATION_MS,
        onCommit: () -> Unit,
        onUndo: () -> Unit,
    ): Long {
        val token = nextToken++
        val job = scope.launch {
            delay(durationMs.coerceAtLeast(600L))
            commit(token)
        }
        pending[token] = PendingEntry(job = job, onCommit = onCommit, onUndo = onUndo)
        activeBanner = UndoToastBannerData(token = token, message = message, actionLabel = actionLabel)
        return token
    }

    fun undo(token: Long): Boolean {
        val entry = pending.remove(token) ?: return false
        entry.job.cancel()
        if (activeBanner?.token == token) {
            activeBanner = null
        }
        entry.onUndo()
        return true
    }

    fun commit(token: Long): Boolean {
        val entry = pending.remove(token) ?: return false
        entry.job.cancel()
        if (activeBanner?.token == token) {
            activeBanner = null
        }
        entry.onCommit()
        return true
    }

    fun flushAll() {
        val tokens = pending.keys.toList()
        for (tok in tokens) {
            commit(tok)
        }
        activeBanner = null
    }
}

@Composable
fun rememberUndoToastController(onDisposedFlush: (() -> Unit)? = null): UndoToastController {
    val scope = rememberCoroutineScope()
    val controller = remember(scope) { UndoToastController(scope) }
    DisposableEffect(controller) {
        onDispose {
            controller.flushAll()
            onDisposedFlush?.invoke()
        }
    }
    return controller
}

@Composable
fun KinoUndoToastHost(
    controller: UndoToastController,
    modifier: Modifier = Modifier,
) {
    val reducedMotion = rememberReducedMotion()
    val haptic = LocalHapticFeedback.current
    val banner = controller.activeBanner

    AnimatedVisibility(
        visible = banner != null,
        enter = if (reducedMotion) {
            fadeIn(tween(80))
        } else {
            fadeIn(tween(KinoMotion.SMALL_MS)) + slideInVertically(KinoMotion.SnappyIntOffset) { it / 2 }
        },
        exit = if (reducedMotion) {
            fadeOut(tween(60))
        } else {
            fadeOut(tween(KinoMotion.EXIT_MS)) + slideOutVertically(tween(KinoMotion.EXIT_MS)) { it / 2 }
        },
        modifier = modifier,
    ) {
        if (banner != null) {
            // Outer radius 10.dp with 8.dp padding -> concentric inner button radius 6.dp (>= 10/2)
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .widthIn(max = 460.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(KinoColors.BgElevated.copy(alpha = 0.97f))
                    .border(1.dp, KinoColors.BorderHairline, RoundedCornerShape(10.dp))
                    .padding(start = 14.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
            ) {
                Text(
                    text = banner.message,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                    color = KinoColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                Spacer(Modifier.width(12.dp))
                Box(
                    contentAlignment = Alignment.Center,
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(KinoColors.AccentPrimary.copy(alpha = 0.14f))
                        .border(1.dp, KinoColors.AccentPrimary.copy(alpha = 0.45f), RoundedCornerShape(6.dp))
                        .clickable {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            controller.undo(banner.token)
                        }
                        .padding(horizontal = 12.dp, vertical = 5.dp),
                ) {
                    Text(
                        text = banner.actionLabel,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = KinoColors.AccentPrimary,
                        maxLines = 1,
                        softWrap = false,
                    )
                }
            }
        }
    }
}
