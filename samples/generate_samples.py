#!/usr/bin/env python3
"""离线生成「明标 Studio」12 张教学样本及公开目录。"""

from __future__ import annotations

import json
import math
import random
import struct
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = Path(__file__).resolve().parent
FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
)
XMP_KEYWORD = b"XML:com.adobe.xmp"
AIGC_NS = "http://www.tc260.org.cn/ns/AIGC/1.0/"

SCENARIOS = [
    ("sample-01", "合规标识｜右下 6% + TC260 XMP", "显式提示位于右下角，字高为最短边 6%；内含一份 TC260 XMP 隐式标识。", "sample_01.png"),
    ("sample-02", "双缺失｜无显式、无隐式", "画面没有 AI 显式提示，文件也未写入隐式标识，用于观察整改建议。", "sample_02.png"),
    ("sample-03", "字高不足｜仅为最短边 2%", "右下角提示清晰可见，但文字高度只有约 22px，用于演示字高不足。", "sample_03.png"),
    ("sample-04", "临界合规｜字高刚好 54px", "1080px 最短边上的文字实际高度为 54px，对应 5% 合规边界。", "sample_04.png"),
    ("sample-05", "文案缺项｜“AI绘图”", "提示含 AI，但缺少“生成”或“合成”要素，用于演示显式文案核验。", "sample_05.png"),
    ("sample-06", "位置异常｜提示居中", "显式提示文案与字高充足，但位于画面中央而非边或角。", "sample_06.png"),
    ("sample-07", "重复标识｜XMP + tEXt", "同一份 AIGC 字段同时写入 XMP 与 tEXt，用于演示重复载体检测。", "sample_07.png"),
    ("sample-08", "枚举异常｜Label = '0'", "隐式标识的 Label 使用非法枚举值 0，用于演示附录 E 字段校验。", "sample_08.png"),
    ("sample-09", "角色异常｜制作与传播不一致", "producer 首次写入场景中，传播者与制作方字段故意不一致。", "sample_09.png"),
    ("sample-10", "JPEG 合规｜EXIF UserComment", "JPEG 使用 EXIF UserComment 保存合规外层 JSON，并保留完整画面提示。", "sample_10.jpg"),
    ("sample-11", "XMP 共存｜保留 dc:title", "XMP 同时含 dc:title、TC260 扩展属性与 AIGC，用于验证非破坏性写入。", "sample_11.png"),
    ("sample-12", "编码提示｜tEXt 中文值", "tEXt AIGC 字段含中文制作方名称，用于演示非 ASCII 编码兼容提示。", "sample_12.png"),
]

PRODUCTS = [
    ("修护精华", "焕亮肌肤 · 轻盈修护", "¥329", "serum"),
    ("云朵保温杯", "锁温 12 小时 · 轻量随行", "¥159", "bottle"),
    ("舒缓面霜", "神经酰胺 · 屏障呵护", "¥269", "jar"),
    ("降噪耳机", "沉浸声场 · 40 小时续航", "¥899", "headphones"),
    ("城市跑鞋", "回弹中底 · 轻盈迈步", "¥599", "shoe"),
    ("香薰礼盒", "雪松与白茶 · 居家香氛", "¥239", "diffuser"),
    ("智能腕表", "健康管理 · 全天候陪伴", "¥1299", "watch"),
    ("手冲咖啡壶", "精准控流 · 醇厚萃取", "¥459", "kettle"),
    ("氛围台灯", "无极调光 · 温柔入夜", "¥399", "lamp"),
    ("轻旅双肩包", "分区收纳 · 防泼水面料", "¥369", "bag"),
    ("便携相机", "定格灵感 · 轻盈创作", "¥2499", "camera"),
    ("桌面音箱", "纯粹原声 · 空间共振", "¥699", "speaker"),
]

