package com.omoai.simpleuvcstreamer.uvc

import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbManager
import com.omoai.simpleuvcstreamer.usb.UvcDeviceFinder
import com.omoai.simpleuvcstreamer.util.FileLogger

/**
 * Owns USB connection + native device handle lifecycle for ONE camera slot.
 *
 * [index] is the native camera slot (0 / 1 / 2); up to three instances can exist
 * at the same time, each wrapping its own UVC device.
 *
 * Main-line: camera MJPEG when available; otherwise YUV encoded to JPEG (turbojpeg)
 * for HTTP push. Preview decode is opt-in via [com.omoai.simpleuvcstreamer.preview.FramePreviewController].
 */
class UvcSession(private val usbManager: UsbManager, val index: Int) {

    var currentDevice: UsbDevice? = null
        private set
    var isStreaming: Boolean = false
        private set

    private var usbConnection: UsbDeviceConnection? = null

    val isDeviceOpen: Boolean
        get() = currentDevice != null && usbConnection != null

    fun open(device: UsbDevice): Boolean {
        FileLogger.log("[$index] Opening device: ${device.deviceName}")
        close()

        val conn = try {
            usbManager.openDevice(device)
        } catch (t: Throwable) {
            FileLogger.log("[$index] openDevice threw: ${t.message}")
            null
        }
        if (conn == null) {
            FileLogger.log("[$index] Failed to open UsbConnection")
            return false
        }

        try {
            UvcDeviceFinder.claimVideoInterfaces(conn, device)
        } catch (t: Throwable) {
            FileLogger.log("[$index] claimVideoInterfaces threw: ${t.message}")
            try {
                conn.close()
            } catch (_: Throwable) {
            }
            return false
        }

        usbConnection = conn
        currentDevice = device

        val res = try {
            UvcNative.nativeOpenDevice(index, conn.fileDescriptor)
        } catch (t: Throwable) {
            FileLogger.log("[$index] nativeOpenDevice threw: ${t.message}")
            close()
            return false
        }
        FileLogger.log("[$index] nativeOpenDevice res: $res")
        if (res != 0) {
            close()
            return false
        }
        return true
    }

    fun loadStreamModes(): List<StreamMode> {
        return try {
            val raw = UvcNative.nativeGetResolutions(index)
            FileLogger.log("[$index] Available modes: $raw")
            StreamMode.parse(raw)
        } catch (t: Throwable) {
            FileLogger.log("[$index] loadStreamModes threw: ${t.message}")
            emptyList()
        }
    }

    fun startStream(width: Int, height: Int, fps: Int, format: String): Int {
        FileLogger.log("[$index] Starting/switching stream to ${width}x${height} @${fps}fps fmt=$format")
        val startRes = try {
            UvcNative.nativeStartStream(index, width, height, fps, format)
        } catch (t: Throwable) {
            FileLogger.log("[$index] nativeStartStream threw: ${t.message}")
            isStreaming = false
            return -1
        }
        FileLogger.log("[$index] nativeStartStream result: $startRes")
        isStreaming = startRes == 0
        return startRes
    }

    fun stopStream() {
        FileLogger.log("[$index] Stopping stream (keep device open)...")
        isStreaming = false
        try {
            UvcNative.nativeStopStream(index)
        } catch (t: Throwable) {
            FileLogger.log("[$index] nativeStopStream threw: ${t.message}")
        }
    }

    fun close() {
        isStreaming = false
        try {
            UvcNative.nativeClose(index)
        } catch (t: Throwable) {
            FileLogger.log("[$index] nativeClose threw: ${t.message}")
        }
        val conn = usbConnection
        val device = currentDevice
        if (conn != null && device != null) {
            UvcDeviceFinder.releaseVideoInterfaces(conn, device)
        }
        try {
            conn?.close()
        } catch (t: Throwable) {
            FileLogger.log("[$index] UsbDeviceConnection.close threw: ${t.message}")
        }
        usbConnection = null
        currentDevice = null
    }

    fun frameCountPerSecond(): Int = try {
        UvcNative.nativeGetFrameCount(index)
    } catch (_: Throwable) {
        0
    }
}
