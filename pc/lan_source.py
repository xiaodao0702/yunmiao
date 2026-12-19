"""云杪 · 自动发现（UDP 心跳 + JPEG 分片接收）。

与手机端「云杪直连」发送端配套：
- 本机（电脑端）周期性向 23302 广播心跳（TLV type=0 广播 / 4 单播）；
- 相机（手机）收到心跳后把 JPEG 以 MSG_IMAGE_V2（type=5）分片发到电脑端 23303；
- 本类监听 23303，按 (ip, port) 识别设备、重组帧并维护设备列表（嘴部/左眼/右眼）。
"""

import socket
import struct
import threading
import time

import cv2
import numpy as np

CAM_PORT = 23302
SERVER_PORT = 23303
MSG_HEARTBEAT = 0
MSG_UNICAST_HEARTBEAT = 4
MSG_IMAGE_V2 = 5

FLAG_LABELS = {0: "左眼", 1: "右眼", 2: "嘴部"}
DEFAULT_PREFER_FLAG = 2  # face tracking wants the mouth camera


class _Device:
    def __init__(self, addr):
        self.addr = addr
        self.flag = -1
        self.last_frame = None
        self.seq = 0
        self.last_seen = 0.0
        self.frames = 0
        self.fps = 0.0
        self._fps_t = time.time()
        self._fps_n = 0
        # JPEG reassembly state
        self._buf_frame = None
        self._buf_total = 0
        self._chunks = {}
        self._got = 0

    def add_chunk(self, offset, total, data, frame_idx):
        """Feed one chunk; returns complete JPEG bytes when the frame is done."""
        if frame_idx != self._buf_frame or total != self._buf_total:
            self._buf_frame = frame_idx
            self._buf_total = total
            self._chunks = {}
            self._got = 0
        if offset not in self._chunks:
            self._chunks[offset] = data
            self._got += len(data)
        if self._got >= self._buf_total:
            buf = bytearray(self._buf_total)
            for off, chunk in self._chunks.items():
                buf[off:off + len(chunk)] = chunk
            self._chunks = {}
            self._got = 0
            self._buf_frame = None
            return bytes(buf)
        return None


