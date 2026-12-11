# 4 步加速 LoRA 目录（`models/accel_lora/`）

本目录用于存放 MOSS-Image 的 **4 步蒸馏加速 LoRA** 权重文件。

## 推荐权重

推荐使用 **lvladikov** 训练并开源的 4 步加速 LoRA：

- **项目地址**：https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA

## 使用方法

1. 从上方 Hugging Face 页面下载兼容的 `.safetensors` 权重文件。
2. 直接放入本目录 `models/accel_lora/` 下（无需修改 `config.json` 路径，服务端会自动扫描本目录内的首个 `.safetensors` 文件）。
3. 启动 MOSS 创作台后，在采样参数中勾选 **「加速 LoRA · SFT 4 步」**，系统将自动切换为 4 步采样（CFG 1、定制 sigmas）完成快速出图。
