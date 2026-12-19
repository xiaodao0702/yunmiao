"""Babble CNN inference + One-Euro smoothing + calibration.

Pipeline (mirrors Project Babble's babble_processor / babble_model_loader):
    gray ROI crop -> resize 224x224 -> /255 -> ONNX model
    -> 45 mouth blendshape values -> One-Euro filter -> calibration -> [0,1]
"""

import os
import time

# Keep CPU usage low: limit BLAS/OpenMP worker threads before numpy/onnxruntime load.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import cv2
import numpy as np

from groups import DEFAULT_GROUP_GAIN, PARAM_GROUPS

try:
    import onnxruntime as ort
except ImportError:  # pragma: no cover
    ort = None

INPUT_SIZE = 224
N_PARAMS = 45


class OneEuroFilter:
    """Vectorized One Euro filter (Babble-compatible behaviour)."""

    def __init__(self, x0, min_cutoff=0.9, beta=0.9, d_cutoff=1.0):
        self.x_prev = np.asarray(x0, dtype=np.float64).copy()
        self.dx_prev = np.zeros_like(self.x_prev)
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self.t_prev = time.perf_counter()

    @staticmethod
    def _alpha(t_e, cutoff):
        r = 2 * np.pi * cutoff * t_e
        return r / (r + 1)

    def __call__(self, x):
        x = np.asarray(x, dtype=np.float64)
        t = time.perf_counter()
        t_e = t - self.t_prev
        if t_e <= 0:
            return x
        a_d = self._alpha(t_e, self.d_cutoff)
        dx = (x - self.x_prev) / t_e
        dx_hat = a_d * dx + (1 - a_d) * self.dx_prev
        cutoff = self.min_cutoff + self.beta * np.abs(dx_hat)
        a = self._alpha(t_e, cutoff)
        x_hat = a * x + (1 - a) * self.x_prev
        self.x_prev = x_hat
        self.dx_prev = dx_hat
        self.t_prev = t
        return x_hat


class CalibrationState:
    NEUTRAL = "neutral"
    FULL = "full"