class LanUdpSource(threading.Thread):
    """Auto-discovered LAN camera source (云杪直连 / UDP 心跳 + JPEG 分片)."""

    def __init__(self, listen_port=SERVER_PORT, cam_port=CAM_PORT):
        super().__init__(daemon=True)
        self.listen_port = listen_port
        self.cam_port = cam_port
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._devices = {}
        self._selected = None
        self._manual = False
        self._error = ""
        self._extra_targets = set()
        self._heartbeat_interval = 1.0

        self._frame = None
        self._seq = 0
        self._fps = 0.0
        self._fps_t = time.time()
        self._fps_n = 0

    # ------------------------------------------------------------------ api

    def stop(self):
        self._stop.set()

    def add_target(self, ip):
        with self._lock:
            ip = ip.strip()
            if ip:
                self._extra_targets.add(ip)

    def devices(self):
        with self._lock:
            now = time.time()
            out = []
            for addr, d in self._devices.items():
                out.append({
                    "addr": addr,
                    "ip": addr[0],
                    "port": addr[1],
                    "flag": d.flag,
                    "label": FLAG_LABELS.get(d.flag, "未知"),
                    "fps": d.fps,
                    "active": (now - d.last_seen) < 3.0,
                })
            out.sort(key=lambda x: (x["flag"] not in (2, 0, 1), -x["fps"]))
            return out

    def select(self, addr):
        with self._lock:
            if addr in self._devices:
                self._selected = addr
                self._manual = True
                d = self._devices[addr]
                self._frame = d.last_frame
                self._seq = d.seq

    def selected(self):
        with self._lock:
            return self._selected

    def latest(self):
        with self._lock:
            return self._frame, self._seq

    @property
    def status(self):
        with self._lock:
            now = time.time()
            connected = self._selected is not None and (
                self._selected in self._devices and
                now - self._devices[self._selected].last_seen < 3.0)
            return connected, self._error, self._fps

    # ------------------------------------------------------------------ run

    def run(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            # 不加 SO_REUSEADDR：端口被其他程序占用时应明确失败，避免两边抢包。
            sock.bind(("0.0.0.0", self.listen_port))
            sock.settimeout(0.02)
        except OSError as e:
            self._error = f"本机 UDP {self.listen_port} 端口绑定失败（是否有其他程序占用？）: {e}"
            return

        hb = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            hb.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except OSError:
            pass

        last_hb = 0.0
        try:
            while not self._stop.is_set():
                now = time.time()
                if now - last_hb >= self._heartbeat_interval:
                    last_hb = now
                    self._broadcast_heartbeat(hb)
                try:
                    data, addr = sock.recvfrom(65535)
                except socket.timeout:
                    self._update_fps(now)
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    time.sleep(0.05)
                    continue
                self._handle_datagram(data, addr)
                self._update_fps(now)
        finally:
            for s in (sock, hb):
                try:
                    s.close()
                except OSError:
                    pass

    # -------------------------------------------------------------- helpers

    def _broadcast_heartbeat(self, hb):
        pkt = struct.pack("<HH", MSG_HEARTBEAT, 0)
        try:
            hb.sendto(pkt, ("255.255.255.255", self.cam_port))
        except OSError:
            pass
        with self._lock:
            now = time.time()
            targets = {a[0] for a, d in self._devices.items() if now - d.last_seen < 10}
            targets |= set(self._extra_targets)
        if targets:
            pkt4 = struct.pack("<HH", MSG_UNICAST_HEARTBEAT, 0)
            for ip in targets:
                try:
                    hb.sendto(pkt4, (ip, self.cam_port))
                except OSError:
                    pass

    def _update_fps(self, now):
        if now - self._fps_t >= 1.0:
            self._fps = self._fps_n / (now - self._fps_t)
            self._fps_n = 0
            self._fps_t = now

    def _handle_datagram(self, data, addr):
        if len(data) < 12:
            return
        mtype, _length = struct.unpack_from("<HH", data, 0)
        if mtype != MSG_IMAGE_V2:
            return
        offset, total, dlen, flag, frame_idx = struct.unpack_from("<HHHBB", data, 4)
        if total == 0 or total > 65535 or dlen > len(data) - 12:
            return
        payload = data[12:12 + dlen]

        now = time.time()
        with self._lock:
            dev = self._devices.get(addr)
            if dev is None:
                dev = _Device(addr)
                self._devices[addr] = dev
            dev.flag = flag
            frame_bytes = dev.add_chunk(offset, total, payload, frame_idx)
            if frame_bytes is None:
                return
            img = cv2.imdecode(np.frombuffer(frame_bytes, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return
            dev.last_frame = img
            dev.last_seen = now
            dev.seq += 1
            dev.frames += 1
            dev._fps_n += 1
            if now - dev._fps_t >= 1.0:
                dev.fps = dev._fps_n / (now - dev._fps_t)
                dev._fps_n = 0
                dev._fps_t = now

            self._auto_select_locked(now)
            if self._selected == addr:
                self._frame = img
                self._seq = dev.seq
                self._fps_n += 1

    def _auto_select_locked(self, now):
        """Keep the manual pick while it is alive; otherwise prefer the mouth cam."""
        if self._manual:
            cur = self._devices.get(self._selected) if self._selected else None
            if cur is not None and now - cur.last_seen < 3.0:
                return
            self._manual = False
        active = [(a, d) for a, d in self._devices.items() if now - d.last_seen < 3.0]
        if not active:
            return
        mouth = [x for x in active if x[1].flag == DEFAULT_PREFER_FLAG]
        pick = mouth[0] if mouth else active[0]
        if pick[0] != self._selected:
            self._selected = pick[0]
            self._frame = pick[1].last_frame
            self._seq = pick[1].seq
