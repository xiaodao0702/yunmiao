"""模拟手机端「云杪直连」发射器（本地测试自动发现用）。

用法: .venv\\Scripts\\python.exe tools\\fake_phone_camera.py
它监听 23302 收心跳，收到后向心跳来源 IP:23303 发送分片 JPEG（flag=2 嘴部）。
"""

import socket
import struct
import time

import cv2
import numpy as np

CAM_PORT = 23302
SERVER_PORT = 23303
MSG_IMAGE_V2 = 5


def make_jpeg():
    img = np.zeros((240, 320, 3), np.uint8)
    img[:, :] = 30
    cv2.circle(img, (160, 120), 40, (210, 210, 210), -1)
    cv2.putText(img, "YUNMIAO TEST", (18, 222), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (120, 200, 255), 2)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return buf.tobytes()


def send_frame(sock, server_ip, jpeg, flag, idx):
    total = len(jpeg)
    off = 0
    while off < total:
        chunk = jpeg[off:off + 1444]
        pkt = struct.pack("<HHHHHBB", MSG_IMAGE_V2, 8 + len(chunk), off, total,
                          len(chunk), flag, idx) + chunk
        sock.sendto(pkt, (server_ip, SERVER_PORT))
        off += len(chunk)


class FakeCamera:
    """Runs in a background thread; records the last heartbeat source."""

    def __init__(self, payload=None):
        self.last_heartbeat = 0.0
        self.heartbeat_from = None
        self._stop = False
        self.payload = payload or make_jpeg()
        self._thread = None

    def start(self):
        import threading
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        cam = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cam.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        cam.bind(("0.0.0.0", CAM_PORT))
        cam.setblocking(False)
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        idx = 0
        next_frame = time.time()
        try:
            while not self._stop:
                try:
                    while True:
                        data, addr = cam.recvfrom(1024)
                        if len(data) >= 4:
                            mtype, _ = struct.unpack_from("<HH", data, 0)
                            if mtype in (0, 4):
                                self.last_heartbeat = time.time()
                                self.heartbeat_from = addr[0]
                except BlockingIOError:
                    pass
                except OSError:
                    pass
                now = time.time()
                if now >= next_frame:
                    next_frame = now + 1 / 30.0
                    if self.heartbeat_from and now - self.last_heartbeat < 5:
                        send_frame(tx, self.heartbeat_from, self.payload, 2, idx)
                        idx = (idx + 1) & 0xFF
                else:
                    time.sleep(0.002)
        finally:
            cam.close()
            tx.close()

    def stop(self):
        self._stop = True


if __name__ == "__main__":
    print("模拟手机端运行中：监听 23302 收心跳，回传到 <电脑端>:23303（Ctrl+C 退出）")
    FakeCamera().start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
