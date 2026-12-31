#!/usr/bin/env python3
"""Offline smoke tests for the DSh-Go exporter."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_dsh_go_pets as exporter


class ExporterTests(unittest.TestCase):
    def make_atlas(self) -> Image.Image:
        atlas = Image.new("RGBA", (1536, 1872), (0, 0, 0, 0))
        draw = ImageDraw.Draw(atlas)
        for row in range(9):
            for col in range(8):
                x0 = col * 192 + 40
                y0 = row * 208 + 32
                draw.rectangle((x0, y0, x0 + 83, y0 + 123), fill=(35 + row * 15, 90 + col * 10, 180, 255))
        return atlas

    def test_builds_adaptive_integer_geometry_and_all_states(self) -> None:
        item = {
            "slug": "sample-pet",
            "displayName": "Sample Pet",
            "submittedBy": {"name": "Example Artist"},
        }
        pet_json = {"displayName": "Sample Pet", "pixelArt": True}
        pack, sheets = exporter._build_pack(item, pet_json, self.make_atlas(), 1)

        self.assertEqual(pack["schema"], 1)
        self.assertEqual(pack["canvas"], {"w": 192, "h": 208})
        self.assertEqual(pack["scale"], 1)
        self.assertIs(pack["pixelArt"], True)
        self.assertEqual(pack["author"], "Example Artist")
        self.assertEqual(pack["source"], "https://petdex.dev/pets/sample-pet")
        self.assertEqual(set(sheets), {f"{name}.png" for name, *_ in exporter.PETDEX_STATES})
        self.assertEqual(pack["states"]["idle"], ["idle"])
        self.assertEqual(pack["states"]["thinking"], ["waiting"])
        self.assertEqual(pack["states"]["error"], ["failed"])
        self.assertEqual(pack["reactions"]["tickle"], "jumping")
        self.assertTrue(all(isinstance(value, int) for value in pack["contentBox"].values()))
        exporter.validate_pack(pack, sheets)

        with Image.open(io.BytesIO(sheets["idle.png"])) as sheet:
            self.assertEqual(sheet.size, (1536, 208))
            self.assertEqual(sheet.mode, "RGBA")

    def test_writes_importable_single_pet_zip(self) -> None:
        item = {"slug": "sample-pet", "displayName": "Sample Pet", "submittedBy": "Maker"}
        pack, sheets = exporter._build_pack(item, {}, self.make_atlas(), 1)
        self.assertIs(pack["pixelArt"], False)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample-pet.zip"
            size = exporter.make_pack_zip(pack, sheets, target)
            self.assertGreater(size, 0)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.namelist()[0], "pack.json")
                self.assertEqual(archive.namelist().count("pack.json"), 1)
                loaded = __import__("json").loads(archive.read("pack.json"))
                self.assertEqual(loaded["id"], "sample-pet")
                self.assertEqual(len(archive.namelist()), 10)

    def test_rejects_invalid_slugs(self) -> None:
        for slug in ("../x", "UpperCase", "bad/name", ""):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                exporter.safe_slug(slug)

    def test_finds_png_atlas_when_codex_path_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.zip"
            image_bytes = io.BytesIO()
            self.make_atlas().save(image_bytes, format="PNG")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("pet.json", '{"displayName":"PNG Pet"}')
                archive.writestr("spritesheet.png", image_bytes.getvalue())
            with zipfile.ZipFile(path) as archive:
                _, sheet, pet = exporter._choose_source_files(archive)
                self.assertEqual(sheet.filename, "spritesheet.png")
                self.assertEqual(pet["displayName"], "PNG Pet")

    def test_detects_v2_atlas_when_catalog_version_is_stale(self) -> None:
        atlas = Image.new("RGBA", (1536, 2288), (0, 0, 0, 0))
        self.assertEqual(exporter._detect_atlas_version(atlas, 1), 2)

    def test_marks_animated_source_and_uses_first_atlas_frame(self) -> None:
        first = self.make_atlas()
        second = Image.new("RGBA", first.size, (255, 0, 0, 255))
        encoded = io.BytesIO()
        first.save(encoded, format="PNG", save_all=True, append_images=[second], duration=100, loop=0)
        atlas, version, animated = exporter._decode_atlas(encoded.getvalue(), 1)
        self.assertTrue(animated)
        self.assertEqual(version, 1)
        self.assertEqual(atlas.size, (1536, 1872))
        self.assertEqual(atlas.getpixel((0, 0))[3], 0)

    def test_replaces_truncated_cached_source_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "source.zip"
            cache.write_bytes(b"PK\x03\x04truncated")
            remote = io.BytesIO()
            with zipfile.ZipFile(remote, "w") as archive:
                archive.writestr("valid.txt", "ok")
            with patch.object(exporter, "http_get", return_value=remote.getvalue()) as fetch:
                loaded = exporter._load_source_zip("https://assets.petdex.dev/pets/test/zip.zip", cache)
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(loaded)))
            self.assertEqual(cache.read_bytes(), loaded)
            fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
