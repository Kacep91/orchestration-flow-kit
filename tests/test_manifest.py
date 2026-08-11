import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "manifest.json"


class ManifestTests(unittest.TestCase):
    def test_categories_match_the_repository_inventory(self):
        with MANIFEST_PATH.open(encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)

        self.assertEqual(set(manifest), {"agents", "skills"})
        self.assertEqual(sum(len(categories) for categories in manifest.values()), 4)
        for categories in manifest.values():
            self.assertIsInstance(categories, dict)
            category_sets = []
            for names in categories.values():
                self.assertIsInstance(names, list)
                self.assertTrue(all(isinstance(name, str) for name in names))
                self.assertEqual(names, sorted(names))
                self.assertEqual(len(names), len(set(names)))
                category_sets.append(set(names))
            for index, names in enumerate(category_sets):
                self.assertTrue(
                    all(not names.intersection(other) for other in category_sets[index + 1 :])
                )

        agent_names = {
            path.stem for path in (ROOT / ".codex" / "agents").glob("*.toml")
        }
        skill_names = {
            path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")
        }
        self.assertEqual(
            set().union(*(set(names) for names in manifest["agents"].values())),
            agent_names,
        )
        self.assertEqual(
            set().union(*(set(names) for names in manifest["skills"].values())),
            skill_names,
        )
        self.assertEqual(list((ROOT / "agents").glob("*.toml")), [])
        self.assertFalse((ROOT / ".codex" / "skills").exists())
        self.assertTrue((ROOT / "skills" / "writing-plans" / "scripts").is_dir())


if __name__ == "__main__":
    unittest.main()
