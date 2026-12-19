package com.omoai.simpleuvcstreamer.faceosc

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.SystemClock
import com.omoai.simpleuvcstreamer.util.FileLogger
import com.omoai.simpleuvcstreamer.uvc.UvcNative
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress

/**
 * On-device face capture (Project Babble ONNX model) → VRChat native OSC face
 * tracking (`/tracking/face/v1`, 102-byte Unified Expressions blob).
 *
 * - Worker thread takes the latest JPEG of [sourceIndex] from the dedicated
 *   native face-model slot, converts it to 224×224 grayscale, runs the model,
 *   smooths (One Euro) and sends one OSC message per inference (~30 fps cap).
 * - Target is the PC running VRChat (default UDP port 9000, configurable).
 * - The camera itself must be streaming in its normal capture card.
 */
class FaceOscBridge(
    private val context: Context,
    private val onStateChanged: () -> Unit = {},
) {
    data class State(
        val enabled: Boolean,
        val modelReady: Boolean,
        val error: String?,
        val sourceIndex: Int,
        val host: String,
        val port: Int,
        val fps: Int,
        val sending: Boolean,
        // --- debugging stats (for the on-device debug panel) ---
        val threadAlive: Boolean = false,
        val framesTaken: Long = 0L,
        val framesSent: Long = 0L,
        val decodeFailures: Long = 0L,
        val lastFrameBytes: Int = 0,
        val lastInferMs: Long = 0L,
        val avgInferMs: Long = 0L,
        val modelLoadMs: Long = 0L,
        val inputWidth: Int = 0,
        val inputHeight: Int = 0,
        val outputLength: Int = 0,
        val nonZeroKeys: Int = 0,
        val lastSentAgoMs: Long = -1L,
    )

    @Volatile
    private var enabled = false

    @Volatile
    private var sourceIndex = FaceOscPrefs.sourceIndex(context)

    @Volatile
    private var host = FaceOscPrefs.host(context)

    @Volatile
    private var port = FaceOscPrefs.port(context)

    @Volatile
    private var modelReady = false

    @Volatile
    private var error: String? = null

    @Volatile
    private var fps = 0

    @Volatile
    private var lastSentAt = 0L

    @Volatile
    private var thread: Thread? = null

    @Volatile
    private var socket: DatagramSocket? = null

    // Debug stats / latest model output (read by the UI at ~10 Hz).
    @Volatile
    private var framesTaken = 0L

    @Volatile
    private var framesSent = 0L

    @Volatile
    private var decodeFailures = 0L

    @Volatile
    private var lastFrameBytes = 0

    @Volatile
    private var lastInferMs = 0L

    @Volatile
    private var avgInferMs = 0L

    @Volatile
    private var modelLoadMs = 0L

    @Volatile
    private var inputWidth = 0

    @Volatile
    private var inputHeight = 0

    @Volatile
    private var outputLength = 0

    @Volatile
    private var nonZeroKeys = 0

    @Volatile
    private var latestValues: FloatArray? = null

    private val modelLock = Any()
    private var model: BabbleFaceModel? = null

    fun isEnabled(): Boolean = enabled

    /** Copy of the latest smoothed Babble outputs (45 values), or null if none yet. */
    fun latestValues(): FloatArray? = latestValues?.copyOf()

    fun state(): State {
        val now = SystemClock.elapsedRealtime()
        return State(
            enabled = enabled,
            modelReady = modelReady,
            error = error,
            sourceIndex = sourceIndex,
            host = host,
            port = port,
            fps = if (enabled) fps else 0,
            sending = enabled && lastSentAt > 0L && now - lastSentAt < 1500L,
            threadAlive = thread?.isAlive == true,
            framesTaken = framesTaken,
            framesSent = framesSent,
            decodeFailures = decodeFailures,
            lastFrameBytes = lastFrameBytes,
            lastInferMs = lastInferMs,
            avgInferMs = avgInferMs,
            modelLoadMs = modelLoadMs,
            inputWidth = inputWidth,
            inputHeight = inputHeight,
            outputLength = outputLength,
            nonZeroKeys = nonZeroKeys,
            lastSentAgoMs = if (lastSentAt > 0L) now - lastSentAt else -1L,
        )
    }

    fun setEnabled(value: Boolean) {
        if (enabled == value) return
        enabled = value
        if (value) {
            framesTaken = 0L
            framesSent = 0L
            decodeFailures = 0L
            lastFrameBytes = 0
            lastInferMs = 0L
            avgInferMs = 0L
            nonZeroKeys = 0
            latestValues = null
            if (UvcNative.isLibLoaded) {
                UvcNative.nativeSetFaceModelEnabled(sourceIndex, true)
            }
            startWorker()
            FileLogger.log("FaceOsc: enabled source=$sourceIndex target=$host:$port")
        } else {
            stopWorker()
            if (UvcNative.isLibLoaded) {
                UvcNative.nativeSetFaceModelEnabled(sourceIndex, false)
            }
            fps = 0
            lastSentAt = 0L
            latestValues = null
            FileLogger.log("FaceOsc: disabled")
        }
        fireStateChanged()
    }

    /** Switch which camera feeds the face model. */
    fun setSource(index: Int) {
        val clamped = index.coerceIn(0, UvcNative.CAMERA_COUNT - 1)
        if (clamped == sourceIndex) return
        val old = sourceIndex
        sourceIndex = clamped
        if (enabled && UvcNative.isLibLoaded) {
            UvcNative.nativeSetFaceModelEnabled(old, false)
            UvcNative.nativeSetFaceModelEnabled(clamped, true)
        }
        FileLogger.log("FaceOsc: source $old -> $clamped")
        fireStateChanged()
    }

    /** Change VRChat PC address / port (takes effect on the next loop). */
    fun setTarget(newHost: String, newPort: Int) {
        host = newHost.trim()
        port = newPort.coerceIn(1, 65535)
        fireStateChanged()
    }

    /** Stop anything running and release the ONNX session. */
    fun release() {
        if (enabled) setEnabled(false)
        synchronized(modelLock) {
            model?.close()
            model = null
        }
        modelReady = false
        latestValues = null
    }

    // ------------------------------------------------------------------ worker

    private fun startWorker() {
        if (thread?.isAlive == true) return
        error = null
        val t = Thread({ workerLoop() }, "FaceOscWorker")
        t.isDaemon = true
        thread = t
        t.start()
    }

    private fun stopWorker() {
        thread?.interrupt()
        thread = null
        runCatching { socket?.close() }
        socket = null
    }

    private fun workerLoop() {
        val loadStart = SystemClock.elapsedRealtime()
        val m: BabbleFaceModel = try {
            ensureModel()
        } catch (t: Throwable) {
            modelReady = false
            error = t.message ?: t.javaClass.simpleName
            FileLogger.log("FaceOsc: model load failed: ${t.message}")
            fireStateChanged()
            return
        }
        modelLoadMs = SystemClock.elapsedRealtime() - loadStart
        inputWidth = m.inputWidth
        inputHeight = m.inputHeight
        outputLength = m.outputLength

        val sock = try {
            DatagramSocket()
        } catch (t: Throwable) {
            error = t.message ?: "socket"
            FileLogger.log("FaceOsc: socket failed: ${t.message}")
            fireStateChanged()
            return
        }
        socket = sock

        val w = m.inputWidth
        val h = m.inputHeight
        val luma = FloatArray(w * h)
        val blob = ByteArray(FaceOscProtocol.KEY_COUNT)
        val filter = OneEuroFilterArray(m.outputLength)
        var resolvedHost: String? = null
        var targetAddr: InetAddress? = null
        var lastInferAt = 0L
        var windowStart = SystemClock.elapsedRealtime()
        var sentInWindow = 0

        try {
            while (enabled && !Thread.currentThread().isInterrupted) {
                if (host != resolvedHost) {
                    resolvedHost = host
                    targetAddr = if (host.isBlank()) {
                        null
                    } else {
                        runCatching { InetAddress.getByName(host) }.getOrNull()
                    }
                }
                val target = targetAddr
                if (target == null) {
                    Thread.sleep(150)
                    continue
                }
                val now = SystemClock.elapsedRealtime()
                if (now - lastInferAt < MIN_INTERVAL_MS) {
                    Thread.sleep(2)
                    continue
                }
                val jpeg = UvcNative.nativeTakeFaceModelFrame(sourceIndex)
                if (jpeg == null || jpeg.isEmpty()) {
                    Thread.sleep(6)
                    continue
                }
                framesTaken++
                lastFrameBytes = jpeg.size
                if (!decodeLuma(jpeg, w, h, luma)) {
                    decodeFailures++
                    continue
                }
                for (i in luma.indices) luma[i] = luma[i] * (1f / 255f)
                val input = m.buildInput(luma)
                val inferStart = SystemClock.elapsedRealtime()
                val raw = m.predict(input)
                val inferMs = SystemClock.elapsedRealtime() - inferStart
                lastInferMs = inferMs
                avgInferMs = if (avgInferMs <= 0L) inferMs else (avgInferMs * 4L + inferMs) / 5L
                val smooth = filter.apply(raw, SystemClock.elapsedRealtime())
                latestValues = smooth.copyOf()
                FaceOscProtocol.buildFaceBlob(smooth, blob)
                var nonZero = 0
                for (b in blob) {
                    if (b.toInt() != 0) nonZero++
                }
                nonZeroKeys = nonZero
                val packet = FaceOscProtocol.buildOscMessage(blob)
                sock.send(DatagramPacket(packet, packet.size, target, port))
                framesSent++
                lastInferAt = now
                lastSentAt = now
                if (error != null) error = null
                sentInWindow++
                val dt = now - windowStart
                if (dt >= 1000L) {
                    fps = sentInWindow
                    sentInWindow = 0
                    windowStart = now
                    fireStateChanged()
                }
            }
        } catch (_: InterruptedException) {
            // shutting down
        } catch (t: Throwable) {
            if (enabled) {
                error = t.message ?: t.javaClass.simpleName
                FileLogger.log("FaceOsc: worker stopped: ${t.message}")
            }
        } finally {
            runCatching { sock.close() }
            if (socket === sock) socket = null
            fireStateChanged()
        }
    }

    private fun ensureModel(): BabbleFaceModel {
        synchronized(modelLock) {
            model?.let {
                modelReady = true
                return it
            }
            val created = BabbleFaceModel(context)
            model = created
            modelReady = true
            return created
        }
    }

    /** Decode JPEG, scale to the model size and compute luma (0..255) per pixel. */
    private fun decodeLuma(jpeg: ByteArray, outW: Int, outH: Int, out: FloatArray): Boolean {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, bounds)
        val sw = bounds.outWidth
        val sh = bounds.outHeight
        if (sw <= 0 || sh <= 0) return false
        var sample = 1
        while (sw / (sample * 2) >= outW && sh / (sample * 2) >= outH) sample *= 2
        val opts = BitmapFactory.Options().apply {
            inSampleSize = sample
            inPreferredConfig = Bitmap.Config.RGB_565
        }
        val decoded = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, opts) ?: return false
        try {
            val scaled = if (decoded.width == outW && decoded.height == outH) {
                decoded
            } else {
                Bitmap.createScaledBitmap(decoded, outW, outH, true)
            }
            val pixels = IntArray(outW * outH)
            try {
                scaled.getPixels(pixels, 0, outW, 0, 0, outW, outH)
            } finally {
                if (scaled !== decoded) scaled.recycle()
            }
            for (i in pixels.indices) {
                val p = pixels[i]
                val r = (p shr 16) and 0xFF
                val g = (p shr 8) and 0xFF
                val b = p and 0xFF
                out[i] = 0.299f * r + 0.587f * g + 0.114f * b
            }
            return true
        } finally {
            decoded.recycle()
        }
    }

    private fun fireStateChanged() {
        runCatching { onStateChanged() }
    }

    /** Per-channel One Euro filter, tuned like Babble's defaults (minCutoff 3, beta 0.9). */
    private class OneEuroFilterArray(
        private val size: Int,
        private val minCutoff: Float = 3f,
        private val beta: Float = 0.9f,
        private val dCutoff: Float = 1f,
    ) {
        private val x = FloatArray(size) { Float.NaN }
        private val dx = FloatArray(size)
        private val out = FloatArray(size)
        private var lastMs = 0L

        fun apply(values: FloatArray, nowMs: Long): FloatArray {
            val dt = if (lastMs == 0L) {
                1f / 30f
            } else {
                ((nowMs - lastMs).coerceIn(1L, 250L)) / 1000f
            }
            lastMs = nowMs
            val alphaD = alpha(dCutoff, dt)
            for (i in 0 until size) {
                val v = if (i < values.size) values[i] else 0f
                if (x[i].isNaN()) {
                    x[i] = v
                    dx[i] = 0f
                    out[i] = v
                    continue
                }
                val d = (v - x[i]) / dt
                dx[i] += alphaD * (d - dx[i])
                val cutoff = minCutoff + beta * kotlin.math.abs(dx[i])
                val a = alpha(cutoff, dt)
                x[i] += a * (v - x[i])
                out[i] = x[i]
            }
            return out
        }

        private fun alpha(cutoff: Float, dt: Float): Float {
            val tau = 1f / (2f * Math.PI.toFloat() * cutoff)
            return 1f / (1f + tau / dt)
        }
    }

    private companion object {
        /** ~33 fps cap so a 720p/1080p camera does not burn CPU on every frame. */
        const val MIN_INTERVAL_MS = 30L
    }
}
