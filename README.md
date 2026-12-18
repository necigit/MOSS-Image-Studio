# MOSS 创作台 · MOSS-Image Studio

面向 [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image) 的**扩写主导**轻量推理与提示词创作工作台。复古 Frutiger Aero 视觉风格（Liquid Glass 玻璃质感 × 水色天空），桌面端与移动端自适应，内置自托管开源字体。

> 本仓库仅提供管线源码、前端界面、提示词工程与一份本地轻量知识库（500 条角色词条、20 条画师词条，不含预览图），**不包含任何模型权重、LoRA 文件、示例图片或 API Key**。

![界面预览](docs/images/ui-preview.jpg)

## 设计宗旨

**扩写主导，零编辑器。** 本工作台不提供任何图像编辑能力——没有蒙版、没有重绘、没有局部修补。所有"类编辑"操作（换角色、换画风、改构图、调氛围）都通过一条路径完成：**用扩写 / 改写命令修改提示词，然后重新生成**。提示词是唯一的创作界面，这也是它足够简单的原因：会说话，就会改图。

**手机遥控 PC 生图。** 在 PC 上启动服务并配置好远程访问后，可用手机浏览器编辑提示词、提交任务和查看画廊。关闭页面后，主题画册队列继续在服务器上运行。

**开箱即用。** 目录放好权重即自动识别，双击脚本启动，无需 Docker（Windows）或一条 `docker compose up`（Linux）。

## 功能展示

**纯提示词"换角色"**——同一构图与场景，仅通过扩写命令替换角色描述重新生成：

| ![角色替换对照](docs/images/character-swap-1.jpg) | ![角色替换对照](docs/images/character-swap-2.jpg) |
| --- | --- |

**区域画布**支持摆放人物、物件、场景和文字。逐张识别参考图后，模型统一扩写整个画面，本地编译器保留各区域的坐标和文字原文。

![区域画布](docs/images/region-canvas.jpg)

**主题画册**——设定必须保留 / 自由变化 / 可选元素三段主题条件，整批抽卡连续出图；离开页面队列照跑：

| 画册队列与抽卡结果 | 主题条件 |
| --- | --- |
| ![主题画册队列](docs/images/album-queue.jpg) | ![主题条件](docs/images/album-topic.jpg) |

| 美学扩写 | 风格拉取 | 梗图创作 |
| --- | --- | --- |
| ![美学扩写](docs/images/aesthetic-expand.jpg) | ![风格拉取](docs/images/style-pull.jpg) | ![梗图创作](docs/images/meme-create.jpg) |

## 版本目录

仓库内直接拆分两个可独立拉取 / 运行的版本，按你的系统二选一进入对应目录即可：

| 目录 | 适用平台 | 启动方式 | 文档 |
| --- | --- | --- | --- |
| [`moss-linux/`](moss-linux/) | Linux（Docker / 原生） | `docker compose up -d --build` 或 `./start.sh` | [moss-linux/README.md](moss-linux/README.md) |
| [`moss-windows/`](moss-windows/) | Windows（原生 Python，免 Docker） | `install_deps.bat` → `start.bat` / `start.ps1` | [moss-windows/README.md](moss-windows/README.md) |

## 核心特性

- **双入口提示词扩写 / 改写（创作的主路径）**：
  - **自定义方向（`custom`）**：在设置中写下你期望的扩写约定，模型照这套约定完成创作。
  - **指令微调（`edit`）**：按单句修改指令精准调整当前提示词。**仅改写文字**——工作台没有任何图像编辑功能，"把人物换成××""改成水墨风"这类指令的落点是提示词，再据此重新生成。
  - **扩写识图**：最多 2 张参考图（点选 / 拖拽 / 粘贴）仅供扩写模型看图提炼视觉细节，MOSS-Image 本身仍是纯文生图；参考图不会拼入成图。上游接口不支持识图时自动降级纯文本。本地参考资产库支持上传入库、按序引用、单张删除。
  - **官方联网检索开关（`🌐 联网`）**：使用 DeepSeek 官方接口时可按需开启 `deepseek_web_search` 与 `deepseek_read_url`。
