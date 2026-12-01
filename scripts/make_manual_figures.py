#!/usr/bin/env python3
"""生成说明书配图（showcase/manual/*.png，2026-12-01）。

素材是 `make_gui_shots.py` 拍好的 1600×1000 展示图；这里只做两件事：
**裁出关键区域** + **画编号圆圈/红框**（图注文字写在说明书里，图上不
放中文，避免字体依赖）。改界面后先重拍展示图，再跑本脚本：

    python scripts/make_gui_shots.py
    python scripts/make_manual_figures.py
"""
from __future__ import annotations

from pathlib import Path

from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "showcase" / "gui"
OUT = ROOT / "showcase" / "manual"
FONT_PATH = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans-Bold.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def figure(name: str, src: str, *, crop=None, width=None,
           marks=(), radius=13, number_size=16) -> None:
    """裁图 + 编号标记。

    marks: (编号, (x, y), (x0, y0, x1, y1) 或 None)，坐标是**原图**像素。
    圆圈画在 (x, y)，红框画在给定矩形上。
    """
    img = Image.open(SRC / src).convert("RGB")
    ox = oy = 0
    if crop is not None:
        ox, oy = crop[0], crop[1]
        img = img.crop(crop)
    draw = ImageDraw.Draw(img)
    for label, (x, y), rect in marks:
        x, y = int(x - ox), int(y - oy)
        if rect is not None:
            draw.rectangle((rect[0] - ox, rect[1] - oy,
                            rect[2] - ox, rect[3] - oy),
                           outline="#c0392b", width=2)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill="#c0392b", outline="white", width=2)
        font = _font(number_size)
        box = draw.textbbox((0, 0), label, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        draw.text((x - tw / 2 - box[0], y - th / 2 - box[1]),
                  label, font=font, fill="white")
    if width and img.width != width:
        height = round(img.height * width / img.width)
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    img.save(path, optimize=True)
    print(f"✓ {path.relative_to(ROOT)}  ({width or img.width}px)")


def main() -> int:
    # 主窗口地图：六个区域（圆圈压在区域角上，不挡控件文字）
    figure("manual_map.png", "gui_main.png", width=1600, radius=16,
           number_size=19, marks=(
               ("1", (8, 120), (8, 52, 218, 128)),        # 文件栏
               ("2", (172, 36), (172, 4, 262, 42)),       # 工具栏
               ("3", (306, 780), (306, 44, 1272, 800)),   # 绘图区
               ("4", (1288, 780), (1288, 44, 1592, 800)),  # 参数坞
               ("5", (306, 950), (306, 850, 1272, 970)),  # 日志
               ("6", (306, 838), (306, 812, 1272, 846)),  # 底栏
           ))
    # 上手第一步：打开 + 勾选 + [1D]
    figure("manual_quick_open.png", "gui_main.png",
           crop=(0, 0, 700, 240), marks=(
               ("1", (8, 96), (8, 52, 218, 96)),
               ("2", (8, 166), (8, 126, 218, 166)),
               ("3", (174, 42), (174, 4, 262, 42)),
           ))
    # 导出按钮
    figure("manual_export_dock.png", "gui_main.png",
           crop=(0, 40, 620, 132), marks=(
               ("1", (445, 56), (445, 56, 535, 82)),
           ))
    # 校准：自动按钮 + 环位偏差 + 结论
    figure("manual_calib_table.png", "gui_calib.png", width=700,
           crop=(1165, 380, 1500, 890), marks=(
               ("1", (1218, 410), (1218, 410, 1485, 445)),
               ("2", (1185, 655), (1175, 648, 1495, 675)),
               ("3", (1185, 815), (1175, 800, 1495, 852)),
           ))
    # 下列是纯裁图：图注写清从上到下是什么，图上不再画标记
    figure("manual_mask_tools.png", "gui_mask.png", width=800,
           crop=(1200, 240, 1600, 1000))
    figure("manual_mask_preview.png", "gui_mask.png",
           crop=(300, 730, 1200, 985))
    figure("manual_1d_params.png", "gui_main.png", width=620,
           crop=(1288, 40, 1600, 815))
    figure("manual_insitu_phases.png", "gui_insitu.png", width=1100,
           crop=(300, 15, 1590, 335))
    figure("manual_refine_steps.png", "gui_refine.png", width=600,
           crop=(300, 80, 600, 790))
    figure("manual_wh_card.png", "gui_wh.png", width=620,
           crop=(1288, 640, 1600, 910))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
