package com.offlinevideo.app.playback

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.offlinevideo.app.MainActivity

/**
 * Policy helper deciding whether playback should pause when the Activity enters ON_STOP
 * (e.g. phone screen turned off or app backgrounded).
 */
fun shouldPauseOnStop(backgroundAudioEnabled: Boolean, isActivityFinishing: Boolean): Boolean {
    return !backgroundAudioEnabled || isActivityFinishing
}

object PlaybackSessionHolder {

    @Volatile
    var player: ExoPlayer? = null
        private set

    @Volatile
    var mediaSession: MediaSession? = null
        private set

    @Synchronized
    fun acquirePlayer(context: Context): ExoPlayer {
        val appCtx = context.applicationContext
        val existing = player
        if (existing != null) {
            ensureSession(appCtx, existing)
            return existing
        }

        val audioAttrs = AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
            .build()

        val created = ExoPlayer.Builder(appCtx)
            .setAudioAttributes(audioAttrs, true)
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(C.WAKE_MODE_LOCAL)
            .build()
            .apply {
                playWhenReady = true
            }

        player = created
        ensureSession(appCtx, created)
        runCatching {
            appCtx.startService(Intent(appCtx, PlaybackService::class.java))
        }
        return created
    }

    @Synchronized
    private fun ensureSession(appCtx: Context, exoPlayer: ExoPlayer) {
        if (mediaSession != null) return
        val launchIntent = Intent(appCtx, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val sessionActivity = PendingIntent.getActivity(
            appCtx,
            0,
            launchIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        mediaSession = MediaSession.Builder(appCtx, exoPlayer)
            .setSessionActivity(sessionActivity)
            .build()
    }

    @Synchronized
    fun releaseAll(context: Context) {
        val appCtx = context.applicationContext
        runCatching { mediaSession?.release() }
        mediaSession = null
        runCatching { player?.release() }
        player = null
        runCatching {
            appCtx.stopService(Intent(appCtx, PlaybackService::class.java))
        }
    }
    @Synchronized
    fun onServiceDestroyed() {
        runCatching { mediaSession?.release() }
        mediaSession = null
    }
}

class PlaybackService : MediaSessionService() {

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? {
        return PlaybackSessionHolder.mediaSession
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        val p = PlaybackSessionHolder.player
        if (p == null || !p.playWhenReady || p.mediaItemCount == 0) {
            stopSelf()
        }
    }

    override fun onDestroy() {
        PlaybackSessionHolder.onServiceDestroyed()
        super.onDestroy()
    }
}
