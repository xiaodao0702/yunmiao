package com.omoai.simpleuvcstreamer.faceosc

import android.content.Context
import com.omoai.simpleuvcstreamer.uvc.UvcNative

/** Persisted settings for on-device face capture → VRChat OSC (babble model). */
object FaceOscPrefs {
    private const val PREFS = "face_osc"
    private const val KEY_ENABLED = "enabled"
    private const val KEY_SOURCE = "source_index"
    private const val KEY_HOST = "host"
    private const val KEY_PORT = "port"

    /** VRChat's default OSC input port. */
    const val DEFAULT_PORT = 9000

    fun isEnabled(context: Context): Boolean = prefs(context).getBoolean(KEY_ENABLED, false)

    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_ENABLED, enabled).apply()
    }

    /** Camera slot feeding the face model (0..CAMERA_COUNT-1). */
    fun sourceIndex(context: Context): Int {
        val raw = prefs(context).getInt(KEY_SOURCE, 0)
        return raw.coerceIn(0, UvcNative.CAMERA_COUNT - 1)
    }

    fun setSourceIndex(context: Context, index: Int) {
        prefs(context).edit().putInt(KEY_SOURCE, index.coerceIn(0, UvcNative.CAMERA_COUNT - 1)).apply()
    }

    /** IP/host of the PC running VRChat. */
    fun host(context: Context): String = prefs(context).getString(KEY_HOST, "").orEmpty()

    fun setHost(context: Context, host: String) {
        prefs(context).edit().putString(KEY_HOST, host).apply()
    }

    fun port(context: Context): Int =
        prefs(context).getInt(KEY_PORT, DEFAULT_PORT).coerceIn(1, 65535)

    fun setPort(context: Context, port: Int) {
        prefs(context).edit().putInt(KEY_PORT, port.coerceIn(1, 65535)).apply()
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
