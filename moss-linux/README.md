# MOSS 创作台 · Linux 独立版

> 本目录为可直接独立运行/开源分发的 **Linux 完整版**，包含 Docker Compose 部署与 Linux 原生启动脚本，**不含任何模型权重、LoRA 或 API Key**。

## 1. 准备权重

按 [models/README.md](models/README.md) 将自行获取的 MOSS-Image 权重放入 `models/` 对应子目录：
- `models/dit/`：MOSS-Image DiT 权重
- `models/te/`：Text Encoder 权重
- `models/vae/`：VAE 权重
- `models/accel_lora/`（推荐）：4 步加速 LoRA（推荐 **lvladikov**：<https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA>，详见 [models/accel_lora/README.md](models/accel_lora/README.md)）
- `models/lora/`（可选）：常规 LoRA 及同名 `.txt` 扳机词 / 预览图

内置轻量知识库位于 `./library/`（角色与画师各最后更新 20 条索引，不含预览图）。

## 2. 方式一：Docker Compose（推荐）

```bash
docker compose up -d --build
```

> 如需适配更新 CUDA / Blackwell 架构的基础镜像，可在构建时指定：
> ```bash
> docker compose build --build-arg BASE_IMAGE=<your-cuda-pytorch-image>
> docker compose up -d
> ```

## 3. 方式二：Linux 原生 Python 启动

```bash
python3 -m venv .venv
source .venv/bin/activate
# 先按本机 CUDA 版本安装 PyTorch，再安装依赖：
pip install -r requirements.txt
chmod +x start.sh
./start.sh
```

启动后浏览器访问 `http://127.0.0.1:8804`，在右上角 **设置** 按需填写 DeepSeek / OpenAI 兼容 API Key（仅存于服务端配置；已有英文提示词亦可直接生图）。

## 致谢

- [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image)（Apache-2.0）
- 4 步加速 LoRA 推荐：<https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA>
- `pipeline/vendor/ComfyUI`（GPL-3.0）

[知识库与 LoRA 入库、输出位置和旧画廊迁移](../使用说明.md)

### 离线补全 LoRA 信息

在「权重区 → 补全信息」扫描本地库，无需密钥或联网。优先使用 models/lora，目录不存在时兼容 models/loras/MOSS 的分类子目录。读取同名 .coral.json 和 Safetensors 文件头（上限 4 MiB），按名称、相对路径或底模搜索，展开条目查看触发词。新增文件或修改元数据后点「重新补全」。

同名 .txt 优先，包括手动留空的文件。没有 TXT 时，扫描到的明确触发词会参与生成。不会从训练标签猜词。索引和回收站记录存放在 MOSS_DATA 下的 _system/lora-index.json，不写入模型目录。

权重区 × 仅移除当前选择。展开补全列表中的条目并确认「移到回收站」会在此管线内按相对路径停用模型，可在回收站展开条目恢复。此操作保留磁盘文件，不释放空间。旧工作簇如果仍引用已停用的模型，请先恢复或移除该项。
