"""Self test: model inference, MJPEG reader, OSC output. No camera/GUI needed.

Run:  .venv\\Scripts\\python.exe selftest.py
"""

import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np

from engine import FaceEngine
from mjpeg import MJPEGReader
from osc_out import N_PARAMS, OscSender

BASE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(BASE, "models", "EFFB0E11BS128V7.5", "onnx", "model.onnx")


def test_model():
    print("== 模型推理 ==")
    assert os.path.exists(MODEL), f"缺少模型: {MODEL}"
    eng = FaceEngine(MODEL)
    gray = np.random.default_rng(0).integers(0, 255, (224, 224), dtype=np.uint8)
    t0 = time.perf_counter()
    raw, filtered, final = eng.process(gray)
    dt = (time.perf_counter() - t0) * 1000
    assert raw.shape == (N_PARAMS,), raw.shape
    assert final.shape == (N_PARAMS,)
    assert np.all((final >= 0) & (final <= 1))
    print(f"   输出 45 维 OK, 单帧耗时 {dt:.1f} ms")
    return eng


def jpeg_bytes(w=160, h=120):
    img = np.zeros((h, w, 3), np.uint8)
    img[:, :] = (30, 30, 30)
    cv2.circle(img, (w // 2, h // 2), min(w, h) // 3, (200, 200, 200), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


class MJPEGHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            for _ in range(10):
                data = jpeg_bytes()
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
                self.wfile.flush()
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


def test_mjpeg():
    print("== MJPEG 读取 ==")
    server = HTTPServer(("127.0.0.1", 0), MJPEGHandler)
    port = server.server_address[1]
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    rd = MJPEGReader(f"http://127.0.0.1:{port}/stream.mjpg", timeout=5)
    rd.start()
    got = None
    t0 = time.time()
    while time.time() - t0 < 5:
        img, seq = rd.latest()
        if img is not None and seq >= 2:
            got = img
            break
        time.sleep(0.02)
    rd.stop()
    server.shutdown()
    assert got is not None, "未收到 MJPEG 帧"
    print(f"   收到帧 OK: {got.shape[1]}x{got.shape[0]}")


def test_osc():
    print("== OSC 发送（VRCFT v2 映射） ==")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2.0)
    port = sock.getsockname()[1]
    osc = OscSender("127.0.0.1", port, "/avatar/parameters/FT/v2", 1.0, True, mode="v2")
    osc.send(np.linspace(0, 1, N_PARAMS))
    packets = []
    try:
        while True:
            data, _ = sock.recvfrom(4096)
            packets.append(data)
    except socket.timeout:
        pass
    sock.close()
    blob = b" ".join(packets)
    for expected in (
        b"/avatar/parameters/FT/v2/JawOpen",
        b"/avatar/parameters/FT/v2/MouthSmileLeft",
        b"/avatar/parameters/FT/v2/CheekPuffSuckLeft",
        b"/avatar/parameters/FT/v2/MouthOpen",
        b"/avatar/parameters/ExpressionTrackingActive",
        b"/avatar/parameters/LipTrackingActive",
    ):
        assert expected in blob, f"缺少 OSC 地址: {expected.decode()}"
    assert len(packets) > N_PARAMS, f"收到 {len(packets)} 条 OSC"
    print(f"   发出 {len(packets)} 条 OSC，FT/v2 标准参数与 active 标记齐全 OK")


if __name__ == "__main__":
    test_model()
    test_mjpeg()
    test_osc()
    print("全部通过")
