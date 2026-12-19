import json
import os

from paths import resource_dir, writable_dir
from groups import DEFAULT_GROUP_GAIN

DEFAULT_MODEL = os.path.join(resource_dir(), "models", "EFFB0E11BS128V7.5", "onnx", "model.onnx")
CONFIG_VERSION = 3

# Old defaults written by earlier versions -> migrate on load.
OLD_PREFIX = "/avatar/parameters/ft/v2"
NEW_PREFIX = "/avatar/parameters/FT/v2"
ARKIT_PREFIX = "/avatar/parameters"
DEFAULT_PARAM_GAIN = [1.0] * 45


class Config:
    """Persisted settings (config.json next to app.py / the exe)."""

    def __init__(self, path=None):
        self.path = path or os.path.join(writable_dir(), "config.json")
        # Camera / stream
        self.stream_url = "http://192.168.1.10:8080/stream.mjpg"
        self.model_path = DEFAULT_MODEL
        # Region of interest on the camera frame: [x, y, w, h]
        self.roi = [0, 0, 0, 0]
        self.auto_roi = True
        # Auto ROI stability tuning
        self.roi_smooth = 0.18
        self.roi_min_ratio = 0.30
        self.roi_deadband = 0.03
        self.rotation = 0.0
        self.flip_vertical = False
        self.flip_horizontal = False
        self.use_red_channel = False
        # OSC (VRChat direct)
        self.osc_ip = "127.0.0.1"
        self.osc_port = 9000
        self.config_version = 1
        # "v2" = VRCFT v2 Unified Expressions names (FT/v2/JawOpen ...),
        # "arkit" = Babble raw ARKit names (JawOpen ... not Pascal)
        self.osc_mode = "v2"
        self.osc_prefix = NEW_PREFIX
        self.osc_multiply = 1.0
        self.osc_enabled = True
        # Smoothing (One Euro filter)
        self.min_cutoff = 1.5
        self.beta = 0.9
        # User tuning (参数调节)
        self.output_deadzone = 0.01
        self.neutral_deadzone = -0.1
        self.use_clahe = False
        self.param_gain = list(DEFAULT_PARAM_GAIN)
        self.group_gain = dict(DEFAULT_GROUP_GAIN)
        # Calibration: 90 floats = 45 mins + 45 maxs (empty = no calibration)
        self.calibration = []
        self.max_fps = 30
        self.inference_threads = 2
        self.load()

    def load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for key, value in data.items():
                if hasattr(self, key):
                    setattr(self, key, value)
            # ---- migration from earlier versions ----
            old_ver = int(getattr(self, "config_version", 1) or 1)
            # VRChat listens for OSC on 9000 and sends on 9001. Older builds
            # wrote 9001 as the target by mistake; fix that once (v2).
            if old_ver < 2 and self.osc_port == 9001:
                self.osc_port = 9000
            if old_ver < 3:
                # v3: stable auto-ROI replaces the jittery one; new tuning defaults.
                self.auto_roi = True
                if abs(float(self.min_cutoff) - 0.9) < 1e-6 and abs(float(self.beta) - 0.9) < 1e-6:
                    self.min_cutoff = 1.5
                if not isinstance(self.param_gain, list) or len(self.param_gain) != 45:
                    self.param_gain = list(DEFAULT_PARAM_GAIN)
            self.config_version = CONFIG_VERSION
            if self.osc_prefix == OLD_PREFIX:
                self.osc_prefix = NEW_PREFIX
            if not isinstance(self.param_gain, list) or len(self.param_gain) != 45:
                self.param_gain = list(DEFAULT_PARAM_GAIN)
            if not isinstance(getattr(self, "group_gain", None), dict):
                self.group_gain = dict(DEFAULT_GROUP_GAIN)
            else:
                for gname, gval in DEFAULT_GROUP_GAIN.items():
                    if gname not in self.group_gain:
                        self.group_gain[gname] = gval
        except Exception as e:  # noqa: BLE001
            print(f"[!] 读取配置失败: {e}")

    def to_dict(self):
        return {
            "config_version": CONFIG_VERSION,
            "stream_url": self.stream_url,
            "model_path": self.model_path,
            "roi": self.roi,
            "auto_roi": self.auto_roi,
            "roi_smooth": self.roi_smooth,
            "roi_min_ratio": self.roi_min_ratio,
            "roi_deadband": self.roi_deadband,
            "rotation": self.rotation,
            "flip_vertical": self.flip_vertical,
            "flip_horizontal": self.flip_horizontal,
            "use_red_channel": self.use_red_channel,
            "osc_ip": self.osc_ip,
            "osc_port": self.osc_port,
            "osc_mode": self.osc_mode,
            "osc_prefix": self.osc_prefix,
            "osc_multiply": self.osc_multiply,
            "osc_enabled": self.osc_enabled,
            "min_cutoff": self.min_cutoff,
            "beta": self.beta,
            "output_deadzone": self.output_deadzone,
            "neutral_deadzone": self.neutral_deadzone,
            "use_clahe": self.use_clahe,
            "param_gain": self.param_gain,
            "group_gain": self.group_gain,
            "calibration": self.calibration,
            "max_fps": self.max_fps,
            "inference_threads": self.inference_threads,
        }

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
            print(f"[i] 配置已保存: {self.path}")
        except Exception as e:  # noqa: BLE001
            print(f"[!] 保存配置失败: {e}")
