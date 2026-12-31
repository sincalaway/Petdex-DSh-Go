# DSh-Go 宠物包导出

本仓库新增 `scripts/export_dsh_go_pets.py`，将 Petdex 的 Codex 精灵图转换为用户提供的 README schema 1 宠物包。每只宠物单独输出一个 ZIP，外层目录/合集只用于传输，不能作为一只宠物直接导入。

## 生成范围与来源

转换器只读取 Petdex 官方搜索 API `commercial=1` 筛选结果。当前接口筛出 492 项；Petdex 的公开搜索结果没有返回每项的具体许可名称，所以包会保留可用的作者名和 Petdex 作品页链接，但不会猜测或伪造逐作品许可。社区作品可能是同人内容，底层角色或其他第三方知识产权仍需单独确认。详见输出中的 `LICENSE-NOTES.md`。

README 规定的动作与状态完整保留：九个 Petdex 精灵动作行转成独立图集；`thinking`/`notification` 使用 `waiting`，`working`/`juggling`/`sweeping`/`carrying` 使用 `running`，`attention` 使用 `review`，`error` 使用 `failed`，`sleeping` 使用待机首帧，`waking` 使用 `jumping`；左右点击、连点和拖动反应分别映射到 `waving`、`jumping` 和 `running-right`。

源包优先按 `pet.json.spritesheetPath` 选图；路径缺失或失效时，仅在 PNG/WebP 中有且只有一张图符合 8×9 或 8×11 精灵网格时回退使用。目录元数据版本与图像网格冲突时以可验证的实际网格为准。检测到 ZIP 缺失目录的截断下载会清缓存并重新下载。若源 WebP/APNG 本身有多帧，为保持最终包符合静态 PNG 规格，会从首个完整图集帧生成包，并在 `CATALOG.csv` 以 `ok-warning` 标明源动画时序没有被映射；请按该备注判断是否接受。

## 设备自适应与跨端假设

用户最新要求是：能适配时不固定放大 3 倍。导出保留 Petdex 的标准 192×208 帧、192×208 画布及 1×资源，不硬编码某个显示器的物理尺寸；目标 App 应按 Windows DPI、Android density、窗口/屏幕空间和自己的尺寸选项缩放。若源 `pet.json` 明确声明 `pixelArt: true`，则保留该标记；否则用 `pixelArt: false`，让目标 App 可平滑缩放任意密度，这与 README 描述的 Codex 转换兼容默认一致。图像坐标、帧尺寸、锚点和 `contentBox` 都是整数。每个动作单独放入 8×1 图集（1536×208），满足 README 中的文件尺寸与解码缓冲限制；`scale` 为 1，因此 Android 悬浮窗 Float32 几何检查不会遇到小数边界。

`pack.json` 是设备无关的数据格式；DPI 和桌面/手机屏幕尺寸最终由读取该格式的 App 渲染器决定。Petdex 源仓库提供 Windows/macOS/Linux 桌面端，但本项目环境只有 Linux ARM64 Rust 目标，未配置 Windows 交叉编译工具链，因此没有生成 Windows EXE。上游源码也不含 Android 工程或 Android 打包配置，因此没有 APK。本导出不修改 Petdex 网站 UI 或桌面应用默认尺寸；它交付的是可供支持 schema 1 的 App 导入的宠物包。同一包能否自动适配 Windows/Android，取决于目标 App 是否实现该格式和设备密度缩放。

## 在 Windows 上运行转换器

需要 Python 3.10 或更高版本：

```powershell
py -m pip install -r scripts/requirements-dsh-go.txt
py scripts/export_dsh_go_pets.py --output dist/dsh-go-pets --workers 4
```

试运行单只宠物：

```powershell
py scripts/export_dsh_go_pets.py --max-pets 1 --output dist/dsh-go-test
```

成功结果会在 `dist/dsh-go-pets/packs/<slug>.zip`，并生成 `CATALOG.csv`、`SUMMARY.md` 与 `LICENSE-NOTES.md`。用户提供的 README 只允许每个宠物 ZIP 有一个 `pack.json`，所以合集内装的是多份单宠 ZIP；请在目标 App 中逐只导入。

## 本地自测

```powershell
py scripts/test_dsh_go_export.py
```

测试用合成图集检查标准帧、状态映射、整数几何与单宠 ZIP 结构。实际导入仍应由目标 App 完成，以验证其具体版本的运行时行为。
