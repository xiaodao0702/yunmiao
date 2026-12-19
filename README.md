# 云杪（YunMiao）

用手机 + IR 摄像头做 VRChat 面捕：手机当采集端，电脑端跑 Project Babble 模型并直发 VRChat OSC。

YunMiao is an open-source face-tracking toolkit for VRChat: an Android phone captures UVC/IR cameras and streams the mouth camera over LAN; the Windows PC app runs the Project Babble ONNX model and sends VRCFT v2 Unified Expressions parameters directly to VRChat via OSC.

> 官网：[xiaodao.bond](https://xiaodao.bond)

## 特性

**手机端（`android/`）**
- USB UVC 摄像头采集，最多三路（左眼 / 右眼 / 嘴部），每路独立 HTTP MJPEG 端口
- **云杪直连**：局域网 UDP 23302/23303 自动发现 + 320×240 灰度 JPEG 分片回传（兼容 Cymple DIY 协议）
- 本机面捕：内置 Babble 模型（ONNX Runtime Android），可直接通过 VRChat 原生 OSC `/tracking/face/v1`（102 字节 Unified Expressions blob）发送
- 面捕参数实时面板 / 面捕调试面板

**电脑端（`pc/`）**
- 自动发现手机（同款 UDP 心跳），也可手动填 MJPEG 地址
- Babble ONNX 模型 → 45 维口部/脸颊/舌头输出 → One-Euro 滤波 → 校准 → OSC 直发 VRChat
- **自动 ROI**（运动跟踪，稳定版：运动累积 + 死区 + 慢速平滑 + 门控）
- **中性校准 / 完整校准**、噪声死区、中性校准死区、输出倍数、逐参数增益、**分组幅度微调**（嘴角 / 舌头 / 脸颊 / 下颌 / 嘴唇 / 鼻子）
- **参数调节窗口**：所有滑块拖动即时生效，自动保存
- OSC 输出：VRCFT v2 标准参数（`/avatar/parameters/FT/v2/JawOpen` 等）与 ARKit 原始名两种模式；自动读取本机 VRChat 角色 OSC 配置匹配参数前缀
- 蓝色主题 GUI：实时预览 + ROI 框 + 全部 45 项参数面板（3×15 实时值/进度条），日志 `yunmiao.log`

> 眼追属于路线图阶段：手机端已预留左眼/右眼通道，电脑端目前只做面捕。

## 仓库结构

```text
yunmiao/
├─ pc/       电脑端（Windows / Python，Babble Software Distribution License 1.0）
│  ├─ models/EFFB0E11BS128V7.5/onnx/model.onnx   # Project Babble 模型（随仓库提供）
│  ├─ gui_main.py / engine.py / pipeline.py / auto_roi.py / osc_out.py ...
│  ├─ README.md            # 电脑端使用与调参说明
│  └─ LICENSE / NOTICE-Babble.md
├─ android/  手机端（Android / Kotlin + NDK，AGPL-3.0）
│  ├─ app/src/main/assets/babble/                 # 内置 Babble 模型与许可
│  ├─ README.md            # 手机端使用与构建说明
│  ├─ LICENSE              # AGPL-3.0
│  └─ .github/workflows/build.yaml                # release 构建工作流
└─ README.md
```

## 快速开始

### 电脑端（从源码运行）

要求：Windows 10/11 x64、Python 3.12（64 位）。

```bat
cd pc
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
run_gui.bat
```

- 首次运行会弹出窗口；模型已随仓库在 `pc/models/` 下（约 22.5 MB）。
- 打包 exe（可选，需要 `pip install pyinstaller`）：
  ```bat
  .venv\Scripts\pyinstaller --noconfirm --clean --windowed --name "云杪" --add-data "models;models" gui_main.py
  ```
- 使用步骤、校准、调参、OSC 地址与故障排查详见 [`pc/README.md`](pc/README.md)。

### 手机端（构建 APK）

用 Android Studio 打开 `android/`，或参考 `android/README.md` 与 `.github/workflows/build.yaml`：
需要 Android SDK（compileSdk 37 / build-tools 37）、NDK `28.2.13676358`、CMake 3.22.1，以及 `VCPKG_ROOT` 指向 vcpkg（构建 libusb / libjpeg-turbo / libhv / libuvc 原生依赖）。

### 连接（云杪直连，推荐）

1. 手机端：接好 IR 摄像头 → 打开「开始采集」→ 打开「云杪直连」，位置选 **嘴部**；
2. 电脑端：打开云杪（自动开始发现，或点「开始发现」）→ 设备列表出现后自动选嘴部；
3. 电脑端框选/自动 ROI → 校准 → 开始面捕。

协议：电脑端向 UDP **23302** 广播心跳（TLV `type=0/4`）；手机收到后把 JPEG 以 `MSG_IMAGE_V2`（`type=5`，12 字节头 + 分片）发到电脑端 **23303**；`flag`：0=左眼、1=右眼、2=嘴部。也支持手动 MJPEG（`http://<手机IP>:8080/stream.mjpg`）。
VRChat 设置里需开启 **OSC**（VRChat 在 **9000** 接收 OSC，9001 为向外发送端口）。

## 许可

本仓库包含两个子项目，各自独立授权：

| 目录 | 许可 | 说明 |
|---|---|---|
| `pc/` | **Babble Software Distribution License 1.0** | 电脑端为 Project Babble 的衍生作品，复用其 ONNX 模型与参数/映射思路；**非商业**、同协议开源、保留声明。见 `pc/LICENSE`、`pc/NOTICE-Babble.md`。商业使用需另行取得 Project Babble 授权。 |
| `android/` | **AGPL-3.0** | 手机端以 AGPL-3.0 发布；内置 Babble 模型另受 Babble Software Distribution License 1.0 约束，见 `android/app/src/main/assets/babble/`。 |

Bundled model: `EFFB0E11BS128V7.5` from [Project Babble](https://github.com/SummerSigh/ProjectBabble), used unmodified, under Babble Software Distribution License 1.0.

## 路线图

- [ ] 眼追（左/右眼采集 → 眼动/眨眼 → OSC）
- [ ] 白墙/低对比度场景的数据微调与更稳的自动 ROI
- [ ] 预编译 Release（exe / APK）
- [ ] 高分辨率云杪直连（当前 320×240 灰度 JPEG）

## 致谢

- [Project Babble](https://github.com/SummerSigh/ProjectBabble) — 面捕模型与 45 维口部参数思路（Babble Software Distribution License 1.0）
- [VRCFaceTracking](https://github.com/benaclejames/VRCFaceTracking) — Unified Expressions / v2 参数规范与 102 字节 OSC blob 布局
- 手机端原工程结构（EasyUVCStreamer）与 libusb / libjpeg-turbo / libhv / libuvc 等开源组件（见 `android/` 依赖与各自许可）
- Cymple DIY 摄像头协议参考 [Project_Cymple](https://github.com/Dominocs/Project_Cymple)（仅做协议兼容，不包含其任何闭源内容）
