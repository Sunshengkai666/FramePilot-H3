![FramePilot H3](banner.svg)

# FramePilot H3 · AI 短剧导演

**用一句中文生成分镜，逐镜送进 ComfyUI，最后在本地拼出一条短片。** 可以先审剧本，也可以直接生成。改动一个镜头，只重拍那一段。

Local-first short film tool for Windows. Plan shots with Ollama, render with MiniMax H3 via ComfyUI or ComfyAgent, and cut with FFmpeg.

![Python](https://img.shields.io/badge/Python-3.11%2B-186e70) ![Windows](https://img.shields.io/badge/platform-Windows-19394b) ![Status](https://img.shields.io/badge/status-early%20preview-d69450)

## 试一个 10 秒故事

> 夕阳下的空教室，一艘蓝色折纸船在桌面上自己滑动。切到窗外，它正驶过一片倒映着天空的水洼。无对白，只留风声和水声。

1. 选择 **10 秒 · 横屏**，点 **先看分镜**。检查两镜的主体、光线和动作。
2. 点 **按分镜生成 / 续做**。两个镜头串行执行，每镜 124 帧，剪辑时取前 120 帧。
3. 如果只想让纸船换个方向，改第二镜再续做。只想换随机种子则点 **重拍本镜**。

```mermaid
flowchart LR
  A[中文要求] --> B[Ollama 分镜]
  B --> C{逐镜调度}
  C -->|直连| D[ComfyUI · H3]
  C -->|可选| E[ComfyAgent]
  E --> D
  D --> F[镜头缓存]
  F --> G[FFmpeg · MP4 / SRT]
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

在项目目录打开 PowerShell。将第一行换成自己的 ComfyUI 便携版根目录，该目录下应有 ComfyUI 和 python_embeded 两个文件夹。

```powershell
$env:COMFY_HOME = 'E:\Tools\ComfyUI_windows_portable'
$env:OLLAMA_MODEL = 'qwen3.5:9b'
python drama.py
```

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
- **输出** · 默认写入用户视频目录下的 FramePilot，可设置 FRAMEPILOT_OUT。每个项目包含分镜 JSON、镜头素材和 MP4。对白有独立 SRT 草稿，时间按镜头估计。
- **当前限制** · 5 至 60 秒的预设时长，固定每镜 5 秒，横屏 864×480 或竖屏 480×864。尚未锁定跨镜人脸、声线或逐字对白。需要本地默认输出路径，不支持远端读取。
- **实测参考** · RTX 5070 Ti Laptop 12 GB，系统内存 32 GB，ComfyUI 0.49.0，PyTorch cu130。横屏 8 步单镜实测约 2–3 分钟，实际速度随硬件和负载变化。

## 开发与验证

运行 `python -m unittest -v` 可离线检查画幅、重拍隔离和两条提交路径，无需显卡。核心逻辑见 [director.py](director.py)，桌面界面见 [drama.py](drama.py)。

独立项目，使用 AI 辅助开发。感谢 ComfyUI、MiniMax、Ollama、FFmpeg 和 ComfyAgent 社区。仓库只包含客户端、工作流配置和测试，不附带上游程序或模型权重。
