#!/usr/bin/env python
"""
Draw what the lit board looks like.

    python tools/render_preview.py <frame.csv> <out.png> [--title "text"]

frame.csv is "led_index,r,g,b" per line - e.g. produced by the C++ test (DUMP_FRAME=frame.csv) from a real feed capture,
so the picture shows the tracker's actual output for real Sound Transit data.  Positions come from link_layout.py.
"""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "hardware"))
import link_layout as L  # noqa: E402

SC = 6.0   # pixels per mm


def font(sz):
    for p in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(p, sz)
        except OSError:
            continue
    return ImageFont.load_default()


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    csv_path, out = sys.argv[1], sys.argv[2]
    title = sys.argv[sys.argv.index("--title") + 1] if "--title" in sys.argv else "Live view"
    frame = {}
    for line in open(csv_path):
        i, r, g, b = (int(x) for x in line.strip().split(","))
        frame[i] = (r, g, b)
    lay = L.build_layout()
    x0, y0, x1, y1 = L.board_bounds()
    W, H = int((x1 - x0) * SC), int((y1 - y0) * SC)
    px = lambda x, y: ((x - x0) * SC, (y - y0) * SC)

    img = Image.new("RGB", (W, H), (14, 15, 18))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=int(4 * SC), outline=(70, 72, 80), width=3)

    # map lines + station rings + labels (the board's silkscreen)
    for a, b in lay.segments:
        d.line([px(*L.POS[a]), px(*L.POS[b])], fill=(70, 72, 80), width=int(0.8 * SC))
    f = font(int(1.55 * SC))
    for sid, st in L.STATIONS.items():
        cx, cy = px(*L.POS[sid])
        r = 3.0 * SC
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(150, 152, 160), width=2)
        lx, ly, ang, just = L.label_spec(sid)
        tx, ty = px(lx, ly)
        tw = d.textlength(st.name, font=f)
        if ang == 0:
            d.text((tx - tw if just == "right" else tx, ty), st.name, font=f, fill=(200, 202, 210), anchor="lm" if just != "right" else "rm")
        else:
            tmp = Image.new("RGBA", (int(tw) + 8, int(2.6 * SC)), (0, 0, 0, 0))
            ImageDraw.Draw(tmp).text((2, tmp.height // 2), st.name, font=f, fill=(200, 202, 210), anchor="lm")
            tmp = tmp.rotate(90 if ang == 90 else -90, expand=True)
            if ang == 90:
                img.paste(tmp, (int(tx - tmp.width / 2), int(ty - tmp.height)), tmp)
            else:
                img.paste(tmp, (int(tx - tmp.width / 2), int(ty)), tmp)

    # LEDs with glow
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    core = Image.new("RGB", (W, H), (0, 0, 0))
    cd = ImageDraw.Draw(core)
    gam = lambda v: int(255 * (v / 255.0) ** 0.8)
    for led in lay.leds:
        r, g, b = frame.get(led.idx, (0, 0, 0))
        col = (gam(r), gam(g), gam(b))
        cx, cy = px(led.x, led.y)
        rad = (1.5 if led.kind == "station" else 1.1) * SC
        cd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col)
        big = rad * 3.2
        gd.ellipse([cx - big, cy - big, cx + big, cy + big], fill=tuple(int(c * 0.55) for c in col))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=2.4 * SC))
    from PIL import ImageChops
    img = ImageChops.add(img, glow)
    img = ImageChops.add(img, core)

    d = ImageDraw.Draw(img)
    d.text((px(72, -164)[0], px(72, -164)[1]), "SEATTLE LINK", font=font(int(4.4 * SC)), fill=(235, 236, 240))
    d.text((px(72, -158)[0], px(72, -158)[1] + 4 * SC), "LIVE TRACKER", font=font(int(4.4 * SC)), fill=(235, 236, 240))
    d.text((px(72, -140)[0], px(72, -140)[1]), title, font=font(int(1.9 * SC)), fill=(150, 200, 255))
    d.text((px(72, -135)[0], px(72, -135)[1]), "green = 1 Line train, blue = 2 Line train", font=font(int(1.7 * SC)), fill=(170, 172, 180))
    d.text((px(72, -131)[0], px(72, -131)[1]), "bright head = train, fading tail trails BEHIND it", font=font(int(1.7 * SC)), fill=(170, 172, 180))
    img.save(out)
    print("wrote", out, img.size)


if __name__ == "__main__":
    main()
