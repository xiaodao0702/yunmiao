"""Automatic ROI: follow the mouth (the moving region) on an IR close-up camera.

Stability is the main goal:
- motion is accumulated over a short window (~0.2 s) and only then evaluated;
- the target box is updated at most every 0.2 s and only when the change
  exceeds a dead-band (hysteresis), so small motion noise cannot make it jump;
- the visible box follows the target with slow exponential smoothing;
- blobs far from the current box are rejected (gating) so hands/head motion
  elsewhere do not teleport the ROI.
"""

import time

import cv2
import numpy as np


class AutoRoiTracker:
    def __init__(self, work_width=160, smooth=0.18, min_ratio=0.30, max_ratio=0.90,
                 deadband=0.03, update_interval=0.20, coverage=0.18):
        self.work_width = work_width
        self.smooth = smooth            # per-update EMA factor toward target box
        self.min_ratio = min_ratio      # minimum ROI side / frame side
        self.max_ratio = max_ratio
        self.deadband = deadband        # ignore target changes smaller than this * size
        self.update_interval = update_interval
        self.coverage = coverage        # fraction of window frames with motion
        self.reset()

    def reset(self):
        self.prev = None
        self.energy = None
        self.frames = 0
        self.box = None                 # [cx, cy, w, h] visible box, full-res
        self.target = None              # [cx, cy, w, h] target box, full-res
        self.last_update = 0.0
        self.moving = False

    def set_prior(self, roi):
        """Seed the tracker from an existing ROI [x, y, w, h]."""
        try:
            x, y, w, h = [float(v) for v in roi]
        except (TypeError, ValueError):
            return
        if w > 1 and h > 1:
            self.box = [x + w / 2.0, y + h / 2.0, w, h]
            self.target = list(self.box)

    def set_params(self, smooth=None, min_ratio=None, max_ratio=None, deadband=None):
        if smooth is not None:
            self.smooth = float(min(max(smooth, 0.02), 0.9))
        if min_ratio is not None:
            self.min_ratio = float(min(max(min_ratio, 0.1), 0.8))
        if max_ratio is not None:
            self.max_ratio = float(min(max(max_ratio, 0.3), 0.98))
        if deadband is not None:
            self.deadband = float(min(max(deadband, 0.0), 0.3))

    # ------------------------------------------------------------------ main

    def update(self, bgr):
        fh, fw = bgr.shape[:2]
        if fw < 8 or fh < 8:
            return None
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
        scale = min(1.0, self.work_width / float(fw))
        if scale < 1.0:
            small = cv2.resize(
                gray, (max(1, int(fw * scale)), max(1, int(fh * scale))),
                interpolation=cv2.INTER_AREA,
            )
        else:
            small = gray
        small = cv2.GaussianBlur(small, (5, 5), 0)
        sh, sw = small.shape[:2]

        if self.box is None:
            self.box = [fw * 0.5, fh * 0.45, fw * 0.56, fh * 0.62]
            self.target = list(self.box)

        if self.prev is None or self.prev.shape != small.shape:
            self.prev = small
            self.energy = np.zeros((sh, sw), np.float32)
            self.frames = 0
            self.last_update = time.time()
            self.moving = False
            return self._result(fw, fh)

        diff = cv2.absdiff(small, self.prev)
        self.prev = small
        mean = float(diff.mean())
        std = float(diff.std())
        thr = max(7.0, mean + 1.3 * std)
        motion = (diff > thr).astype(np.float32)
        self.energy += motion
        self.frames += 1

        now = time.time()
        if now - self.last_update >= self.update_interval:
            self.last_update = now
            if self.frames > 0:
                self._update_target(self.energy / float(self.frames), fw, fh, scale, sw, sh)
            self.energy[:] = 0.0
            self.frames = 0

        # visible box glides toward the target every call (cheap, always smooth)
        a = self.smooth
        for i in range(4):
            self.box[i] += (self.target[i] - self.box[i]) * a

        return self._result(fw, fh)

    def _update_target(self, coverage_map, fw, fh, scale, sw, sh):
        mask = (coverage_map > self.coverage).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            self.moving = False
            return

        frame_area = float(sw * sh)
        cur = self.target or self.box
        gate = max(cur[2], cur[3]) * 0.9
        best = None
        best_area = 0.0
        for c in contours:
            area = cv2.contourArea(c)
            if not (0.0015 * frame_area < area < 0.30 * frame_area):
                continue
            bx, by, bw, bh = cv2.boundingRect(c)
            cx = (bx + bw / 2.0) / scale
            cy = (by + bh / 2.0) / scale
            # gating: reject things far away from the current mouth box
            if (cx - cur[0]) ** 2 + (cy - cur[1]) ** 2 > gate ** 2:
                continue
            if area > best_area:
                best_area = area
                best = (bx, by, bw, bh)

        if best is None:
            self.moving = False
            return
        bx, by, bw, bh = best
        cx = (bx + bw / 2.0) / scale
        cy = (by + bh / 2.0) / scale
        nw = max(bw / scale * 1.9, fw * self.min_ratio)
        nh = max(bh / scale * 1.9, fh * self.min_ratio)
        nw = min(nw, fw * self.max_ratio)
        nh = min(nh, fh * self.max_ratio)
        cx = min(max(cx, nw / 2.0), fw - nw / 2.0)
        cy = min(max(cy, nh / 2.0), fh - nh / 2.0)

        db = self.deadband
        moved = (
            abs(cx - cur[0]) > db * cur[2]
            or abs(cy - cur[1]) > db * cur[3]
            or abs(nw - cur[2]) > db * cur[2]
            or abs(nh - cur[3]) > db * cur[3]
        )
        if moved:
            self.target = [cx, cy, nw, nh]
            self.moving = True
        else:
            self.moving = False

    def _result(self, fw, fh):
        cx, cy, w, h = self.box
        w = max(8.0, min(w, float(fw)))
        h = max(8.0, min(h, float(fh)))
        cx = min(max(cx, w / 2.0), fw - w / 2.0)
        cy = min(max(cy, h / 2.0), fh - h / 2.0)
        x = int(max(0, round(cx - w / 2.0)))
        y = int(max(0, round(cy - h / 2.0)))
        w2 = int(min(fw - x, max(8, round(w))))
        h2 = int(min(fh - y, max(8, round(h))))
        return [x, y, w2, h2]
