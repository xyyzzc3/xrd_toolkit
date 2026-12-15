"""扩展相库：manifest、zip 安装、离线下载、删除（2026-12-02）。"""
import hashlib
import json
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from xrd_toolkit.services import phase_libraries as libs  # noqa: E402

PACKS = ROOT / "docs" / "phase_libraries"
MINERAL_DATA = ROOT / "data" / "mineral_phases"


class TestManifest(unittest.TestCase):
    def test_manifest_lists_public_directions(self):
        data = libs.fetch_manifest(str(PACKS / "index.json"))
        ids = {entry["id"] for entry in data["libraries"]}
        self.assertEqual(ids, {"battery-cathodes",
                               "battery-anodes-electrolytes",
                               "metals-collectors", "oxides-ceramics",
                               "mxene-2d", "salt-phases",
                               "mineral-phases"})
        cat = next(e for e in data["libraries"]
                   if e["id"] == "battery-cathodes")
        self.assertIn("正极", cat["materials"])
        self.assertTrue(cat["sha256"])
        self.assertEqual(cat["_url"], (PACKS / "battery-cathodes.zip").as_uri())

    def test_missing_manifest_falls_back_to_bundled_packs(self):
        data = libs.fetch_manifest(str(ROOT / "no_such_manifest.json"))
        self.assertTrue(data.get("_offline"))
        self.assertIn("battery-cathodes",
                      {e["id"] for e in data["libraries"]})
        self.assertTrue(data["libraries"][0]["_url"].startswith("file:"))


class TestUpdateReason(unittest.TestCase):
    def test_version_preferred_over_count(self):
        from xrd_toolkit.gui.phase_library import _remote_update_reason
        self.assertEqual(
            _remote_update_reason({"version": "1.0", "cif_count": 10},
                                  {"version": "1.1", "cif_count": 10}),
            "版本 1.0 → 1.1")

    def test_only_remote_newer_counts(self):
        from xrd_toolkit.gui.phase_library import _remote_update_reason
        self.assertEqual(
            _remote_update_reason({"version": "1.0"}, {"version": "1.0"}),
            "")
        self.assertEqual(
            _remote_update_reason({"version": "1.1"}, {"version": "1.0"}),
            "")

    def test_count_fallback_when_no_version(self):
        from xrd_toolkit.gui.phase_library import _remote_update_reason
        self.assertEqual(
            _remote_update_reason({"cif_count": 10}, {"cif_count": 12}),
            "已装 10 张 → 远端 12 张 CIF")
        self.assertEqual(
            _remote_update_reason({"cif_count": 10}, {"cif_count": 10}), "")
        self.assertEqual(
            _remote_update_reason({"cif_count": 12}, {"cif_count": 10}), "")


