#!/usr/bin/env python3
"""PC 面捕（自用）——手机 IR 摄像头 → Babble 模型 → VRChat 直连 OSC。

用法:
    python app.py --url http://192.168.1.10:8080/stream.mjpg
    python app.py                # 使用 config.json 里的 stream_url

首次运行会弹出窗口让你框选"嘴部区域"，之后按 Enter 确认。
快捷键:
    q 退出        r 重选 ROI      c 校准(中性表情, ~3s)   v 校准(完整, 做表情 ~8s)
    s 保存配置    o 开关 OSC      l 重置校准             z/x 旋转 -5°/+5°
    b 水平翻转    n 垂直翻转      m 红通道模式
"""

import argparse
import os
import sys
import time

import cv2
import numpy as np

from config import Config
from engine import FaceEngine
from mjpeg import MJPEGReader
from osc_out import N_PARAMS, OscSender
from paths import resource_dir

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def pick_roi(frame):
    """Let the user drag a rectangle; returns [x,y,w,h] or None."""
    h, w = frame.shape[:2]
    scale = min(1.0, 1000.0 / float(w))
    disp = frame if scale >= 1.0 else cv2.resize(frame, (int(w * scale), int(h * scale)))
    name = "框选嘴部区域 [拖拽后按 Enter 确认 / c 取消]"
    try:
        roi = cv2.selectROI(name, disp, showCrosshair=False, fromCenter=False)
        cv2.destroyWindow(name)
    except cv2.error:
        return None
    x, y, rw, rh = [int(v) for v in roi]
    if rw <= 1 or rh <= 1:
        return None
    return [int(x / scale), int(y / scale), int(rw / scale), int(rh / scale)]


def clamp_roi(roi, frame_w, frame_h):
    x, y, w, h = [int(v) for v in roi]
    x = max(0, min(x, frame_w - 2))
    y = max(0, min(y, frame_h - 2))
    w = max(2, min(w, frame_w - x))
    h = max(2, min(h, frame_h - y))
    return [x, y, w, h]


def crop_process(frame, cfg):
    """Apply ROI + flips + rotation; return (gray, roi_in_frame)."""
    fh, fw = frame.shape[:2]
    x, y, w, h = clamp_roi(cfg.roi, fw, fh)
    crop = frame[y:y + h, x:x + w]
    if crop.size == 0:
        return None, [x, y, w, h]
    if cfg.flip_vertical:
        crop = cv2.flip(crop, 0)
    if cfg.flip_horizontal:
        crop = cv2.flip(crop, 1)
    if abs(cfg.rotation) > 0.01:
        center = (w / 2.0, h / 2.0)
        m = cv2.getRotationMatrix2D(center, float(cfg.rotation), 1.0)
        crop = cv2.warpAffine(crop, m, (w, h), borderMode=cv2.BORDER_REPLICATE)
    if cfg.use_red_channel:
        gray = crop[:, :, 2].copy()
    else:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return gray, [x, y, w, h]


