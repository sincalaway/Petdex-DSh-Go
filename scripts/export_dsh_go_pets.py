#!/usr/bin/env python3
"""Export Petdex's commercially licensed catalog to README.md schema-1 pet packs.

Each resulting ZIP is a standalone DSH-Go pack. The outer output directory is
only a collection; import the individual ZIP files from ``packs/``.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image, ImageChops, ImageFile

API_URL = "https://petdex.dev/api/pets/search"
PETDEX_PAGE = "https://petdex.dev/pets/"
USER_AGENT = "Petdex-DShGo-Exporter/1.0 (local format conversion)"
PAGE_SIZE = 60
SOURCE_ZIP_LIMIT = 32 * 1024 * 1024
SOURCE_JSON_LIMIT = 256 * 1024
SOURCE_ATLAS_COMPRESSED_LIMIT = 16 * 1024 * 1024
SOURCE_ATLAS_DECODE_LIMIT = 128 * 1024 * 1024
TARGET_SCALE = 1
TARGET_FRAME_W = 192
TARGET_FRAME_H = 208
TARGET_COLS = 8
TARGET_ROWS = 1
PNG_LIMIT = 8 * 1024 * 1024
TOTAL_PNG_LIMIT = 48 * 1024 * 1024
PACK_JSON_LIMIT = 256 * 1024
PACK_ARCHIVE_LIMIT = 64 * 1024 * 1024
PACK_EXPANDED_LIMIT = 64 * 1024 * 1024
MAX_ENTRIES = 256
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# Petdex's canonical 8-column atlas states, verified in src/lib/pet-states.ts.
# Duration is the total loop length in milliseconds; output frame durations are
# integers, as required by the README's strict Android/overlay validator.
PETDEX_STATES: tuple[tuple[str, int, int, int], ...] = (
    ("idle", 0, 6, 1100),
    ("running-right", 1, 8, 1060),
    ("running-left", 2, 8, 1060),
    ("waving", 3, 4, 700),
    ("jumping", 4, 5, 840),
    ("failed", 5, 8, 1220),
    ("waiting", 6, 6, 1010),
    ("running", 7, 6, 820),
    ("review", 8, 6, 1030),
)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def http_get(url: str, *, limit: int, attempts: int = 4) -> bytes:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"download exceeds {limit} bytes: {url}")
                    chunks.append(chunk)
                return b"".join(chunks)
        except Exception as exc:  # network and transient CDN failures are retried
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(min(2**attempt, 8))
    raise RuntimeError(f"download failed: {url}: {last_error}") from last_error


def fetch_catalog(max_pets: int | None = None) -> tuple[list[dict[str, Any]], int]:
    items: list[dict[str, Any]] = []
    cursor = 0
    catalog_total: int | None = None
    while True:
        params = urllib.parse.urlencode(
            {
                "sort": "alpha",
                "commercial": "1",
                "limit": str(PAGE_SIZE),
                "cursor": str(cursor),
                "includeMeta": "1",
            }
        )
        payload = json.loads(http_get(f"{API_URL}?{params}", limit=8 * 1024 * 1024))
        page = payload.get("pets")
        if not isinstance(page, list):
            raise ValueError("Petdex search API did not return a pets list")
        if catalog_total is None:
            catalog_total = int(payload.get("total", len(page)))
        items.extend(p for p in page if isinstance(p, dict))
        if not payload.get("nextCursor") or not page:
            break
        cursor = int(payload["nextCursor"])
        if max_pets is not None and len(items) >= max_pets:
            break
    if max_pets is not None:
        items = items[:max_pets]
    return items, catalog_total or len(items)


def safe_slug(raw: Any) -> str:
    slug = str(raw or "").strip()
    if not SLUG_RE.fullmatch(slug):
        raise ValueError(f"unsupported source slug: {raw!r}")
    return slug


def pack_id(slug: str) -> str:
    if len(slug) <= 48:
        return slug
    digest = hashlib.sha256(slug.encode("utf-8")).hexdigest()[:8]
    return f"{slug[:39].rstrip('-')}-{digest}"


def _is_safe_member(name: str) -> bool:
    if not name or "\x00" in name or "\\" in name or ":" in name:
        return False
    path = PurePosixPath(name)
    return not path.is_absolute() and all(part not in ("", ".", "..") for part in path.parts)


def _is_regular_file(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    file_type = mode & 0o170000
    return not info.is_dir() and file_type != 0o120000


def _choose_source_files(zf: zipfile.ZipFile) -> tuple[zipfile.ZipInfo, zipfile.ZipInfo, dict[str, Any]]:
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ValueError(f"source archive has too many entries ({len(infos)})")
    safe_infos = [i for i in infos if _is_safe_member(i.filename) and _is_regular_file(i)]
    pet_infos = [
        i for i in safe_infos
        if PurePosixPath(i.filename).name.casefold() == "pet.json"
        and "__macosx" not in i.filename.casefold()
    ]
    if len(pet_infos) != 1:
        raise ValueError(f"expected exactly one source pet.json; found {len(pet_infos)}")
    pet_info = pet_infos[0]
    if pet_info.file_size > SOURCE_JSON_LIMIT:
        raise ValueError("source pet.json exceeds 256 KiB")
    pet_json = json.loads(zf.read(pet_info))
    if not isinstance(pet_json, dict):
        raise ValueError("source pet.json is not an object")
    sheet_path = pet_json.get("spritesheetPath") or "spritesheet.webp"
    if not isinstance(sheet_path, str):
        raise ValueError("source spritesheetPath is not a string")
    sheet_path = sheet_path.replace("\\", "/")
    sheet_name = PurePosixPath(sheet_path).name
    if not sheet_name or sheet_name in (".", "..") or ":" in sheet_name:
        raise ValueError(f"invalid source spritesheetPath: {sheet_path!r}")
    parent = PurePosixPath(pet_info.filename).parent
    preferred = str(parent / sheet_name) if str(parent) != "." else sheet_name
    matching = [i for i in safe_infos if i.filename == preferred]
    if not matching:
        matching = [
            i for i in safe_infos
            if PurePosixPath(i.filename).name.casefold() == sheet_name.casefold()
            and "__macosx" not in i.filename.casefold()
        ]
    if len(matching) != 1:
        candidates: list[zipfile.ZipInfo] = []
        for info in safe_infos:
            if PurePosixPath(info.filename).suffix.casefold() not in (".png", ".webp"):
                continue
            if "__macosx" in info.filename.casefold():
                continue
            try:
                with Image.open(io.BytesIO(zf.read(info))) as image:
                    _detect_atlas_version(image, pet_json.get("spriteVersionNumber", 1))
                candidates.append(info)
            except Exception:
                continue
        if len(candidates) != 1:
            raise ValueError(
                f"expected one spritesheet matching {sheet_name!r}; found {len(matching)} exact, "
                f"{len(candidates)} valid atlas fallback candidates"
            )
        matching = candidates
    sheet_info = matching[0]
    if sheet_info.file_size > SOURCE_ATLAS_COMPRESSED_LIMIT:
        raise ValueError("source spritesheet exceeds 16 MiB compressed")
    return pet_info, sheet_info, pet_json


def _cell_dimensions(image: Image.Image, version: int) -> tuple[int, int, int]:
    rows = 11 if version == 2 else 9
    if image.width % 8 or image.height % rows:
        raise ValueError(f"atlas dimensions {image.width}x{image.height} do not fit the 8x{rows} grid")
    fw, fh = image.width // 8, image.height // rows
    # The input can be an integer-scaled canonical Petdex atlas; normalize its
    # source cell to the canonical 192x208 frame for the schema-1 output.
    if fw * 208 != fh * 192 or fw % 192 or fh % 208:
        raise ValueError(f"atlas cell {fw}x{fh} is not an integer-scaled 192x208 frame")
    if image.width * image.height * 4 > SOURCE_ATLAS_DECODE_LIMIT:
        raise ValueError("source atlas decoded RGBA buffer exceeds the 128 MiB working limit")
    return fw, fh, rows


def _detect_atlas_version(image: Image.Image, preferred: Any) -> int:
    order: list[int] = []
    try:
        requested = int(preferred)
    except (TypeError, ValueError):
        requested = 1
    if requested in (1, 2):
        order.append(requested)
    order.extend(version for version in (2, 1) if version not in order)
    errors: list[str] = []
    for version in order:
        try:
            _cell_dimensions(image, version)
            return version
        except ValueError as exc:
            errors.append(str(exc))
    raise ValueError(errors[0] if errors else "unsupported sprite version")


def _decode_atlas(sprite_data: bytes, preferred_version: Any) -> tuple[Image.Image, int, bool]:
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    with Image.open(io.BytesIO(sprite_data)) as source_image:
        animated = getattr(source_image, "n_frames", 1) > 1
        if animated:
            source_image.seek(0)
        version = _detect_atlas_version(source_image, preferred_version)
        source_image.load()
        atlas = source_image.convert("RGBA")
    return atlas, version, animated


def _load_source_zip(zip_url: str, cached: Path) -> bytes:
    if cached.exists() and cached.stat().st_size <= SOURCE_ZIP_LIMIT:
        data = cached.read_bytes()
        if zipfile.is_zipfile(io.BytesIO(data)):
            return data
        cached.unlink(missing_ok=True)
    for attempt in range(3):
        data = http_get(zip_url, limit=SOURCE_ZIP_LIMIT)
        if zipfile.is_zipfile(io.BytesIO(data)):
            cached.write_bytes(data)
            return data
        if attempt < 2:
            time.sleep(min(2**attempt, 8))
    raise ValueError("source ZIP download was incomplete or invalid after 3 attempts")


def _resize_filter(pixel_art: bool) -> Image.Resampling:
    return Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS


def _crop_resized_frame(
    atlas: Image.Image,
    col: int,
    row: int,
    source_fw: int,
    source_fh: int,
    pixel_art: bool,
) -> Image.Image:
    frame = atlas.crop((col * source_fw, row * source_fh, (col + 1) * source_fw, (row + 1) * source_fh)).convert("RGBA")
    if frame.size != (TARGET_FRAME_W, TARGET_FRAME_H):
        frame = frame.resize((TARGET_FRAME_W, TARGET_FRAME_H), _resize_filter(pixel_art))
    return frame


def _frame_ms(total_ms: int, count: int) -> int:
    return max(1, int((total_ms + count // 2) // count))


def _box_for_idle(atlas: Image.Image, source_fw: int, source_fh: int, pixel_art: bool) -> tuple[int, int, int, int]:
    union: tuple[int, int, int, int] | None = None
    alpha_threshold = 24
    for col in range(6):
        frame = _crop_resized_frame(atlas, col, 0, source_fw, source_fh, pixel_art)
        alpha = frame.getchannel("A")
        if alpha_threshold:
            alpha = alpha.point(lambda value: 255 if value >= alpha_threshold else 0)
        bbox = alpha.getbbox()
        if bbox is None:
            continue
        if union is None:
            union = bbox
        else:
            union = (
                min(union[0], bbox[0]),
                min(union[1], bbox[1]),
                max(union[2], bbox[2]),
                max(union[3], bbox[3]),
            )
    if union is None:
        raise ValueError("idle row has no visible pixels")
    x, y, right, bottom = union
    return x, y, right - x, bottom - y


def _make_sheet(atlas: Image.Image, row: int, count: int, source_fw: int, source_fh: int, pixel_art: bool) -> bytes:
    sheet = Image.new("RGBA", (TARGET_COLS * TARGET_FRAME_W, TARGET_ROWS * TARGET_FRAME_H), (0, 0, 0, 0))
    for index in range(count):
        frame = _crop_resized_frame(atlas, index, row, source_fw, source_fh, pixel_art)
        sheet.paste(frame, ((index % TARGET_COLS) * TARGET_FRAME_W, (index // TARGET_COLS) * TARGET_FRAME_H))
    output = io.BytesIO()
    sheet.save(output, format="PNG", optimize=False, compress_level=6)
    raw = output.getvalue()
    if len(raw) > PNG_LIMIT:
        raise ValueError(f"generated atlas exceeds 8 MiB ({len(raw)} bytes)")
    if sheet.width > 4096 or sheet.height > 4096 or sheet.width * sheet.height * 4 > 16 * 1024 * 1024:
        raise ValueError("generated PNG violates the README image dimension/decode limit")
    return raw


def _animation(sheet: str, frames: int, duration_ms: int) -> dict[str, Any]:
    each_ms = _frame_ms(duration_ms, frames)
    return {
        "sheet": sheet,
        "frameW": TARGET_FRAME_W,
        "frameH": TARGET_FRAME_H,
        "cols": TARGET_COLS,
        "box": {"x": 0, "y": 0, "w": TARGET_FRAME_W, "h": TARGET_FRAME_H},
        "frames": [{"i": index, "ms": each_ms} for index in range(frames)],
        "loop": True,
    }


def _build_pack(item: dict[str, Any], pet_json: dict[str, Any], atlas: Image.Image, version: int) -> tuple[dict[str, Any], dict[str, bytes]]:
    slug = safe_slug(item.get("slug"))
    name = str(item.get("displayName") or pet_json.get("displayName") or slug).strip()
    if not name:
        name = slug
    submitted_by = item.get("submittedBy")
    if isinstance(submitted_by, dict):
        author = submitted_by.get("name")
    else:
        author = submitted_by
    if not isinstance(author, str) or not author.strip():
        author = None
    source_url = PETDEX_PAGE + urllib.parse.quote(slug, safe="-")

    source_fw, source_fh, _source_rows = _cell_dimensions(atlas, version)
    # Honor explicit source metadata. Default to smooth resampling for
    # arbitrary display-density scaling, matching the Codex import contract.
    pixel_art = pet_json.get("pixelArt") is True
    sheets: dict[str, bytes] = {}
    animations: dict[str, Any] = {}
    for anim_name, row, frame_count, total_ms in PETDEX_STATES:
        sheet_name = f"{anim_name}.png"
        sheets[sheet_name] = _make_sheet(atlas, row, frame_count, source_fw, source_fh, pixel_art)
        animations[anim_name] = _animation(sheet_name, frame_count, total_ms)

    sleeping = dict(animations["idle"])
    sleeping["frames"] = [{"i": 0, "ms": 1000}]
    animations["sleeping"] = sleeping

    x, y, w, h = _box_for_idle(atlas, source_fw, source_fh, pixel_art)
    if min(w, h) <= 0 or x + w > TARGET_FRAME_W or y + h > TARGET_FRAME_H:
        raise ValueError("derived idle contentBox is empty or outside the standard canvas")
    baseline = min(TARGET_FRAME_H, y + h)
    pack: dict[str, Any] = {
        "schema": 1,
        "id": pack_id(slug),
        "name": name,
        "author": author,
        "source": source_url,
        "pixelArt": pixel_art,
        # Keep canonical art coordinates; the target app handles display DPI.
        # Integer geometry keeps Android Float32 validation exact.
        "scale": 1,
        "canvas": {"w": TARGET_FRAME_W, "h": TARGET_FRAME_H},
        "anchor": {"x": TARGET_FRAME_W // 2, "baseline": baseline},
        "contentBox": {"x": x, "y": y, "w": w, "h": h},
        "animations": animations,
        "states": {
            "idle": ["idle"],
            "thinking": ["waiting"],
            "working": ["running"],
            "juggling": ["running"],
            "sweeping": ["running"],
            "notification": ["waiting"],
            "attention": ["review"],
            "error": ["failed"],
            "carrying": ["running"],
            "sleeping": ["sleeping"],
            "waking": ["jumping"],
        },
        "reactions": {
            "tapLeft": "waving",
            "tapRight": "waving",
            "tickle": "jumping",
            "drag": "running-right",
        },
        "roam": {"anim": "running-right", "faces": "right"},
        "sleep": {"afterMs": 60000},
        "timings": {"wakeMs": 840},
    }
    if author:
        pack["author"] = author
    else:
        pack.pop("author", None)

    total_png = sum(len(data) for data in sheets.values())
    if total_png > TOTAL_PNG_LIMIT:
        raise ValueError(f"all generated PNGs exceed 48 MiB ({total_png} bytes)")
    validate_pack(pack, sheets)
    return pack, sheets


def validate_pack(pack: dict[str, Any], sheets: dict[str, bytes]) -> None:
    encoded = json.dumps(pack, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > PACK_JSON_LIMIT:
        raise ValueError("pack.json exceeds 256 KiB")
    if not sheets or len(sheets) > 64:
        raise ValueError("sheet count must be between 1 and 64")
    if len(sheets) != len(set(name.casefold() for name in sheets)):
        raise ValueError("sheet names collide after casefold")
    for filename, data in sheets.items():
        if not filename.endswith(".png") or "/" in filename or "\\" in filename or filename.startswith("."):
            raise ValueError(f"invalid flat PNG filename: {filename!r}")
        if len(filename.encode("utf-16-le")) // 2 > 120:
            raise ValueError(f"sheet filename exceeds 120 UTF-16 code units: {filename}")
        if len(data) > PNG_LIMIT:
            raise ValueError(f"sheet exceeds 8 MiB: {filename}")
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.width > 4096 or image.height > 4096:
                raise ValueError(f"invalid output PNG dimensions: {filename}")
            if image.width * image.height * 4 > 16 * 1024 * 1024:
                raise ValueError(f"output PNG decoded buffer exceeds 16 MiB: {filename}")
    if sum(map(len, sheets.values())) > TOTAL_PNG_LIMIT:
        raise ValueError("all output PNGs exceed 48 MiB")
    if not pack.get("states", {}).get("idle"):
        raise ValueError("pack must include states.idle")
    if not pack.get("animations"):
        raise ValueError("pack must include at least one animation")


def make_pack_zip(pack: dict[str, Any], sheets: dict[str, bytes], output_path: Path) -> int:
    pack_json = json.dumps(pack, ensure_ascii=False, indent=2).encode("utf-8")
    temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("pack.json", pack_json)
        for filename, data in sheets.items():
            zf.writestr(filename, data)
    temp_path.replace(output_path)
    with zipfile.ZipFile(output_path, "r") as zf:
        names = zf.namelist()
        total_expanded = sum(info.file_size for info in zf.infolist())
        if len(names) > MAX_ENTRIES or total_expanded > PACK_EXPANDED_LIMIT:
            output_path.unlink(missing_ok=True)
            raise ValueError("generated ZIP violates the README archive entry/expanded-size limit")
        if output_path.stat().st_size > PACK_ARCHIVE_LIMIT:
            output_path.unlink(missing_ok=True)
            raise ValueError("generated ZIP exceeds the README 64 MiB archive limit")
        if names.count("pack.json") != 1 or any(not _is_safe_member(name) for name in names):
            output_path.unlink(missing_ok=True)
            raise ValueError("generated ZIP has invalid paths or pack.json count")
    return output_path.stat().st_size


def process_item(item: dict[str, Any], output_dir: Path, cache_dir: Path) -> dict[str, Any]:
    slug = safe_slug(item.get("slug"))
    zip_url = item.get("zipUrl")
    if not isinstance(zip_url, str) or not zip_url.startswith("https://assets.petdex.dev/"):
        raise ValueError("missing or unexpected Petdex asset ZIP URL")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{slug}.zip"
    source_zip = _load_source_zip(zip_url, cached)
    with zipfile.ZipFile(io.BytesIO(source_zip), "r") as zf:
        _pet_info, sprite_info, pet_json = _choose_source_files(zf)
        sprite_data = zf.read(sprite_info)
    atlas, version, animated_source = _decode_atlas(
        sprite_data, pet_json.get("spriteVersionNumber") or item.get("spriteVersionNumber") or 1
    )
    pack, sheets = _build_pack(item, pet_json, atlas, version)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{slug}.zip"
    size = make_pack_zip(pack, sheets, output_path)
    submitted_by = item.get("submittedBy")
    author = submitted_by.get("name") if isinstance(submitted_by, dict) else submitted_by
    return {
        "slug": slug,
        "name": pack["name"],
        "author": author or "",
        "source": pack["source"],
        "description": item.get("description") or pet_json.get("description") or "",
        "status": "ok-warning" if animated_source else "ok",
        "pack": f"packs/{slug}.zip",
        "bytes": size,
        "scale": TARGET_SCALE,
        "version": version,
        "note": (
            "Animated source atlas: first atlas frame exported; source WebP/APNG timing is not represented."
            if animated_source
            else ""
        ),
    }


def write_catalog(output: Path, rows: list[dict[str, Any]], total: int) -> None:
    fields = ["slug", "name", "author", "source", "description", "status", "pack", "bytes", "scale", "version", "note"]
    with (output / "CATALOG.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    ok_count = sum(row.get("status") in ("ok", "ok-warning") for row in rows)
    warning_count = sum(row.get("status") == "ok-warning" for row in rows)
    fail_count = len(rows) - ok_count
    summary = f"""# DSh-Go 宠物包导出摘要

