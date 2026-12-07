#!/usr/bin/env python3
"""发布/更新一个扩展相库包（2026-12-07）。

输入一个包目录（至少含 .cif，可选 `library.json` / `SOURCES.md`），
生成：

    docs/phase_libraries/<id>.zip
    docs/phase_libraries/index.json   # 新增/更新这个 id 的条目

之后提交并 push `docs/phase_libraries/`，GitHub Pages 部署完成后，
用户打开「相库…」或点 `[刷新列表]` 就能看到新库并下载。

用法：
    python scripts/publish_phase_library.py \
        --folder path/to/pack \
        --id my-pack \
        --name "我的相库" \
        --version 1.1 \
        --materials "电池,正极" \
        --description "..." \
        --license "COD; see SOURCES.md"

版本号必须由发布者递增；App 用它判断“可更新”。大库/完整库不在本脚本
范围内（需要索引/许可/托管，另做）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "phase_libraries"
DEFAULT_INDEX = DEFAULT_OUT / "index.json"
_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


def publish(folder, pack_id, *, name=None, version="1.0", description="",
            materials=(), license="", out_dir=None, index_path=None,
            updated=None) -> dict:
    """打包一个目录并更新 index.json；返回写入的 manifest 条目。"""
    folder = Path(folder)
    pack_id = str(pack_id or "").strip()
    if not folder.is_dir():
        raise FileNotFoundError(f"包目录不存在：{folder}")
    if not pack_id or pack_id in (".", "..") or not _ID_RE.match(pack_id):
        raise ValueError(f"相库 id 非法：{pack_id!r}")
    version = str(version or "").strip()
    if not version:
        raise ValueError("必须给版本号（内容变了就递增）")
    cifs = sorted(folder.rglob("*.cif"))
    if not cifs:
        raise ValueError(f"包目录里没有 .cif：{folder}")

    out_dir = Path(out_dir or DEFAULT_OUT)
    index_path = Path(index_path or (out_dir / "index.json"))
    out_dir.mkdir(parents=True, exist_ok=True)

    existing = {}
    info_path = folder / "library.json"
    if info_path.is_file():
        try:
            existing = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
    if not isinstance(existing, dict):
        existing = {}

    materials_list = [str(item).strip() for item in materials
                      if str(item).strip()]
    if not materials_list:
        materials_list = list(existing.get("materials") or [])
    meta = {
        "id": pack_id,
        "name": str(name or existing.get("name") or pack_id),
        "description": str(description or existing.get("description") or ""),
        "materials": materials_list,
        "version": version,
        "license": str(license or existing.get("license")
                       or "see SOURCES.md"),
        "cif_count": len(cifs),
    }

    staging = Path(tempfile.mkdtemp(prefix="xrd_publish_"))
    try:
        pack_dir = staging / pack_id
        shutil.copytree(folder, pack_dir, dirs_exist_ok=True)
        (pack_dir / "library.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        zip_path = out_dir / f"{pack_id}.zip"
        tmp_zip = zip_path.with_name(zip_path.name + ".tmp")
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(pack_dir.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(staging).as_posix())
        os.replace(tmp_zip, zip_path)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    entry = {
        **meta,
        "size": zip_path.stat().st_size,
        "sha256": _sha256(zip_path),
        "url": zip_path.name,
    }
    data = _read_json(index_path, {"version": 1, "libraries": []})
    if not isinstance(data.get("libraries"), list):
        raise ValueError(f"index.json 格式不对：{index_path}")
    libraries = [item for item in data["libraries"]
                 if isinstance(item, dict) and item.get("id") != pack_id]
    libraries.append(entry)
    data["version"] = int(data.get("version") or 1)
    data["updated"] = str(updated or date.today().isoformat())
    data["libraries"] = libraries
    _write_json_atomic(index_path, data)
    return entry


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", required=True, help="包目录（至少含 .cif）")
    parser.add_argument("--id", required=True, help="库 id（文件名/URL 用）")
    parser.add_argument("--name", default="", help="显示名")
    parser.add_argument("--version", required=True,
                        help="版本号；内容变了必须递增")
    parser.add_argument("--description", default="")
    parser.add_argument("--materials", default="",
                        help="方向标签，逗号分隔")
    parser.add_argument("--license", default="")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--index", default="")
    parser.add_argument("--updated", default="")
    args = parser.parse_args(argv)
    materials = [x.strip() for x in args.materials.split(",") if x.strip()]
    entry = publish(
        args.folder, args.id, name=args.name, version=args.version,
        description=args.description, materials=materials,
        license=args.license, out_dir=args.out,
        index_path=(args.index or str(Path(args.out) / "index.json")),
        updated=args.updated)
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    print(f"已写入：{Path(args.out) / entry['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
