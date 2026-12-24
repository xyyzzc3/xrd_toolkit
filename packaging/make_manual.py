#!/usr/bin/env python3
"""把 docs/快速上手.md + docs/使用说明.md 生成**唯一的自包含 HTML**。

2026-12-24 用户拍板：说明书只有一个入口，打开默认显示「简洁版」，页面顶部
按钮切到「完整版」；两个版本仍在同一个 docs/使用说明.html 里（截图 base64
内嵌、CSS/JS 内联），桌面端/打包/网站都不变。

构建约定：
  * docs/使用说明.md 作为完整版，标题 id 原样保留——网站/README 里已有的
    #2 / #5-mask / #12-html 等锚点继续有效；
  * docs/快速上手.md 作为简洁版，标题 id 加 quick- 前缀避免和完整版冲突；
  * 页面默认简洁（完整 section 带 hidden）；JS 根据 #full 或完整版章节锚点
    自动切到完整版并滚动；无 JS 时回退显示完整版。

用法：python packaging/make_manual.py
"""
import base64
import re
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "docs" / "使用说明.md"          # 完整版
QUICK_SRC = ROOT / "docs" / "快速上手.md"     # 简洁版
OUT = ROOT / "docs" / "使用说明.html"

SWITCH_HTML = """<nav class="manual-switch" id="manual-switch" aria-label="说明书版本切换">
  <button type="button" class="view-btn active" data-view="quick" aria-pressed="true">简洁版</button>
  <button type="button" class="view-btn" data-view="full" aria-pressed="false">完整版</button>
  <span class="switch-hint">默认简洁版 · 需要全部细节可切换到完整版</span>
</nav>"""

