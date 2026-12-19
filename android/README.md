# 云杪（手机端）

用 Android 手机当 USB Host，把 UVC 摄像头的 **原始 MJPEG** 低延迟推到局域网。手机端是云杪的采集端，与云杪电脑端配合使用。

> 界面截图待更新：旧截图仍带历史品牌名，已从本文档移除。

## 能做什么

- 枚举 / 打开 USB UVC 设备，协商 MJPEG 分辨率并开流
- **同时采集三路摄像头**（每路一个独立的 USB 句柄、分辨率/帧率、状态机）
- **每路一个独立 HTTP MJPEG 端口**（`multipart/x-mixed-replace`），三路互不影响，可分别被多台设备访问
- **云杪直连**：按云杪局域网协议（UDP 23302 / 23303，320×240 灰度 JPEG 分片）把画面直接发给云杪电脑端，当前用于面捕（眼追预留），最多三路（左眼 / 右眼 / 嘴部）
- **本机面捕 → VRChat OSC**：内置 Project Babble 开源面捕模型，在手机端识别嘴型后按 VRChat 原生 OSC 面捕接口（`/tracking/face/v1`，102 字节 Unified Expressions blob）直接发给 VRChat（见下）
- 启动后自动开 HTTP 服务；每路端口可单独修改；按网卡列出可访问地址（点按复制）
- 本机预览默认关闭（避免解码费电）；三路都可单独打开
- 可选：插入摄像头时由系统唤起 App 并尝试开流

主线不做转码：摄像头 → 原始 JPEG → 网络。没有订阅客户端时，采集回调里尽量不额外拷贝帧；多路的 YUV→JPEG 编码各自使用独立的线程内压缩器，互不排队。

## 环境要求

