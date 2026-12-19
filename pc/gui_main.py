#!/usr/bin/env python3
"""云杪 · 电脑端控制台（蓝色主题 GUI）。

连接方式：
- 自动发现（云杪直连）：本机广播 UDP 心跳，手机端「云杪直连」自动回传画面；
- 手动地址：直接拉手机端的 MJPEG 流。
"""

import os

# Must be set before numpy / onnxruntime load — keeps BLAS/OpenMP from stealing CPU.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import sys
import time
import traceback

import tkinter as tk
from tkinter import messagebox, font as tkfont

import cv2
import numpy as np

from config import Config
from engine import FaceEngine
from groups import GROUP_NAMES
from lan_source import LanUdpSource
from mjpeg import MJPEGReader
from osc_out import N_PARAMS, PARAMS, OscSender
from paths import resource_dir, writable_dir
from pipeline import FacePipeline
from vrchat_avatar import detect_avatar_prefix

# ------------------------------------------------------------------ palette
BG = "#08111f"
PANEL = "#0e1f36"
PANEL_DARK = "#0a1728"
BORDER = "#1d3a5f"
ACCENT = "#2f81f7"
ACCENT_HOVER = "#5a9cff"
TEXT = "#e6edf3"
MUTED = "#8fa6c4"
GOOD = "#3fb950"
WARN = "#e3b341"

DEFAULT_PREFIX_V2 = "/avatar/parameters/FT/v2"
DEFAULT_PREFIX_ARKIT = "/avatar/parameters"

LOG_FILE = os.path.join(writable_dir(), "yunmiao.log")


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    try:
        print(line)
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


