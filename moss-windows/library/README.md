# 本地轻量知识库

默认提供 500 条角色词条和 20 条画师词条，只包含可检索的文字。角色可按性别和作品筛选，也可以输入角色名、作品名或外观关键词。

角色索引为 `characters_index.json`，包含东方 Project 120 人、动画 180 人、VOCALOID 20 人，以及原神、蔚蓝档案、崩坏：星穹铁道、明日方舟、鸣潮、绝区零各 30 人。画师索引为 `artists_index.json`。

默认的 `thumb` 为空，界面会显示文字占位。若需添加自有缩略图，请将图片保存到 `characters/` 或 `artists/`，在对应词条的 `thumb` 里填写相对路径，例如 `characters/example.webp`。支持 WebP、PNG 与 JPEG。

## 路径覆盖

默认由 `pipeline/knowledge.py` 直接读取仓库根目录下的 `./library`。如需挂载外部完整知识库，可设置环境变量 `MOSS_LIBRARY=/path/to/your/library`。