SCRIPT = """<script>
(function () {
  var quick = document.getElementById("quick-view");
  var full = document.getElementById("full-view");
  var btnQ = document.querySelector('[data-view="quick"]');
  var btnF = document.querySelector('[data-view="full"]');
  if (!quick || !full || !btnQ || !btnF) return;
  var baseUrl = window.location.href.split("#")[0];

  function setView(mode, keepHash) {
    var showFull = mode === "full";
    quick.hidden = showFull;
    full.hidden = !showFull;
    btnQ.classList.toggle("active", !showFull);
    btnF.classList.toggle("active", showFull);
    btnQ.setAttribute("aria-pressed", String(!showFull));
    btnF.setAttribute("aria-pressed", String(showFull));
    if (!keepHash) {
      try {
        history.replaceState(null, "", showFull ? baseUrl + "#full" : baseUrl);
      } catch (e) {}
    }
  }

  function targetOf(hash) {
    if (!hash || hash === "#") return null;
    var id = hash.slice(1);
    try { id = decodeURIComponent(id); } catch (e) {}
    if (!id) return null;
    return document.getElementById(id);
  }

  function showHashTarget(scroll) {
    var hash = window.location.hash || "";
    if (!hash || hash === "#") return false;
    if (hash === "#full" || hash === "#full-view") {
      setView("full", true);
      if (scroll) window.scrollTo(0, 0);
      return true;
    }
    var el = targetOf(hash);
    if (el && full.contains(el)) {
      setView("full", true);
      if (scroll) setTimeout(function () {
        if (el.scrollIntoView) el.scrollIntoView();
      }, 0);
      return true;
    }
    if (el && quick.contains(el)) {
      setView("quick", true);
      if (scroll) setTimeout(function () {
        if (el.scrollIntoView) el.scrollIntoView();
      }, 0);
      return true;
    }
    return false;
  }

  function switchWithHash(mode) {
    setView(mode, true);
    try {
      history.replaceState(null, "",
        mode === "full" ? baseUrl + "#full" : baseUrl);
    } catch (e) {}
    window.scrollTo(0, 0);
  }

  btnQ.addEventListener("click", function () { switchWithHash("quick"); });
  btnF.addEventListener("click", function () { switchWithHash("full"); });

  document.addEventListener("click", function (ev) {
    var node = ev.target, a = null;
    while (node && node !== document) {
      if (node.tagName && node.tagName.toLowerCase() === "a") {
        a = node;
        break;
      }
      node = node.parentNode;
    }
    if (!a) return;
    var href = a.getAttribute("href") || "";
    if (href.charAt(0) !== "#" || href.length < 2) return;
    if (href === "#full" || href === "#full-view") {
      ev.preventDefault();
      switchWithHash("full");
      return;
    }
    var el = targetOf(href);
    if (el && full.contains(el)) {
      ev.preventDefault();
      setView("full", true);
      try { history.replaceState(null, "", baseUrl + href); } catch (e) {}
      setTimeout(function () {
        if (el.scrollIntoView) el.scrollIntoView();
      }, 0);
    } else if (el && quick.contains(el)) {
      ev.preventDefault();
      setView("quick", true);
      try { history.replaceState(null, "", baseUrl + href); } catch (e) {}
      setTimeout(function () {
        if (el.scrollIntoView) el.scrollIntoView();
      }, 0);
    }
  });

  window.addEventListener("hashchange", function () { showHashTarget(true); });
  if (!showHashTarget(true)) setView("quick", true);
})();
</script>"""

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>XRD Toolkit 使用说明</title>
<style>
  body {{ max-width: 760px; margin: 1.2rem auto 2.2rem; padding: 0 1.1rem;
         font-family: -apple-system, "PingFang SC", "Microsoft YaHei",
                      "Segoe UI", sans-serif; line-height: 1.75;
         color: #1c2733; }}
  h1 {{ font-size: 1.7rem; border-bottom: 2px solid #e3e8ee;
        padding-bottom: .5rem; }}
  h2 {{ font-size: 1.25rem; margin-top: 2.2rem; color: #11324f; }}
  h1, h2, h3 {{ scroll-margin-top: 3.6rem; }}
  img {{ display: block; max-width: 100%; height: auto; margin: .9rem auto;
        border: 1px solid #dde3ea; border-radius: 6px; }}
  p > em:only-child {{ display: block; margin: -.4rem 0 1.1rem;
        text-align: center; color: #5b6b7b; font-size: .92em; }}
  .manual-switch {{ position: sticky; top: 0; z-index: 20;
        display: flex; align-items: center; gap: .45rem;
        margin: 0 0 1rem; padding: .55rem 0;
        background: rgba(255, 255, 255, .96);
        border-bottom: 1px solid #dde3ea; }}
  .manual-switch .view-btn {{ padding: .3rem .85rem; border-radius: 6px;
        border: 1px solid #b3c1d0; background: #f7f9fc;
        color: #1c2733; font: inherit; font-size: .92rem; cursor: pointer; }}
  .manual-switch .view-btn:hover {{ background: #e6edf6; }}
  .manual-switch .view-btn.active {{ background: #1d5496; color: #fff;
        border-color: #1d5496; font-weight: 600; }}
  .manual-switch .switch-hint {{ margin-left: auto; color: #5b6b7b;
        font-size: .82rem; }}
  [hidden] {{ display: none !important; }}
  .toc {{ background: #f7f9fb; border: 1px solid #dde3ea;
         border-radius: 6px; padding: .6rem 1rem; margin: 1.2rem 0; }}
  .toc > ul {{ margin: .3rem 0; padding-left: 1.1rem; }}
  .toc a {{ color: #1d5496; text-decoration: none; }}
  .toc a:hover {{ text-decoration: underline; }}
  details {{ background: #f7f9fb; border: 1px solid #dde3ea;
            border-radius: 6px; padding: .45rem .9rem; margin: 1rem 0; }}
  summary {{ cursor: pointer; color: #1d5496; font-weight: 600; }}
  details[open] summary {{ margin-bottom: .35rem; }}
  code, pre {{ font-family: Menlo, Consolas, monospace; font-size: .92em; }}
  code {{ background: #f2f5f8; padding: .1em .35em; border-radius: 4px; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #dde3ea; padding: .45rem .6rem;
            text-align: left; }}
  th {{ background: #f6f8fa; }}
  blockquote {{ margin: 0; padding: .4rem 1rem; color: #5b6b7b;
                border-left: 4px solid #cbd5e0; background: #fafbfc; }}
  hr {{ border: none; border-top: 1px solid #e3e8ee; margin: 2.5rem 0; }}
  @media print {{ .manual-switch {{ position: static; }} }}
</style>
<noscript><style>
  .manual-switch {{ display: none !important; }}
  #quick-view {{ display: none !important; }}
  #full-view[hidden] {{ display: block !important; }}
</style></noscript>
</head>
<body>
{switch_html}
{body}
{script}
</body>
</html>
"""


def inline_images(html: str, base: Path) -> str:
    """把 <img src="相对路径"> 换成 base64 内嵌（自包含的关键一步）。

    注意 markdown 的输出是 `<img alt="…" src="…" />`——**src 不一定紧跟
    在 `<img` 后面**（第一版按 `<img src=` 匹配，一张图都没换到，
    自包含变成了空壳还默默"成功"，现在加了一道数量断言兜底）。
    """
    def repl(m):
        head, src = m.group(1), m.group(2)
        path = (base / src).resolve()
        if not path.is_file():
            raise SystemExit(f"！图片找不到：{path}")
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'{head}src="data:image/png;base64,{data}"'
    return re.sub(r'(<img\b[^>]*?)src="([^"]+)"', repl, html)


def _render(text: str) -> str:
    return markdown.markdown(
        text, extensions=["tables", "fenced_code", "toc", "md_in_html",
                          "attr_list"],
        extension_configs={"toc": {"toc_depth": "2"}})


def main() -> int:
    full_text = SRC.read_text(encoding="utf-8")
    quick_text = QUICK_SRC.read_text(encoding="utf-8")
    n_src = (len(re.findall(r"!\[[^\]]*\]\(", full_text))
             + len(re.findall(r"!\[[^\]]*\]\(", quick_text)))

    full_html = _render(full_text)
    quick_html = _render(quick_text)
    # 简洁版自己的标题 id 加前缀，避免抢走完整版/网站已有的锚点 id
    quick_html = re.sub(r'\bid="([^"]+)"', r'id="quick-\1"', quick_html)

    quick_section = (
        '<section class="manual-view" id="quick-view">\n'
        + quick_html + "\n</section>")
    full_section = (
        '<section class="manual-view" id="full-view" hidden>\n'
        + full_html + "\n</section>")
    body = inline_images(quick_section + "\n" + full_section, SRC.parent)
    n_hit = body.count("data:image/png")
    if n_src != n_hit:            # 自包含是硬要求，数量对不上就当场报错
        raise SystemExit(f"！内嵌数量不符：源 {n_src} 张、内嵌 {n_hit} 张")
    OUT.write_text(
        TEMPLATE.format(switch_html=SWITCH_HTML, body=body, script=SCRIPT),
        encoding="utf-8")
    kb = OUT.stat().st_size // 1024
    print(f"✓ {OUT}（简洁+完整、自包含 {n_hit} 张截图，{kb} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