class FaceApp:
    def __init__(self, root):
        self.root = root
        root.title("云杪 · 电脑端")
        root.configure(bg=BG)
        root.geometry("1280x940")
        root.minsize(1120, 820)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.cfg = Config()
        self._pick_fonts()
        self.engine = self._load_engine()
        self.osc = OscSender(
            self.cfg.osc_ip, self.cfg.osc_port, self.cfg.osc_prefix,
            self.cfg.osc_multiply, self.cfg.osc_enabled, mode=self.cfg.osc_mode,
        )

        self.source = None          # MJPEGReader 或 LanUdpSource
        self.source_kind = None     # "auto" / "manual"
        self.pipeline = None

        self._photo = None
        self._img_item = None
        self._fit = None
        self._frame_size = (0, 0)
        self._selecting = False
        self._sel_start = None
        self._sel_item = None
        self._last_seq = -1
        self._device_addrs = []
        self._devices_sig = ""
        self._last_draw_t = 0.0
        self._last_param_t = 0.0
        self._last_roi_lbl_t = 0.0
        self._param_items = []

        self._init_vars()
        self._build_ui()
        self._on_mode_change()
        self._detect_avatar(silent=True)
        # 云杪直连自动连接：打开即开始广播心跳（可点「停止」关掉）
        if self.mode_var.get() == "auto":
            self.root.after(300, self._start_auto)
        self.root.after(33, self._poll)

    # ------------------------------------------------------------- helpers

    def _pick_fonts(self):
        fams = set(tkfont.families(self.root))
        base = "Microsoft YaHei UI" if "Microsoft YaHei UI" in fams else (
            "Microsoft YaHei" if "Microsoft YaHei" in fams else "TkDefaultFont")
        self.f_base = (base, 10)
        self.f_title = (base, 10, "bold")
        self.f_small = (base, 9)
        self.f_tiny = (base, 8)

    def _load_engine(self):
        model = self.cfg.model_path
        if not os.path.exists(model):
            model = os.path.join(resource_dir(), "models", "EFFB0E11BS128V7.5", "onnx", "model.onnx")
        if not os.path.exists(model):
            messagebox.showerror("缺少模型", f"找不到模型文件:\n{model}")
            raise SystemExit(1)
        log(f"加载模型: {model}")
        eng = FaceEngine(model, self.cfg.min_cutoff, self.cfg.beta,
                         threads=int(getattr(self.cfg, "inference_threads", 2) or 2))
        eng.set_calibration(self.cfg.calibration)
        # user tuning (参数调节) stored in config
        eng.set_clahe(bool(getattr(self.cfg, "use_clahe", False)))
        eng.set_user_adjust(
            getattr(self.cfg, "param_gain", None),
            getattr(self.cfg, "output_deadzone", None),
            getattr(self.cfg, "group_gain", None),
        )
        eng.set_neutral_deadzone(float(getattr(self.cfg, "neutral_deadzone", -0.1)))
        return eng

    def _init_vars(self):
        self.mode_var = tk.StringVar(value="auto")
        self.url_var = tk.StringVar(value=self.cfg.stream_url)
        self.new_ip_var = tk.StringVar(value="")
        self.rot_var = tk.IntVar(value=int(round(self.cfg.rotation)))
        self.auto_var = tk.BooleanVar(value=bool(getattr(self.cfg, "auto_roi", True)))
        self.flip_v = tk.BooleanVar(value=self.cfg.flip_vertical)
        self.flip_h = tk.BooleanVar(value=self.cfg.flip_horizontal)
        self.red = tk.BooleanVar(value=self.cfg.use_red_channel)
        self.osc_en = tk.BooleanVar(value=self.cfg.osc_enabled)
        self.v2_var = tk.BooleanVar(value=getattr(self.cfg, "osc_mode", "v2") != "arkit")
        self.ip_var = tk.StringVar(value=self.cfg.osc_ip)
        self.port_var = tk.StringVar(value=str(self.cfg.osc_port))
        self.prefix_var = tk.StringVar(value=self.cfg.osc_prefix)
        self.mult_var = tk.StringVar(value=str(self.cfg.osc_multiply))
        self.cutoff_var = tk.StringVar(value=str(self.cfg.min_cutoff))
        self.beta_var = tk.StringVar(value=str(self.cfg.beta))

    def _label(self, parent, text, fg=MUTED, font=None):
        return tk.Label(parent, text=text, bg=PANEL, fg=fg, font=font or self.f_base, anchor="w")

    def _button(self, parent, text, command, primary=False, width=None):
        bg = ACCENT if primary else PANEL_DARK
        fg = "#ffffff" if primary else TEXT
        active_bg = ACCENT_HOVER if primary else "#14305a"
        b = tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=active_bg, activeforeground=fg,
            relief="flat", bd=0, font=self.f_base, padx=10, pady=4,
            cursor="hand2", highlightthickness=0,
        )
        if width:
            b.configure(width=width)
        return b

    def _entry(self, parent, var, width=12):
        return tk.Entry(
            parent, textvariable=var, bg=PANEL_DARK, fg=TEXT,
            insertbackground=TEXT, relief="flat", highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=ACCENT,
            width=width, font=self.f_base,
        )

    def _check(self, parent, text, var, command=None):
        return tk.Checkbutton(
            parent, text=text, variable=var, command=command,
            bg=PANEL, fg=TEXT, selectcolor=PANEL_DARK,
            activebackground=PANEL, activeforeground=TEXT,
            font=self.f_base, anchor="w", highlightthickness=0,
        )

    def _radio(self, parent, text, value):
        return tk.Radiobutton(
            parent, text=text, variable=self.mode_var, value=value,
            command=self._on_mode_change, bg=PANEL, fg=TEXT,
            selectcolor=PANEL_DARK, activebackground=PANEL,
            activeforeground=TEXT, font=self.f_base,
        )

    def _panel(self, parent, title):
        outer = tk.Frame(parent, bg=BG)
        inner = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        inner.pack(fill="both", expand=True)
        tk.Label(inner, text=title, bg=PANEL, fg=ACCENT_HOVER, font=self.f_title,
                 anchor="w").pack(fill="x", padx=10, pady=(6, 2))
        body = tk.Frame(inner, bg=PANEL)
        body.pack(fill="x", padx=10, pady=(0, 6))
        return outer, body

    # ----------------------------------------------------------------- UI

    def _build_ui(self):
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=10, pady=10)

        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="both", expand=True)

        right = tk.Frame(main, bg=BG, width=356)
        right.pack(side="right", fill="y", padx=(10, 0))
        right.pack_propagate(False)

        self.canvas = tk.Canvas(left, bg="#050c17", highlightthickness=1, highlightbackground=BORDER)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        info = tk.Frame(left, bg=BG)
        info.pack(fill="x", pady=(6, 0))
        self.lbl_status = tk.Label(info, text="未连接", bg=BG, fg=MUTED, font=self.f_base, anchor="w")
        self.lbl_status.pack(side="left")
        self.lbl_fps = tk.Label(info, text="", bg=BG, fg=MUTED, font=self.f_base, anchor="e")
        self.lbl_fps.pack(side="right")

        self._build_param_panel(left)

        # ---------------- 连接 ----------------
        p, c = self._panel(right, "连接")
        p.pack(fill="x")
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x")
        self._radio(row, "自动发现（云杪直连）", "auto").pack(side="left")
        self._radio(row, "手动地址", "manual").pack(side="left", padx=(8, 0))

        # -- 自动区 --
        self.auto_frame = tk.Frame(c, bg=PANEL)
        row = tk.Frame(self.auto_frame, bg=PANEL)
        row.pack(fill="x", pady=(6, 0))
        self._button(row, "开始发现", self._start_auto, primary=True).pack(side="left")
        self._button(row, "停止", self._stop_source).pack(side="left", padx=(6, 0))
        self.lbl_discover = self._label(
            self.auto_frame, "等待开始…（手机开「云杪直连」，位置选嘴部）", fg=MUTED, font=self.f_small)
        self.lbl_discover.pack(anchor="w", pady=(4, 2))
        self.dev_list = tk.Listbox(
            self.auto_frame, height=3, bg=PANEL_DARK, fg=TEXT,
            selectbackground=ACCENT, selectforeground="#ffffff",
            relief="flat", highlightthickness=1, highlightbackground=BORDER,
            font=self.f_small, activestyle="none",
        )
        self.dev_list.pack(fill="x", pady=(0, 4))
        self.dev_list.bind("<<ListboxSelect>>", self._on_device_select)
        row = tk.Frame(self.auto_frame, bg=PANEL)
        row.pack(fill="x")
        self._entry(row, self.new_ip_var, width=14).pack(side="left", fill="x", expand=True)
        self._button(row, "添加手机 IP", self._add_ip_target).pack(side="left", padx=(6, 0))
        self.auto_frame.pack(fill="x")

        # -- 手动区 --
        self.manual_frame = tk.Frame(c, bg=PANEL)
        self._label(self.manual_frame, "手机推流地址（MJPEG）").pack(anchor="w")
        self._entry(self.manual_frame, self.url_var, width=30).pack(fill="x", pady=(2, 6))
        row = tk.Frame(self.manual_frame, bg=PANEL)
        row.pack(fill="x")
        self._button(row, "连接", self._connect_manual, primary=True).pack(
            side="left", fill="x", expand=True)
        self._button(row, "断开", self._stop_source).pack(side="left", padx=(6, 0), fill="x", expand=True)

        # ---------------- 画面 ----------------
        p, c = self._panel(right, "画面")
        p.pack(fill="x", pady=(4, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x")
        self._button(row, "框选嘴部区域", self._start_roi_select).pack(side="left")
        self.lbl_roi = self._label(row, "ROI: 未设置", fg=MUTED, font=self.f_small)
        self.lbl_roi.pack(side="left", padx=(8, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._check(row, "自动 ROI（跟踪嘴部）", self.auto_var, self._on_auto_roi).pack(side="left")
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "旋转").pack(side="left")
        self._button(row, "-5°", lambda: self._rotate(-5)).pack(side="left", padx=(6, 2))
        self._button(row, "+5°", lambda: self._rotate(5)).pack(side="left")
        self.lbl_rot = self._label(row, "0°", fg=TEXT, font=self.f_small)
        self.lbl_rot.pack(side="left", padx=(8, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._check(row, "水平翻转", self.flip_h, self._sync_orient).pack(side="left")
        self._check(row, "垂直翻转", self.flip_v, self._sync_orient).pack(side="left", padx=(8, 0))
        self._check(row, "红通道", self.red, self._sync_orient).pack(side="left", padx=(8, 0))

        # ---------------- 校准 ----------------
        p, c = self._panel(right, "校准")
        p.pack(fill="x", pady=(4, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x")
        self._button(row, "中性校准 (~3s)", lambda: self._calibrate("neutral", 90),
                     primary=True).pack(side="left", fill="x", expand=True)
        self._button(row, "完整校准 (~8s)", lambda: self._calibrate("full", 240)).pack(
            side="left", padx=(6, 0), fill="x", expand=True)
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(6, 0))
        self._button(row, "重置校准", self._reset_calibration).pack(side="left")
        self.lbl_calib = self._label(c, "未校准", fg=MUTED, font=self.f_small)
        self.lbl_calib.pack(side="left", padx=(8, 0))

        # ---------------- OSC / 平滑 ----------------
        p, c = self._panel(right, "OSC 输出 / 平滑")
        p.pack(fill="x", pady=(4, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x")
        self._check(row, "启用 OSC（→ VRChat）", self.osc_en, self._on_osc_enable).pack(side="left")
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(2, 0))
        self._check(row, "VRCFT v2 标准参数名（FT/v2/JawOpen…）", self.v2_var, self._on_osc_mode).pack(side="left")
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "IP").pack(side="left")
        self._entry(row, self.ip_var, width=12).pack(side="left", padx=(4, 8))
        self._label(row, "端口").pack(side="left")
        self._entry(row, self.port_var, width=6).pack(side="left", padx=(4, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "前缀").pack(side="left")
        self._entry(row, self.prefix_var, width=26).pack(side="left", padx=(4, 0), fill="x", expand=True)
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "倍数").pack(side="left")
        self._entry(row, self.mult_var, width=6).pack(side="left", padx=(4, 0))
        self._button(row, "应用 OSC", self._apply_osc).pack(side="left", padx=(10, 0))
        self._button(row, "检测 avatar", lambda: self._detect_avatar()).pack(side="left", padx=(6, 0))
        row = tk.Frame(c, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        self._label(row, "平滑 min_cutoff").pack(side="left")
        self._entry(row, self.cutoff_var, width=6).pack(side="left", padx=(4, 8))
        self._label(row, "beta").pack(side="left")
        self._entry(row, self.beta_var, width=6).pack(side="left", padx=(4, 0))
        self._button(row, "应用", self._apply_smoothing).pack(side="left", padx=(10, 0))

        # ---------------- bottom ----------------
        bottom = tk.Frame(right, bg=BG)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        self._button(bottom, "参数调节…", self._open_tuning).pack(side="left", padx=(0, 6), fill="x", expand=True)
        self._button(bottom, "保存配置", self._save, primary=True).pack(side="left", fill="x", expand=True)
        self._button(bottom, "退出", self.on_close).pack(side="left", padx=(6, 0), fill="x", expand=True)

        self._update_roi_label()
        self._update_calib_label()

    # ------------------------------------------------------ param panel

    def _build_param_panel(self, parent):
        frame = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        frame.pack(fill="x", pady=(6, 0))
        tk.Label(frame, text="表情参数 · 全部 45 项实时值（模型输出，校准后 0.00–1.00）",
                 bg=PANEL, fg=ACCENT_HOVER, font=self.f_title, anchor="w").pack(fill="x", padx=10, pady=(4, 0))
        cols = tk.Frame(frame, bg=PANEL)
        cols.pack(fill="x", padx=6, pady=(0, 4))

        per_col = 15
        row_h = 19
        self._param_items = []
        for c in range(3):
            cv = tk.Canvas(cols, width=280, height=per_col * row_h + 4, bg=PANEL, highlightthickness=0)
            cv.pack(side="left", fill="x", expand=True, padx=4)
            for r in range(per_col):
                idx = c * per_col + r
                if idx >= N_PARAMS:
                    break
                y = r * row_h + 2
                cv.create_text(4, y + 11, text=PARAMS[idx], anchor="w", fill=TEXT, font=self.f_tiny)
                cv.create_rectangle(132, y + 5, 214, y + 15, fill=PANEL_DARK, outline=BORDER)
                fill = cv.create_rectangle(132, y + 5, 132, y + 15, fill=ACCENT, outline="")
                val = cv.create_text(220, y + 11, text="0.00", anchor="w", fill=ACCENT_HOVER, font=self.f_tiny)
                self._param_items.append((cv, fill, val, y))

    def _update_params(self, values):
        for idx, (cv, fill, val, y) in enumerate(self._param_items):
            v = float(values[idx]) if idx < len(values) else 0.0
            v = max(0.0, min(1.0, v))
            cv.coords(fill, 132, y + 5, 132 + int(82 * v), y + 15)
            cv.itemconfigure(val, text=f"{v:.2f}")

    # -------------------------------------------------------- mode / source

    def _on_mode_change(self):
        auto = self.mode_var.get() == "auto"
        if auto:
            self.manual_frame.pack_forget()
            self.auto_frame.pack(fill="x")
            if self.source_kind == "manual":
                self._stop_source()
            self.lbl_status.config(text="自动发现模式：点「开始发现」", fg=MUTED)
        else:
            self.auto_frame.pack_forget()
            self.manual_frame.pack(fill="x")
            if self.source_kind == "auto":
                self._stop_source()
            self.lbl_status.config(text="手动模式：填 MJPEG 地址后点「连接」", fg=MUTED)

    def _start_auto(self):
        self._stop_source()
        self.source_kind = "auto"
        self.source = LanUdpSource()
        self.pipeline = FacePipeline(self.cfg, self.engine, self.osc, self.source)
        self.source.start()
        self.pipeline.start()
        self.lbl_discover.config(text="正在广播心跳，等待手机回传画面…", fg=WARN)
        log("自动发现: 开始广播心跳 (UDP 23302)")

    def _connect_manual(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("提示", "请填写手机推流地址（MJPEG）")
            return
        self._stop_source()
        self.source_kind = "manual"
        self.cfg.stream_url = url
        self.source = MJPEGReader(url)
        self.pipeline = FacePipeline(self.cfg, self.engine, self.osc, self.source)
        self.source.start()
        self.pipeline.start()
        self.lbl_status.config(text="连接中…", fg=WARN)
        log(f"手动连接 {url}")
        self._save()

    def _stop_source(self):
        if self.pipeline is not None:
            self.pipeline.stop()
            self.pipeline = None
        if self.source is not None:
            self.source.stop()
            self.source = None
        self.source_kind = None
        self._devices_sig = ""
        self._device_addrs = []
        try:
            self.dev_list.delete(0, tk.END)
        except (AttributeError, tk.TclError):
            pass
        self.lbl_status.config(text="已停止", fg=MUTED)
        self._clear_preview()

    def _add_ip_target(self):
        ip = self.new_ip_var.get().strip()
        if not ip:
            return
        if isinstance(self.source, LanUdpSource):
            self.source.add_target(ip)
        elif self.source is None and self.source_kind is None:
            self._start_auto()
            if isinstance(self.source, LanUdpSource):
                self.source.add_target(ip)
        self.lbl_discover.config(text=f"已添加目标 {ip}（将单播心跳）", fg=GOOD)

    def _on_device_select(self, _event=None):
        if not isinstance(self.source, LanUdpSource):
            return
        sel = self.dev_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._device_addrs):
            self.source.select(self._device_addrs[idx])

    # ------------------------------------------------------------ actions

    def _on_auto_roi(self):
        enabled = bool(self.auto_var.get())
        self.cfg.auto_roi = enabled
        if self.pipeline is not None:
            self.pipeline.set_auto_roi(enabled)
        self._update_roi_label()
        self.lbl_status.config(
            text="自动 ROI：跟踪嘴部中（拖动画面可改手动）" if enabled else "手动 ROI",
            fg=GOOD if enabled else MUTED)
        self._save()

    def _on_press(self, ev):
        if not self._selecting:
            return
        self._sel_start = (ev.x, ev.y)
        if self._sel_item is not None:
            self.canvas.delete(self._sel_item)
        self._sel_item = self.canvas.create_rectangle(
            ev.x, ev.y, ev.x, ev.y, outline=ACCENT, width=2, dash=(4, 2))

    def _on_drag(self, ev):
        if not self._selecting or self._sel_start is None or self._sel_item is None:
            return
        x0, y0 = self._sel_start
        self.canvas.coords(self._sel_item, x0, y0, ev.x, ev.y)

    def _on_release(self, ev):
        if not self._selecting:
            return
        self._selecting = False
        self.canvas.configure(cursor="")
        if self._sel_item is not None:
            self.canvas.delete(self._sel_item)
            self._sel_item = None
        if self._sel_start is None or not self._fit:
            return
        x0, y0 = self._sel_start
        x1, y1 = ev.x, ev.y
        self._sel_start = None
        scale, offx, offy = self._fit
        if scale <= 0 or self._frame_size[0] < 2:
            return
        fx0 = (min(x0, x1) - offx) / scale
        fy0 = (min(y0, y1) - offy) / scale
        fx1 = (max(x0, x1) - offx) / scale
        fy1 = (max(y0, y1) - offy) / scale
        fw, fh = self._frame_size
        fx0 = max(0.0, min(fx0, fw - 2.0))
        fy0 = max(0.0, min(fy0, fh - 2.0))
        fx1 = max(0.0, min(fx1, fw))
        fy1 = max(0.0, min(fy1, fh))
        w = fx1 - fx0
        h = fy1 - fy0
        if w < 8 or h < 8:
            self.lbl_status.config(text="框选区域太小，请重新框选", fg=WARN)
            return
        self.cfg.roi = [int(fx0), int(fy0), int(w), int(h)]
        self.cfg.auto_roi = False
        self.auto_var.set(False)
        if self.pipeline is not None:
            self.pipeline.set_auto_roi(False)
        self._update_roi_label()
        self.lbl_status.config(text="ROI 已更新（手动 ROI）", fg=GOOD)
        self._save()

    def _start_roi_select(self):
        if self.pipeline is None:
            messagebox.showinfo("提示", "请先连接摄像头")
            return
        self._selecting = True
        self.canvas.configure(cursor="crosshair")
        self.lbl_status.config(text="在画面上拖拽框选嘴部区域…", fg=WARN)

    def _rotate(self, delta):
        val = max(-180, min(180, int(self.rot_var.get()) + delta))
        self.rot_var.set(val)
        self.cfg.rotation = float(val)
        self.lbl_rot.config(text=f"{val}°")
        self._save()

    def _sync_orient(self):
        self.cfg.flip_vertical = bool(self.flip_v.get())
        self.cfg.flip_horizontal = bool(self.flip_h.get())
        self.cfg.use_red_channel = bool(self.red.get())
        self._save()

    def _calibrate(self, mode, frames):
        if self.pipeline is None:
            messagebox.showinfo("提示", "请先连接摄像头")
            return
        self.pipeline.calibrate(mode, frames)

    def _reset_calibration(self):
        if self.pipeline is not None:
            self.pipeline.reset_calibration()
        else:
            self.engine.reset_calibration()
        self._update_calib_label()
        self._save()

    def _on_osc_enable(self):
        enabled = bool(self.osc_en.get())
        self.osc.enabled = enabled
        self.cfg.osc_enabled = enabled
        self._save()

    def _on_osc_mode(self):
        v2 = bool(self.v2_var.get())
        self.cfg.osc_mode = "v2" if v2 else "arkit"
        self.osc.set_mode(self.cfg.osc_mode)
        cur = self.prefix_var.get().strip()
        if v2 and cur == DEFAULT_PREFIX_ARKIT:
            self.prefix_var.set(DEFAULT_PREFIX_V2)
            self.cfg.osc_prefix = DEFAULT_PREFIX_V2
            self.osc.prefix = DEFAULT_PREFIX_V2
        elif (not v2) and cur in (DEFAULT_PREFIX_V2, "/avatar/parameters/ft/v2"):
            self.prefix_var.set(DEFAULT_PREFIX_ARKIT)
            self.cfg.osc_prefix = DEFAULT_PREFIX_ARKIT
            self.osc.prefix = DEFAULT_PREFIX_ARKIT
        self._save()

    def _apply_osc(self):
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showwarning("提示", "端口必须是数字")
            return
        try:
            mult = float(self.mult_var.get().strip())
        except ValueError:
            mult = 1.0
        v2 = bool(self.v2_var.get())
        self.cfg.osc_ip = self.ip_var.get().strip() or "127.0.0.1"
        self.cfg.osc_port = port
        self.cfg.osc_mode = "v2" if v2 else "arkit"
        self.cfg.osc_prefix = self.prefix_var.get().strip() or (
            DEFAULT_PREFIX_V2 if v2 else DEFAULT_PREFIX_ARKIT)
        self.cfg.osc_multiply = mult
        self.osc.set_target(self.cfg.osc_ip, self.cfg.osc_port)
        self.osc.prefix = self.cfg.osc_prefix.rstrip("/")
        self.osc.multiply = mult
        self.osc.set_mode(self.cfg.osc_mode)
        self._set_tune_var("osc_multiply", mult)
        self._save()
        self.lbl_status.config(
            text=f"OSC 已应用：{self.cfg.osc_ip}:{self.cfg.osc_port} · {self.cfg.osc_mode}",
            fg=GOOD)

    def _detect_avatar(self, silent=False):
        """Auto-match the current VRChat avatar's FT/v2 parameter set (local OSC config)."""
        try:
            info = detect_avatar_prefix()
        except Exception as e:  # noqa: BLE001
            log(f"检测 avatar 参数失败: {e}")
            info = None
        if info:
            changed = self.prefix_var.get().strip() != info["prefix"]
            self.prefix_var.set(info["prefix"])
            self.cfg.osc_prefix = info["prefix"]
            self.osc.prefix = info["prefix"].rstrip("/")
            if not self.v2_var.get():
                self.v2_var.set(True)
                self.cfg.osc_mode = "v2"
                self.osc.set_mode("v2")
            self._save()
            msg = (f"已匹配 avatar「{info['avatar']}」：{info['prefix']}"
                   f"（命中 {info['matched']} 项）")
            log(msg)
            if not silent or changed:
                self.lbl_status.config(text=msg, fg=GOOD)
            return info
        if not silent:
            self.lbl_status.config(
                text="未检测到带 v2 参数的 avatar（先进入游戏加载角色，再点「检测 avatar」）", fg=WARN)
        return None

    # ------------------------------------------------------- tuning window

    TUNE_FMT = {
        "min_cutoff": "{:.2f}", "beta": "{:.2f}", "osc_multiply": "{:.2f}",
        "output_deadzone": "{:.3f}", "neutral_deadzone": "{:.2f}",
        "roi_smooth": "{:.2f}", "roi_min_ratio": "{:.2f}", "roi_deadband": "{:.3f}",
        "max_fps": "{:.0f}",
    }

    def _open_tuning(self):
        win = getattr(self, "_tune_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_set()
            return
        win = tk.Toplevel(self.root)
        win.title("参数调节 · 云杪")
        win.configure(bg=BG)
        win.transient(self.root)
        try:
            self.root.update_idletasks()
            px = max(20, self.root.winfo_x() + self.root.winfo_width() - 660)
            py = max(10, self.root.winfo_y() + 20)
            win.geometry(f"620x880+{px}+{py}")
        except tk.TclError:
            win.geometry("620x880")
        win.minsize(600, 820)
        self._tune_win = win
        self._tune_vars = {}
        self._tune_labels = {}
        self._group_vars = {}
        self._group_labels = {}

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=8)

        def section(text, hint=""):
            tk.Label(body, text=text, bg=BG, fg=ACCENT_HOVER, font=self.f_title,
                     anchor="w").pack(fill="x", pady=(6, 1))
            if hint:
                tk.Label(body, text=hint, bg=BG, fg=MUTED, font=self.f_small,
                         anchor="w").pack(fill="x")

        def slider(key, label, lo, hi, res):
            row = tk.Frame(body, bg=BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=label, bg=BG, fg=TEXT, font=self.f_base, width=15,
                     anchor="w").pack(side="left")
            var = tk.DoubleVar(value=float(getattr(self.cfg, key)))
            self._tune_vars[key] = var
            fmt = self.TUNE_FMT[key]
            val_lbl = tk.Label(row, text=fmt.format(var.get()), bg=BG, fg=ACCENT_HOVER,
                               font=self.f_small, width=7, anchor="e")
            tk.Scale(
                row, from_=lo, to=hi, resolution=res, orient="horizontal", variable=var,
                showvalue=False, length=320, bg=BG, fg=TEXT, troughcolor="#16324f",
                activebackground=ACCENT, highlightthickness=0, bd=0, sliderrelief="flat",
                command=lambda v, k=key, lbl=val_lbl: self._on_tune(k, float(v), lbl),
            ).pack(side="left", padx=(4, 6), fill="x", expand=True)
            val_lbl.pack(side="left")
            self._tune_labels[key] = val_lbl

        section("平滑 / 输出（拖动即时生效）")
        slider("min_cutoff", "平滑 min_cutoff", 0.2, 4.0, 0.05)
        slider("beta", "响应 beta", 0.0, 2.5, 0.05)
        slider("osc_multiply", "输出倍数", 0.3, 2.0, 0.05)
        slider("output_deadzone", "噪声死区", 0.0, 0.15, 0.005)
        slider("neutral_deadzone", "中性校准死区", -0.3, 0.2, 0.01)

        section("画质（模型输入）")
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=2)
        self.clahe_var = tk.BooleanVar(value=bool(getattr(self.cfg, "use_clahe", False)))
        tk.Checkbutton(
            row, text="CLAHE 对比度增强（IR 低对比度/白墙时可试）", variable=self.clahe_var,
            command=self._on_clahe, bg=BG, fg=TEXT, selectcolor=PANEL_DARK,
            activebackground=BG, activeforeground=TEXT, font=self.f_small,
            highlightthickness=0,
        ).pack(side="left")

        section("自动 ROI（抖动大 → 加大死区/降低平滑）")
        slider("roi_smooth", "ROI 平滑", 0.02, 0.6, 0.01)
        slider("roi_min_ratio", "ROI 最小比例", 0.12, 0.6, 0.01)
        slider("roi_deadband", "ROI 死区", 0.0, 0.15, 0.005)

        section("性能")
        slider("max_fps", "推理帧率上限", 15, 60, 1)

        section("分组幅度微调（嘴角 / 舌头 / 脸颊 / 下颌 / 嘴唇 / 鼻子）",
                "按组统一放大/缩小：嘴角笑容不够→调大「嘴角」；伸舌不够→调大「舌头」；鼓腮/吸腮→「脸颊」")
        for gname in GROUP_NAMES:
            grow = tk.Frame(body, bg=BG)
            grow.pack(fill="x", pady=1)
            tk.Label(grow, text=f"{gname}幅度", bg=BG, fg=TEXT, font=self.f_base, width=15,
                     anchor="w").pack(side="left")
            gvar = tk.DoubleVar(value=float(self.cfg.group_gain.get(gname, 1.0)))
            self._group_vars[gname] = gvar
            glbl = tk.Label(grow, text=f"{gvar.get():.2f}", bg=BG, fg=ACCENT_HOVER,
                            font=self.f_small, width=7, anchor="e")
            tk.Scale(
                grow, from_=0.2, to=2.5, resolution=0.05, orient="horizontal", variable=gvar,
                showvalue=False, length=320, bg=BG, fg=TEXT, troughcolor="#16324f",
                activebackground=ACCENT, highlightthickness=0, bd=0, sliderrelief="flat",
                command=lambda v, g=gname, lbl=glbl: self._on_group_tune(g, float(v), lbl),
            ).pack(side="left", padx=(4, 6), fill="x", expand=True)
            glbl.pack(side="left")
            self._group_labels[gname] = glbl

        section("单参数增益（0.2=减弱 1=原样 2.5=加强）")
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=2)
        self._gain_idx = 0
        self._gain_name = tk.StringVar(value=PARAMS[0])
        om = tk.OptionMenu(row, self._gain_name, *PARAMS, command=self._on_gain_select)
        om.configure(bg=PANEL_DARK, fg=TEXT, activebackground=ACCENT, activeforeground="#ffffff",
                     highlightthickness=0, bd=0, font=self.f_small, width=22)
        om["menu"].configure(bg=PANEL_DARK, fg=TEXT, activebackground=ACCENT, font=self.f_small)
        om.pack(side="left")
        self._gain_var = tk.DoubleVar(value=1.0)
        self._gain_lbl = tk.Label(row, text="1.00", bg=BG, fg=ACCENT_HOVER, font=self.f_small,
                                  width=6, anchor="e")
        self._gain_guard = True
        tk.Scale(
            row, from_=0.2, to=2.5, resolution=0.05, orient="horizontal",
            variable=self._gain_var, showvalue=False, length=200, bg=BG, fg=TEXT,
            troughcolor="#16324f", activebackground=ACCENT, highlightthickness=0, bd=0,
            sliderrelief="flat", command=self._on_gain_slide,
        ).pack(side="left", padx=(6, 4), fill="x", expand=True)
        self._gain_lbl.pack(side="left")
        self._gain_guard = False
        self._on_gain_select(PARAMS[0])
        row2 = tk.Frame(body, bg=BG)
        row2.pack(fill="x", pady=2)
        self._button(row2, "该项增益=1", self._reset_gain).pack(side="left")
        self._button(row2, "全部增益=1", self._reset_all_gains).pack(side="left", padx=(6, 0))

        rowp = tk.Frame(body, bg=BG)
        rowp.pack(fill="x", pady=(8, 2))
        tk.Label(rowp, text="预设", bg=BG, fg=MUTED, font=self.f_base).pack(side="left")
        for name in ("柔和", "标准", "灵敏"):
            self._button(rowp, name, lambda n=name: self._apply_preset(n)).pack(side="left", padx=(8, 0))

        rowb = tk.Frame(win, bg=BG)
        rowb.pack(side="bottom", fill="x", padx=14, pady=(4, 10))
        self._button(rowb, "恢复默认", self._reset_tuning).pack(side="left", fill="x", expand=True)
        self._button(rowb, "关闭", self._close_tuning, primary=True).pack(
            side="left", padx=(6, 0), fill="x", expand=True)
        win.protocol("WM_DELETE_WINDOW", self._close_tuning)

    def _on_tune(self, key, val, lbl=None):
        fmt = self.TUNE_FMT.get(key, "{:.2f}")
        if lbl is not None:
            lbl.config(text=fmt.format(val))
        if key == "min_cutoff":
            self.cfg.min_cutoff = val
            self.engine.set_smoothing(val, self.cfg.beta)
            self.cutoff_var.set(f"{val:.2f}")
        elif key == "beta":
            self.cfg.beta = val
            self.engine.set_smoothing(self.cfg.min_cutoff, val)
            self.beta_var.set(f"{val:.2f}")
        elif key == "osc_multiply":
            self.cfg.osc_multiply = val
            self.osc.multiply = val
            self.mult_var.set(f"{val:.2f}")
        elif key == "output_deadzone":
            self.cfg.output_deadzone = val
            self.engine.set_user_adjust(output_deadzone=val)
        elif key == "neutral_deadzone":
            self.cfg.neutral_deadzone = val
            self.engine.set_neutral_deadzone(val)
        elif key in ("roi_smooth", "roi_min_ratio", "roi_deadband"):
            setattr(self.cfg, key, val)
            if self.pipeline is not None:
                self.pipeline.set_roi_params()
        elif key == "max_fps":
            self.cfg.max_fps = int(round(val))

    def _set_tune_var(self, key, val):
        var = getattr(self, "_tune_vars", {}).get(key)
        if var is None:
            return
        var.set(val)
        lbl = self._tune_labels.get(key)
        if lbl is not None:
            lbl.config(text=self.TUNE_FMT[key].format(val))

    def _on_clahe(self):
        enabled = bool(self.clahe_var.get())
        self.cfg.use_clahe = enabled
        self.engine.set_clahe(enabled)
        self.lbl_status.config(text=f"CLAHE {'开' if enabled else '关'}", fg=GOOD)

    def _on_gain_select(self, name):
        try:
            idx = PARAMS.index(name)
        except ValueError:
            return
        self._gain_idx = idx
        v = float(self.cfg.param_gain[idx])
        self._gain_guard = True
        self._gain_var.set(v)
        self._gain_lbl.config(text=f"{v:.2f}")
        self._gain_guard = False

    def _on_gain_slide(self, svalue):
        if getattr(self, "_gain_guard", False):
            return
        v = float(svalue)
        if getattr(self, "_gain_lbl", None) is not None:
            self._gain_lbl.config(text=f"{v:.2f}")
        gains = list(self.cfg.param_gain)
        gains[self._gain_idx] = v
        self.cfg.param_gain = gains
        self.engine.set_user_adjust(gain=gains)

    def _set_gain_value(self, v):
        self._gain_guard = True
        self._gain_var.set(v)
        self._gain_lbl.config(text=f"{v:.2f}")
        self._gain_guard = False

    def _on_group_tune(self, group, val, lbl=None):
        if lbl is not None:
            lbl.config(text=f"{val:.2f}")
        gains = dict(self.cfg.group_gain)
        gains[group] = val
        self.cfg.group_gain = gains
        self.engine.set_group_gain(gains)

    def _set_group_var(self, group, val):
        var = getattr(self, "_group_vars", {}).get(group)
        if var is None:
            return
        var.set(val)
        lbl = self._group_labels.get(group)
        if lbl is not None:
            lbl.config(text=f"{val:.2f}")

    def _reset_gain(self):
        gains = list(self.cfg.param_gain)
        gains[self._gain_idx] = 1.0
        self.cfg.param_gain = gains
        self.engine.set_user_adjust(gain=gains)
        self._set_gain_value(1.0)

    def _reset_all_gains(self):
        gains = [1.0] * N_PARAMS
        self.cfg.param_gain = gains
        self.engine.set_user_adjust(gain=gains)
        self._set_gain_value(1.0)

    def _apply_preset(self, name):
        presets = {"柔和": (0.7, 0.6, 1.0), "标准": (1.5, 0.9, 1.0), "灵敏": (2.5, 1.1, 1.15)}
        cut, beta, mult = presets[name]
        self.cfg.min_cutoff = cut
        self.cfg.beta = beta
        self.cfg.osc_multiply = mult
        self.engine.set_smoothing(cut, beta)
        self.osc.multiply = mult
        self.cutoff_var.set(f"{cut:.2f}")
        self.beta_var.set(f"{beta:.2f}")
        self.mult_var.set(f"{mult:.2f}")
        self._set_tune_var("min_cutoff", cut)
        self._set_tune_var("beta", beta)
        self._set_tune_var("osc_multiply", mult)
        self.lbl_status.config(text=f"已应用「{name}」预设", fg=GOOD)

    def _reset_tuning(self):
        defaults = {
            "min_cutoff": 1.5, "beta": 0.9, "osc_multiply": 1.0, "output_deadzone": 0.01,
            "neutral_deadzone": -0.1, "roi_smooth": 0.18, "roi_min_ratio": 0.30,
            "roi_deadband": 0.03, "max_fps": 30,
        }
        for key, val in defaults.items():
            self._set_tune_var(key, val)
            self._on_tune(key, val)
        if getattr(self, "clahe_var", None) is not None:
            self.clahe_var.set(False)
            self._on_clahe()
        self.cfg.param_gain = [1.0] * N_PARAMS
        self.engine.set_user_adjust(gain=self.cfg.param_gain)
        for gname in GROUP_NAMES:
            self._set_group_var(gname, 1.0)
            self._on_group_tune(gname, 1.0)
        if getattr(self, "_gain_lbl", None) is not None:
            self._on_gain_select(PARAMS[self._gain_idx])
        self._save()
        self.lbl_status.config(text="参数已恢复默认", fg=GOOD)

    def _close_tuning(self):
        win = getattr(self, "_tune_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self._tune_win = None
        self._save()

    def _apply_smoothing(self):
        try:
            cut = float(self.cutoff_var.get().strip())
            beta = float(self.beta_var.get().strip())
        except ValueError:
            messagebox.showwarning("提示", "平滑参数必须是数字")
            return
        self.cfg.min_cutoff = cut
        self.cfg.beta = beta
        self.engine.set_smoothing(cut, beta)
        self._set_tune_var("min_cutoff", cut)
        self._set_tune_var("beta", beta)
        self._save()
        self.lbl_status.config(text="平滑参数已应用", fg=GOOD)

    def _save(self):
        try:
            self.cfg.rotation = float(self.rot_var.get())
            self.cfg.stream_url = self.url_var.get().strip() or self.cfg.stream_url
            self.cfg.osc_enabled = bool(self.osc_en.get())
            self.cfg.auto_roi = bool(self.auto_var.get())
            self.cfg.osc_mode = "v2" if self.v2_var.get() else "arkit"
            self.cfg.calibration = self.engine.get_calibration()
            self.cfg.save()
        except Exception as e:  # noqa: BLE001
            log(f"保存配置失败: {e}")

    def _update_roi_label(self):
        x, y, w, h = [int(v) for v in self.cfg.roi]
        if w <= 1 or h <= 1:
            self.lbl_roi.config(text="ROI: 自动跟踪" if self.auto_var.get() else "ROI: 未设置",
                                fg=MUTED)
        elif self.auto_var.get():
            self.lbl_roi.config(text=f"ROI: 自动 {w}x{h}", fg=GOOD)
        else:
            self.lbl_roi.config(text=f"ROI {x},{y} {w}x{h}", fg=TEXT)

    def _update_calib_label(self):
        if self.engine.calib_min is not None:
            self.lbl_calib.config(text="已校准", fg=GOOD)
        else:
            self.lbl_calib.config(text="未校准", fg=MUTED)

    # -------------------------------------------------------------- poll

    def _poll(self):
        try:
            self._refresh()
        except Exception:  # noqa: BLE001
            log("刷新异常:\n" + traceback.format_exc())
        self.root.after(33, self._poll)

    def _refresh(self):
        self._update_calib_label()
        if self.pipeline is None or self.source is None:
            return
        preview, values, fps, sfps, status, seq, box = self.pipeline.snapshot()
        now = time.time()

        if seq != self._last_seq or self._last_draw_t == 0.0:
            self._last_seq = seq
            if preview is not None and now - self._last_draw_t >= 0.04:
                self._last_draw_t = now
                self._frame_size = (preview.shape[1], preview.shape[0])
                self._draw_preview(preview)
            if now - self._last_param_t >= 0.07:
                self._last_param_t = now
                self._update_params(values)

        if now - self._last_roi_lbl_t >= 0.25:
            self._last_roi_lbl_t = now
            self.cfg.roi = list(box)
            self._update_roi_label()

        connected, err, _ = self.source.status
        if self.source_kind == "auto":
            self._refresh_devices()
            if connected:
                self.lbl_status.config(text=status, fg=TEXT)
            elif err:
                self.lbl_status.config(text=err, fg=WARN)
            else:
                self.lbl_status.config(text="自动发现中：等待手机回传画面…", fg=WARN)
        else:
            if connected:
                self.lbl_status.config(text=status, fg=TEXT)
            else:
                self.lbl_status.config(text=f"连接中… {err}" if err else "连接中…", fg=WARN)
        self.lbl_fps.config(text=f"推理 {fps:.0f} fps · 流 {sfps:.0f} fps")

    def _refresh_devices(self):
        if not isinstance(self.source, LanUdpSource):
            return
        devs = self.source.devices()
        active = sum(1 for d in devs if d["active"])
        sig = "|".join(f"{d['ip']}:{d['port']}:{d['flag']}:{int(d['fps'])}" for d in devs)
        if sig != self._devices_sig:
            self._devices_sig = sig
            self._device_addrs = []
            self.dev_list.delete(0, tk.END)
            selected = self.source.selected()
            sel_idx = None
            for i, d in enumerate(devs):
                self.dev_list.insert(
                    tk.END, f"{d['ip']}:{d['port']} · {d['label']} · {d['fps']:.0f}fps")
                self._device_addrs.append(d["addr"])
                if d["addr"] == selected:
                    sel_idx = i
            if sel_idx is not None:
                self.dev_list.selection_clear(0, tk.END)
                self.dev_list.selection_set(sel_idx)
        if active > 0:
            self.lbl_discover.config(text=f"已发现 {active} 台设备（自动选嘴部，可点选切换）", fg=GOOD)
        else:
            self.lbl_discover.config(text="正在广播心跳，等待手机回传画面…", fg=WARN)

    def _draw_preview(self, bgr):
        cw = max(self.canvas.winfo_width(), 50)
        ch = max(self.canvas.winfo_height(), 50)
        h, w = bgr.shape[:2]
        if w <= 0 or h <= 0:
            return
        scale = min(cw / w, ch / h)
        dw, dh = max(1, int(w * scale)), max(1, int(h * scale))
        offx, offy = (cw - dw) // 2, (ch - dh) // 2
        small = cv2.resize(bgr, (dw, dh), interpolation=cv2.INTER_AREA) if (dw, dh) != (w, h) else bgr
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        ppm = ("P6\n%d %d\n255\n" % (dw, dh)).encode() + rgb.tobytes()
        try:
            self._photo = tk.PhotoImage(data=ppm)
        except tk.TclError:
            return
        if self._img_item is None:
            self._img_item = self.canvas.create_image(offx, offy, anchor="nw", image=self._photo)
        else:
            self.canvas.itemconfigure(self._img_item, image=self._photo)
            self.canvas.coords(self._img_item, offx, offy)
        self._fit = (dw / float(w), offx, offy)

    def _clear_preview(self):
        self._photo = None
        self._last_seq = -1
        self._last_draw_t = 0.0
        if self._img_item is not None:
            try:
                self.canvas.delete(self._img_item)
            except tk.TclError:
                pass
            self._img_item = None

    # ------------------------------------------------------------- close

    def on_close(self):
        try:
            self._stop_source()
            self._save()
        finally:
            self.root.destroy()


def main():
    try:
        try:
            from ctypes import windll  # noqa: PLC0415
            windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
        root = tk.Tk()
        FaceApp(root)
        root.mainloop()
    except SystemExit:
        raise
    except Exception:
        err = traceback.format_exc()
        log("启动/运行崩溃:\n" + err)
        try:
            messagebox.showerror("云杪 - 错误", err[-1500:])
        except Exception:  # noqa: BLE001
            pass
        raise


if __name__ == "__main__":
    main()
