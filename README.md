# MOSS 创作台 · MOSS-Image Studio

在浏览器里用 [MOSS-Image](https://github.com/OpenMOSS/MOSS-Image) 画图。你可以从一段英文提示词开始，也可以选好角色、写一句故事，再把喜欢的场景做成一本主题画册。

**[安装与升级](INSTALL.md)**　·　[Windows](moss-windows/README.md)　·　[Linux / Docker](moss-linux/README.md)　·　[使用说明](使用说明.md)　·　[扩写与渲染](docs/扩写与渲染.md)

<picture>
  <source media="(max-width: 600px)" srcset="docs/images/mobile-preview.jpg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/ui-dark.jpg">
  <img src="docs/images/ui-preview.jpg" alt="从画册载入的红帆船实测图。桌面左侧写提示词，右侧预览，下方可改比例、像素档位和种子。">
</picture>

**本地出图无需 API 密钥。** 选择 Windows 或 Linux 版，自备 DiT、文本编码器和 VAE。两个版本都不附带任何模型权重或 API 密钥。内置 MOSS Torch v1.3 和 ComfyUI 兼容组件，无需另开 ComfyUI 服务。电脑负责生成，手机也能[改词、看图和翻画册](docs/images/mobile-preview.jpg)。

<details>
<summary>试画上面的红帆船</summary>

把这段英文粘贴到「画面描述」，选择 `1:1` 和 `1M`，直接点「生成画面」。

> A red wooden sailing boat with one cream sail rests on a clear turquoise lake beneath snowy alpine peaks. A pine tree on the left, golden reflections on the ripples at dusk. Bright gouache travel poster, clean shapes, empty landscape, no writing.

截图使用 Windows 版、SFT BF16 底模、匹配的四步加速 LoRA 和种子 `13829`。没有加速 LoRA 时，关闭加速并使用默认采样参数即可，画面会有差异。想换一种构图，点像素档位旁的骰子恢复随机种子。

</details>

## 写一句故事，让角色入场

在「知识库」搜「孤独摇滚」，依次选中后藤一里和山田凉。把角色卡左上角的编号写进草稿，就能说明谁在做什么。

![按作品搜索，后藤一里标为 01，山田凉标为 02](docs/images/character-selection.jpg)

> 演出结束，观众已经走光了。`@01` 蹲在舞台边找掉落的拨片，`@02` 站在她身后，手里正捏着那枚拨片。

「画面描述」旁的开关决定在哪里扩写。首次使用默认选中「在线 API」，浏览器会记住你的选择。

- **离线 TE** 复用本机的文本编码器，支持定向扩写、指令微调和人物编号。选择精简、标准或详细即可试用。需要有文本输出层的兼容 INT8 TE 和至少 11 GiB 空闲显存。[查看要求与限制](docs/扩写与渲染.md#离线-te)
- **在线 API** 在「设置」中配置接口后使用。扩写、识图和主题规划会把相关文字、选用的知识条目或参考图发给所选服务，可能计费。关闭「联网」只关闭额外检索。

**区域画布和主题抽卡都在测试中。** 建议先校验画布里的区域，或预览一小批构图，再开始生成。

把这句话填进「画面描述」，选「自定义方向」再点「定向扩写」。检查英文稿，确认拨片在谁手里，再点「生成画面」。

| 想做什么 | 选择 | 可以这样写 |
| --- | --- | --- |
| 换词或换人物 | 本地替换 | 选中 yellow 换成 blue，预览后确认。无需扩写接口。 |
| 给画面定下基调 | 自定义方向 | 小型地下演出厅，暖黄工作灯，地板上留着胶带印。 |
| 只改现有稿件的一处 | 指令微调 | 保留机位和人物动作，把门上的字改成「本日終演」。 |

选人不会改写草稿，人物条件可以在「权重区」查看。两版各有 **3,757 位角色**，最多同时选 20 位。想带上服饰和发型标签，可以打开「全量 Tag」。想核对最终文本，点「预览实际送模提示词」。

<details>
<summary>换角色时，怎样保留相近的构图？</summary>

在「指令微调」里明确要留下的画面元素，例如「换成新选中的角色，保留俯拍机位、闭眼的神情和水面上的花瓣」。下面两张示例沿用了相近的构图。微调会改写提示词，生成时仍会重绘整张图。

| 原角色 | 换角后 |
| --- | --- |
| ![俯拍，棕发少女闭眼躺在花瓣和星光倒影之间](docs/images/character-swap-1.jpg) | ![相近机位下的银发精灵，周围保留花瓣和星光倒影](docs/images/character-swap-2.jpg) |

</details>

## 在画布上给拨片留个位置 · 区域画布（测试中）

**手写画布可以直接在本地出图。** 本地文本编码器（TE）负责把最终描述编码给生图模型。逐张识图、整体扩写和整体微调需要配置 API，详见[区域画布的离线用法](docs/扩写与渲染.md#区域画布的离线用法)。

打开「区域画布」，点「放入未使用人物」。把一里的框拖到舞台左下方，让凉站在右侧。整体描述只写共用的环境和灯光，比如「地下演出厅，暖黄工作灯，地板上留着胶带印」。

![区域画布中的人物、门牌和拨片。勾选指定位置后，可以单独移动红色拨片的框。](docs/images/region-canvas.jpg)

- **拨片**　点「＋ 通用元素」，写清它的颜色和归属。想让它落在具体位置，勾选「指定位置」再拖动小框。
- **门牌**　点「＋ 文字」，把「本日終演」放进文字原文，另写「黑底白字，横排」。程序保留原文，实际字形取决于模型。
- **参考图**　可按区域添加，点「逐张识图」后再点「整体扩写」。参考图提供特征，区域框提供位置。一次最多放 32 个区域，最后统一扩写整幅画面。

## 把一场演出做成一本画册 · 主题抽卡（测试中）

打开「画廊 → ＋ 新建 → 主题抽卡」，在[主题条件](docs/images/album-topic.jpg)里把不想丢掉的细节和允许变化的部分分开写。画册沿用选中的人物和 LoRA，每张图可以重新安排构图。

- **必须保留**　`@01` 和 `@02`，同一间演出厅，一枚红色拨片。
- **自由变化**　找拨片、递还拨片、收拾琴盒。试试从观众席看舞台，或贴近地面拍手部。
- **可选元素**　卷起的线缆、半瓶汽水、门缝里透进的晨光。

本批扩写默认跟随主页，也可单独选「离线 TE」或「在线 API」。预览或开始后，本批沿用当时的选择。离线失败会暂停，继续时仍用 TE。

保存主题后，先点「预览计划」看镜头安排，再点「开始抽卡」。每批 **1–20 张**，像素档位统一，自动构图可以横竖混排。只要服务仍在运行，关掉网页后队列也会继续。

![主题画册的本轮要求、像素档位、自动构图、张数和预览计划](docs/images/album-queue.jpg)

## 连续出图时，哪些工作可以复用？

**MOSS Torch v1.3** 在生成前检查模型、采样器和运行环境。默认 `auto` 会为支持的任务选择独立引擎，其他任务可走内置的 ComfyUI 兼容引擎。

- **只换种子**　提示词和编码条件相同时，命中缓存就能跳过文本编码。
- **改提示词**　单图开启 DiT 常驻后，显存允许时可保留绘图模型，重新编码新文本。显存不足时会先释放模型。
- **跑主题画册**　先集中编码整批提示词，再逐张渲染。每批最多挂载 10 个普通 LoRA，四步加速 LoRA 单独管理。

<details>
<summary>查看一次 1024 × 1024 实测与测试条件</summary>

Linux 开源版，RTX 5060 Ti，SFT INT8 ConvRot，INT8 文本编码器，四步加速，固定种子 `13829`。同一进程按下表顺序运行，记录提交生成到返回结果的耗时，不含外部扩写。

| 操作 | 耗时 |
| --- | ---: |
| 首次加载并生成红帆船 | 18.48 秒 |
| 在原文末尾添加 `Blue clouds.`，保留 DiT | 4.61 秒 |
| 切回原文，命中文本编码缓存 | 2.65 秒 |

第三张与首张的像素一致。以上是一次运行记录，显存余量、权重格式、图像尺寸和采样设置都会影响耗时。

</details>

## 使用与维护

- [安装、升级及首张图排错](INSTALL.md) · [模型目录](moss-linux/models/README.md) · [四步加速 LoRA](moss-linux/models/accel_lora/README.md)
- 在「权重区 → 补全信息」离线读取本地 LoRA 的底模和触发词，无需额外密钥。普通 LoRA 的强度可在 −4 到 4 之间调整。
- [人物图鉴维护](moss-linux/library/README.md) · [本地 LoRA 入库](使用说明.md#lora-入库) · [画册管理与旧画廊迁移](使用说明.md#输出识图输入与旧画廊)
- 服务默认仅向本机开放。手机或远程访问请使用受保护的连接。应用没有内置用户登录，请勿直接暴露到公网。

## 致谢与许可

- [OpenMOSS/MOSS-Image](https://github.com/OpenMOSS/MOSS-Image) 提供模型和原始推理实现。[MOSS Torch](moss-linux/runtime/moss_torch/) 中改编的代码保留 [Apache-2.0 许可](moss-linux/runtime/moss_torch/LICENSE)。
- [ComfyUI](moss-linux/pipeline/vendor/ComfyUI/) 提供兼容运行组件，采用 GPL-3.0 许可。
- [lvladikov/MOSS-SFT-Distill-4step-LoRA](https://huggingface.co/lvladikov/MOSS-SFT-Distill-4step-LoRA) 提供 SFT 四步加速权重。
