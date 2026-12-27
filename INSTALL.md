# MOSS 安装指南

首次安装需要联网下载依赖。模型放好后，用英文提示词就能在本机出图。只有使用扩写、识图等接口功能时，才需要在网页设置中填写对应的 API 密钥。

| 使用环境 | 进入目录 | 操作 |
| --- | --- | --- |
| Windows | `moss-windows` | [安装并启动](#windows) |
| Linux，已有 Docker 和 NVIDIA 容器环境 | `moss-linux` | [用 Compose 启动](#linux-docker) |
| Linux，使用本机 Python | `moss-linux` | [创建虚拟环境](#linux-python) |

## 先准备模型

1. 选定上表中的一个目录，保留完整目录结构。打开终端，进入该目录，运行 `nvidia-smi` 确认系统能识别显卡。
2. 将配套的 `.safetensors` 文件放入对应的文件夹。建议第一次每类只放一个，保留下载时的文件名。权重需自行获取，可参考 [MOSS-Image 项目](https://github.com/OpenMOSS/MOSS-Image)。
3. 先关闭四步加速，验证基础出图后再添加 LoRA。

| 文件夹 | 放什么 | 何时需要 |
| --- | --- | --- |
| `models/dit/` | MOSS-Image 主模型，选择 Base 或 SFT | 必需 |
| `models/te/` | 配套文本编码器 | 必需 |
| `models/vae/` | 配套 VAE | 必需 |
| `models/accel_lora/` | 与底模系列匹配的四步加速 LoRA | 开启加速时 |
| `models/lora/` | 人物、画风等普通 LoRA | 可选 |

已有模型库可在原生启动前设置 `MOSS_MODELS` 指向含上述子目录的根目录。Docker 用户可把 Compose 文件中 `/models` 对应的宿主机目录改为自己的模型库，保留只读挂载。

## Windows

准备 64 位 Python，以下手动命令以 Python 3.11 为例。打开 `moss-windows` 文件夹，在地址栏输入 `cmd` 并回车。两种方式选一种。

**使用现成脚本**　如果使用 CUDA 12.4 版 PyTorch，双击 `install_deps.bat`。脚本会创建 `.venv` 并安装依赖。安装成功后双击 `start.bat`。

**单独选择 PyTorch**　例如 RTX 50 系列，可在驱动支持时选用 [CUDA 12.8 对应的 PyTorch 软件包](https://pytorch.org/get-started/previous-versions/)。在刚打开的命令提示符中运行下面的命令，完成后直接使用 `start.bat`。

```bat
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
start.bat
```

最后的检查应显示 `True`。其他驱动组合可按 [PyTorch 安装选择器](https://pytorch.org/get-started/locally/) 替换上面的 PyTorch 安装命令。后续启动只需要运行 `start.bat`。如果之前设置过 `PYTHON_EXE`，启动脚本会优先使用它。

<a id="linux-docker"></a>
## Linux · Docker Compose

先准备 Docker、Compose 和 [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)。在 `moss-linux` 目录执行以下命令。

```bash
docker compose config --quiet
docker compose up -d --build
docker compose logs --tail=50 moss
```

默认基础镜像使用 CUDA 12.4。若显卡需要其他版本，先将 `BASE_IMAGE` 指定为已确认兼容的 PyTorch CUDA 镜像，再运行 `docker compose build --build-arg BASE_IMAGE="$BASE_IMAGE"` 和 `docker compose up -d`。可用 `docker compose exec moss nvidia-smi` 检查容器里的显卡。停止服务用 `docker compose stop`。

<a id="linux-python"></a>
## Linux · 原生 Python

在 `moss-linux` 目录创建独立环境。这里同样以 CUDA 12.8 版 PyTorch 为例，按本机环境选择对应的软件包。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
bash start.sh
```

检查应显示 `True`。以后在该目录运行 `bash start.sh` 即可。脚本会优先选择 `PYTHON_BIN` 指定的解释器，其次使用 `.venv`。

## 验证第一张图

1. 保持启动窗口或容器运行，在服务所在电脑打开 [模型检查](http://127.0.0.1:8804/api/health)。`ok` 应为 `true`，`missing` 应为 `[]`。这一步检查文件是否就位，实际加载要到第一次生成时完成。
2. 打开 [MOSS 创作台](http://127.0.0.1:8804/)，选 `1:1` 和 `1M`，用默认采样参数，直接输入下面的英文并点「生成画面」。

   > A red sailboat on a turquoise lake, snowy peaks in the distance, soft evening light.

3. 首次加载模型需要等待。出图后再打开模型检查页面。如果开启了 DiT 常驻，`render.backend` 显示 `torch` 表示使用 MOSS Torch，`comfy` 表示使用兼容引擎。未常驻时可查看相应的 `data/_system/jobs/` 任务 JSON 中的 `backend` 和 `fallback_reason`。

## 升级与排错

- **从旧版升级**　先停服务，备份 `data/`、`input/`、`output/` 和自行修改的模型库、图鉴。更新代码后，原生安装用原来的虚拟环境重新执行 `python -m pip install -r requirements.txt`，Docker 安装重新执行 `docker compose up -d --build`。已有设置会保留。
- **看到缺少模型**　按 `missing` 中的名称检查模型目录。如果只缺 `accel_lora`，可先关掉四步加速。容器内的路径以 `/models` 开头。
- **仍在使用兼容引擎**　检查是否开启了「TE 常驻 CPU 内存」。想使用新引擎，可关闭该项，使用支持的 INT8 文本编码器、匹配的底模和 Euler 采样器。若需暂时回到原引擎，可在启动前设置 `MOSS_ENGINE=comfy`。具体方法见 [Windows 说明](moss-windows/README.md) 或 [Linux 说明](moss-linux/README.md)。
- **分享故障信息**　只分享错误摘要，先遮住个人路径、提示词和凭据。不要上传 `data/config.json`、完整任务文件或整个数据目录。
