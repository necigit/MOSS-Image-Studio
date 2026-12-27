# MOSS 创作台 · MOSS-Image Studio

想画一张「初音和灵梦在便利店门口躲雨」？先在人物图鉴里选中她们，再写一句话就能开始。

> 初音抱着两袋刚买的零食，灵梦站在雨棚边，伸出一只手试探雨有没有停。隔着湿漉漉的玻璃，能看见店员正在关灯。

这是一套给 [MOSS-Image](https://github.com/OpenMOSS/MOSS-Image) 用的本地生图工作台。电脑负责跑图，手机也能写提示词、排任务、翻画册。

[首次安装与升级](INSTALL.md) · [Windows 说明](moss-windows/README.md) · [Linux 说明](moss-linux/README.md) · [使用说明](使用说明.md)

![界面预览](docs/images/ui-preview.jpg)

## 先选人，再写戏

| <img src="moss-linux/library/characters/catalog/378d419f851b9d1f7ca514dc.webp" alt="初音未来的图鉴头像" width="96"> | <img src="moss-linux/library/characters/catalog/807dfb09acd1538366201891.webp" alt="博丽灵梦的图鉴头像" width="96"> |
|:---:|:---:|
| 初音未来 · VOCALOID | 博丽灵梦 · 东方 Project |

**人物知识库的头像已补齐。** Windows 和 Linux 各自收录 3,757 位人物和 3,757 张预览图。搜中文名、英文名或作品名都可以。选完人，输入框仍然是你的草稿，人物条件在后台合并。

| 想试试 | 在创作台里这样做 |
| --- | --- |
| 给两人换上雨衣 | 保持「全量 Tag」关闭，只带英文名和英文作品名，衣服由你描述 |
| 找回熟悉的发型和配饰 | 打开「全量 Tag」，把人物库里的全部标签也带上 |
| 让灵梦站到画面右侧 | 打开「区域画布」，把她绑定到右侧的框 |
| 试试雨停后的下一幕 | 在「指令微调」里写“雨刚停，两人绕过水坑往车站走，保留便利店的灯光” |

想知道最终送进模型的提示词长什么样？打开「权重区」，点「预览实际送模提示词」。

## 一句话交给画面导演

假设权重区里的初音是 @01，灵梦是 @02。在「画面描述」里写下这个瞬间，选「画面导演」，点「导演扩写」。

> 乡间车站的末班车快到了。左边的 @01 认出了右边的 @02，把伞往她那边倾了倾。

想让两人靠近一点，可以在补充要求里写「半身中景，雨幕偏蓝，暖色站灯透过伞面」。导演会把景别放在英文提示词开头，再安排动作、遮挡和光影。展开「构图要点」看看这次用了什么建议，满意后再点「生成画面」。

[三种扩写方式怎么选](docs/扩写与渲染.md) · [人物知识库和补图说明](使用说明.md#在图鉴里找人)

## 从一张图到一册图

**换角色**时，可以在「指令微调」里说明哪些细节要保留。创作台会先改写提示词，再生成新图。下面两张沿用了相近的构图。

| ![角色替换对照](docs/images/character-swap-1.jpg) | ![角色替换对照](docs/images/character-swap-2.jpg) |
| --- | --- |

**区域画布**支持摆放人物、物件、场景和文字。逐张识别参考图后，模型统一扩写整个画面，本地编译器保留各区域的坐标和文字原文。

![区域画布](docs/images/region-canvas.jpg)

**主题画册**适合试一组连贯的画面。把两位主角和便利店放进「必须保留」，让动作和镜头自由变化，再把“路过的猫”放进可选项。关掉网页，服务器上的队列仍会继续。

| 画册队列与抽卡结果 | 主题条件 |
| --- | --- |
| ![主题画册队列](docs/images/album-queue.jpg) | ![主题条件](docs/images/album-topic.jpg) |

| 美学扩写 | 风格拉取 | 梗图创作 |
| --- | --- | --- |
| ![美学扩写](docs/images/aesthetic-expand.jpg) | ![风格拉取](docs/images/style-pull.jpg) | ![梗图创作](docs/images/meme-create.jpg) |

## 版本目录

两个版本都带完整的人物图鉴，选一个就能用。模型权重、LoRA 和扩写接口密钥需要自行准备。

| 目录 | 适用平台 | 启动方式 | 文档 |
| --- | --- | --- | --- |
| [`moss-linux/`](moss-linux/) | Linux（Docker / 原生） | `docker compose up -d --build` 或 `bash start.sh` | [moss-linux/README.md](moss-linux/README.md) |
| [`moss-windows/`](moss-windows/) | Windows（原生 Python，免 Docker） | `install_deps.bat` → `start.bat` / `start.ps1` | [moss-windows/README.md](moss-windows/README.md) |

## 常用功能

- **参考图**。可以拖入或粘贴最多两张图，让支持识图的扩写模型提取细节。参考图用于写提示词，人物图鉴里的缩略图只用于认人。
- **区域画布**。最多放 32 个区域，一根羽毛、一个齿轮也可以单独定位。参考图逐张识别，整个画面统一扩写。
- **主题抽卡**。每批 1～20 张。例如让 `@01` 把伞递给 `@02`，编号以权重区为准。最多选 10 个固定 LoRA，加速 LoRA 单独管理。预览构图和开始抽卡会调用扩写接口，可能产生费用。
- **自定义方向**。把常用的镜头、色调和叙述偏好写进设置，之后就不用每次重写。使用支持联网的 DeepSeek 接口时，可按需打开检索。
- **LoRA 信息补全**可以在「权重区 → 补全信息」离线扫描本地权重，查看底模和触发词，无需额外密钥。
- **本地模型**。四步加速权重放进 `models/accel_lora/`，普通 LoRA 放进 `models/lora/`，强度可在 -4 到 4 之间调整。TE 和 DiT 可按需常驻。

## 快速开始（Windows）

1. 双击运行 `moss-windows/install_deps.bat`（默认安装 CUDA 12.4 版 PyTorch）。如需 CUDA 12.8，请按[手动安装步骤](INSTALL.md#windows)操作。
2. 按 [moss-windows/models/README.md](moss-windows/models/README.md) 将自行获取的 DiT / TE / VAE 权重放入 `models\` 对应子目录。
3. 双击 `start.bat`，浏览器访问 `http://127.0.0.1:8804`。已有英文提示词即可直接生图；要用扩写 / 改写，在「设置」里填写 DeepSeek / OpenAI 兼容 API 的地址、模型和 Key（仅保存在本地 `data\config.json`）。

Linux 版详见 [moss-linux/README.md](moss-linux/README.md)。服务默认只向本机开放：局域网 / 远程使用请通过 SSH 端口转发或反向代理（含认证）访问，应用接口本身没有用户登录。

## 图鉴和本地数据

两端的 `library/` 都能独立使用。3,757 张人物头像均为生成图，方便在搜索结果里快速辨认角色。认人时请以名字和作品为准，生成图的服饰和细节可能有偏差。

想自己加人、换图或接入其他库，可以看 [图鉴维护说明](moss-linux/library/README.md)。自定义内容建议放进单独的目录，通过 `MOSS_LIBRARY` 指定，更新仓库时更方便。

## 使用说明

[启动、知识库与 LoRA 入库、旧画廊迁移](使用说明.md)

## 致谢与开源许可

- **MOSS-Image 推理核心与节点**：来自 [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image)（Apache-2.0）。
- **4 步蒸馏加速 LoRA（推荐）**：来自 [lvladikov/MOSS-SFT-Distill-4step-LoRA](https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA)。
- **ComfyUI 运行时组件快照**：位于 `pipeline/vendor/ComfyUI`（GPL-3.0）。