- Android **8.0+**（`minSdk 28`），设备需支持 **USB Host**
- Android Studio + NDK（可通过 `ANDROID_NDK_HOME` 指定路径）
- [vcpkg](https://vcpkg.io/)，并设置环境变量 `VCPKG_ROOT`（未设置时默认 `~/vcpkg`）

Native 依赖（manifest 模式，构建时自动拉取）：

- libusb / libuvc（含 Android isoch 相关 overlay）
- libhv（HTTP 服务）

## 构建

```bash
# 确认 VCPKG_ROOT
echo $VCPKG_ROOT

# Android Studio 打开工程，或：
./gradlew :app:assembleDebug
```

CI 或自定义环境可通过 `ANDROID_NDK_HOME` 指定 NDK 路径。

ABI：`arm64-v8a`、`x86_64`。

### GitHub Release

发布 GitHub Release 后，Actions 会从 Release Tag（如 `v1.2.3`）读取 `versionName`，调用
`scripts/build-release.sh` 构建，并把 APK 上传到该 Release。仓库需要配置以下 Actions Secrets：

- `RELEASE_KEYSTORE_BASE64`：release keystore 的 Base64 内容
- `RELEASE_STORE_PASSWORD`
- `RELEASE_KEY_ALIAS`
- `RELEASE_KEY_PASSWORD`

## 使用

界面顶部有三个标签页：**摄像头连接**（三路摄像头卡片 + 通用设置）、**电脑连接**（HTTP 推流地址）、**面捕与眼追**（云杪直连、面捕 → VRChat OSC、面捕参数、面捕调试）。

1. 授权 USB 摄像头 / 录音（部分机型插 UVC 会提示麦克风；视频主线仍可用）
2. 插入 UVC 摄像头并授予 USB 权限
3. 「摄像头连接」标签页：在「摄像头 1」/「摄像头 2」/「摄像头 3」卡片里分别选择设备、分辨率、帧率，打开各自的「开始采集」
4. 「电脑连接」标签页：在「推流」区查看三路地址，例如：

   - 摄像头 1：`http://<手机局域网IP>:8080/stream.mjpg`
   - 摄像头 2：`http://<手机局域网IP>:8081/stream.mjpg`
   - 摄像头 3：`http://<手机局域网IP>:8082/stream.mjpg`

5. 同网电脑用浏览器、VLC 等分别打开上述 URL 即可看到各路画面

三路端口互相独立（默认 8080 / 8081 / 8082），可在各自端口框里单独修改。每路也可以单独配置：

- 页面：`http://<IP>:<端口>/`（该路的简单预览页）
- 状态：`http://<IP>:<端口>/status`（JSON，含 `camera` 路号）

注意：同一台摄像头不能被两路同时占用；在另一路的下拉框里选中正在使用的设备会提示「该摄像头已被另一路使用」。

### 云杪直连（电脑端）

把手机画面直接发送给云杪电脑端，不需要虚拟摄像头驱动：

1. 电脑端打开云杪并开始自动发现；
2. 手机与电脑连同一个 Wi-Fi；
3. App 里打开「云杪直连」开关，状态显示「已连接云杪电脑端：&lt;IP&gt; · N fps」即成功；
4. 在「位置」下拉里给三路摄像头分别指定 左眼 / 右眼 / 嘴部 / 不发送。

协议要点（实现见 `app/src/main/java/com/omoai/simpleuvcstreamer/facetrack/`）：

- 云杪电脑端向 UDP **23302** 广播心跳（TLV `type=0/4`），本端记录来源 IP；
- 本端把每路画面缩放到 **320×240 灰度** JPEG，按 TLV `type=5`（`MSG_IMAGE_V2_E`）分片（每片 ≤1444 字节，含 offset/total/len/位置旗标/frameIndex）发往 **PC:23303**；
- 三路发送端用不同本地源端口（23302 / 23304 / 23305）区分设备，追踪端按 address:port 识别；
- 5 秒收不到心跳自动停发；位置旗标：0=左眼、1=右眼、2=嘴部。

### 面捕 → VRChat（本机 Babble 模型 + OSC）

不需要电脑端任何中间软件，手机/头显本机跑面捕模型，把结果用 VRChat 原生 OSC 面捕接口发给 VRChat：

1. 手机与运行 VRChat 的电脑连同一个 Wi‑Fi；
2. VRChat 设置中开启 **OSC**（默认输入端口 **9000**），并使用开启了 **Face Tracking**（Use All Tracking Keys）的虚拟形象；
3. App「面捕与眼追」标签页 →「面捕 → VRChat（OSC）」卡片：选择「面捕摄像头」（对准嘴/脸的那一路，需先在对应摄像头卡片打开采集），填写电脑 IP 和端口（默认 9000），点「应用」；
4. 打开「开启面捕」开关；状态显示「已发送 · N fps · → IP:9000」即成功。
5. 同一标签页下方还有「面捕参数」面板（实时显示 Babble 模型的 45 个面部表情值）和「面捕调试」面板（模型/推理耗时/帧数/OSC 发送状态/最近面捕日志，可一键复制）。

实现要点（`app/src/main/java/com/omoai/simpleuvcstreamer/faceosc/`）：

- 模型：Project Babble 开源面捕模型（`EFFB0E11BS128V7.5`，ONNX，随 APK 内置在 `assets/babble/model.onnx`）；EfficientNetV2-B0，输入 224×224 灰度 `[1,1,224,224]`，输出 45 个嘴部/脸颊/舌头 blendshape。用 ONNX Runtime Android 在本机推理，约 30 fps 上限，带 One Euro 平滑；
- 发送：VRChat 原生 OSC 面捕 `/tracking/face/v1`，单个 102 字节 blob（Unified Expressions 键位，值 = byte/255）。Babble 的 45 个输出按 VRCFT-Babble 模块的映射填入 102 键；当前只填嘴部/脸颊/舌头相关键，眼/眉键为 0；
- 模型许可：**Babble Software Distribution License 1.0（非商用、Copyleft）**，见 `app/src/main/assets/babble/LICENSE.babble.md` 与 `NOTICE.md`；商业使用需另行获得 Project Babble 授权。

## 结构概览

```
app/src/main/
  java/.../          # UI、USB、会话、HTTP 控制器
  java/.../facetrack/   # 云杪直连协议
  java/.../faceosc/     # 本机面捕 ONNX 推理 + VRChat OSC 面捕发送
  assets/babble/        # Project Babble 面捕模型 model.onnx 与许可
  cpp/               # JNI、libuvc 采集、帧管线、libhv MJPEG 服务
  cpp/overlay-ports/ # libuvc Android 补丁（iso transfer 等）
images/              # 截图（待重拍）
```

## 许可

本项目以 [AGPL-3.0](LICENSE) 发布。若你基于本项目提供网络服务，需遵守 AGPL 对源码公开的要求。
