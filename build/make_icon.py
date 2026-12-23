"""畫程式圖示 ui/icon.ico、ui/touch.png（iPad 主畫面）：python3 build/make_icon.py [預覽.png]。每個尺寸各畫一次，書頁邊緣對齊像素。"""
import pathlib
import sys

from PIL import Image, ImageDraw

OUT = pathlib.Path(__file__).resolve().parents[1] / "ui" / "icon.ico"
SIZES = [16, 20, 24, 32, 40, 48, 64, 256]
FINE = 8
BLUE, PAGE, LINE = "#0b63b0", "#ffffff", "#8dbbe4"


def draw(n, square=False):
    im = Image.new("RGBA", (n * FINE, n * FINE))
    d = ImageDraw.Draw(im)
    u = lambda v: round(v * n) * FINE  # 對齊這個尺寸的整數像素
    d.rounded_rectangle((0, 0, n * FINE - 1, n * FINE - 1), 0 if square else n * FINE * 0.2, fill=BLUE)
    gap = max(1, round(n / 24)) * FINE
    if (n * FINE - gap) % (2 * FINE):  # 中縫兩邊要一樣寬
        gap += FINE
    mid, side, top, bottom, dip = n * FINE // 2, u(0.13), u(0.25), u(0.75), max(1, round(n * 0.06)) * FINE
    for s in (-1, 1):
        inner, outer = mid + s * gap // 2, side if s < 0 else n * FINE - side
        d.polygon([(outer, top), (inner, top + dip), (inner, bottom + dip), (outer, bottom)], fill=PAGE)
        if n >= 32:  # 小尺寸畫線會糊成一片
            w, pad = max(1, round(n / 32)) * FINE, u(0.07)
            for k in range(3):
                y = top + dip + u(0.09) + k * u(0.13)
                d.rectangle((min(inner + s * pad, outer - s * pad), y, max(inner + s * pad, outer - s * pad), y + w - 1), fill=LINE)
    return im.resize((n, n), Image.Resampling.BOX)


if __name__ == "__main__":
    images = [draw(n) for n in SIZES]
    images[-1].save(OUT, sizes=[(n, n) for n in SIZES], append_images=images[:-1])
    draw(180, square=True).convert("RGB").save(OUT.with_name("touch.png"))  # iPad 主畫面用，系統自己會切圓角
    if len(sys.argv) > 1:
        sheet, x = Image.new("RGB", (1100, 300), "#e8e8e8"), 10
        for n, im in zip(SIZES, images):
            big = im.resize((n * max(1, 128 // n),) * 2, Image.Resampling.NEAREST)
            sheet.paste(big, (x, 10), big)
            x += big.width + 10
        sheet.save(sys.argv[1])