class TestInstall(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name) / "libs"

    def tearDown(self):
        self._td.cleanup()

    def test_install_list_and_remove(self):
        info = libs.install_from_zip(
            PACKS / "battery-cathodes.zip", root=self.root)
        self.assertEqual(info["id"], "battery-cathodes")
        self.assertEqual(info["cif_count"], 15)
        installed = libs.installed_libraries(self.root)
        self.assertEqual([i["id"] for i in installed], ["battery-cathodes"])
        self.assertTrue((self.root / "battery-cathodes" / "SOURCES.md").is_file())
        self.assertTrue(libs.remove_library("battery-cathodes", root=self.root))
        self.assertEqual(libs.installed_libraries(self.root), [])

    def test_install_salt_phases_pack(self):
        info = libs.install_from_zip(
            PACKS / "salt-phases.zip", root=self.root)
        self.assertEqual(info["id"], "salt-phases")
        self.assertEqual(info["cif_count"], 24)
        self.assertEqual(info["name"], "盐类 / 蒸发盐")
        self.assertTrue(
            (self.root / "salt-phases" / "Halite_NaCl.cif").is_file())

    def test_install_mxene_pack(self):
        info = libs.install_from_zip(
            PACKS / "mxene-2d.zip", root=self.root)
        self.assertEqual(info["id"], "mxene-2d")
        self.assertEqual(info["cif_count"], 20)
        self.assertEqual(info["name"], "MXene / MAX + 常见杂相")
        self.assertTrue(
            (self.root / "mxene-2d" / "TiC_rocksalt.cif").is_file())

    def test_install_mineral_phases_pack(self):
        info = libs.install_from_zip(
            PACKS / "mineral-phases.zip", root=self.root)
        self.assertEqual(info["id"], "mineral-phases")
        self.assertEqual(info["cif_count"], 66)
        self.assertEqual(info["name"], "矿物 / 造岩矿物")
        self.assertTrue((self.root / "mineral-phases" / "Quartz.cif").is_file())
        self.assertTrue(
            (self.root / "mineral-phases" / "SOURCES.md").is_file())

    def test_reinstall_replaces_old_version(self):
        """同 id 再装（在线更新）要整体替换旧版本文件。"""
        def make_zip(path, version, marker):
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("test-lib/library.json",
                            json.dumps({"id": "test-lib", "name": "T",
                                        "version": version}))
                zf.writestr(f"test-lib/{marker}.cif", "data_x\n")

        old = Path(self._td.name) / "old.zip"
        new = Path(self._td.name) / "new.zip"
        make_zip(old, "1.0", "old")
        make_zip(new, "1.1", "new")
        libs.install_from_zip(old, root=self.root)
        info = libs.install_from_zip(new, root=self.root)
        self.assertEqual(info["version"], "1.1")
        self.assertTrue((self.root / "test-lib" / "new.cif").is_file())
        self.assertFalse((self.root / "test-lib" / "old.cif").exists())

    def test_download_verifies_sha_and_installs(self):
        data = libs.fetch_manifest(str(PACKS / "index.json"))
        entry = next(e for e in data["libraries"]
                     if e["id"] == "metals-collectors")
        info = libs.download_library(entry, root=self.root)
        self.assertEqual(info["cif_count"], 10)
        self.assertTrue((self.root / "metals-collectors" / "Al_fcc.cif").is_file())

    def test_zip_traversal_is_rejected(self):
        bad = Path(self._td.name) / "bad.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("../evil.cif", "data_evil\n")
        with self.assertRaises(ValueError):
            libs.install_from_zip(bad, root=self.root)

    def test_illegal_library_id_is_rejected(self):
        bad = Path(self._td.name) / "bad_id.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("library.json", json.dumps({"id": "../evil"}))
            zf.write(ROOT / "data" / "phase_library" / "Al_fcc.cif",
                     "Al_fcc.cif")
        with self.assertRaises(ValueError):
            libs.install_from_zip(bad, root=self.root)
        self.assertFalse((self.root.parent / "evil").exists())

    def test_zip_without_cif_is_rejected(self):
        bad = Path(self._td.name) / "empty.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("readme.txt", "no cif")
        with self.assertRaises(ValueError):
            libs.install_from_zip(bad, root=self.root)

    def test_bad_sha_fails(self):
        data = libs.fetch_manifest(str(PACKS / "index.json"))
        entry = dict(next(e for e in data["libraries"]
                          if e["id"] == "metals-collectors"))
        entry["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            libs.download_library(entry, root=self.root)

    def test_missing_sha_is_rejected(self):
        entry = {"id": "no-sha", "url": "file:///tmp/nope.zip",
                 "sha256": ""}
        with self.assertRaises(ValueError):
            libs.download_library(entry, root=self.root)

    def test_hidden_backup_dirs_are_not_listed(self):
        hidden = self.root / ".stale-backup"
        hidden.mkdir(parents=True)
        (hidden / "x.cif").write_text("data_x\n", encoding="utf-8")
        self.assertEqual(libs.installed_libraries(self.root), [])

    def test_failed_update_restores_old_library(self):
        """更新库时 move 失败：旧目录必须恢复，不能只剩半成品。"""
        from unittest import mock

        def make_zip(path, marker):
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("test-lib/library.json",
                            json.dumps({"id": "test-lib", "name": "T"}))
                zf.writestr(f"test-lib/{marker}.cif", "data_x\n")

        old = Path(self._td.name) / "old.zip"
        new = Path(self._td.name) / "new.zip"
        make_zip(old, "old")
        make_zip(new, "new")
        libs.install_from_zip(old, root=self.root)
        self.assertTrue((self.root / "test-lib" / "old.cif").is_file())
        with mock.patch.object(libs.shutil, "move",
                               side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                libs.install_from_zip(new, root=self.root)
        self.assertTrue((self.root / "test-lib" / "old.cif").is_file())
        self.assertFalse((self.root / "test-lib" / "new.cif").exists())
        installed = libs.installed_libraries(self.root)
        self.assertEqual([item["id"] for item in installed], ["test-lib"])


class TestMineralLibraryData(unittest.TestCase):
    """data/mineral_phases 与已发布 zip/manifest 必须一致，全部 CIF 能读。"""

    def test_data_manifest_and_zip_match(self):
        cifs = sorted(p.name for p in MINERAL_DATA.glob("*.cif"))
        self.assertGreaterEqual(len(cifs), 50)
        self.assertEqual(len(cifs), len(set(cifs)))
        for expected in ("Quartz.cif", "Calcite.cif", "Pyrite.cif",
                         "Dolomite.cif", "Gypsum.cif", "Muscovite.cif"):
            self.assertIn(expected, cifs)
        meta = json.loads((MINERAL_DATA / "library.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(meta["id"], "mineral-phases")
        self.assertEqual(meta["version"], "1.0")
        self.assertEqual(meta["cif_count"], len(cifs))
        sources = (MINERAL_DATA / "SOURCES.md").read_text(encoding="utf-8")
        for name in cifs:
            self.assertIn(name, sources)
        index = json.loads((PACKS / "index.json").read_text(encoding="utf-8"))
        entry = next(e for e in index["libraries"]
                     if e["id"] == "mineral-phases")
        zpath = PACKS / "mineral-phases.zip"
        self.assertTrue(zpath.is_file())
        self.assertEqual(entry["sha256"],
                         hashlib.sha256(zpath.read_bytes()).hexdigest())
        self.assertEqual(entry["size"], zpath.stat().st_size)
        self.assertEqual(entry["cif_count"], len(cifs))
        self.assertEqual(entry["version"], meta["version"])
        with zipfile.ZipFile(zpath) as zf:
            names = sorted(n.split("/", 1)[1] for n in zf.namelist()
                           if n.endswith(".cif"))
        self.assertEqual(names, cifs)

    def test_all_mineral_cifs_load(self):
        from xrd_toolkit.simulation import load_structure
        files = sorted(MINERAL_DATA.glob("*.cif"))
        self.assertTrue(files)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for path in files:
                structure = load_structure(str(path))
                self.assertGreater(len(structure), 0, path.name)


if __name__ == "__main__":
    unittest.main()
