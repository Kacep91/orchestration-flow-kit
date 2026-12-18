"""Validate the generated portable Pi inventory manifest."""

from __future__ import annotations

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "manifest.json"
EXCLUDED_DIRS = {".git", ".tasks", "__pycache__", "node_modules"}
EXCLUDED_NAMES = {"manifest.json", ".DS_Store"}


def repository_files() -> list[str]:
    paths: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(ROOT)
        parts = relative.parts
        if any(part in EXCLUDED_DIRS for part in parts):
            continue
        if path.name in EXCLUDED_NAMES or path.suffix == ".pyc":
            continue
        paths.append(relative.as_posix())
    return sorted(paths)


class ManifestTests(unittest.TestCase):
    def test_manifest_matches_the_repository_inventory(self) -> None:
        with MANIFEST_PATH.open(encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)

        self.assertEqual(set(manifest), {"pi", "files"})
        self.assertEqual(manifest["pi"], "1.10.0")
        self.assertIsInstance(manifest["files"], list)
        self.assertEqual(manifest["files"], sorted(manifest["files"]))
        self.assertEqual(len(manifest["files"]), len(set(manifest["files"])))
        self.assertTrue(all(isinstance(item, str) for item in manifest["files"]))
        self.assertEqual(manifest["files"], repository_files())

        for item in manifest["files"]:
            path = Path(item)
            self.assertFalse(path.is_absolute(), item)
            self.assertNotIn("..", path.parts, item)
            self.assertNotIn(path.name, EXCLUDED_NAMES, item)
            self.assertNotEqual(path.suffix, ".pyc", item)
            self.assertFalse(EXCLUDED_DIRS.intersection(path.parts), item)
            self.assertTrue((ROOT / path).is_file(), item)


if __name__ == "__main__":
    unittest.main()