- 来源：Petdex 公共目录；仅查询官方 `commercial=1` 筛选结果。
- 目录许可筛选结果总数：{total}
- 本次处理：{len(rows)} 项；成功 {ok_count} 项（含格式警告 {warning_count} 项）；失败 {fail_count} 项。
- 每只宠物单独生成一个可导入 ZIP，位于 `packs/`；外层目录/ZIP 是合集，不能直接作为单只宠物导入。
- 保留 Petdex 标准 192×208 帧与原始显示逻辑尺寸；九种动作分图集，使用整数几何、`scale: 1`、无平台专属字段，目标 App 负责按设备 DPI 和屏幕尺寸缩放。
- 精确的逐作品许可证名称不在 Petdex 公共搜索结果中公开；包保留作者名及 Petdex 作品页 URL，`pack.json` 不伪造单作品许可证。请参见 `LICENSE-NOTES.md`。
- Petdex 源码含 Windows 桌面端，但当前构建环境没有 Windows 交叉编译目标/工具链，未生成 EXE；源码没有 Android 工程，未生成 APK。安卓运行需目标 App 支持本 README 的 schema 1。
"""
    (output / "SUMMARY.md").write_text(summary, encoding="utf-8")


def write_license_notes(output: Path) -> None:
    notes = """# 作品来源与许可说明

