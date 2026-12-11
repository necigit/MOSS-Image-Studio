# 模型权重目录说明

本开源仓库不包含任何模型或 LoRA 权重文件。请自行准备 MOSS-Image 对应权重，并按以下子目录放入 `.safetensors` 文件（服务端会自动扫描各子目录，也可在界面的 `设置 → 底座模型 · DiT` 中切换底座）：

```text
models/
├── dit/          # MOSS-Image 主模型 DiT 权重
├── te/           # 文本编码器 Text Encoder 权重
├── vae/          # 配套 VAE 解码器权重
├── accel_lora/   # 4 步加速 LoRA 专用目录（推荐：https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA）
└── lora/         # 日常 LoRA（支持子目录；可选同目录同名 .txt 扳机词与 .png/.jpg/.webp 预览图）
```

## 4 步加速 LoRA 说明

- 默认指向仓库内的 `models/accel_lora/` 文件夹（见 `config.example.json` 中 `"accel_lora": "accel_lora"`）。
- 推荐放入 **lvladikov** 发布的 4 步加速 LoRA：<https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA>，详细说明见 [models/accel_lora/README.md](accel_lora/README.md)。
