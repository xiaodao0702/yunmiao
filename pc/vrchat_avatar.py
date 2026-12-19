"""Detect the current VRChat avatar's FT/v2 parameter prefix.

VRChat writes an OSC config JSON per loaded avatar under
    %USERPROFILE%/AppData/LocalLow/VRChat/VRChat/OSC/<user-id>/Avatars/<avatar-id>.json
Each entry lists the avatar's expression parameters (and the address suffix after
`/avatar/parameters`).  We read the most recently used avatar, find which of our
v2 Unified Expressions names it exposes, and derive the prefix before `v2/`
(e.g. `FT/v2/JawOpen` -> prefix `/avatar/parameters/FT/v2`).
"""

import glob
import json
import os

from osc_out import unified_values


def _osc_root():
    profile = os.environ.get("USERPROFILE", "")
    return os.path.join(profile, "AppData", "LocalLow", "VRChat", "VRChat", "OSC")


def detect_avatar_prefix(max_files=10, min_matches=5):
    """Return {'prefix': ..., 'avatar': ..., 'matched': N} for the latest avatar, or None."""
    files = glob.glob(os.path.join(_osc_root(), "*", "Avatars", "*.json"))
    if not files:
        return None
    files.sort(key=os.path.getmtime, reverse=True)
    ours = set(unified_values([0.0] * 45).keys())

    best = None
    for path in files[:max_files]:
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        names = [p.get("name", "") for p in data.get("parameters", []) if isinstance(p, dict)]
        matches = {}
        for name in names:
            if not isinstance(name, str):
                continue
            if "/v2/" in name:
                pre, _, shape = name.rpartition("/v2/")
                if shape in ours:
                    matches[pre] = matches.get(pre, 0) + 1
            elif name.startswith("v2/"):
                if name[3:] in ours:
                    matches[""] = matches.get("", 0) + 1
        if not matches:
            continue
        pre, count = max(matches.items(), key=lambda kv: kv[1])
        prefix = "/avatar/parameters" + (("/" + pre) if pre else "") + "/v2"
        cand = (count, prefix, data.get("name", ""))
        if best is None or cand[0] > best[0]:
            best = cand

    if best is None or best[0] < min_matches:
        return None
    return {"prefix": best[1], "avatar": best[2], "matched": best[0]}


if __name__ == "__main__":
    print(detect_avatar_prefix())
