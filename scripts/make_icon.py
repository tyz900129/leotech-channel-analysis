"""生成应用图标 assets/app.ico（绿白风格：总线 + 挂载节点）。

运行：python scripts/make_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "app.ico"
SIZE = 256


def rounded(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(size * 0.04)
    radius = int(size * 0.22)
    # 竖向渐变绿
    top = (76, 183, 133)
    bottom = (26, 116, 78)
    grad = Image.new("RGBA", (size, size))
    gd = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        gd.line([(0, y), (size, y)], fill=color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    # 一条总线 + 三个挂载节点
    line_x = int(size * 0.24)
    ys = [int(size * 0.31), int(size * 0.50), int(size * 0.69)]
    lw = max(2, int(size * 0.045))
    d.line([(line_x, ys[0]), (line_x, ys[-1])], fill=(255, 255, 255, 235), width=lw)
    for i, y in enumerate(ys):
        r = int(size * 0.062)
        cx = line_x
        d.ellipse([cx - r, y - r, cx + r, y + r], fill=(255, 255, 255, 255))
        # 每个节点向右伸出的支线
        d.line([(cx + r, y), (int(size * 0.70), y)], fill=(255, 255, 255, 200), width=max(2, lw - 2))
        # 支线末端的方块（设备）
        s = int(size * 0.055)
        bx = int(size * 0.71)
        d.rounded_rectangle([bx, y - s, bx + s * 1.5, y + s], radius=int(size * 0.02),
                            fill=(255, 255, 255, 255))
    return img


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    base = rounded(SIZE)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    base.save(OUT, format="ICO", sizes=sizes)
    base.save(OUT.with_suffix(".png"))
    print("icon:", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
