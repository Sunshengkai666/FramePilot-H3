![FramePilot H3](banner.svg)

# FramePilot H3 · AI 短剧导演

**用一句中文生成分镜，逐镜送进 ComfyUI，最后在本地拼出一条短片。** 一个网页窗口管完全程：写分镜、锁脸、接力、出片、盯进度。独立镜头可单独重拍，接力镜头需检查后续衔接。

Local-first short film tool for Windows. One web console drives the whole pipeline: plan shots with Ollama, render with MiniMax H3 via ComfyUI or ComfyAgent, QC each shot with a local vision model, and cut with FFmpeg.

![Python](https://img.shields.io/badge/Python-3.11%2B-186e70) ![Windows](https://img.shields.io/badge/platform-Windows-19394b) ![Status](https://img.shields.io/badge/status-early%20preview-d69450) ![Deps](https://img.shields.io/badge/runtime-stdlib%20only-0d8577) ![Tests](https://img.shields.io/badge/tests-29%20passing-2f9e5f)

## 总控台 · 一个窗口管完

**v2.4** · [更新记录](CHANGELOG.md)

| 从一句话开始 | 拍摄和修改 | 检查和交付 |
| --- | --- | --- |
| 用 Ollama 写分镜，选择角色卡 | 设定每镜时长，选用上一镜末帧接力 | 抽帧检查，拼接 MP4，导出 SRT 草稿 |

**作品存在哪里？** Windows 检测到 D 盘时默认使用 `D:/AI/短剧作品`，没有 D 盘时使用用户视频目录中的 FramePilot。设置 `FRAMEPILOT_OUT` 可以指定其他位置，需在启动前生效。升级前请备份旧项目，连同进度和镜头一起迁移，或将该变量指向原目录。ComfyUI 自己的原始输出仍由其安装配置决定。

```powershell
python webui/server.py --open
```

浏览器打开 `http://127.0.0.1:8790/`。

> **别在 AI 助手的沙箱会话里启动它。** 总控台要靠 `ffmpeg` 抽帧和拼接，如果它是由某个受限制的会话（沙箱、CI、临时终端）拉起来的，那个会话一结束，进程就会失去创建子进程的能力——表现是第一次渲染成功，之后每次都报 `ffmpeg 失败（码 5）`，stderr 还是空的。用下面的方式从 Windows 计划任务启动，进程挂在系统服务下，不受会话影响。

```powershell
# 只需注册一次
$py   = (Get-Command python).Source
$dir  = "C:\path\to\FramePilot-H3"
$act  = New-ScheduledTaskAction -Execute $py -Argument "-X utf8 -u `"$dir\webui\server.py`"" -WorkingDirectory $dir
$trg  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(5)
$set  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
          -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'FramePilotConsole' -Action $act -Trigger $trg -Settings $set -Force
```

```powershell
# 之后每次启动（也可直接双击 webui\start.cmd）
Start-ScheduledTask -TaskName 'FramePilotConsole'
```

闲着想知道到底第几次调用出的问题，开 `http://127.0.0.1:8790/api/fftrace` 看留痕；它会记下引擎每次调 ffmpeg 的退出码、耗时和 stderr。`?clear=1` 清空。

| 分区 | 做什么 |
| --- | --- |
| 创作 | 写一句要求 → 分镜 → 出片。选角色、选时长、开接力、开质检都在这一页 |
| 进度 | 看每一镜跑到哪了、还剩多久，可以「本镜后停止」 |
| 项目 | 历史作品的进度条和成片，能续做、能删进回收站、能捞回来 |
| 角色库 | 读 ComfyAgent 的角色卡，一键加入演员表 |
| 画廊 | 所有成片，点开就播 |
| 服务 | ComfyUI / ComfyAgent / Ollama 的在线状态、显存、一键启动 |

总控台不碰 GPU：它只是调度中心，**同时只允许一个任务在跑**，网页点和 AI 点都一样，不会两边抢显存。

### 让 AI 直接指挥产线

总控台自带 MCP 入口（`webui/mcp_server.py`，纯标准库）。任何支持 MCP 的客户端挂上它，就能用中文指挥整条产线：查角色、读分镜、写某一镜、出片、盯进度。它自己不占显存，任务统一转交总控台。

```json
"framepilot": {
  "command": "python",
  "args": ["C:/path/to/FramePilot-H3/webui/mcp_server.py"]
}
```

可用工具：`framepilot_status`、`framepilot_characters`、`framepilot_projects`、`framepilot_project`、`framepilot_plan`、`framepilot_render`、`framepilot_write_shot`、`framepilot_precheck`、`framepilot_progress`、`framepilot_stop`、`framepilot_gallery`。

## 提交前预检

每次提交前会先对照 ComfyUI 的节点表检查一遍，省下一次两分钟的白跑：

- 节点类型在本机 ComfyUI 里存不存在
- 必填字段有没有缺、有没有多塞它不认识的字段
- 连线指向的节点和输出路数对不对
- 帧数是不是 `17n+5`
- 钉帧节点有没有接 vae、要用的图片在不在 `input` 里

预检不通过就直接报出问题，不进队列。命令行和 MCP 都走同一套检查。

## 自动质检重拍

目前仅检查列出人物的镜头中间帧。模型离线时可能跳过，最后一次自动重拍后请手动复核。

本地视觉模型可以顺手看一眼成片：该出现的人脸数对不对、外貌像不像参考照片、有没有多手多脚、有没有字幕水印。不合格就换种子重拍，最多 N 次。

```powershell
python director.py "高中教室，课间，两名男生差点打起来" -s 10 -e 5 -c actor_a,actor_b -r --retake 2
```

总控台「创作」页的 **自动质检** 下拉框是同一功能。质检一次约 5 秒，比重新渲染一条便宜得多。仍然不合格的镜头会连同样张 `qual_NN.jpg` 一起报出来，交给人工决定——本地模型的判断不做最终裁决。

## 常用操作

| 场景 | 怎么做 |
| --- | --- |
| 只想尽快看到东西 | 总控台「创作」页填一句要求，选 **10 秒 · 横屏**，点 **写分镜并出片** |
| 想一次生成 10–15 秒的长镜头 | 把 **每镜** 调到 10–12 秒，**接力长镜头** 选开 |
| 想复用指定角色 | **出场角色** 里点选角色卡，使用已获授权的参考图辅助保持外貌一致 |
| 想让片子自己被挑毛病 | **自动质检** 选「不合格重拍 1–2 次」 |

命令行同样可用，适合脚本和批量：

```powershell
python director.py "中国高中教室，下午课间，两名男生在后排差点打起来，最后突然跳起舞" -s 36 -e 12 -c actor_a,actor_b -r --agent --retake 2
python director.py --folder "D:\AI\短剧作品\20261223_190000_000001"   # 续做已有项目
```

桌面版 Tk 界面（`python drama.py`）提供同样能力，适合不想开浏览器的情况。

## 试一个 10 秒故事

> 夕阳下的空教室，一艘蓝色折纸船在桌面上自己滑动。切到窗外，它正驶过一片倒映着天空的水洼。无对白，只留风声和水声。

1. 选择 **10 秒 · 横屏**，点 **先看分镜**。检查两镜的主体、光线和动作。
2. 点 **按分镜生成 / 续做**。两个镜头串行执行，每镜 124 帧，剪辑时取前 120 帧。
3. 如果只想让纸船换个方向，改第二镜再续做。只想换随机种子则点 **重拍本镜**。

```mermaid
flowchart LR
  A[中文要求] --> B[Ollama 分镜]
  B --> C{逐镜调度}
  C --> P[提交前预检]
  P -->|锁脸| R[ReferenceToVideo]
  P -->|接力| G[AddGuide 末帧锚定]
  P -->|直连| D[ComfyUI · H3]
  P -->|可选| E[ComfyAgent]
  E --> D
  R --> D
  G --> D
  D --> F[镜头缓存]
  F --> Q{视觉质检}
  Q -->|不合格| C
  Q -->|通过| H[FFmpeg · MP4 / SRT]
```

## 快速开始

面向已有本地生成环境的用户。桌面端只用 Python 标准库，视频模型和推理环境需另备。

| 依赖 | 用途 |
| --- | --- |
| Windows + Python 3.11 或更高，含 Tk | 运行桌面界面 |
| [Ollama](https://ollama.com/) | 本机 11434，默认 qwen3.5:9b |
| [ComfyUI 便携版](https://github.com/Comfy-Org/ComfyUI/releases) | 本机 8188，使用下方 H3 模型，默认输出目录 |
| [FFmpeg](https://ffmpeg.org/) | 加入 PATH，需包含 libx264 和 AAC |
| [ComfyAgent](https://github.com/IvenKooLab/comfy-agent)（可选） | 本机 8190，转交任务到同一台 ComfyUI |

在项目目录打开 PowerShell。填上自己的 ComfyUI 便携版根目录，该目录下应有 ComfyUI 和 python_embeded 两个文件夹（本机是 `D:\AI\setup\ComfyUI_windows_portable`）。

```powershell
$env:COMFY_HOME = 'D:\AI\setup\ComfyUI_windows_portable'
$env:OLLAMA_MODEL = 'qwen3.5:9b'
python drama.py
```

不设 `COMFY_HOME` 也能跑：程序会按常见安装位置自动找，找不到再回落到项目内的同名目录。设了它就以它为准。

先用 **先看分镜** 验证 Ollama。默认尝试启动本机服务，不会自动下载模型。可选的 ComfyAgent 需自行启动并设置为本机模式，目标为 http://127.0.0.1:8188。勾选 **经 ComfyAgent** 后，提交走其本地接口，进度和成片仍从本机 ComfyUI 读取。请勿将服务暴露到公网。

### H3 模型清单

从 [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main) 获取对应权重，按照各自许可使用。目录相对 ComfyUI/models，也可用 extra_model_paths.yaml 映射。工作流见 [h3_api.json](h3_api.json)。

| 目录 | 文件 |
| --- | --- |
| diffusion_models | minimax_h3_fl2va_pruned_int8_convrot.safetensors |
| text_encoders | qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors |
| vae | minimax_h3_video_vae_int8_convrot.safetensors |
| vae | minimax_h3_audio_vae_fp32.safetensors |
| loras | minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors |

## 工作原理与边界

- **镜头复用** · 对每个镜头的完整生成参数计算摘要。复用相同任务的成片，保留旧版本。修改全局画风或角色描述会让所有镜头重新生成。
- **本镜后暂停** · 当前任务结束后再停。下次从历史项目进入，点击续做。进度文件记录 ComfyUI 任务 ID。
- **输出** · 桌面、网页和命令行共用作品目录，设置 FRAMEPILOT_OUT 可更改。每个项目包含分镜 JSON、镜头素材和 MP4。对白有独立 SRT 草稿，时间按镜头估计。
- **当前限制** · 每镜 5–15 秒（`17n+5` 帧），横屏 864×480 或竖屏 480×864。人脸靠角色卡参考图锁定，**声线**尚未锁定（同一角色在不同镜头音色会有差异），对白也不是逐字对齐。需要本地默认输出路径，不支持远端读取。
- **实测参考** · RTX 5070 Ti Laptop 12 GB，系统内存 32 GB，ComfyUI 0.49.0，PyTorch cu130。横屏 8 步单镜实测约 2–3 分钟，实际速度随硬件和负载变化。

## 用照片锁脸

分镜只写文字时，人物每镜一张脸，前后对不上。想让同一个人贯穿全片，先做角色卡。

**角色卡**存放在 ComfyAgent 的 `/api/characters`，每张卡是一条外貌锁定串（lock）外加 2–4 张本人照片（refs）。这些字段由 ComfyAgent 维护，FramePilot 只读取。

1. 在 ComfyAgent 里为每个人建卡，`lock` 写五官、发型、眼镜、脸型，`refs` 放本人照片（正面一张，左右小幅侧脸各一张，光线均匀的原始照片）。
2. 点 **载入演员表**，FramePilot 会把卡里的人和锁脸串读进来。
3. 生成时只把该镜出场角色的参考照片送进 `MiniMaxH3ReferenceToVideo`，`ref_image_size` 用 `match` 让脸型比例更贴参考。

> 参考照片在 ComfyUI 的 `input` 目录里会被复制成 `fp/<id>_<n>.jpg`，改了角色卡会自动重拷。

## 长镜头接力

一镜超过 10 秒时，模型容易丢掉上下文，前后两镜也接不上。接力模式解决后者：

- 上一镜渲染完，自动抽它**最后一帧**，作为下一镜第 0 帧的锚点（`MiniMaxH3AddGuide`，`frame_idx=0`）。
- 下一镜的提示词开头会写明「上一镜此刻状态」，让模型知道这是同一段连续时间。
- 首镜没有锚点，直接从 `ReferenceToVideo` 出图。

实测两镜接缝 PSNR 约 33–35 dB，肉眼基本看不出跳变。接力对渲染时间几乎无影响，可以放心开。

### 原照只定妆

项目里设 `"原照只定妆": true` 并开启接力后，角色卡原照只在首镜（以及新角色第一次入镜的那一镜）送进 `ref_images`。上一镜已经出场的角色不再重复喂原照：它的脸、站位和光线由上一镜末帧锚定，外貌锁定串只作为文本约束。这样后一镜的开头是上一镜的结尾，不是又摆回一次定妆照。没开接力时这项不生效。

未出场的角色从别处入镜时仍会带原照定妆；角色退场后又回来，需要重新把它放回上一镜或改成独立新场景。当前「原照只定妆」按相邻两镜的 `人物` 名单判断谁已出场。

### 帧数必须合法

H3 只接受 `17n+5` 的帧数。代码里的 `snap()` 会自动把任意秒数吸附到最近合法值：

| 时长 | 帧数 | 说明 |
| --- | --- | --- |
| 5 秒 | 124 | 默认每镜 |
| 10 秒 | 243 | 约 10.1 秒 |
| 12 秒 | 294 | 约 12.25 秒 |
| 15 秒 | 362 | 训练上限 |

## 说话人必须点名

H3 默认把台词处理成角色的内心独白——嘴不动、声音是画外音。要真的开口，提示词里必须写清是谁在说：

> 普通话对白（由 actor_a 开口说出）："哟，挺闲啊。" 画面中只有 actor_a 的嘴在动，actor_b 保持闭嘴。

分镜 JSON 里的 `说话人` 字段就是干这个的。只填说话那个人的 id，其余人会被自动补上"保持闭嘴"。

`说话人` 不在本镜 `人物` 名单里时按画外音处理：要求画面中不要出现此人，所有角色闭嘴，只留声音。

## 开发与验证

运行 `python -m unittest -v` 可离线检查画幅、帧数吸附、重拍隔离、锁脸槽位、接力链和提交前预检，无需显卡（当前 29 项通过）。核心逻辑见 [director.py](director.py)，桌面界面见 [drama.py](drama.py)，总控台见 [webui/server.py](webui/server.py)，MCP 入口见 [webui/mcp_server.py](webui/mcp_server.py)。命令行示例 `python director.py --help`，版本变化见 [CHANGELOG.md](CHANGELOG.md)。

独立项目，使用 AI 辅助开发。感谢 ComfyUI、MiniMax、Ollama、FFmpeg 和 ComfyAgent 社区。仓库只包含客户端、工作流配置和测试，不附带上游程序或模型权重。
