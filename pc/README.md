# 云杪（电脑端）

手机 IR 摄像头 → 云杪（Babble 模型 + 自动 ROI + 校准 + 滤波）→ VRChat 直连 OSC。

## 连接方式

### 自动发现（默认，云杪直连）

1. 手机 App 的「云杪直连」里：打开开关，把对应摄像头位置设为 **嘴部**；
2. 云杪打开后会自动开始发现（也可点「开始发现」/「停止」）；
3. 云杪向局域网广播 UDP 心跳（23302），手机收到后自动把画面回传到电脑的
   23303 端口；软件自动识别设备（嘴部/左眼/右眼），默认选嘴部；
4. 设备列表可点选切换；若路由器屏蔽广播，可在「添加手机 IP」填手机 IP 单播心跳。

### 手动地址（备选）

手机 App「推流」区拿 `http://<手机IP>:8080/stream.mjpg`，选「手动地址」填入后点连接。

## 快速开始

1. 手机：云杪手机端接好 IR 摄像头，打开「开始采集」；打开「云杪直连」，位置选 **嘴部**。
2. 电脑：双击 `dist\云杪\云杪.exe`（或源码 `run_gui.bat`）。等设备出现（默认自动选嘴部）。
3. **自动 ROI** 默认开启（会跟着嘴部动）；也可以点「框选嘴部区域」在预览上手动框选
   （框选后自动切回手动 ROI，可再勾选「自动 ROI」恢复）。
   > IR 黑白画面里白墙和脸颊亮度接近，ROI 里背景越少识别越稳。
4. 「校准」→ **中性校准 (~3s)**（保持正常表情）或 **完整校准 (~8s)**（做表情）。
5. **VRChat**：主菜单 → OSC → **Enabled**（VRChat 默认在 **9000** 接收 OSC；9001 是它向外发送用的）。
   角色需要带 `FT/v2/*` 面捕参数（VRCFT v2 标准的 avatar）。
6. 张嘴/微笑看 VRChat 表情是否跟随。

## OSC 输出（重点）

云杪默认按 **VRCFT v2 / Unified Expressions** 标准直发 VRChat：

- 端口：`127.0.0.1:9000`（VRChat 默认的 OSC **接收**端口；9001 是 VRChat 向外发送用的，填 9001 不会生效）
- 前缀：`/avatar/parameters/FT/v2`（即 `/avatar/parameters/FT/v2/JawOpen` 这样的地址）
- 参数名为 **PascalCase**（区分大小写），由模型 45 项 ARKit 口部值映射而来：
  - 直接对应：`JawOpen`、`JawZ`、`JawForward`、`JawX`、`NoseSneerLeft/Right`、`LipFunnel`、`LipPucker`、
    `LipSuckUpper/Lower`、`MouthClosed`、`MouthDimpleLeft/Right`、`MouthUpperUpLeft/Right`、
    `MouthLowerDownLeft/Right`、`MouthPressLeft/Right`、`MouthStretchLeft/Right`、`TongueOut`、
    `TongueRoll`、`TongueX`、`TongueY` 等
  - 组合/有符号：`CheekPuffSuckLeft/Right`（鼓腮 − 吸腮）、`SmileFrownLeft/Right`（笑 − 皱眉，±1）、
    `SmileSad*`、`TongueArchY`、`TongueShape`、`TongueTwistLeft/Right`
  - 简化聚合：`MouthOpen`、`MouthUpperUp`、`MouthLowerDown`、`MouthSadLeft/Right` 等（avatar 没有会被忽略）
  - 活跃标记：`ExpressionTrackingActive`、`LipTrackingActive`、`EyeTrackingActive`（每 2 秒发一次 1.0）
- **自动检测 avatar 前缀**：启动时（以及点「检测 avatar」时）会读取本机 VRChat 最近加载角色的
  `AppData\LocalLow\VRChat\VRChat\OSC\*\Avatars\*.json`，自动匹配当前角色实际拥有的 `*/v2/*` 参数
  并设置前缀。例如角色「沫沫-FT」使用 `FT/v2/...`（含 `SmileFrownLeft/Right`、`JawForward`），
  会自动匹配到 `/avatar/parameters/FT/v2`。
- 若角色参数是 `v2/xxx`（无前缀）或 `自定义前缀/v2/xxx`，把「前缀」改成
  `/avatar/parameters/v2` 或 `/avatar/parameters/自定义前缀/v2` 即可（或直接点「检测 avatar」）。
- 取消勾选「VRCFT v2 标准参数名」可切回 Babble 原始 ARKit 参数名（给自定义/老式角色用）。

## GUI 界面（蓝色主题）

