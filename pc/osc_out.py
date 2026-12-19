"""VRChat direct OSC output.

Two naming modes:
- "v2"    : VRCFT v2 Unified Expressions params, e.g. /avatar/parameters/FT/v2/JawOpen
            (this is what modern VRCFT-ready avatars listen for; ARKit mouth values are
            mapped/combined into Unified Expressions shapes)
- "arkit" : Babble raw ARKit names, e.g. /avatar/parameters/jawOpen (legacy / custom avatars)
"""

import time

import numpy as np

try:
    from pythonosc.udp_client import SimpleUDPClient
except ImportError:  # pragma: no cover
    SimpleUDPClient = None

# Order of the 45 values produced by the Babble model (raw ARKit-like names).
PARAMS = [
    "cheekPuffLeft", "cheekPuffRight", "cheekSuckLeft", "cheekSuckRight",
    "jawOpen", "jawForward", "jawLeft", "jawRight",
    "noseSneerLeft", "noseSneerRight",
    "mouthFunnel", "mouthPucker", "mouthLeft", "mouthRight",
    "mouthRollUpper", "mouthRollLower", "mouthShrugUpper", "mouthShrugLower",
    "mouthClose", "mouthSmileLeft", "mouthSmileRight",
    "mouthFrownLeft", "mouthFrownRight", "mouthDimpleLeft", "mouthDimpleRight",
    "mouthUpperUpLeft", "mouthUpperUpRight", "mouthLowerDownLeft", "mouthLowerDownRight",
    "mouthPressLeft", "mouthPressRight", "mouthStretchLeft", "mouthStretchRight",
    "tongueOut", "tongueUp", "tongueDown", "tongueLeft", "tongueRight",
    "tongueRoll", "tongueBendDown", "tongueCurlUp", "tongueSquish", "tongueFlat",
    "tongueTwistLeft", "tongueTwistRight",
]

N_PARAMS = len(PARAMS)

ACTIVE_ADDRESSES = (
    "/avatar/parameters/ExpressionTrackingActive",
    "/avatar/parameters/LipTrackingActive",
    "/avatar/parameters/EyeTrackingActive",
)


def _clamp(value, lo, hi):
    return float(max(lo, min(hi, value)))


