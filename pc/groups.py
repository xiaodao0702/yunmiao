"""Group definitions for the 45 Babble mouth outputs (tuning window)."""

GROUP_NAMES = ("嘴角", "舌头", "脸颊", "下颌", "嘴唇", "鼻子")

# Same order as osc_out.PARAMS (45 items).
PARAM_GROUPS = (
    # 0-3 cheeks
    "脸颊", "脸颊", "脸颊", "脸颊",
    # 4-7 jaw
    "下颌", "下颌", "下颌", "下颌",
    # 8-9 nose
    "鼻子", "鼻子",
    # 10-11 funnel / pucker
    "嘴唇", "嘴唇",
    # 12-13 mouthLeft / mouthRight
    "嘴角", "嘴角",
    # 14-18 roll upper/lower, shrug upper/lower, close
    "嘴唇", "嘴唇", "嘴唇", "嘴唇", "嘴唇",
    # 19-24 smileL/R, frownL/R, dimpleL/R
    "嘴角", "嘴角", "嘴角", "嘴角", "嘴角", "嘴角",
    # 25-30 upperUpL/R, lowerDownL/R, pressL/R
    "嘴唇", "嘴唇", "嘴唇", "嘴唇", "嘴唇", "嘴唇",
    # 31-32 stretchL/R
    "嘴角", "嘴角",
    # 33-44 tongue
    "舌头", "舌头", "舌头", "舌头", "舌头", "舌头",
    "舌头", "舌头", "舌头", "舌头", "舌头", "舌头",
)

DEFAULT_GROUP_GAIN = {name: 1.0 for name in GROUP_NAMES}

assert len(PARAM_GROUPS) == 45, len(PARAM_GROUPS)


def members(group):
    return [i for i, g in enumerate(PARAM_GROUPS) if g == group]
