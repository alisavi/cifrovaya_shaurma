# -*- coding: utf-8 -*-
"""Bundle and skill files stay consistent (paths exist, versions match)."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)  # CRLF-safe for Windows clones
    assert m, f"{path}: no frontmatter"
    return dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)


class SkillsTest(unittest.TestCase):
    def setUp(self):
        self.index = json.loads((ROOT / "bundles" / "index.json").read_text(encoding="utf-8"))
        # every bundle registered in the index, not only the active one
        self.bundles = [
            json.loads((ROOT / "bundles" / entry["file"]).read_text(encoding="utf-8"))
            for entry in self.index["bundles"].values()
        ]
        self.bundle = next(b for b in self.bundles if b["id"] == "education")

    def test_every_bundle_is_registered_and_consistent(self):
        self.assertGreaterEqual(len(self.bundles), 2)
        for b in self.bundles:
            entry = self.index["bundles"][b["id"]]
            self.assertEqual(entry["version"], b["version"], b["id"])
            self.assertEqual(sorted(entry["skills"]), sorted(s["id"] for s in b["skills"]), b["id"])
            for skill in b["skills"]:
                path = ROOT / skill["path"]
                self.assertTrue(path.is_file(), skill["path"])
                fm = frontmatter(path)
                self.assertEqual(fm["name"].strip(), skill["id"])
                self.assertTrue(fm.get("version", "").strip().isdigit(), skill["id"])
                scripts = list((path.parent / "scripts").glob("*.py"))
                tests = list((path.parent / "tests").glob("test_*.py"))
                if scripts:
                    self.assertTrue(tests, f"{skill['id']}: scripts without tests")

    def test_bundle_paths_exist(self):
        for skill in self.bundle["skills"]:
            path = ROOT / skill["path"]
            self.assertTrue(path.is_file(), skill["path"])
            for ref in skill.get("references", []):
                self.assertTrue((ROOT / ref).is_file(), ref)
        for key, rel in self.bundle["inputs"].items():
            if key != "raw_dir":
                self.assertTrue((ROOT / rel).exists(), rel)

    def test_versions_and_names_agree(self):
        entry = self.index["bundles"][self.bundle["id"]]
        self.assertEqual(entry["version"], self.bundle["version"])
        self.assertEqual(sorted(entry["skills"]), sorted(s["id"] for s in self.bundle["skills"]))
        for skill in self.bundle["skills"]:
            fm = frontmatter(ROOT / skill["path"])
            self.assertEqual(fm["name"].strip(), skill["id"])
            self.assertTrue(fm.get("description", "").strip())
            self.assertTrue(fm.get("version", "").strip().isdigit())

    def test_skill_references_resolve(self):
        # Every `references/...` mentioned in a SKILL.md exists next to it.
        for skill in self.bundle["skills"]:
            path = ROOT / skill["path"]
            for ref in set(re.findall(r"`(references/[\w./-]+)`", path.read_text(encoding="utf-8"))):
                self.assertTrue((path.parent / ref).is_file(), f"{skill['id']}: {ref}")

    def test_executor_has_no_expected_results(self):
        text = (ROOT / ".opencode/skills/executor/SKILL.md").read_text(encoding="utf-8")
        body = text.split("## CHANGELOG")[0]
        self.assertNotRegex(body, r"n\s*=\s*\d[\d\s]{2,}")  # no hard-coded sample sizes


if __name__ == "__main__":
    unittest.main()
