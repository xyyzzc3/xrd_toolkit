"""更新检查：manifest、版本比较、平台选择、SHA256 校验（2026-12-07）。"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

from xrd_toolkit.services import updates  # noqa: E402


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestVersion(unittest.TestCase):
    def test_tuple_and_compare(self):
        self.assertEqual(updates.version_tuple("v0.2.5"), (0, 2, 5))
        self.assertEqual(updates.version_tuple("0.3.0rc1"), (0, 3, 0, 1))
        self.assertTrue(updates.is_newer("0.2.6", "0.2.5"))
        self.assertTrue(updates.is_newer("0.3", "0.2.9"))
        self.assertFalse(updates.is_newer("0.2.5", "0.2.5"))
        self.assertFalse(updates.is_newer("0.2.4", "0.2.5"))

    def test_platform_key_known(self):
        self.assertIn(updates.platform_key(),
                      ("windows", "macos-arm64", "macos-x86_64", ""))


class TestManifestAndDownload(unittest.TestCase):
    def test_default_manifest_is_release_asset(self):
        self.assertIn("releases/latest/download/update.json",
                      updates.DEFAULT_MANIFEST_URL)
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.payload = b"fake update zip bytes"
        self.asset = self.dir / "XRD-Toolkit-test.zip"
        self.asset.write_bytes(self.payload)
        self.manifest = self.dir / "update.json"
        self.key = updates.platform_key()
        self.write_manifest()

    def write_manifest(self, *, latest="9.9.9", sha=None, size=None):
        self.manifest.write_text(json.dumps({
            "schema": 1,
            "latest": latest,
            "released": "2026-12-07",
            "notes": "test notes",
            "assets": {
                self.key: {
                    "url": self.asset.name,
                    "size": len(self.payload) if size is None else size,
                    "sha256": _sha(self.payload) if sha is None else sha,
                },
            },
        }), encoding="utf-8")

    def test_local_manifest_and_relative_url(self):
        data = updates.fetch_manifest(str(self.manifest))
        self.assertEqual(data["latest"], "9.9.9")
        self.assertEqual(data["assets"][self.key]["_url"],
                         self.asset.resolve().as_uri())

    def test_check_for_update(self):
        info = updates.check_for_update("0.2.5", source=str(self.manifest))
        self.assertTrue(info.available)
        self.assertEqual(info.latest, "9.9.9")
        self.assertEqual(info.notes, "test notes")
        self.assertIsNotNone(info.asset)
        self.write_manifest(latest="0.2.5")
        info = updates.check_for_update("0.2.5", source=str(self.manifest))
        self.assertFalse(info.available)

    def test_download_and_verify(self):
        data = updates.fetch_manifest(str(self.manifest))
        out_dir = self.dir / "out"
        path = updates.download_asset(data["assets"][self.key],
                                      dest_dir=out_dir)
        self.assertEqual(path.name, self.asset.name)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertFalse(any(out_dir.glob("*.part")))

    def test_bad_sha_is_rejected(self):
        self.write_manifest(sha="0" * 64)
        data = updates.fetch_manifest(str(self.manifest))
        with self.assertRaises(ValueError):
            updates.download_asset(data["assets"][self.key],
                                   dest_dir=self.dir / "out")
        self.assertFalse((self.dir / "out" / self.asset.name).exists())

    def test_missing_sha_is_rejected(self):
        self.write_manifest(sha="")
        data = updates.fetch_manifest(str(self.manifest))
        with self.assertRaises(ValueError):
            updates.download_asset(data["assets"][self.key],
                                   dest_dir=self.dir / "out")

    def test_bad_size_is_rejected(self):
        self.write_manifest(size=1)
        data = updates.fetch_manifest(str(self.manifest))
        with self.assertRaises(ValueError):
            updates.download_asset(data["assets"][self.key],
                                   dest_dir=self.dir / "out")

    def test_missing_latest_is_rejected(self):
        self.manifest.write_text(json.dumps({"assets": {}}),
                                 encoding="utf-8")
        with self.assertRaises(ValueError):
            updates.fetch_manifest(str(self.manifest))


if __name__ == "__main__":
    unittest.main()