- **主题画册**支持每批生成 1–20 张。在「画廊 → 新建 → 主题抽卡」设定必须保留、自由变化和可选元素，选择统一像素档位和固定或自动比例。可先预览构图计划，再整批进行 TE 编码，随后复用 DiT 逐张渲染。队列可暂停、继续和重试失败项。
- **人物与 LoRA 联动**。画册开始时读取当前权重区。用 `@01`、`@02` 指定人物动作与互动，最多挂载 3 个固定 LoRA，加速 LoRA 独立管理。预览或开始抽卡会调用配置的扩写接口，可能产生费用。
- **区域画布**支持最多 32 个区域。知识库人物可直接绑定到区域，细小元素可融入整体描述或指定位置。识图结果可复用，正式生图前可在「画布设置与预览」检查完整提示词。
- **动作与构图描述**。普通扩写、区域画布和主题画册共用肢体约束，按画面复杂度调整细节，重点描述手部动作、物体接触、重心和遮挡。
- **本地轻量知识库与分组权重区**：内置 500 条角色词条（含作品、性别、发色瞳色等筛选维度）与 20 条画师词条，默认读取各自版本根目录 `./library/`（支持 `MOSS_LIBRARY` 覆盖）。权重区按 LoRA / 人物 / 画风 / 自定义词条折叠，LoRA 强度支持 -4 到 4 负权重，本地元数据自动富化标题、底模与触发词，缩略图预览。
- **开箱即用的轻量目录约定**：
  - `models/accel_lora/` 专用 **4 步加速 LoRA** 目录（推荐 **lvladikov**：<https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA>），放入 `.safetensors` 文件即可自动识别并在界面勾选开启 4 步极速出图。
  - `models/dit/`、`models/te/`、`models/vae/`、`models/lora/` 自动扫描 `.safetensors` 权重，支持界面切换 DiT 底座及 LoRA 同名 `.txt` 扳机词 / 预览图加载。
- **TE CPU 常驻与 DiT 显存常驻可选**：支持预填充 `.pt` 缓存复用及按需释放，远程调用时把显存留给生成本身。
- **移动端自适应界面**：手机浏览器即是完整控制台，适合"PC 出算力、手机出想法"的使用方式。

## 快速开始（Windows）

1. 双击运行 `moss-windows/install_deps.bat`（自动创建 `.venv` 并安装 PyTorch CUDA 与依赖；RTX 50 系列可将 `cu124` 替换为 `cu128`）。
2. 按 [moss-windows/models/README.md](moss-windows/models/README.md) 将自行获取的 DiT / TE / VAE 权重放入 `models\` 对应子目录。
3. 双击 `start.bat`，浏览器访问 `http://127.0.0.1:8804`。已有英文提示词即可直接生图；要用扩写 / 改写，在「设置」里填写 DeepSeek / OpenAI 兼容 API 的地址、模型和 Key（仅保存在本地 `data\config.json`）。

Linux 版详见 [moss-linux/README.md](moss-linux/README.md)。服务默认只向本机开放：局域网 / 远程使用请通过 SSH 端口转发或反向代理（含认证）访问，应用接口本身没有用户登录。

## 为什么是 MOSS-Image

真心话：好用才做的。[MOSS-Image](https://github.com/OpenMOSS/MOSS-Image) 的底子相当能打——

- **开箱即美的画面美学**：不堆负面提示词、不折腾采样参数，默认出图就有扎实的光影和构图，省下的调参时间正好用来写想法。
- **听得懂"人话"的文本编码器**：对长段自然语言描述的跟随度很高，扩写出来的成段提示词能被完整消化，这正是"扩写主导"工作流能成立的前提——模型接得住，工作台才敢只做提示词。
- **对 LoRA 生态友好**：角色 / 画风 LoRA 即放即用，配合同名扳机词自动拼接；4 步蒸馏加速 LoRA 更是把出图压到秒级，手机上连点几张的体验全靠它兜底。
- **轻量可常驻**：TE 可以留在 CPU、DiT 常驻显存按需调度，一张消费级显卡就能长期在线，随时响应手机那头的召唤。

感谢 OpenMOSS 的高质量开源。本工作台只是站在它肩膀上，把"想清楚 → 说出来 → 出好图"这条路径铺得更平。

## 使用说明

[启动、知识库与 LoRA 入库、旧画廊迁移](使用说明.md)

## 致谢与开源许可

- **MOSS-Image 推理核心与节点**：来自 [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image)（Apache-2.0）。
- **4 步蒸馏加速 LoRA（推荐）**：来自 [lvladikov/MOSS-SFT-Distill-4step-LoRA](https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA)。
- **ComfyUI 运行时组件快照**：位于 `pipeline/vendor/ComfyUI`（GPL-3.0）。