- 左侧：实时预览（含 ROI 框，自动时标 `AUTO ROI`）+ 状态行（推理/流 fps）。
- **预览下方独立参数面板**：3 列 × 15 行，显示模型全部 45 项实时值（校准后 0.00–1.00）+ 进度条。
- 右侧：
  - **连接**：自动发现（云杪直连）/ 手动地址；
  - **画面**：框选嘴部区域、自动 ROI 开关、旋转 ±5°、水平/垂直翻转、红通道；
  - **校准**：中性 / 完整 / 重置，显示是否已校准；
  - **OSC 输出 / 平滑**：启用、v2 标准参数开关、IP/端口/前缀/倍数、检测 avatar、min_cutoff/beta；
  - **底部**：**参数调节…** / 保存配置 / 退出。
- 设置自动写入 exe 同目录 `config.json`；日志 `yunmiao.log`。

## 性能说明

- ONNX Runtime 使用 2 线程并**关闭自旋**（`allow_spinning=0`，与 Babble 一致），避免空转占满 CPU；
- 限制 BLAS/OpenMP 线程为 1、推理上限 30fps（源帧不变时跳过推理）、预览约 25fps、参数面板约 14fps 刷新；
- 实测（含假相机端到端）：约 25–30fps，CPU 约占单核 60%（含测试用假相机编码开销）；
  实际使用只用一条 QVGA 流时更低。

## 自动 ROI 说明（v3 稳定版）

- 运动能量累积约 0.2 秒后才评估一次目标位置；目标变化小于「ROI 死区」时忽略（滞回）；
  可见框再以很慢的指数平滑滑向目标；远离当前嘴部框的移动区域会被剔除（防止手/身体动作把框带走）。
- 初始以已保存的 ROI（或画面中上部）为起点；静止时保持位置，不会来回跳。
- 可调参数（参数调节… → 自动 ROI）：`ROI 平滑`（越小越稳、跟随越慢）、`ROI 最小比例`
  （框的最小尺寸占画面比例）、`ROI 死区`（越大越稳）。
- 对 IR 近景嘴部相机效果最好；镜头里经常有手/大范围晃动时，可取消自动 ROI 改手动框选。
- GUI 中 `ROI: 自动 WxH` 表示自动跟踪生效中。

## 参数调节（调参窗口）

点主界面底部「**参数调节…**」，所有改动**拖动即时生效**，关闭时自动保存到 `config.json`：

| 滑块 | 作用 | 建议 |
|---|---|---|
| 平滑 min_cutoff | One-Euro 静止平滑（0.2–4.0） | 抖→调小；跟手慢→调大；默认 1.5 |
| 响应 beta | One-Euro 速度响应（0–2.5） | 快速动作跟不上→调大；默认 0.9 |
| 输出倍数 | 所有参数统一放大（0.3–2.0） | 动作幅度小→1.1~1.3 |
| 噪声死区 | 低于该值的输出直接归 0（0–0.15） | 静止时嘴角乱动→0.01~0.03 |
| 中性校准死区 | 中性校准的下限偏移（-0.3–0.2） | -0.1 更敏感（Babble 默认）；0 更保守 |
| CLAHE 对比度增强 | 模型输入前做局部对比度增强 | IR 低对比度/白墙时可试 |
| ROI 平滑 / 最小比例 / 死区 | 自动 ROI 稳定性 | 抖动大：死区调大、平滑调小 |
| 推理帧率上限 | 15–60 | 电脑卡就降到 24 |
| **分组幅度微调** | 嘴角 / 舌头 / 脸颊 / 下颌 / 嘴唇 / 鼻子 六组各自 0.2–2.5 倍 | 嘴角笑容不够→「嘴角」调大；伸舌不够→「舌头」；鼓腮/吸腮→「脸颊」；张嘴幅度→「下颌」；撅嘴/咧嘴→「嘴唇」；皱鼻→「鼻子」 |
| 单参数增益 | 45 项里任选一项，0.2–2.5 | 某个表情过强/过弱单独调 |
| 预设 | 柔和 / 标准 / 灵敏 | 一键设置 min_cutoff/beta/倍数 |

**分组归属**（对应模型 45 项输出，最终增益 = 单参数增益 × 组增益）：
- **嘴角**（10 项）：mouthLeft/Right、mouthSmileLeft/Right、mouthFrownLeft/Right、mouthDimpleLeft/Right、mouthStretchLeft/Right
- **舌头**（12 项）：tongueOut、tongueUp/Down/Left/Right、tongueRoll、tongueBendDown、tongueCurlUp、tongueSquish、tongueFlat、tongueTwistLeft/Right
- **脸颊**（4 项）：cheekPuffLeft/Right、cheekSuckLeft/Right
- **下颌**（4 项）：jawOpen、jawForward、jawLeft、jawRight
- **嘴唇**（13 项）：mouthFunnel、mouthPucker、mouthRollUpper/Lower、mouthShrugUpper/Lower、mouthClose、mouthUpperUpLeft/Right、mouthLowerDownLeft/Right、mouthPressLeft/Right
- **鼻子**（2 项）：noseSneerLeft/Right

> 调完建议重新点一次「中性校准」（新校准使用可调的校准死区，默认 -0.1，比旧版更灵敏）。

## 追踪效果调优建议

