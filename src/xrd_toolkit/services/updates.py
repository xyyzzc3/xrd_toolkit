"""软件更新检查与更新包下载（2026-12-07）。

默认离线、按需联网：只有用户点「检查更新」时才发请求，不做后台轮询，
也没有任何遥测。manifest 默认是 Release 附件
（`releases/latest/download/update.json`，由 release workflow 生成），
也可以是测试/内网的静态 JSON：

    {
      "schema": 1,
      "latest": "0.2.6",
      "released": "2026-12-10",
      "notes": "本次更新说明…",
      "assets": {
        "windows": {
          "url": "https://github.com/.../XRD-Toolkit-windows.zip",
          "size": 123456789,
          "sha256": "…",
          "name": "XRD-Toolkit-windows-0.2.6.zip"
        },
        "macos-arm64": {...},
        "macos-x86_64": {...}
      }
    }

相对 URL 按 manifest 所在地址解析；测试/内网可用
`XRD_UPDATE_MANIFEST` 指向本地文件或另一个 URL。

下载只负责“拿到并校验”：写入 `OUTPUTS_DIR/updates/`，SHA256 不符就删掉
临时文件并报错。安装/替换由界面引导用户完成（1.0 再考虑全自动）。
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from xrd_toolkit import paths

# 0.2.6 起更新清单作为 Release 附件自动生成：
# https://github.com/.../releases/latest/download/update.json
# 这样发版 workflow 不用再手动提交 Pages 文件；测试/内网镜像仍可用
# XRD_UPDATE_MANIFEST 覆盖。
DEFAULT_MANIFEST_URL = (
    "https://github.com/xyyzzc3/xrd_toolkit/"
    "releases/latest/download/update.json")
RELEASES_URL = "https://github.com/xyyzzc3/xrd_toolkit/releases/latest"
MANIFEST_ENV = "XRD_UPDATE_MANIFEST"
_CHUNK = 64 * 1024


def manifest_source() -> str:
    return os.environ.get(MANIFEST_ENV, DEFAULT_MANIFEST_URL)


def updates_dir() -> Path:
    """下载的更新包默认落点（用户可写区，不碰程序目录）。"""
    return Path(paths.OUTPUTS_DIR) / "updates"


def version_tuple(text) -> tuple:
    """版本串 → 可比较的整数元组；非数字后缀忽略（0.3.0rc1 → 0,3,0,1）。"""
    numbers = re.findall(r"\d+", str(text or ""))
    return tuple(int(item) for item in numbers[:6]) or (0,)


def is_newer(latest, current) -> bool:
    """latest 是否比 current 新（按数字段逐段比较，缺位补 0）。"""
    a = version_tuple(latest)
    b = version_tuple(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def platform_key() -> str:
    """当前平台在 manifest.assets 里的键；没有对应包时返回空串。"""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        machine = platform.machine().lower()
        return "macos-arm64" if machine in ("arm64", "aarch64") \
            else "macos-x86_64"
    return ""


def _load_json(source: str) -> dict:
    if source.startswith(("http://", "https://")):
        request = urllib.request.Request(
            source, headers={"User-Agent": "XRD-Toolkit-updater"})
        with urllib.request.urlopen(request, timeout=8) as resp:
            data = resp.read()
        return json.loads(data.decode("utf-8"))
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def _resolve_url(source: str, url: str) -> str:
    """manifest 里的相对地址 → 可下载地址（HTTP 或 file://）。"""
    url = str(url or "").strip()
    if not url:
        return ""
    if url.startswith(("http://", "https://", "file://")):
        return url
    if source.startswith(("http://", "https://")):
        return urllib.parse.urljoin(source, url)
    base = Path(source).expanduser().parent
    return (base / url).resolve().as_uri()


