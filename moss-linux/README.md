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

## 人物与权重区

权重区按 LoRA、人物、画风和自定义词条折叠显示。画师和风格归入画风。分组不改变原始词条顺序。每个工作簇最多选择 20 位人物，所有词条合计最多 64 项。

在知识库选人后，到区域画布点「放入未使用人物」，也可以逐框指定人物。已有框保持原位。没有参考图时显示知识库头像，头像只用于定位。关系栏用 @01、@02 指代已放入的人物。取消选择会解除绑定并保留框和描述，编号可复用。如提示人物关系已变更，删除旧引用并重新选择。切换人物后请检查已写入描述的旧外貌。

画布最多 32 个区域，包含文字和通用元素。绑定人物可以直接生成，整体扩写只引用参与画布的人物，人物资料随对应框发送。人数上限不代表实际出图能稳定还原所有人物。

## 区域画布

在生图页切换到「区域画布」。先写整体光影、氛围和色调，再按需补充主体之间的关系。手机上点区域标签即可编辑，收起面板后拖动框调整构图。

- 用「＋图片」一次添加多张参考图，每张默认建一个人物框。可切换类型，也可给现有区域单独选图。图片保存在资产库，画布只显示缩略图。
- 用「＋通用元素」保留小细节，例如“一根白羽毛，羽尖沾着蓝墨水”。默认并入整体描述。需要落在帽檐上时，勾选「指定位置」，把框移到帽檐，再写清接触关系。
- 点「整体扩写」即可自动逐张识图，再用一次文本请求协调全图。坐标、原文字样和区域类型由本地保留。可先点「逐张识图」检查观察结果，失败时重试或勾选「跳过识图」。
- 自定义方向从原始输入重新组织画面。指令微调参考上一版结果。联网只用于整体扩写，需要支持联网的 DeepSeek 接口。识图按参考资产、类型、识图规则和接口模型复用，移动框无需重新识图。
- 原始描述、识图结果、扩写结果分别保存。「使用扩写结果」决定预览和生成使用哪一版。原稿变更后可重新扩写或取消勾选。切换人物请检查原有描述。旧画布首次使用新流程时需要重新提取图片事实。
- 「画布设置与预览」可检查编译结果。生成时 MOSS 读取描述和位置，参考图不会拼入成图。小元素的实际呈现取决于模型。

## 致谢

- [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image)（Apache-2.0）
- 4 步加速 LoRA 推荐：<https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA>
- `pipeline/vendor/ComfyUI`（GPL-3.0）

[知识库与 LoRA 入库、输出位置和旧画廊迁移](../使用说明.md)

### 离线补全 LoRA 信息

在「权重区 → 补全信息」扫描本地库，无需密钥或联网。优先使用 models/lora，目录不存在时兼容 models/loras/MOSS 的分类子目录。读取同名 .coral.json 和 Safetensors 文件头（上限 4 MiB），按名称、相对路径或底模搜索，展开条目查看触发词。新增文件或修改元数据后点「重新补全」。

同名 .txt 优先，包括手动留空的文件。没有 TXT 时，扫描到的明确触发词会参与生成。不会从训练标签猜词。索引和回收站记录存放在 MOSS_DATA 下的 _system/lora-index.json，不写入模型目录。

权重区 × 仅移除当前选择。展开补全列表中的条目并确认「移到回收站」会在此管线内按相对路径停用模型，可在回收站展开条目恢复。此操作保留磁盘文件，不释放空间。旧工作簇如果仍引用已停用的模型，请先恢复或移除该项。
