# DSh-Go 宠物包导出摘要

- 来源：Petdex 公共目录；仅查询官方 `commercial=1` 筛选结果。
- 目录许可筛选结果总数：492
- 本次处理：492 项；成功 492 项（含格式警告 1 项）；失败 0 项。
- 每只宠物单独生成一个可导入 ZIP，位于 `packs/`；外层目录/ZIP 是合集，不能直接作为单只宠物导入。
- 保留 Petdex 标准 192×208 帧与原始显示逻辑尺寸；九种动作分图集，使用整数几何、`scale: 1`、无平台专属字段，目标 App 负责按设备 DPI 和屏幕尺寸缩放。
- 精确的逐作品许可证名称不在 Petdex 公共搜索结果中公开；包保留作者名及 Petdex 作品页 URL，`pack.json` 不伪造单作品许可证。请参见 `LICENSE-NOTES.md`。
- Petdex 源码含 Windows 桌面端，但当前构建环境没有 Windows 交叉编译目标/工具链，未生成 EXE；源码没有 Android 工程，未生成 APK。安卓运行需目标 App 支持本 README 的 schema 1。