def fetch_manifest(source: str = None) -> dict:
    """读更新 manifest；校验基本结构并把相对 URL 解析成绝对地址。

    返回的 dict 带 `_source`；每个 asset 带 `_url`。格式不对抛 ValueError。
    """
    src = str(source or manifest_source())
    fetch_src = src
    if src.startswith(("http://", "https://")):
        sep = "&" if "?" in src else "?"
        fetch_src = f"{src}{sep}_={int(time.time())}"
    data = _load_json(fetch_src)
    if not isinstance(data, dict):
        raise ValueError("更新 manifest 顶层不是对象")
    latest = str(data.get("latest") or "").strip()
    if not latest:
        raise ValueError("更新 manifest 缺少 latest 版本号")
    assets = data.get("assets")
    if assets is None:
        assets = {}
    if not isinstance(assets, dict):
        raise ValueError("更新 manifest 的 assets 不是对象")
    clean = {}
    for key, entry in assets.items():
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        item["_url"] = _resolve_url(src, item.get("url"))
        clean[str(key)] = item
    data["assets"] = clean
    data["_source"] = src
    return data


@dataclass
class UpdateInfo:
    """一次检查的结果（界面只读这个对象）。"""

    current: str
    latest: str
    available: bool
    notes: str = ""
    released: str = ""
    asset: dict = None
    source: str = ""


def check_for_update(current: str = None, source: str = None) -> UpdateInfo:
    """检查是否有新版本；不下载任何东西。"""
    from xrd_toolkit import __version__
    current = str(current or __version__)
    data = fetch_manifest(source)
    latest = str(data.get("latest") or "").strip()
    key = platform_key()
    asset = (data.get("assets") or {}).get(key)
    return UpdateInfo(
        current=current,
        latest=latest,
        available=is_newer(latest, current),
        notes=str(data.get("notes") or ""),
        released=str(data.get("released") or ""),
        asset=asset if isinstance(asset, dict) else None,
        source=str(data.get("_source") or ""),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_name(asset: dict) -> str:
    name = str(asset.get("name") or "").strip()
    if name:
        return Path(name).name
    url = str(asset.get("_url") or asset.get("url") or "")
    parsed = urllib.parse.urlparse(url)
    return Path(urllib.parse.unquote(parsed.path)).name or "update.zip"


def download_asset(asset: dict, dest_dir=None, progress=None) -> Path:
    """下载一个更新包并校验 SHA256/大小；返回保存路径。

    progress(done, total) 可选；total 为 0 表示未知。SHA256 不符或大小
    不符会删除临时文件并抛 ValueError——绝不把未校验的包交给用户。
    """
    if not isinstance(asset, dict):
        raise ValueError("更新包信息格式不对")
    url = str(asset.get("_url") or asset.get("url") or "")
    if not url:
        raise ValueError("更新包缺少下载地址")
    want_sha = str(asset.get("sha256") or "").strip().lower()
    if not want_sha:
        raise ValueError("更新包缺少 SHA256，拒绝下载未校验的文件")
    try:
        want_size = int(asset.get("size"))
    except (TypeError, ValueError):
        want_size = 0

    target_dir = Path(dest_dir) if dest_dir is not None else updates_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    final = target_dir / _download_name(asset)
    fd, tmp_name = tempfile.mkstemp(
        prefix="xrd_update_", suffix=".part", dir=target_dir)
    tmp = Path(tmp_name)
    os.close(fd)
    done = 0
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "XRD-Toolkit-updater"})
        with urllib.request.urlopen(request, timeout=30) as resp, \
                open(tmp, "wb") as out:
            total = want_size
            header = resp.headers.get("Content-Length")
            if not total and header:
                try:
                    total = int(header)
                except ValueError:
                    total = 0
            if callable(progress):
                progress(0, total)
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if callable(progress):
                    progress(done, total)
        if want_size and done != want_size:
            raise ValueError(
                f"更新包大小不符：下载 {done} B，manifest 写 {want_size} B")
        actual = _sha256(tmp)
        if actual != want_sha:
            raise ValueError(
                "更新包 SHA256 校验失败（文件可能损坏或被替换）")
        os.replace(tmp, final)
        return final
    finally:
        tmp.unlink(missing_ok=True)
