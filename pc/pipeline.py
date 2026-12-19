"""Inference pipeline thread: frame source -> ROI -> model -> OSC -> preview."""

import queue
import threading
import time

import cv2
import numpy as np

from auto_roi import AutoRoiTracker
from engine import N_PARAMS


class FacePipeline(threading.Thread):
    def __init__(self, cfg, engine, osc, reader=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.engine = engine
        self.osc = osc
        self._reader = reader
        self._lock = threading.Lock()
        self._cmds = queue.Queue()
        self._stop = threading.Event()

        self._preview = None        # annotated BGR frame
        self._values = np.zeros(N_PARAMS)
        self._roi = [0, 0, 0, 0]
        self._fps = 0.0
        self._stream_fps = 0.0
        self._status = "等待画面…"
        self._seq = 0

        self._prev_infer_t = 0.0
        self._fps_n = 0
        self._fps_t = time.time()
        self._last_frame_seq = -1
        self._last_src = None

        self.tracker = AutoRoiTracker(
            smooth=float(getattr(self.cfg, "roi_smooth", 0.18)),
            min_ratio=float(getattr(self.cfg, "roi_min_ratio", 0.30)),
            deadband=float(getattr(self.cfg, "roi_deadband", 0.03)),
        )
        if getattr(self.cfg, "auto_roi", False):
            self.tracker.set_prior(self.cfg.roi)

    # ------------------------------------------------------------------ api

    def stop(self):
        self._stop.set()

    def set_reader(self, reader):
        with self._lock:
            self._reader = reader

    def calibrate(self, mode, frames):
        self._cmds.put(("calibrate", mode, frames))

    def reset_calibration(self):
        self._cmds.put(("reset_calib", None, None))

    def set_auto_roi(self, enabled):
        self._cmds.put(("auto_roi", bool(enabled), None))

    def reset_tracker(self):
        self._cmds.put(("reset_tracker", None, None))

    def set_roi_params(self):
        self._cmds.put(("roi_params", None, None))

    def snapshot(self):
        with self._lock:
            return (
                self._preview,
                self._values.copy(),
                self._fps,
                self._stream_fps,
                self._status,
                self._seq,
                list(self._roi),
            )

    # ----------------------------------------------------------------- run

    def run(self):
        while not self._stop.is_set():
            try:
                self._handle_cmds()
                reader = self._reader
                frame, frame_seq = reader.latest() if reader else (None, 0)
                if frame is None:
                    self._set_status("等待画面…")
                    self._last_frame_seq = -1
                    time.sleep(0.02)
                    continue
                # Don't re-run the model on the same frame.
                if reader is self._last_src and frame_seq == self._last_frame_seq:
                    time.sleep(0.004)
                    continue
                self._last_src = reader
                self._last_frame_seq = frame_seq

                now = time.time()
                min_interval = 1.0 / max(1, int(self.cfg.max_fps))
                if now - self._prev_infer_t < min_interval:
                    time.sleep(0.002)
                    continue
                self._prev_infer_t = now

                if getattr(self.cfg, "auto_roi", False):
                    roi = self.tracker.update(frame)
                    if roi is None:
                        continue
                    self.cfg.roi = list(roi)
                else:
                    roi = [int(v) for v in self.cfg.roi]

                gray, box = self._crop(frame, roi)
                if gray is None:
                    continue
                _, _, final = self.engine.process(gray)
                self.osc.send(final)

                self._fps_n += 1
                if now - self._fps_t >= 1.0:
                    self._fps = self._fps_n / (now - self._fps_t)
                    self._fps_n = 0
                    self._fps_t = now

                _, _, stream_fps = reader.status
                preview = self._annotate(frame, box)
                status = self._status_text()

                with self._lock:
                    self._preview = preview
                    self._values = np.asarray(final).copy()
                    self._roi = list(box)
                    self._stream_fps = stream_fps
                    self._status = status
                    self._seq += 1
            except Exception as e:  # noqa: BLE001
                self._set_status(f"错误: {e}")
                time.sleep(0.2)

    # -------------------------------------------------------------- helpers

    def _handle_cmds(self):
        while True:
            try:
                cmd = self._cmds.get_nowait()
            except queue.Empty:
                return
            if cmd[0] == "calibrate":
                self.engine.start_calibration(cmd[1], cmd[2])
            elif cmd[0] == "reset_calib":
                self.engine.reset_calibration()
            elif cmd[0] == "auto_roi":
                self.tracker.reset()
                self.tracker.set_prior(self.cfg.roi)
            elif cmd[0] == "roi_params":
                self.tracker.set_params(
                    smooth=getattr(self.cfg, "roi_smooth", None),
                    min_ratio=getattr(self.cfg, "roi_min_ratio", None),
                    deadband=getattr(self.cfg, "roi_deadband", None),
                )
            elif cmd[0] == "reset_tracker":
                self.tracker.reset()

    def _set_status(self, text):
        with self._lock:
            self._status = text

    def _status_text(self):
        if self.engine.calibrating:
            return f"校准中… 剩余 {self.engine.calibration_frames_left} 帧"
        osc = "OSC 开" if self.osc.enabled else "OSC 关"
        roi = "自动ROI" if getattr(self.cfg, "auto_roi", False) else "手动ROI"
        calib = "" if self.engine.calib_min is not None else " · 未校准"
        return f"运行中 · {roi} · {osc}{calib}"

    def _crop(self, frame, roi):
        fh, fw = frame.shape[:2]
        x, y, w, h = [int(v) for v in roi]
        x = max(0, min(x, fw - 2))
        y = max(0, min(y, fh - 2))
        w = max(2, min(w, fw - x))
        h = max(2, min(h, fh - y))
        crop = frame[y:y + h, x:x + w]
        if crop.size == 0:
            return None, [x, y, w, h]
        if self.cfg.flip_vertical:
            crop = cv2.flip(crop, 0)
        if self.cfg.flip_horizontal:
            crop = cv2.flip(crop, 1)
        if abs(self.cfg.rotation) > 0.01:
            center = (w / 2.0, h / 2.0)
            mat = cv2.getRotationMatrix2D(center, float(self.cfg.rotation), 1.0)
            crop = cv2.warpAffine(crop, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
        if self.cfg.use_red_channel:
            gray = crop[:, :, 2].copy()
        else:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return gray, [x, y, w, h]

    def _annotate(self, frame, box):
        disp = frame.copy()
        x, y, w, h = box
        cv2.rectangle(disp, (x, y), (x + w, y + h), (247, 129, 47), 2)
        if getattr(self.cfg, "auto_roi", False):
            cv2.rectangle(disp, (x + 2, y + 2), (x + 64, y + 20), (47, 64, 18), -1)
            cv2.putText(disp, "AUTO ROI", (x + 5, y + 16),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (190, 220, 255), 1, cv2.LINE_AA)
        return disp