1. **先修 ROI**：开启新的稳定自动 ROI，或手动框到只含嘴部/下巴；ROI 抖动是识别不稳的第一原因；
2. **重新校准**：中性校准（保持自然表情 3 秒）→ 必要时完整校准（做张嘴/微笑/撇嘴 8 秒）；
3. **调响应**：默认标准（min_cutoff 1.5 / beta 0.9）；觉得慢用「灵敏」，觉得抖用「柔和」；
4. **噪声死区 0.01–0.03**：能明显压住静止时的小抖动；
5. **单参数增益**：例如 `jawOpen`/`mouthSmile` 不够明显就单独加到 1.3–1.6；
6. **CLAHE**：IR 画面发灰、嘴唇/嘴角对比度低时勾选试试；
7. **手机端画面是 320×240 灰度**（Cymple 协议规格），嘴部细节有限；
   如仍不够，下一步可在手机端增加高分辨率发送选项（640×480）。

## config.json 新增参数

| 键 | 说明 |
|---|---|
| `auto_roi` | `true` = 自动 ROI；`false` = 手动 ROI |
| `roi_smooth` / `roi_min_ratio` / `roi_deadband` | 自动 ROI 稳定性（平滑/最小比例/死区） |
| `min_cutoff` / `beta` | One-Euro 滤波（默认 1.5 / 0.9） |
| `osc_multiply` | 输出统一倍数 |
| `output_deadzone` / `neutral_deadzone` | 噪声死区 / 中性校准死区（默认 0.01 / -0.1） |
| `use_clahe` | 模型输入 CLAHE 对比度增强（默认关） |
| `param_gain` | 45 项单参数增益（默认全 1.0） |
| `group_gain` | 分组增益：`{"嘴角":1.0,"舌头":1.0,"脸颊":1.0,"下颌":1.0,"嘴唇":1.0,"鼻子":1.0}` |
| `osc_mode` | `"v2"`（VRCFT v2 标准）或 `"arkit"`（Babble 原始名） |
| `inference_threads` | ONNX 推理线程数（默认 2） |
| `osc_port` | 默认 9000（旧配置里误写的 9001 会被自动迁移为 9000） |
| `osc_prefix` | 默认 `/avatar/parameters/FT/v2`（旧的小写 `/ft/v2` 会自动迁移） |

## 常见问题

- **OSC 有数据但 avatar 不动**：
  1. 端口必须是 **9000**（不是 9001）；
  2. 地址/参数名必须是 avatar 实际拥有的（用「检测 avatar」自动匹配；或看 VRChat 日志/OSC 配置里角色的参数名）；
  3. 角色本身要带面捕参数（`*/v2/*`，或老式 ARKit 参数）；
  4. VRChat 设置里 OSC 要 Enabled；有时需要重新加载 avatar。
- **自动发现没设备**：手机与电脑同局域网；手机「云杪直连」开着；防火墙允许 UDP 23302/23303；
  用「添加手机 IP」单播兜底或切手动地址。
- **23303 端口被占用**：其他程序正在占用该端口，关闭后重试，或切换连接方式。
- **卡顿**：确认用的是本版（关闭 ORT 自旋）；可把 config 里 `max_fps` 降到 24、`inference_threads` 设 1；
  手机端关掉本机预览。
- **白墙识别差**：开启自动 ROI 或把 ROI 收紧到只含嘴部/下巴、旋转对齐、加 IR 补光；
  试一下参数调节里的 CLAHE / 单参数增益；仍不够再做数据微调。
- **自动 ROI 抖动**：本版已改为「运动累积 0.2s + 死区 + 慢速平滑 + 远离区域剔除」；
  仍嫌抖可在参数调节里把「ROI 死区」调到 0.05 以上、「ROI 平滑」调到 0.10 以下，或改用手动 ROI。
- **追踪不跟手 / 不灵敏**：参数调节里用「灵敏」预设；确认已重新做中性校准（新校准默认更灵敏）；
  开启 CLAHE 试试；`输出倍数`调到 1.1~1.3。

## 打包 exe

```bat
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name "云杪" ^
    --add-data "models;models" gui_main.py
```

产物：`dist\云杪\云杪.exe`（onedir，含 `_internal` 依赖与模型）。
整个 `dist\云杪` 文件夹拷走即可运行（Windows 10/11 x64，需与手机同一局域网）。

## 许可与致谢

复用 **Project Babble**（https://github.com/SummerSigh/ProjectBabble）的
ONNX 模型与 45 维口部参数/OSC 地址约定，遵循其
**Babble Software Distribution License 1.0**（非商业、同协议开源、保留声明）。
本项目为个人自用工具，不得商用；若要分发，需按该协议开源并保留声明。
许可全文见 [`LICENSE`](LICENSE)，模型与归属说明见 [`NOTICE-Babble.md`](NOTICE-Babble.md)
与 [`NOTICE-Babble-model.md`](NOTICE-Babble-model.md)。

模型文件位置：`models/EFFB0E11BS128V7.5/onnx/model.onnx`（约 22.5 MB）。
