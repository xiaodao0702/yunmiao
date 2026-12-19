"""Minimal low-latency MJPEG (multipart/x-mixed-replace) reader.

Pulls the stream from the phone app (http://<phone-ip>:8080/stream.mjpg) and
keeps only the latest decoded BGR frame. Reconnects automatically.
"""

import threading
import time
import urllib.request

import cv2
import numpy as np


class MJPEGReader(threading.Thread):
    def __init__(self, url, timeout=10):
        super().__init__(daemon=True)
        self.url = url
        self.timeout = timeout
        self._lock = threading.Lock()
        self._frame = None
        self._seq = 0
        self._connected = False
        self._last_error = ""
        self._frames = 0
        self._fps = 0.0
        self._last_fps_t = time.time()
        self._stop = threading.Event()

    # ------------------------------------------------------------------ thread

    def run(self):
        while not self._stop.is_set():
            try:
                self._read_stream()
            except Exception as e:  # noqa: BLE001
                self._connected = False
                self._last_error = f"{type(e).__name__}: {e}"
                time.sleep(1.0)

    def _read_stream(self):
        req = urllib.request.Request(self.url, headers={"User-Agent": "PCFaceTracker/0.1"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            self._connected = True
            self._last_error = ""
            buf = b""
            while not self._stop.is_set():
                chunk = resp.read(16384)
                if not chunk:
                    break
                buf += chunk
                while True:
                    start = buf.find(b"\xff\xd8")
                    if start < 0:
                        # Keep the tail in case a marker spans two reads.
                        if len(buf) > 1 << 20:
                            buf = buf[-(1 << 16):]
                        break
                    end = buf.find(b"\xff\xd9", start + 2)
                    if end < 0:
                        buf = buf[start:]
                        break
                    jpg = buf[start:end + 2]
                    buf = buf[end + 2:]
                    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        with self._lock:
                            self._frame = img
                            self._seq += 1
                            self._frames += 1
                now = time.time()
                if now - self._last_fps_t >= 1.0:
                    self._fps = self._frames / (now - self._last_fps_t)
                    self._frames = 0
                    self._last_fps_t = now
        self._connected = False

    # -------------------------------------------------------------------- api

    def latest(self):
        """Return (frame_copy_or_None, seq)."""
        with self._lock:
            if self._frame is None:
                return None, self._seq
            return self._frame.copy(), self._seq

    @property
    def status(self):
        _, _, fps = self._connected, self._last_error, self._fps
        return self._connected, self._last_error, fps

    def stop(self):
        self._stop.set()
