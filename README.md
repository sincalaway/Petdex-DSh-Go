# Petdex 源码与 DSh-Go 宠物包

这里收录 Petdex 源码、DSh-Go schema 1 宠物包导出工具，以及一套包含 **492 个独立宠物包**的合集。合集压缩包和逐项目录可在 [Releases](https://github.com/sincalaway/Petdex-DSh-Go/releases/latest) 下载。

## 下载并导入宠物包

1. 打开 [最新 Release](https://github.com/sincalaway/Petdex-DSh-Go/releases/latest)，下载 `DSh-Go-Pet-Pack-Collection.zip`。
2. 解压合集。`packs/` 目录中的每个 ZIP 都是一只宠物；外层合集 ZIP 不能作为单只宠物直接导入。
3. 在 DSh-Go App 中打开 **设置 → 宠物 → 选择器最后一格「导入」**，选择要导入的单只宠物 ZIP。需要多只时逐个导入。
4. 如需浏览作品名、作者和来源页面，可查看 [`CATALOG.csv`](docs/pet-pack-collection/CATALOG.csv)。

合集按 DSh-Go 的 schema 1 格式生成，保留 192×208 逻辑帧和 `scale: 1`。Windows/Android 的实际显示需要目标 App 支持 schema 1；此仓库不附 Windows EXE 或 Android APK。

## 使用源码

本仓库保留 Petdex 源码，并包含 DSh-Go 导出脚本和格式文档。完整包规范见 [`docs/dsh-go-pack-author-guide.md`](docs/dsh-go-pack-author-guide.md)。

### 本地运行 Petdex

需要 Bun，以及 Docker 或 Podman：

```sh
bun install
bun run dev:docker
```

开发服务启动后访问 <http://localhost:3000>。连接真实服务运行 `bun run dev` 需要维护者配置 `.env.local`。

### 重新导出 DSh-Go 宠物包

需要 Python 3。先安装脚本依赖，再运行导出器：

```sh
python -m pip install -r scripts/requirements-dsh-go.txt
python scripts/export_dsh_go_pets.py --output dist/dsh-go-pets
```

可用 `--max-pets N` 做小批量测试；`--workers` 可设置 1–8 个并发下载任务。导出逻辑和来源筛选说明见 [`docs/dsh-go-export.md`](docs/dsh-go-export.md)。

## 合集资料

- [逐只宠物目录（CSV）](docs/pet-pack-collection/CATALOG.csv)
- [生成摘要](docs/pet-pack-collection/SUMMARY.md)
- [作品来源与许可说明](docs/pet-pack-collection/LICENSE-NOTES.md)

## 许可与来源

源码保留在 [`LICENSE`](LICENSE) 所列的 MIT 许可下。宠物图像来自 Petdex 社区作品；导出筛选使用 Petdex 公共目录的 `commercial=1` 结果，并在单只包中保留可用的作者名和作品来源链接。公开搜索结果未提供每项确切许可证，因此合集没有替作者标注具体许可。社区同人作品的作者许可也不自动授予底层角色或第三方素材权利。公开转载或商业使用前，请逐项核对作品页上的许可和相关权利；细节见 [`LICENSE-NOTES.md`](docs/pet-pack-collection/LICENSE-NOTES.md)。

Petdex 上游项目：<https://github.com/crafter-station/petdex>。
