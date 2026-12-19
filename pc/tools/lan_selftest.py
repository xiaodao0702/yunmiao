"""LAN 自动发现自测：模拟手机端 + LanUdpSource，验证心跳与收帧。"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lan_source import LanUdpSource  # noqa: E402
from tools.fake_phone_camera import FakeCamera  # noqa: E402


def test_auto_discover():
    print("== 自动发现（云杪直连 UDP） ==")
    cam = FakeCamera().start()
    src = LanUdpSource()
    src.add_target("127.0.0.1")  # 本机广播不一定回环，用单播保证测试可靠
    src.start()

    got = None
    t0 = time.time()
    while time.time() - t0 < 8:
        frame, seq = src.latest()
        if frame is not None and seq >= 2:
            got = frame
            break
        time.sleep(0.02)

    hb_seen = cam.heartbeat_from is not None
    devs = src.devices()
    src.stop()
    cam.stop()
    time.sleep(0.2)

    assert hb_seen, "假相机没有收到 PC 心跳（自动发现失效）"
    assert got is not None, "没有收到相机画面"
    assert devs, "设备列表为空"
    print(f"   心跳来自 {cam.heartbeat_from} OK，收到帧 {got.shape[1]}x{got.shape[0]}，"
          f"设备 {[(d['ip'], d['label']) for d in devs]}")


if __name__ == "__main__":
    test_auto_discover()
    print("LAN 自测通过")
