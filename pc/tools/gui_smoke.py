"""GUI 冒烟测试：构造窗口、渲染一帧假预览、跑几次 update 后退出。"""

import os
import sys
import time

import numpy as np
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gui_main  # noqa: E402


def main():
    root = tk.Tk()
    app = gui_main.FaceApp(root)
    root.update()
    # 假预览：画一个渐变帧
    fake = np.zeros((240, 320, 3), np.uint8)
    fake[:, :, 0] = 255
    app._draw_preview(fake)
    root.update()
    t0 = time.time()
    while time.time() - t0 < 0.6:
        root.update()
        time.sleep(0.01)
    root.destroy()
    print("GUI_OK")


if __name__ == "__main__":
    main()