这些宠物图像来自 Petdex 社区作品。转换器只从 Petdex 官方搜索 API 的 `commercial=1` 结果中选取作品（该筛选用于允许商业使用的 CC0、CC BY、CC BY-SA 作品），并在每只宠物的 `pack.json` 中保留可用的作者名与 Petdex 作品页 URL。Petdex 的公开搜索响应不提供单只作品的确切许可证类型，因此本包不会替作者声明具体许可证。

Petdex 仓库说明社区宠物可能属于用户提交的 fan art；作者声明的许可不能自动授予底层第三方角色/IP 的权利。此合集适合个人本地导入测试；公开再发布、商业分发或用于其他作品前，请在 Petdex 作品页核对具体许可和底层素材权利，并遵守署名或相同方式共享要求。
"""
    (output / "LICENSE-NOTES.md").write_text(notes, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create schema-1 DSh-Go pet packs from Petdex's commercially licensed catalog.")
    parser.add_argument("--output", type=Path, default=Path("dist/dsh-go-pets"), help="output collection directory")
    parser.add_argument("--cache", type=Path, default=Path(".cache/dsh-go-source-zips"), help="download cache for upstream ZIPs")
    parser.add_argument("--max-pets", type=int, default=None, help="process only the first N catalog entries (for a trial run)")
    parser.add_argument("--workers", type=int, default=4, help="parallel downloads/conversions (1-8)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.max_pets is not None and args.max_pets < 1:
        raise SystemExit("--max-pets must be positive")
    if not 1 <= args.workers <= 8:
        raise SystemExit("--workers must be between 1 and 8")
    output = args.output.resolve()
    cache = args.cache.resolve()
    packs_dir = output / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    log("Fetching Petdex commercial-use catalog…")
    items, total = fetch_catalog(args.max_pets)
    log(f"Catalog filter reports {total} pets; processing {len(items)}.")
    results: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(process_item, item, packs_dir, cache): item for item in items}
        for index, future in enumerate(concurrent.futures.as_completed(futures), 1):
            item = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                slug = str(item.get("slug", "unknown"))
                submitted_by = item.get("submittedBy")
                author = submitted_by.get("name") if isinstance(submitted_by, dict) else submitted_by
                result = {
                    "slug": slug,
                    "name": item.get("displayName") or slug,
                    "author": author or "",
                    "source": PETDEX_PAGE + urllib.parse.quote(slug, safe="-"),
                    "description": item.get("description") or "",
                    "status": "failed",
                    "pack": "",
                    "bytes": 0,
                    "scale": TARGET_SCALE,
                    "version": item.get("spriteVersionNumber", ""),
                    "note": str(exc)[:500],
                }
            results.append(result)
            if index % 10 == 0 or index == len(items):
                log(f"Processed {index}/{len(items)}; latest={result['slug']} ({result['status']}).")
    results.sort(key=lambda row: row["slug"].casefold())
    write_catalog(output, results, total)
    write_license_notes(output)
    failures = [row for row in results if row["status"] not in ("ok", "ok-warning")]
    warnings = sum(row["status"] == "ok-warning" for row in results)
    log(f"Finished: {len(results) - len(failures)} success, {warnings} warning, {len(failures)} failed. Output: {output}")
    if failures:
        log("Failure details are in CATALOG.csv.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