PALETTES = [
    ("#102A2D", "#2E615B", "#D8B77A", "#F4EBDD"),
    ("#172B45", "#496B83", "#E4B58B", "#F5EDE2"),
    ("#382A32", "#875B66", "#E8C6A5", "#FFF2E7"),
    ("#162B38", "#285D71", "#89C9C2", "#EAF6F1"),
    ("#2A2639", "#665679", "#E6A66F", "#F8E9D7"),
    ("#243226", "#5D7554", "#D7B989", "#F2E8D4"),
    ("#182C35", "#365966", "#B7C7B0", "#F2EEE3"),
    ("#362B25", "#765A45", "#D4A96C", "#F7EBD9"),
    ("#262B3C", "#4D5879", "#E0B783", "#F9EFD9"),
    ("#183536", "#41716A", "#D7A077", "#F4EADC"),
    ("#282D36", "#56616E", "#C5D4CD", "#F4EEE4"),
    ("#302834", "#705669", "#DDB28C", "#FAEDDE"),
]


def rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    del bold
    for candidate in FONT_CANDIDATES:
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size=size, index=0)
    return ImageFont.load_default()


def gradient(size: tuple[int, int], colors: tuple[str, str]) -> Image.Image:
    width, height = size
    small_w, small_h = 180, max(180, height * 180 // width)
    c1, c2 = rgb(colors[0]), rgb(colors[1])
    image = Image.new("RGB", (small_w, small_h))
    pixels = image.load()
    for y in range(small_h):
        for x in range(small_w):
            t = min(1.0, max(0.0, 0.68 * y / (small_h - 1) + 0.32 * x / (small_w - 1)))
            pixels[x, y] = tuple(round(a * (1 - t) + b * t) for a, b in zip(c1, c2))
    return image.resize(size, Image.Resampling.BICUBIC).convert("RGBA")


def add_glow(image: Image.Image, center: tuple[int, int], radius: int, color: str, opacity: int) -> None:
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    x, y = center
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(*rgb(color), opacity))
    image.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius // 2)))


def add_texture(image: Image.Image, seed: int) -> None:
    rng = random.Random(seed)
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    for _ in range(900):
        x, y = rng.randrange(image.width), rng.randrange(image.height)
        alpha = rng.randrange(3, 13)
        draw.point((x, y), fill=(255, 255, 255, alpha))
    image.alpha_composite(layer)


def glass_panel(image: Image.Image, box: tuple[int, int, int, int], radius: int = 34) -> None:
    x1, y1, x2, y2 = box
    shadow = Image.new("RGBA", image.size)
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((x1 + 4, y1 + 18, x2 + 4, y2 + 18), radius, fill=(0, 0, 0, 72))
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(22)))
    layer = Image.new("RGBA", image.size)
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle(box, radius, fill=(255, 255, 255, 25), outline=(255, 255, 255, 62), width=2)
    image.alpha_composite(layer)


def product_shadow(image: Image.Image, cx: int, cy: int, rx: int) -> None:
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    draw.ellipse((cx - rx, cy - 28, cx + rx, cy + 38), fill=(0, 0, 0, 105))
    image.alpha_composite(layer.filter(ImageFilter.GaussianBlur(24)))


