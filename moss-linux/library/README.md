# 本地轻量化知识库说明

本目录随开源仓库内置一份**最轻量示例知识库**（分别取角色与画师索引最后更新的 20 条记录），不含受版权保护的第三方预览图片（`"thumb"` 已清空为 `""`，前端将以首字/代号占位展示）。

- 角色索引：`library/characters_index.json`（20 条）
- 画师索引：`library/artists_index.json`（20 条）
- 缩略图目录（可选）：`library/characters/` 与 `library/artists/`（若需要缩略图，可自行放入 `.webp` / `.png` / `.jpg` 并在对应条目的 `thumb` 字段填写相对路径，如 `"characters/example.webp"`）。

## 路径覆盖

默认由 `pipeline/knowledge.py` 直接读取仓库根目录下的 `./library`。如需挂载外部完整知识库，可设置环境变量 `MOSS_LIBRARY=/path/to/your/library`。