def draw_overlay(disp, box, cfg, osc, engine, fps, stream_fps, status):
    x, y, w, h = box
    cv2.rectangle(disp, (x, y), (x + w, y + h), (0, 220, 0), 2)
    lines = [
        f"fps {fps:5.1f}  stream {stream_fps:4.1f}  OSC {'ON ' if osc.enabled else 'OFF'} {osc.ip}:{osc.port}",
        f"rot {cfg.rotation:.0f}  flipH {cfg.flip_horizontal}  flipV {cfg.flip_vertical}  red {cfg.use_red_channel}",
        status,
    ]
    for i, text in enumerate(lines):
        cv2.putText(disp, text, (8, 22 + i * 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1, cv2.LINE_AA)
    return disp


def main():
    parser = argparse.ArgumentParser(description="PC 面捕（自用）——Babble 模型 + VRChat OSC")
    parser.add_argument("--config", default=os.path.join(BASE_DIR, "config.json"))
    parser.add_argument("--url", default=None, help="MJPEG 流地址，如 http://192.168.1.10:8080/stream.mjpg")
    parser.add_argument("--osc-ip", default=None)
    parser.add_argument("--osc-port", type=int, default=None)
    parser.add_argument("--no-osc", action="store_true", help="不发 OSC")
    parser.add_argument("--no-display", action="store_true", help="无窗口模式（调试/无桌面）")
    parser.add_argument("--roi", default=None, help="ROI x,y,w,h（跳过框选）")
    parser.add_argument("--max-fps", type=int, default=None, help="推理帧率上限（默认 30）")
    args = parser.parse_args()

    cfg = Config(args.config)
    if args.url:
        cfg.stream_url = args.url
    if args.osc_ip:
        cfg.osc_ip = args.osc_ip
    if args.osc_port:
        cfg.osc_port = args.osc_port
    if args.no_osc:
        cfg.osc_enabled = False
    if args.max_fps:
        cfg.max_fps = args.max_fps
    if args.roi:
        try:
            cfg.roi = [int(v) for v in args.roi.split(",")]
        except ValueError:
            pass

    model_path = cfg.model_path
    if not os.path.exists(model_path):
        fallback = os.path.join(resource_dir(), "models", "EFFB0E11BS128V7.5", "onnx", "model.onnx")
        if os.path.exists(fallback):
            model_path = fallback
    if not os.path.exists(model_path):
        print(f"[!] 找不到模型: {model_path}")
        print("    请把 Babble 的 model.onnx 放到 models/EFFB0E11BS128V7.5/onnx/ 下")
        return 2

    print(f"[i] 加载模型: {model_path}")
    engine = FaceEngine(model_path, cfg.min_cutoff, cfg.beta)
    engine.set_calibration(cfg.calibration)

    osc = OscSender(cfg.osc_ip, cfg.osc_port, cfg.osc_prefix, cfg.osc_multiply, cfg.osc_enabled)
    print(f"[i] OSC -> {cfg.osc_ip}:{cfg.osc_port}  prefix={cfg.osc_prefix}")
    print(f"[i] 拉流: {cfg.stream_url}")

    reader = MJPEGReader(cfg.stream_url)
    reader.start()

    frame = None
    t0 = time.time()
    last_report = 0.0
    while frame is None:
        if time.time() - t0 > 20:
            print("[!] 20 秒内没收到画面。检查：")
            print("    1) 手机 App 已打开『开始采集』且地址是 http://<手机IP>:8080/stream.mjpg")
            print("    2) 手机与电脑在同一 WiFi/局域网，防火墙放行 8080")
            print(f"    3) 当前地址: {cfg.stream_url}")
            _, err, _ = reader.status
            if err:
                print(f"    最后一次错误: {err}")
            reader.stop()
            return 2
        frame, _ = reader.latest()
        if frame is None:
            time.sleep(0.05)
            if time.time() - last_report > 3:
                print("[i] 等待画面…")
                last_report = time.time()
    print(f"[i] 收到画面: {frame.shape[1]}x{frame.shape[0]}")

    if cfg.roi[2] <= 1 or cfg.roi[3] <= 1:
        if args.no_display:
            print("[!] 未设置 ROI 且处于无窗口模式，请用 --roi x,y,w,h 指定")
            return 2
        roi = pick_roi(frame)
        if not roi:
            print("[!] 未选择 ROI，退出")
            return 2
        cfg.roi = roi
        cfg.save()

    win = "面捕预览 | q退出 r重选ROI c中性校准 v完整校准 s保存 o开关OSC z/x旋转 b/n翻转 m红通道 l重置校准"
    if not args.no_display:
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)

    min_interval = 1.0 / max(1, int(cfg.max_fps))
    last_infer = 0.0
    fps_counter = 0
    fps_t = time.time()
    fps_value = 0.0
    status = "就绪"
    frame = None
    last_seq = -1

    print("[i] 运行中。窗口内快捷键见标题；Ctrl+C 也可退出。")
    try:
        while True:
            now = time.time()
            # ---------------- keys (even when no new frame) ----------------
            if not args.no_display:
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q') or key == 27:
                    break
                elif key == ord('r'):
                    snap, _ = reader.latest()
                    if snap is not None:
                        roi = pick_roi(snap)
                        if roi:
                            cfg.roi = clamp_roi(roi, snap.shape[1], snap.shape[0])
                            cfg.save()
                            status = "ROI 已更新"
                elif key == ord('c'):
                    engine.start_calibration("neutral", 90)
                    status = "校准中（保持中性表情）…"
                elif key == ord('v'):
                    engine.start_calibration("full", 240)
                    status = "校准中（做各种表情）…"
                elif key == ord('s'):
                    cfg.calibration = engine.get_calibration()
                    cfg.save()
                    status = "配置已保存"
                elif key == ord('o'):
                    osc.enabled = not osc.enabled
                    status = f"OSC {'开启' if osc.enabled else '关闭'}"
                elif key == ord('l'):
                    engine.reset_calibration()
                    status = "校准已重置"
                elif key == ord('z'):
                    cfg.rotation -= 5.0
                    status = f"旋转 {cfg.rotation:.0f}°"
                elif key == ord('x'):
                    cfg.rotation += 5.0
                    status = f"旋转 {cfg.rotation:.0f}°"
                elif key == ord('b'):
                    cfg.flip_horizontal = not cfg.flip_horizontal
                    status = f"水平翻转 {cfg.flip_horizontal}"
                elif key == ord('n'):
                    cfg.flip_vertical = not cfg.flip_vertical
                    status = f"垂直翻转 {cfg.flip_vertical}"
                elif key == ord('m'):
                    cfg.use_red_channel = not cfg.use_red_channel
                    status = f"红通道 {cfg.use_red_channel}"

                try:
                    if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                        break
                except cv2.error:
                    break

            # ---------------- new frame? ----------------
            new_frame, seq = reader.latest()
            if new_frame is None:
                time.sleep(0.01)
                continue
            if now - last_infer < min_interval:
                time.sleep(0.002)
                continue
            last_infer = now
            frame = new_frame

            gray, box = crop_process(frame, cfg)
            if gray is None:
                continue
            _, filtered, final = engine.process(gray)
            osc.send(final)

            if engine.calibrating:
                status = f"校准中… 剩余 {engine.calibration_frames_left} 帧"

            fps_counter += 1
            if now - fps_t >= 1.0:
                fps_value = fps_counter / (now - fps_t)
                fps_counter = 0
                fps_t = now

            if not args.no_display:
                _, _, stream_fps = reader.status
                disp = frame.copy()
                draw_overlay(disp, box, cfg, osc, engine, fps_value, stream_fps, status)
                # a few value bars so the user can see it works
                bars = [("jawOpen", 4), ("mouthSmileL", 19), ("mouthSmileR", 20), ("pucker", 11)]
                base_y = disp.shape[0] - 20
                for i, (label, idx) in enumerate(bars):
                    v = float(final[idx]) if idx < N_PARAMS else 0.0
                    x0 = 10 + i * 150
                    cv2.rectangle(disp, (x0, base_y - int(60 * v) - 0), (x0 + 40, base_y), (0, 200, 255), -1)
                    cv2.putText(disp, f"{label} {v:.2f}", (x0, base_y - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                                (255, 255, 255), 1, cv2.LINE_AA)
                dw = disp.shape[1]
                if dw > 1280:
                    disp = cv2.resize(disp, (1280, int(disp.shape[0] * 1280 / dw)))
                cv2.imshow(win, disp)
                last_seq = seq
            else:
                # headless: throttle printing
                if time.time() - last_report > 2:
                    print(f"[i] frameless-mode fps={fps_value:.1f} jawOpen={final[4]:.3f} "
                          f"smileL={final[19]:.3f} smileR={final[20]:.3f}")
                    last_report = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        reader.stop()
        if not args.no_display:
            cv2.destroyAllWindows()
        print("[i] 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
