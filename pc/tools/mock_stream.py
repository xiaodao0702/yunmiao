"""本地假 MJPEG 摄像头（不接手机也能测全链路）。

用法: .venv\\Scripts\\python.exe tools\\mock_stream.py [port]
然后用浏览器或 app.py --url http://127.0.0.1:18081/stream.mjpg 访问。
"""

import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18081


def make_frame():
    img = np.zeros((120, 160, 3), np.uint8)
    img[:, :] = (30, 30, 30)
    cv2.circle(img, (80, 60), 20, (200, 200, 200), -1)
    ok, buf = cv2.imencode(".jpg", img)
    return buf.tobytes()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            while True:
                data = make_frame()
                self.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n"
                )
                self.wfile.flush()
                time.sleep(1 / 30)
        except Exception:  # noqa: BLE001
            pass

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"mock stream on http://127.0.0.1:{PORT}/stream.mjpg")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
