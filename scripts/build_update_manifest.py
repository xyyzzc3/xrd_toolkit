#!/usr/bin/env python3
"""生成软件更新用的 docs/update.json（2026-12-07）。

用法（在仓库根）：

    python scripts/build_update_manifest.py \
        --version 0.2.6 \
        --notes-file /tmp/notes.md \
        --asset windows=dist/XRD-Toolkit-windows.zip \
        --asset macos-arm64=dist/XRD-Toolkit-macos-apple-silicon.zip \
        --asset macos-x86_64=dist/XRD-Toolkit-macos-intel.zip

每个 `--asset 平台=文件` 会算 SHA256 与大小，URL 默认指向
`https://github.com/xyyzzc3/xrd_toolkit/releases/download/v<version>/<文件名>`。
输出默认是仓库根的 `update.json`；release workflow 会把它作为 Release
附件上传，App 从
`https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/update.json`
读取。

发布流程：CI 收齐三个 zip 后跑这个脚本，把 `update.json` 和 zip 一起挂
Release——不再需要手动提交 Pages 文件。测试/内网镜像可用
`XRD_UPDATE_MANIFEST` 指向别的 manifest。
"""
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "update.json"
REPO = "xyyzzc3/xrd_toolkit"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(version: str, notes: str, assets: dict, out: Path,
          released: str = "") -> dict:
    tag = version if version.startswith("v") else f"v{version}"
    clean_version = version[1:] if version.startswith("v") else version
    payload = {
        "schema": 1,
        "latest": clean_version,
        "released": released or date.today().isoformat(),
        "notes": notes,
        "assets": {},
    }
    for key, path in assets.items():
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"更新包不存在：{path}")
        name = path.name
        payload["assets"][key] = {
            "name": name,
            "url": f"https://github.com/{REPO}/releases/download/{tag}/{name}",
            "size": path.stat().st_size,
            "sha256": _sha256(path),
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True,
                        help="版本号，如 0.2.6（可带 v）")
    parser.add_argument("--notes-file", default="",
                        help="更新说明 Markdown/纯文本文件")
    parser.add_argument("--notes", default="", help="更新说明（短文本）")
    parser.add_argument("--released", default="",
                        help="发布日期；默认今天")
    parser.add_argument("--asset", action="append", default=[],
                        metavar="PLATFORM=PATH",
                        help="平台=更新包文件；可重复")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    notes = args.notes
    if args.notes_file:
        notes = Path(args.notes_file).read_text(encoding="utf-8")
    assets = {}
    for item in args.asset:
        if "=" not in item:
            parser.error(f"--asset 需要 平台=路径：{item!r}")
        key, path = item.split("=", 1)
        assets[key.strip()] = path.strip()
    if not assets:
        parser.error("至少给一个 --asset")
    out = Path(args.out)
    payload = build(args.version, notes, assets, out,
                    released=args.released)
    print(f"已写 {out}：{payload['latest']}，{len(payload['assets'])} 个附件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