class FaceEngine:
    def __init__(self, model_path, min_cutoff=0.9, beta=0.9, threads=0):
        if ort is None:
            raise RuntimeError("onnxruntime 未安装，请先运行 pip install onnxruntime")
        opts = ort.SessionOptions()
        # Babble uses 2 inference threads with spinning disabled (~3% more savings).
        # Default ORT threads busy-spin between kernels, which pegs the CPU and
        # makes the whole PC laggy — disable spinning on both op pools.
        opts.intra_op_num_threads = threads if threads > 0 else 2
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.enable_mem_pattern = False
        opts.log_severity_level = 3
        for key, value in (
            ("session.intra_op.allow_spinning", "0"),
            ("session.inter_op.allow_spinning", "0"),
        ):
            try:
                opts.add_session_config_entry(key, value)
            except Exception:  # noqa: BLE001
                pass
        self.session = ort.InferenceSession(model_path, opts)
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

        self.filter = OneEuroFilter(np.zeros(N_PARAMS), min_cutoff, beta)
        self.calib_min = None
        self.calib_max = None
        # calibration collection
        self._calib_buf = []
        self._calib_left = 0
        self._calib_mode = None
        # user-adjustable post-processing (tuning window)
        self.use_clahe = False
        self._clahe = None
        self.user_gain = np.ones(N_PARAMS)
        self.group_gain = dict(DEFAULT_GROUP_GAIN)
        self.output_deadzone = 0.0
        self.neutral_deadzone = -0.1

    # ----------------------------------------------------------------- model

    def preprocess(self, gray):
        if self.use_clahe:
            if self._clahe is None:
                self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            gray = self._clahe.apply(gray)
        g = cv2.resize(gray, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
        return (g.astype(np.float32)[None, None, :, :] / 255.0)

    def infer(self, gray):
        out = self.session.run([self.output_name], {self.input_name: self.preprocess(gray)})
        return np.asarray(out[0], dtype=np.float64).reshape(N_PARAMS)

    # ------------------------------------------------------------- pipeline

    def process(self, gray):
        """gray (H,W) uint8 -> (raw45, filtered45, final45 in [0,1])."""
        raw = self.infer(gray)
        filtered = self.filter(raw)
        if self._calib_left > 0:
            self._calib_buf.append(np.asarray(filtered, dtype=np.float64).copy())
            self._calib_left -= 1
            if self._calib_left == 0:
                self._finish_calibration()
        final = self.apply_calibration(filtered)
        final = self.apply_user_adjust(final)
        return raw, filtered, final

    # ---------------------------------------------------------- calibration

    def start_calibration(self, mode, frames):
        if mode not in (CalibrationState.NEUTRAL, CalibrationState.FULL):
            raise ValueError(mode)
        self._calib_mode = mode
        self._calib_buf = []
        self._calib_left = int(frames)
        print(f"[i] 开始校准 ({mode}), 需要 {frames} 帧")

    @property
    def calibrating(self):
        return self._calib_left > 0

    @property
    def calibration_frames_left(self):
        return self._calib_left

    def _finish_calibration(self):
        values = np.array(self._calib_buf)
        if values.size == 0:
            self._calib_mode = None
            return
        mins = np.zeros(N_PARAMS)
        maxs = np.zeros(N_PARAMS)
        if self._calib_mode == CalibrationState.FULL:
            # Babble "Full": per-channel 1%/99% percentile clipping, then min/max.
            for i in range(N_PARAMS):
                col = values[:, i]
                lo = np.percentile(col, 1)
                hi = np.percentile(col, 99)
                kept = col[(col >= lo) & (col <= hi)]
                if kept.size == 0:
                    kept = col
                mins[i] = kept.min()
                maxs[i] = kept.max()
        else:
            # "Neutral": mean (+ deadzone, Babble default -0.1) as lower bound, 1.0 upper.
            mean = np.clip(values.mean(axis=0) + float(self.neutral_deadzone), 0.0, 1.0)
            mins = mean
            maxs = np.ones(N_PARAMS)
        maxs = np.where(maxs <= mins + 1e-4, mins + 0.05, maxs)
        self.calib_min = mins
        self.calib_max = maxs
        self._calib_mode = None
        self._calib_buf = []
        print("[i] 校准完成")

    def apply_calibration(self, arr):
        a = np.clip(arr, 0.0, 1.0)
        if self.calib_min is None or self.calib_max is None:
            return a
        denom = np.maximum(self.calib_max - self.calib_min, 1e-6)
        return np.clip((arr - self.calib_min) / denom, 0.0, 1.0)

    def get_calibration(self):
        if self.calib_min is None:
            return []
        return [float(x) for x in self.calib_min] + [float(x) for x in self.calib_max]

    def set_calibration(self, values):
        if not values or len(values) != N_PARAMS * 2:
            return
        self.calib_min = np.asarray(values[:N_PARAMS], dtype=np.float64)
        self.calib_max = np.asarray(values[N_PARAMS:], dtype=np.float64)

    def reset_calibration(self):
        self.calib_min = None
        self.calib_max = None

    def set_smoothing(self, min_cutoff, beta):
        self.filter.min_cutoff = float(min_cutoff)
        self.filter.beta = float(beta)

    # ------------------------------------------------- user tuning hooks

    def _effective_gain(self):
        """Per-parameter gain multiplied by its group gain (嘴角/舌头/脸颊/...)."""
        g = np.asarray(self.user_gain, dtype=np.float64).copy()
        for i, grp in enumerate(PARAM_GROUPS):
            g[i] *= float(self.group_gain.get(grp, 1.0))
        return g

    def apply_user_adjust(self, arr):
        """Per-parameter/group gain + small noise gate (applied after calibration)."""
        a = np.clip(np.asarray(arr, dtype=np.float64) * self._effective_gain(), 0.0, 1.0)
        if self.output_deadzone > 0.0:
            a = np.where(a < self.output_deadzone, 0.0, a)
        return a

    def set_user_adjust(self, gain=None, output_deadzone=None, group_gain=None):
        if gain is not None:
            g = np.asarray(gain, dtype=np.float64)
            if g.size == N_PARAMS:
                self.user_gain = np.clip(g, 0.05, 5.0)
        if group_gain is not None and isinstance(group_gain, dict):
            for name in self.group_gain:
                if name in group_gain:
                    self.group_gain[name] = float(min(max(group_gain[name], 0.05), 5.0))
        if output_deadzone is not None:
            self.output_deadzone = float(min(max(output_deadzone, 0.0), 0.5))

    def set_group_gain(self, group_gain):
        if isinstance(group_gain, dict):
            for name in self.group_gain:
                if name in group_gain:
                    self.group_gain[name] = float(min(max(group_gain[name], 0.05), 5.0))

    def set_neutral_deadzone(self, value):
        self.neutral_deadzone = float(min(max(value, -0.5), 0.5))

    def set_clahe(self, enabled):
        self.use_clahe = bool(enabled)