def unified_values(values, multiply=1.0):
    """Map the 45 Babble (ARKit-like) outputs onto VRCFT v2 Unified Expressions.

    Returns an ordered dict name -> value ([-1,1] for signed shapes, [0,1] others).
    Sends both the full shapes and the simplified aggregates (some avatars use
    only the simplified set).
    """
    v = np.clip(np.asarray(values, dtype=float) * float(multiply), 0.0, 1.0)

    def g(i):
        return float(v[i]) if i < len(v) else 0.0

    out = {}

    # ---- cheeks (puff +, suck -) ----
    cheek_l = g(0) - g(2)
    cheek_r = g(1) - g(3)
    out["CheekPuffSuckLeft"] = _clamp(cheek_l, -1.0, 1.0)
    out["CheekPuffSuckRight"] = _clamp(cheek_r, -1.0, 1.0)
    out["CheekPuffSuck"] = _clamp((cheek_l + cheek_r) / 2.0, -1.0, 1.0)

    # ---- jaw ----
    out["JawOpen"] = g(4)
    out["JawZ"] = g(5)
    out["JawForward"] = g(5)  # some avatars (e.g. 沫沫-FT) use JawForward instead of JawZ
    out["JawX"] = _clamp(g(7) - g(6), -1.0, 1.0)  # right +, left -

    # ---- nose ----
    out["NoseSneerLeft"] = g(8)
    out["NoseSneerRight"] = g(9)
    out["NoseSneer"] = (g(8) + g(9)) / 2.0

    # ---- lips ----
    out["LipFunnel"] = g(10)
    out["LipPucker"] = g(11)
    out["LipSuckUpper"] = g(14)
    out["LipSuckLower"] = g(15)

    # ---- mouth X (right +, left -) ----
    mouth_x = _clamp(g(13) - g(12), -1.0, 1.0)
    out["MouthX"] = mouth_x
    out["MouthUpperX"] = mouth_x
    out["MouthLowerX"] = mouth_x

    out["MouthRaiserUpper"] = g(16)
    out["MouthRaiserLower"] = g(17)
    out["MouthClosed"] = g(18)

    out["MouthSmileLeft"] = g(19)
    out["MouthSmileRight"] = g(20)
    out["MouthFrownLeft"] = g(21)
    out["MouthFrownRight"] = g(22)
    out["MouthDimpleLeft"] = g(23)
    out["MouthDimpleRight"] = g(24)
    out["MouthUpperUpLeft"] = g(25)
    out["MouthUpperUpRight"] = g(26)
    out["MouthLowerDownLeft"] = g(27)
    out["MouthLowerDownRight"] = g(28)
    out["MouthPressLeft"] = g(29)
    out["MouthPressRight"] = g(30)
    out["MouthStretchLeft"] = g(31)
    out["MouthStretchRight"] = g(32)

    # ---- tongue ----
    out["TongueOut"] = g(33)
    out["TongueY"] = _clamp(g(34) - g(35), -1.0, 1.0)          # up +, down -
    out["TongueX"] = _clamp(g(37) - g(36), -1.0, 1.0)          # right +, left -
    out["TongueRoll"] = g(38)
    out["TongueArchY"] = _clamp(g(40) - g(39), -1.0, 1.0)      # curl up +, bend down -
    out["TongueShape"] = _clamp(g(41) - g(42), -1.0, 1.0)      # squish +, flat -
    out["TongueTwistLeft"] = g(43)
    out["TongueTwistRight"] = g(44)

    # ---- simplified aggregates ----
    upper = (g(25) + g(26)) / 2.0
    lower = (g(27) + g(28)) / 2.0
    out["MouthUpperUp"] = upper
    out["MouthLowerDown"] = lower
    out["MouthOpen"] = _clamp(upper + lower, 0.0, 1.0)

    sad_l = _clamp(max(g(21), g(31)), 0.0, 1.0)
    sad_r = _clamp(max(g(22), g(32)), 0.0, 1.0)
    out["MouthSadLeft"] = sad_l
    out["MouthSadRight"] = sad_r

    sf_l = _clamp(g(19) - g(21), -1.0, 1.0)
    sf_r = _clamp(g(20) - g(22), -1.0, 1.0)
    out["SmileFrownLeft"] = sf_l
    out["SmileFrownRight"] = sf_r
    out["SmileFrown"] = _clamp((sf_l + sf_r) / 2.0, -1.0, 1.0)

    ss_l = _clamp(g(19) - g(21) - g(31), -1.0, 1.0)
    ss_r = _clamp(g(20) - g(22) - g(32), -1.0, 1.0)
    out["SmileSadLeft"] = ss_l
    out["SmileSadRight"] = ss_r
    out["SmileSad"] = _clamp((ss_l + ss_r) / 2.0, -1.0, 1.0)

    return out


class OscSender:
    def __init__(self, ip, port, prefix, multiply=1.0, enabled=True, mode="v2"):
        if SimpleUDPClient is None:
            raise RuntimeError("python-osc 未安装，请先运行 pip install python-osc")
        self.ip = ip
        self.port = int(port)
        self.prefix = prefix.rstrip("/")
        self.multiply = float(multiply)
        self.enabled = enabled
        self.mode = mode if mode in ("v2", "arkit") else "v2"
        self.client = SimpleUDPClient(self.ip, self.port)
        self.sent = 0
        self._last_active_t = 0.0

    def send(self, values):
        if not self.enabled:
            return
        if values is None or len(values) != N_PARAMS:
            return
        vec = np.clip(np.asarray(values, dtype=float) * self.multiply, 0.0, 1.0)

        if self.mode == "v2":
            for name, val in unified_values(vec).items():
                self.client.send_message(f"{self.prefix}/{name}", float(val))
        else:
            for name, val in zip(PARAMS, vec):
                self.client.send_message(f"{self.prefix}/{name}", float(val))

        # Tracking-active flags (sent periodically; harmless if avatar lacks them).
        now = time.time()
        if now - self._last_active_t > 2.0:
            self._last_active_t = now
            for addr in ACTIVE_ADDRESSES:
                self.client.send_message(addr, 1.0)

        self.sent += 1

    def send_message(self, address, value):
        if not self.enabled:
            return
        self.client.send_message(address, value)

    def set_target(self, ip, port):
        self.ip = ip
        self.port = int(port)
        self.client = SimpleUDPClient(self.ip, self.port)
        self._last_active_t = 0.0

    def set_mode(self, mode):
        self.mode = mode if mode in ("v2", "arkit") else "v2"