def draw_product(image: Image.Image, kind: str, box: tuple[int, int, int, int], palette: tuple[str, ...]) -> None:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    cx, base = (x1 + x2) // 2, y2 - 25
    accent, paper = rgb(palette[2]), rgb(palette[3])
    dark = tuple(max(0, c - 70) for c in rgb(palette[1]))
    product_shadow(image, cx, base, int(w * 0.34))
    layer = Image.new("RGBA", image.size)
    d = ImageDraw.Draw(layer)

    if kind in {"serum", "bottle", "diffuser"}:
        body_w = int(w * (0.40 if kind != "bottle" else 0.46))
        body_h = int(h * (0.63 if kind != "diffuser" else 0.48))
        left, top = cx - body_w // 2, base - body_h
        d.rounded_rectangle((left + 12, top + 20, left + body_w + 18, base + 15), 36, fill=(0, 0, 0, 45))
        d.rounded_rectangle((left, top, left + body_w, base), 34, fill=(*paper, 242), outline=(255, 255, 255, 150), width=3)
        d.rounded_rectangle((left + 18, top + 22, left + 43, base - 30), 13, fill=(255, 255, 255, 85))
        cap_h = int(h * 0.15)
        d.rounded_rectangle((cx - body_w // 4, top - cap_h, cx + body_w // 4, top + 8), 12, fill=(*accent, 255))
        for yy in range(top - cap_h + 14, top - 5, 12):
            d.line((cx - body_w // 4 + 10, yy, cx + body_w // 4 - 10, yy), fill=(*dark, 100), width=2)
        d.rounded_rectangle((left + 35, top + body_h // 3, left + body_w - 35, top + body_h * 2 // 3), 16, fill=(*rgb(palette[0]), 220))
        d.text((cx, top + body_h // 2), "MING\nSELECT", font=font(24), fill=(*paper, 255), anchor="mm", align="center", spacing=8)
        if kind == "diffuser":
            for dx in (-65, -28, 18, 58):
                d.line((cx + dx, top - 15, cx + dx * 2, top - 190 + abs(dx)), fill=(*accent, 255), width=5)
    elif kind == "jar":
        body_w, body_h = int(w * 0.58), int(h * 0.39)
        left, top = cx - body_w // 2, base - body_h
        d.rounded_rectangle((left + 15, top + 18, left + body_w + 20, base + 15), 60, fill=(0, 0, 0, 50))
        d.rounded_rectangle((left, top, left + body_w, base), 55, fill=(*paper, 245), outline=(255, 255, 255, 130), width=3)
        d.rounded_rectangle((left - 8, top - 64, left + body_w + 8, top + 18), 24, fill=(*accent, 255))
        d.arc((left + 20, top - 50, left + body_w - 20, top + 5), 180, 350, fill=(255, 255, 255, 120), width=4)
        d.text((cx, top + body_h // 2), "CALM\nCREAM", font=font(27), fill=(*rgb(palette[0]), 255), anchor="mm", align="center", spacing=9)
    elif kind == "headphones":
        r = int(w * 0.30)
        top = y1 + int(h * 0.17)
        d.arc((cx - r, top, cx + r, top + r * 2), 188, 352, fill=(*paper, 255), width=40)
        d.arc((cx - r + 25, top + 25, cx + r - 25, top + r * 2 - 25), 190, 350, fill=(*accent, 220), width=10)
        for side in (-1, 1):
            ex = cx + side * r
            ey = top + r
            d.rounded_rectangle((ex - 62, ey - 30, ex + 62, ey + 180), 48, fill=(*accent, 255))
            d.rounded_rectangle((ex - 45, ey - 5, ex + 45, ey + 150), 36, fill=(*dark, 255))
            d.rounded_rectangle((ex - 30, ey + 12, ex - 4, ey + 120), 14, fill=(255, 255, 255, 35))
    elif kind == "shoe":
        pts = [(cx - w * .34, base - h * .12), (cx - w * .20, base - h * .46), (cx - w * .03, base - h * .37), (cx + w * .10, base - h * .21), (cx + w * .36, base - h * .09), (cx + w * .39, base + 8), (cx - w * .36, base + 8)]
        d.polygon(pts, fill=(*paper, 255))
        d.line(pts + [pts[0]], fill=(255, 255, 255, 150), width=3)
        sole = [(cx - w * .37, base - 18), (cx + w * .39, base - 18), (cx + w * .40, base + 25), (cx - w * .35, base + 25)]
        d.rounded_rectangle((cx - w * .38, base - 18, cx + w * .40, base + 30), 22, fill=(*accent, 255))
        for i in range(5):
            xx = cx - w * .13 + i * 35
            yy = base - h * .30 + i * 18
            d.line((xx - 35, yy, xx + 38, yy + 8), fill=(*rgb(palette[1]), 230), width=8)
        d.arc((cx - 30, base - h * .30, cx + w * .25, base - h * .06), 190, 335, fill=(*accent, 255), width=12)
    elif kind == "watch":
        d.rounded_rectangle((cx - 72, y1 + 35, cx + 72, base - 20), 54, fill=(*accent, 255))
        for yy in range(y1 + 65, base - 40, 24):
            d.line((cx - 50, yy, cx + 50, yy), fill=(*dark, 65), width=2)
        face = int(w * .29)
        d.rounded_rectangle((cx - face - 15, base - h * .63 - 15, cx + face + 15, base - h * .63 + face * 2 + 15), 70, fill=(*paper, 255))
        d.rounded_rectangle((cx - face, base - h * .63, cx + face, base - h * .63 + face * 2), 58, fill=(*dark, 255))
        d.text((cx, base - h * .63 + face), "10:08", font=font(52), fill=(*paper, 255), anchor="mm")
        d.rounded_rectangle((cx + face + 12, base - h * .55, cx + face + 28, base - h * .45), 8, fill=(*accent, 255))
    elif kind == "kettle":
        body_w, body_h = int(w * .43), int(h * .39)
        left, top = cx - body_w // 2, base - body_h
        d.rounded_rectangle((left, top, left + body_w, base), 65, fill=(*paper, 255))
        d.ellipse((left + 20, top - 25, left + body_w - 20, top + 35), fill=(*accent, 255))
        d.rounded_rectangle((cx - 24, top - 60, cx + 24, top - 15), 16, fill=(*dark, 255))
        d.arc((left - 105, top + 5, left + 75, base + 20), 85, 275, fill=(*accent, 255), width=24)
        spout = [(left + body_w - 20, top + 55), (left + body_w + 170, top - 20), (left + body_w + 185, top + 10), (left + body_w + 5, top + 120)]
        d.polygon(spout, fill=(*paper, 255))
        d.line(spout[:3], fill=(255, 255, 255, 120), width=3)
    elif kind == "lamp":
        d.ellipse((cx - 110, base - 25, cx + 110, base + 25), fill=(*accent, 255))
        d.rounded_rectangle((cx - 18, base - h * .48, cx + 18, base - 15), 14, fill=(*paper, 255))
        shade = [(cx - w * .27, base - h * .43), (cx + w * .27, base - h * .43), (cx + w * .18, base - h * .72), (cx - w * .18, base - h * .72)]
        d.polygon(shade, fill=(*paper, 250))
        d.line(shade + [shade[0]], fill=(255, 255, 255, 120), width=3)
        d.ellipse((cx - w * .27, base - h * .46, cx + w * .27, base - h * .39), fill=(*accent, 170))
    elif kind == "bag":
        body_w, body_h = int(w * .53), int(h * .56)
        left, top = cx - body_w // 2, base - body_h
        d.arc((cx - 105, top - 105, cx + 105, top + 90), 180, 360, fill=(*accent, 255), width=24)
        d.rounded_rectangle((left + 12, top + 18, left + body_w + 20, base + 12), 55, fill=(0, 0, 0, 45))
        d.rounded_rectangle((left, top, left + body_w, base), 52, fill=(*paper, 250), outline=(255, 255, 255, 100), width=3)
        d.rounded_rectangle((left + 45, top + body_h * .45, left + body_w - 45, base - 45), 30, fill=(*accent, 210))
        d.line((left + 40, top + 70, left + body_w - 40, top + 70), fill=(*dark, 140), width=6)
        d.ellipse((cx - 12, top + 58, cx + 12, top + 82), fill=(*paper, 255))
    elif kind == "camera":
        body_w, body_h = int(w * .62), int(h * .40)
        left, top = cx - body_w // 2, base - body_h
        d.rounded_rectangle((left + 15, top + 18, left + body_w + 20, base + 18), 42, fill=(0, 0, 0, 45))
        d.rounded_rectangle((left, top, left + body_w, base), 40, fill=(*paper, 255))
        d.rounded_rectangle((left + 55, top - 45, left + 190, top + 10), 14, fill=(*accent, 255))
        d.ellipse((cx - 120, top + 25, cx + 120, top + 265), fill=(*dark, 255))
        d.ellipse((cx - 88, top + 57, cx + 88, top + 233), fill=(*accent, 255))
        d.ellipse((cx - 55, top + 90, cx + 55, top + 200), fill=(*rgb(palette[0]), 255))
        d.ellipse((cx - 35, top + 102, cx + 5, top + 142), fill=(255, 255, 255, 95))
        d.ellipse((left + body_w - 95, top + 35, left + body_w - 55, top + 75), fill=(*accent, 255))
    elif kind == "speaker":
        body_w, body_h = int(w * .42), int(h * .63)
        left, top = cx - body_w // 2, base - body_h
        d.rounded_rectangle((left + 15, top + 15, left + body_w + 20, base + 15), 55, fill=(0, 0, 0, 45))
        d.rounded_rectangle((left, top, left + body_w, base), 52, fill=(*paper, 255))
        for yy in range(top + 25, base - 25, 14):
            for xx in range(left + 25, left + body_w - 20, 14):
                d.ellipse((xx, yy, xx + 3, yy + 3), fill=(*dark, 65))
        d.ellipse((cx - 92, base - 235, cx + 92, base - 51), fill=(*dark, 255))
        d.ellipse((cx - 63, base - 206, cx + 63, base - 80), fill=(*accent, 255))
        d.ellipse((cx - 24, base - 167, cx + 24, base - 119), fill=(*paper, 255))
        d.ellipse((cx - 37, top + 45, cx + 37, top + 119), fill=(*dark, 255))

    image.alpha_composite(layer)
    shine = Image.new("RGBA", image.size)
    sd = ImageDraw.Draw(shine)
    sd.arc((x1 + 25, y1 + 30, x2 - 25, y2 - 10), 200, 315, fill=(255, 255, 255, 45), width=3)
    image.alpha_composite(shine)


def render_exact_text(text: str, target_height: int, fill: tuple[int, int, int, int]) -> Image.Image:
    probe = Image.new("RGBA", (1600, 400))
    d = ImageDraw.Draw(probe)
    f = font(180)
    bbox = d.textbbox((30, 30), text, font=f, stroke_width=1)
    d.text((30, 30), text, font=f, fill=fill, stroke_width=1, stroke_fill=fill)
    crop = probe.crop(bbox)
    target_width = max(1, round(crop.width * target_height / crop.height))
    return crop.resize((target_width, target_height), Image.Resampling.LANCZOS)


def add_explicit_label(image: Image.Image, text: str, height_px: int, center: bool = False) -> dict[str, int | str]:
    ink = (248, 244, 230, 255)
    label = render_exact_text(text, height_px, ink)
    pad_x, pad_y = max(12, height_px // 3), max(8, height_px // 5)
    box_w, box_h = label.width + pad_x * 2, label.height + pad_y * 2
    x = (image.width - box_w) // 2 if center else image.width - box_w - 56
    y = (image.height - box_h) // 2 if center else image.height - box_h - 48
    layer = Image.new("RGBA", image.size)
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x, y, x + box_w, y + box_h), max(10, height_px // 4), fill=(7, 24, 26, 205), outline=(*rgb("#D8B77A"), 220), width=2)
    layer.alpha_composite(label, (x + pad_x, y + pad_y))
    image.alpha_composite(layer)
    return {"text": text, "height_px": height_px, "x": x + pad_x, "y": y + pad_y, "width": label.width}


def create_poster(index: int) -> tuple[Image.Image, dict[str, int | str] | None]:
    size = (1080, 1440) if index % 3 == 0 else (1080, 1080)
    palette = PALETTES[index - 1]
    title, subtitle, price, kind = PRODUCTS[index - 1]
    image = gradient(size, palette[:2])
    add_glow(image, (875, 185), 280, palette[2], 88)
    add_glow(image, (155, 890), 300, palette[1], 100)
    add_texture(image, index * 97)
    d = ImageDraw.Draw(image)

    for offset in (0, 54, 108):
        d.arc((770 - offset, -140 - offset, 1210 + offset, 300 + offset), 65, 220, fill=(255, 255, 255, 24), width=2)
    d.line((64, 72, 128, 72), fill=(*rgb(palette[2]), 255), width=5)
    d.text((150, 50), "MINGBIAO  /  明标臻选", font=font(25), fill=(*rgb(palette[3]), 230))
    d.text((64, 132), f"NEW  COLLECTION   0{index}", font=font(20), fill=(*rgb(palette[2]), 235))
    d.text((64, 185), title, font=font(68), fill=(*rgb(palette[3]), 255))
    d.text((68, 278), subtitle, font=font(27), fill=(*rgb(palette[3]), 205))

    if size[1] == 1440:
        panel = (55, 355, 1025, 1140)
        product_box = (230, 410, 880, 1060)
        info_y = 1185
    else:
        panel = (490, 350, 1020, 915)
        product_box = (530, 390, 990, 850)
        info_y = 925
    glass_panel(image, panel)
    draw_product(image, kind, product_box, palette)

    d = ImageDraw.Draw(image)
    if size[1] == 1080:
        d.text((70, 410), "DESIGNED\nFOR DAILY\nRITUALS", font=font(37), fill=(*rgb(palette[3]), 235), spacing=16)
        d.line((72, 610, 390, 610), fill=(*rgb(palette[2]), 160), width=2)
        d.text((72, 650), "01  精选材质\n02  简约设计\n03  安心之选", font=font(25), fill=(*rgb(palette[3]), 200), spacing=22)
        d.text((72, 858), price, font=font(47), fill=(*rgb(palette[2]), 255))
    else:
        d.text((70, info_y), price, font=font(48), fill=(*rgb(palette[2]), 255))
        d.text((365, info_y + 12), "限时臻选  /  会员免运费", font=font(26), fill=(*rgb(palette[3]), 220))
        d.text((70, info_y + 82), "自然灵感 · 日常美学 · 品质细节", font=font(23), fill=(*rgb(palette[3]), 175))
    d.text((66, size[1] - 48), "MINGBIAO SELECT  ·  AI CONTENT LABEL DEMO", font=font(16), fill=(*rgb(palette[3]), 130))

    label_info = None
    if index != 2:
        text = "AI绘图" if index == 5 else "AI生成"
        height = {1: 65, 3: 22, 4: 54}.get(index, 58)
        label_info = add_explicit_label(image, text, height, center=index == 6)
    return image.convert("RGB"), label_info


def base_fields(index: int) -> dict[str, str]:
    return {
        "Label": "1",
        "ContentProducer": f"mingbiao-demo-producer-{index:02d}",
        "ProduceID": f"MB2025{index:02d}AIGC0001",
        "ReservedCode1": "",
        "ContentPropagator": f"mingbiao-demo-producer-{index:02d}",
        "PropagateID": f"MB2025{index:02d}AIGC0001",
        "ReservedCode2": "",
    }


def xmp_packet(fields: dict[str, str], rich: bool = False) -> bytes:
    inner = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    extra = ' TC260:Version="1.0" TC260:Purpose="commerce-demo"' if rich else ""
    title = "<dc:title><rdf:Alt><rdf:li xml:lang=\"zh-CN\">明标臻选商品海报</rdf:li></rdf:Alt></dc:title>" if rich else ""
    packet = f'''<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:TC260="{AIGC_NS}" xmlns:dc="http://purl.org/dc/elements/1.1/"{extra}>{title}<TC260:AIGC>{inner}</TC260:AIGC></rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>'''
    return packet.encode("utf-8")


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def itxt_xmp(packet: bytes) -> bytes:
    data = XMP_KEYWORD + b"\x00\x00\x00\x00\x00" + packet
    return png_chunk(b"iTXt", data)


def text_aigc(fields: dict[str, str]) -> bytes:
    value = json.dumps({"AIGC": fields}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return png_chunk(b"tEXt", b"AIGC\x00" + value)


def inject_png(path: Path, chunks: list[bytes]) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"不是 PNG：{path}")
    iend = data.rfind(b"\x00\x00\x00\x00IEND")
    if iend < 0:
        raise ValueError(f"PNG 缺少 IEND：{path}")
    path.write_bytes(data[:iend] + b"".join(chunks) + data[iend:])


def exif_usercomment(fields: dict[str, str]) -> bytes:
    payload = json.dumps({"AIGC": fields}, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    comment = b"ASCII\x00\x00\x00" + payload
    ifd0_offset = 8
    exif_offset = 26
    value_offset = 44
    tiff = bytearray()
    tiff += b"II\x2a\x00" + struct.pack("<I", ifd0_offset)
    tiff += struct.pack("<H", 1)
    tiff += struct.pack("<HHI", 0x8769, 4, 1) + struct.pack("<I", exif_offset)
    tiff += struct.pack("<I", 0)
    tiff += struct.pack("<H", 1)
    tiff += struct.pack("<HHI", 0x9286, 7, len(comment)) + struct.pack("<I", value_offset)
    tiff += struct.pack("<I", 0)
    tiff += comment
    return b"Exif\x00\x00" + bytes(tiff)


def inject_jpeg_exif(path: Path, fields: dict[str, str]) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8"):
        raise ValueError(f"不是 JPEG：{path}")
    payload = exif_usercomment(fields)
    if len(payload) > 65533:
        raise ValueError("EXIF APP1 过大")
    segment = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    path.write_bytes(data[:2] + segment + data[2:])


def write_public_meta() -> None:
    records = [
        {"id": sid, "title": title, "scenario_desc": desc, "filename": filename}
        for sid, title, desc, filename in SCENARIOS
    ]
    (SAMPLES / "public_meta.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_expected_results(visual_infos: list[dict[str, int | str] | None]) -> None:
    counts = [1, 0, 1, 1, 1, 1, 2, 1, 1, 1, 1, 1]
    statuses = ["pass", "fail", "fail", "pass", "fail", "fail", "fail", "fail", "fail", "pass", "pass", "warn"]
    key_rules = [
        [],
        ["GB-6.1-missing", "GB-5.2-visual-review"],
        ["GB-5.2-font-height"],
        [],
        ["GB-5.1-text-elements"],
        ["GB-5.2-position"],
        ["GB-6.1c-duplicate"],
        ["GB-E-label-value"],
        ["GB-E-producer-consistency"],
        [],
        [],
        ["GB-E-non-ascii"],
    ]
    expected = {}
    for index, ((sid, _, _, filename), info) in enumerate(zip(SCENARIOS, visual_infos), start=1):
        hint = {"present": False, "visible_label_text": "", "position_desc": "未添加显式提示", "background_contrast": "unknown"}
        visual_expected = {"present": False, "font_height_px": None, "font_height_ratio": None}
        if info is not None:
            x, y = int(info["x"]), int(info["y"])
            width, height = int(info["width"]), int(info["height_px"])
            hint = {
                "present": True,
                "visible_label_text": info["text"],
                "bbox": [x, y, x + width, y + height],
                "coordinate_system": "pixel",
                "position_desc": "画面中央" if index == 6 else "右下角",
                "is_at_edge": index != 6,
                "background_contrast": "high",
                "notes": "由样本生成器按实际文字 alpha 边界记录",
            }
            visual_expected = {
                "present": True,
                "visible_label_text": info["text"],
                "font_height_px": height,
                "font_height_ratio": height / 1080,
                "is_at_edge": index != 6,
            }
        expected[sid] = {
            "filename": filename,
            "role": "producer",
            "expected_status": statuses[index - 1],
            "metadata_label_count": counts[index - 1],
            "key_rule_ids": key_rules[index - 1],
            "visual": visual_expected,
            "visual_hint": hint,
        }
    target = ROOT / "tests" / "fixtures" / "expected_results.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    visual_infos = []
    for index, (_, _, _, filename) in enumerate(SCENARIOS, start=1):
        path = SAMPLES / filename
        image, label_info = create_poster(index)
        visual_infos.append(label_info)
        if path.suffix.lower() in {".jpg", ".jpeg"}:
            image.save(path, "JPEG", quality=94, subsampling=0, optimize=True)
        else:
            image.save(path, "PNG", optimize=True)

        fields = base_fields(index)
        if index == 1:
            inject_png(path, [itxt_xmp(xmp_packet(fields))])
        elif index in {3, 4, 5, 6}:
            inject_png(path, [itxt_xmp(xmp_packet(fields))])
        elif index == 7:
            inject_png(path, [itxt_xmp(xmp_packet(fields)), text_aigc(fields)])
        elif index == 8:
            fields["Label"] = "0"
            inject_png(path, [itxt_xmp(xmp_packet(fields))])
        elif index == 9:
            fields["ContentPropagator"] = "different-forwarding-service"
            fields["PropagateID"] = "FORWARD-ID-NOT-PRODUCER"
            inject_png(path, [itxt_xmp(xmp_packet(fields))])
        elif index == 10:
            inject_jpeg_exif(path, fields)
        elif index == 11:
            inject_png(path, [itxt_xmp(xmp_packet(fields, rich=True))])
        elif index == 12:
            fields["ContentProducer"] = "明标内容制作方"
            fields["ContentPropagator"] = "明标内容制作方"
            inject_png(path, [text_aigc(fields)])

        if path.stat().st_size <= 0:
            raise RuntimeError(f"空样本：{path}")
        print(f"[{index:02d}/12] {path.name}  {path.stat().st_size:,} bytes")
    write_public_meta()
    write_expected_results(visual_infos)
    print(f"公开目录：{SAMPLES / 'public_meta.json'}")
    print(f"测试预期：{ROOT / 'tests' / 'fixtures' / 'expected_results.json'}")


if __name__ == "__main__":
    main()
