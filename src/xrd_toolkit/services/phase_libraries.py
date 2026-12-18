"""可下载的扩展相库（2026-12-02）。

内置精选相库随包发布，扩展库按材料方向单独下载：

  * manifest 是一份 JSON（`index.json`），列出库 id、名称、方向、大小、
    SHA256、下载地址与许可说明；
  * 下载后校验 SHA256、安全解压到**用户目录**
    （`OUTPUTS_DIR/phase_libraries/<id>`，绝不写进只读的包目录）；
  * 也支持"从文件安装"—下载好的 zip 直接导入，离线可用。

manifest 地址默认指向官网 Pages；测试/内网可用
`XRD_PHASE_LIBRARY_MANIFEST` 指向本地文件或另一个 URL。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from xrd_toolkit import paths

DEFAULT_MANIFEST_URL = (
    "https://xyyzzc3.github.io/xrd_toolkit/phase_libraries/index.json")
MANIFEST_ENV = "XRD_PHASE_LIBRARY_MANIFEST"

# 外部开放晶体数据库（2026-12-15）：只提供入口链接与说明，软件不代下载这些
# 外部库数据；官方扩展相库另行在包内 SOURCES.md 写明来源与许可。
EXTERNAL_SOURCES = (
    {
        "name": "COD · Crystallography Open Database",
        "url": "https://www.crystallography.net/cod/",
        "note": ("开放晶体结构库：按化学式、元素或空间群搜索，条目页点 CIF "
                 "下载。数据以 CC0 公有领域发布；使用或发表时请引用原始文献。"),
    },
    {
        "name": "AMCSD · American Mineralogist Crystal Structure Database",
        "url": "https://www.rruff.net/amcsd/",
        "note": ("矿物晶体结构库：按矿物名或化学式搜索并下载 CIF。"
                 "使用与再分发请以 AMCSD 官方条款为准，并引用原始文献。"),
    },
    {
        "name": "Materials Project",
        "url": "https://materialsproject.org/",
        "note": ("计算材料结构库（DFT）：注册免费账号后下载 CIF；晶胞为"
                 "计算值，可能与实验值有偏差。数据为 CC BY 4.0，使用或"
                 "发表请按页面要求引用。"),
    },
)


def libraries_root() -> Path:
    """扩展库安装目录（开发/打包都落在用户可写区）。"""
    return Path(paths.OUTPUTS_DIR) / "phase_libraries"


def manifest_source() -> str:
    return os.environ.get(MANIFEST_ENV, DEFAULT_MANIFEST_URL)


def _load_json(source: str) -> dict:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=8) as resp:
            data = resp.read()
        return json.loads(data.decode("utf-8"))
    return json.loads(Path(source).expanduser().read_text(encoding="utf-8"))


def bundled_manifest():
    """随包离线 manifest（没有就 None）；给管理页立即显示用。"""
    fallback = paths.phase_packs_dir() / "index.json"
    if not fallback.is_file():
        return None
    try:
        data = _load_json(str(fallback))
    except (OSError, ValueError):
        return None
    data["_offline"] = True
    return data


def fetch_manifest(source: str = None) -> dict:
    """读 manifest；返回 dict（含 `libraries` 列表）。地址相对 manifest 解析。"""
    src = str(source or manifest_source())
    fetch_src = src
    if src.startswith(("http://", "https://")):
        # Pages CDN 会缓存 index.json：带一个时间戳参数，保证新库马上可见
        sep = "&" if "?" in src else "?"
        fetch_src = f"{src}{sep}_={int(time.time())}"
    try:
        data = _load_json(fetch_src)
    except Exception:
        # 在线列表未发布 / 网络超时：退回随包的离线 manifest（四个方向库
        # 已随包，点"下载并安装"就是从本地 zip 安装）
        fallback = bundled_manifest()
        if fallback is None:
            raise
        data = fallback
        src = str(paths.phase_packs_dir() / "index.json")
    if not isinstance(data, dict) or not isinstance(
            data.get("libraries"), list):
        raise ValueError("相库 manifest 格式不对：缺少 libraries 列表")
    base = src if src.startswith(("http://", "https://")) else (
        Path(src).expanduser().resolve().as_uri())
    for entry in data["libraries"]:
        if not isinstance(entry, dict) or not entry.get("id"):
            raise ValueError("相库 manifest 里有条目缺少 id")
        entry["_base"] = base
        url = str(entry.get("url") or "")
        if url:
            entry["_url"] = urllib.parse.urljoin(base, url)
    return data


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    base = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if target != base and base not in target.parents:
            raise ValueError(f"压缩包里有越界路径：{member.filename}")
    zf.extractall(dest)


def _library_root(folder: Path) -> Path:
    """zip 里可能包了一层目录：找到真正放 CIF 的那一层。"""
    if any(folder.glob("*.cif")):
        return folder
    children = [p for p in folder.iterdir() if p.is_dir()]
    if len(children) == 1 and any(children[0].glob("*.cif")):
        return children[0]
    return folder


def _read_info(folder: Path, fallback_id: str = None) -> dict:
    info_path = folder / "library.json"
    info = {}
    if info_path.is_file():
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
    if not isinstance(info, dict):
        info = {}
    cifs = sorted(folder.glob("*.cif"))
    lid = str(info.get("id") or fallback_id or folder.name)
    return {
        "id": lid,
        "name": str(info.get("name") or lid),
        "description": str(info.get("description") or ""),
        "materials": list(info.get("materials") or []),
        "version": str(info.get("version") or ""),
        "license": str(info.get("license") or ""),
        "cif_count": len(cifs),
        "path": str(folder),
    }


def install_from_zip(zip_path, *, root=None, replace=True) -> dict:
    """把一个库 zip 安装到用户目录，返回库信息。

    校验：zip 里至少有一张 `.cif`；解压路径不许逃出目标目录。
    同名库默认覆盖（GUI 会先确认）；`replace=False` 时已存在则报错。
    """
    src = Path(zip_path)
    root = Path(root or libraries_root())
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="xrd_lib_", dir=str(root)))
    try:
        with zipfile.ZipFile(src) as zf:
            _safe_extract(zf, staging)
        folder = _library_root(staging)
        cifs = list(folder.glob("*.cif"))
        if not cifs:
            raise ValueError("这个压缩包里没有 .cif 文件")
        info = _read_info(folder, fallback_id=src.stem)
        lid = str(info.get("id") or "")
        if not lid or lid in (".", "..") or "/" in lid or "\\" in lid:
            raise ValueError(f"相库 id 非法：{lid!r}")
        dest = root / lid
        if dest.exists() and not replace:
            raise FileExistsError(f"相库已存在：{info['id']}")
        # 更新时先给旧目录改名备份，新目录成功落位后再删除备份；
        # move 失败则恢复旧目录，避免“更到一半旧库没了”。
        backup = None
        if dest.exists():
            backup = root / f".{lid}.old-{os.getpid()}-{int(time.time() * 1000)}"
            os.replace(dest, backup)
        try:
            shutil.move(str(folder), str(dest))
        except Exception:
            if backup is not None and backup.exists():
                shutil.rmtree(dest, ignore_errors=True)
                os.replace(backup, dest)
            raise
        else:
            if backup is not None:
                shutil.rmtree(backup, ignore_errors=True)
        info = _read_info(dest, fallback_id=info["id"])
        return info
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def download_library(entry, *, root=None, progress=None, replace=True) -> dict:
    """按 manifest 条目下载并安装；进度回调 `progress(done, total)`。"""
    url = str(entry.get("_url") or entry.get("url") or "")
    if not url:
        raise ValueError(f"相库 {entry.get('id')} 没有下载地址")
    want = str(entry.get("sha256") or "").strip().lower()
    if not want:
        raise ValueError(
            f"相库 {entry.get('id')} 缺少 SHA256，拒绝下载未校验的文件")
    root = Path(root or libraries_root())
    root.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="xrd_lib_", suffix=".zip",
                                    dir=str(root))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, \
                open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if _sha256(tmp) != want:
            raise ValueError(f"相库 {entry.get('id')} 的 SHA256 校验失败")
        return install_from_zip(tmp, root=root, replace=replace)
    finally:
        tmp.unlink(missing_ok=True)


def installed_libraries(root=None) -> list:
    """已安装的扩展库列表（按名称排序）；缺 library.json 的目录也算。"""
    base = Path(root or libraries_root())
    if not base.is_dir():
        return []
    out = []
    for folder in sorted(p for p in base.iterdir()
                         if p.is_dir() and not p.name.startswith(".")):
        if not any(folder.glob("*.cif")):
            continue
        out.append(_read_info(folder))
    return sorted(out, key=lambda item: (item["name"], item["id"]))


def remove_library(library_id: str, *, root=None) -> bool:
    """删除一个已安装库（只删用户目录下的子目录）。"""
    lid = str(library_id or "")
    if not lid or lid in (".", "..") or "/" in lid or "\\" in lid:
        raise ValueError(f"非法的库 id：{library_id!r}")
    target = Path(root or libraries_root()) / lid
    if target.is_dir():
        shutil.rmtree(target)
        return True
    return False
