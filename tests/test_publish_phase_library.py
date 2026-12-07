"""扩展相库发布脚本：zip、SHA、index 更新（2026-12-07）。"""
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

_spec = importlib.util.spec_from_file_location(
    "publish_phase_library", ROOT / "scripts" / "publish_phase_library.py")
publish_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish_mod)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class TestPublishPhaseLibrary(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = Path(self._td.name)
        self.folder = self.dir / "pack"
        self.folder.mkdir()
        (self.folder / "A.cif").write_text("data_A\n", encoding="utf-8")
        (self.folder / "B.cif").write_text("data_B\n", encoding="utf-8")
        (self.folder / "SOURCES.md").write_text("source", encoding="utf-8")
        self.out = self.dir / "packs"

    def test_publish_new_and_update(self):
        entry = publish_mod.publish(
            self.folder, "my-pack", name="我的库", version="1.0",
            description="desc", materials=["电池", "正极"],
            license="COD", out_dir=self.out)
        zpath = self.out / "my-pack.zip"
        self.assertTrue(zpath.is_file())
        self.assertEqual(entry["cif_count"], 2)
        self.assertEqual(entry["size"], zpath.stat().st_size)
        self.assertEqual(entry["sha256"], _sha(zpath))
        with zipfile.ZipFile(zpath) as zf:
            names = set(zf.namelist())
            self.assertIn("my-pack/A.cif", names)
            self.assertIn("my-pack/library.json", names)
            self.assertIn("my-pack/SOURCES.md", names)
            meta = json.loads(zf.read("my-pack/library.json"))
        self.assertEqual(meta["id"], "my-pack")
        self.assertEqual(meta["version"], "1.0")
        self.assertEqual(meta["materials"], ["电池", "正极"])

        index = json.loads((self.out / "index.json").read_text("utf-8"))
        self.assertEqual([e["id"] for e in index["libraries"]], ["my-pack"])
        self.assertTrue(index["updated"])

        # 同 id 再发一次：更新条目，不重复
        publish_mod.publish(
            self.folder, "my-pack", name="我的库", version="1.1",
            materials=["电池"], out_dir=self.out)
        index = json.loads((self.out / "index.json").read_text("utf-8"))
        self.assertEqual([e["id"] for e in index["libraries"]], ["my-pack"])
        self.assertEqual(index["libraries"][0]["version"], "1.1")

    def test_existing_entries_are_preserved(self):
        self.out.mkdir()
        index_path = self.out / "index.json"
        index_path.write_text(json.dumps({
            "version": 1, "libraries": [{"id": "old", "name": "Old"}],
        }), encoding="utf-8")
        publish_mod.publish(
            self.folder, "new-pack", name="New", version="2.0",
            out_dir=self.out)
        index = json.loads(index_path.read_text("utf-8"))
        self.assertEqual({e["id"] for e in index["libraries"]},
                         {"old", "new-pack"})

    def test_illegal_id_or_empty_folder(self):
        with self.assertRaises(ValueError):
            publish_mod.publish(self.folder, "../evil", version="1.0",
                                out_dir=self.out)
        empty = self.dir / "empty"
        empty.mkdir()
        with self.assertRaises(ValueError):
            publish_mod.publish(empty, "empty", version="1.0",
                                out_dir=self.out)


if __name__ == "__main__":
    unittest.main()
