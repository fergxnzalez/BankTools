"""Generates the PNG images of the BankTools look (rounded buttons, fields, cards, checkboxes...).
Run once after changing colours:  python tools/make_ui_assets.py   (needs Pillow).
The PNGs are shipped in assets/ui/, so the app itself does not need Pillow for them.
Everything is drawn at 4x and reduced, so the rounded corners are smooth."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets" / "ui"
S = 4  # supersampling

PRIMARY, PRIMARY_HOVER, PRIMARY_PRESSED = "#2563EB", "#1D4ED8", "#1E40AF"
BORDER, BORDER_STRONG = "#DCE2EC", "#C3CCDB"
WHITE, SOFT, SOFT_2 = "#FFFFFF", "#EEF4FF", "#E2ECFE"


def rounded(name, w, h, r, fill, border=None, width=1, inset=0):
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = (inset * S, inset * S, (w - inset) * S - 1, (h - inset) * S - 1)
    if border:
        d.rounded_rectangle(box, r * S, fill=border)
        b = width * S
        d.rounded_rectangle((box[0] + b, box[1] + b, box[2] - b, box[3] - b), max(0, (r - width)) * S, fill=fill)
    elif fill:
        d.rounded_rectangle(box, r * S, fill=fill)
    img.resize((w, h), Image.LANCZOS).save(OUT / f"{name}.png")


def check(name, on, disabled=False):
    w, h = 26, 18
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = (1 * S, 1 * S, 17 * S - 1, 17 * S - 1)
    if on:
        d.rounded_rectangle(box, 4 * S, fill="#9DB7F0" if disabled else PRIMARY)
        d.line([(5 * S, 9 * S), (8 * S, 12 * S), (13 * S, 6 * S)], fill=WHITE, width=int(2 * S), joint="curve")
    else:
        d.rounded_rectangle(box, 4 * S, fill=BORDER_STRONG)
        d.rounded_rectangle((box[0] + S + S // 2, box[1] + S + S // 2, box[2] - S - S // 2, box[3] - S - S // 2),
                            3 * S, fill="#F3F4F6" if disabled else WHITE)
    img.resize((w, h), Image.LANCZOS).save(OUT / f"{name}.png")


def radio(name, on, disabled=False):
    w, h = 26, 18
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = (1 * S, 1 * S, 17 * S - 1, 17 * S - 1)
    colour = "#9DB7F0" if disabled else PRIMARY
    d.ellipse(box, fill=colour if on else BORDER_STRONG)
    inner = (box[0] + int(1.5 * S), box[1] + int(1.5 * S), box[2] - int(1.5 * S), box[3] - int(1.5 * S))
    d.ellipse(inner, fill=WHITE)
    if on:
        d.ellipse((5 * S, 5 * S, 13 * S - 1, 13 * S - 1), fill=colour)
    img.resize((w, h), Image.LANCZOS).save(OUT / f"{name}.png")


def chevron(name, colour="#6B7280"):
    w, h = 20, 16
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.line([(6 * S, 6 * S), (10 * S, 10 * S), (14 * S, 6 * S)], fill=colour, width=int(1.8 * S), joint="curve")
    img.resize((w, h), Image.LANCZOS).save(OUT / f"{name}.png")




# ------------------------------------------------------------------ line icons (drawn, so every computer
# shows the same thing, whatever fonts it has)
def _canvas(size):
    img = Image.new("RGBA", (size * S, size * S), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _save(img, size, name):
    img.resize((size, size), Image.LANCZOS).save(OUT / f"{name}.png")


def icon(name, size, colour, draw):
    img, d = _canvas(size)
    k = size * S / 24.0                       # icons are designed on a 24 x 24 grid
    w = max(1, int(round(1.9 * k)))
    P = lambda *pts: [(x * k, y * k) for x, y in pts]  # noqa: E731
    draw(d, P, k, w, colour)
    _save(img, size, name)


def _convert(d, P, k, w, c):
    d.line(P((4, 8), (19, 8)), fill=c, width=w)
    d.line(P((15, 4), (19, 8), (15, 12)), fill=c, width=w, joint="curve")
    d.line(P((20, 16), (5, 16)), fill=c, width=w)
    d.line(P((9, 12), (5, 16), (9, 20)), fill=c, width=w, joint="curve")


def _library(d, P, k, w, c):
    d.rounded_rectangle(P((3, 9), (21, 20)), 2 * k, outline=c, width=w)
    d.line(P((5, 6), (19, 6)), fill=c, width=w)
    d.line(P((7, 3.2), (17, 3.2)), fill=c, width=w)
    d.line(P((9.5, 13), (14.5, 13)), fill=c, width=w)


def _viewer(d, P, k, w, c):
    d.rounded_rectangle(P((5, 2.5), (19, 21.5)), 2 * k, outline=c, width=w)
    for y in (8, 12, 16):
        d.line(P((8.5, y), (15.5, y)), fill=c, width=w)


def _balances(d, P, k, w, c):
    d.line(P((3, 21), (21, 21)), fill=c, width=w)
    for x, top in ((6, 13), (12, 6), (18, 10)):
        d.rounded_rectangle(P((x - 2, top), (x + 2, 18.5)), 1 * k, outline=c, width=w)


def _banks(d, P, k, w, c):
    d.line(P((3, 9), (12, 3.5), (21, 9), (3, 9)), fill=c, width=w, joint="curve")
    for x in (6, 10, 14, 18):
        d.line(P((x, 11.5), (x, 17.5)), fill=c, width=w)
    d.line(P((3, 20.5), (21, 20.5)), fill=c, width=w)


def _settings(d, P, k, w, c):
    import math
    cx = cy = 12 * k
    for i in range(8):
        a = i * math.pi / 4
        x1, y1 = cx + math.cos(a) * 6.5 * k, cy + math.sin(a) * 6.5 * k
        x2, y2 = cx + math.cos(a) * 9.6 * k, cy + math.sin(a) * 9.6 * k
        d.line([(x1, y1), (x2, y2)], fill=c, width=int(w * 1.6))
    d.ellipse((cx - 7 * k, cy - 7 * k, cx + 7 * k, cy + 7 * k), outline=c, width=w)
    d.ellipse((cx - 2.8 * k, cy - 2.8 * k, cx + 2.8 * k, cy + 2.8 * k), outline=c, width=w)


def _upload(d, P, k, w, c):          # tray with an arrow going in (drop files here)
    d.line(P((12, 3), (12, 14)), fill=c, width=w)
    d.line(P((7.5, 9.5), (12, 14), (16.5, 9.5)), fill=c, width=w, joint="curve")
    d.line(P((3.5, 14), (3.5, 20.5), (20.5, 20.5), (20.5, 14)), fill=c, width=w, joint="curve")


def _ok(d, P, k, w, c):
    d.ellipse(P((2.5, 2.5), (21.5, 21.5)), outline=c, width=w)
    d.line(P((7.5, 12.5), (10.8, 15.6), (16.8, 8.8)), fill=c, width=w, joint="curve")


def _document(d, P, k, w, c):
    d.line(P((14, 2.5), (5.5, 2.5), (5.5, 21.5), (18.5, 21.5), (18.5, 7), (14, 2.5), (14, 7), (18.5, 7)),
           fill=c, width=w, joint="curve")
    d.line(P((8.5, 12.5), (15.5, 12.5)), fill=c, width=w)
    d.line(P((8.5, 16.5), (15.5, 16.5)), fill=c, width=w)


def _excel(d, P, k, w, c):
    d.rounded_rectangle(P((3.5, 3.5), (20.5, 20.5)), 2 * k, outline=c, width=w)
    d.line(P((3.5, 9.5), (20.5, 9.5)), fill=c, width=w)
    d.line(P((3.5, 15), (20.5, 15)), fill=c, width=w)
    d.line(P((10, 3.5), (10, 20.5)), fill=c, width=w)


NAV = {"convert": _convert, "library": _library, "viewer": _viewer, "balances": _balances,
       "banks": _banks, "settings": _settings}
BIG = {"upload": (_upload, PRIMARY), "ok": (_ok, "#16A34A"), "document": (_document, PRIMARY),
       "excel": (_excel, PRIMARY), "banks": (_banks, PRIMARY)}


def icons():
    for name, draw in NAV.items():
        icon(f"nav_{name}", 20, "#AEBAD3", draw)
        icon(f"nav_{name}_on", 20, "#FFFFFF", draw)
    for name, (draw, colour) in BIG.items():
        icon(f"big_{name}", 48, colour, draw)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # buttons (9-slice, border 8)
    rounded("btn_primary", 32, 32, 8, PRIMARY)
    rounded("btn_primary_hover", 32, 32, 8, PRIMARY_HOVER)
    rounded("btn_primary_pressed", 32, 32, 8, PRIMARY_PRESSED)
    rounded("btn_primary_disabled", 32, 32, 8, "#A9C1F5")
    rounded("btn_secondary", 32, 32, 8, WHITE, BORDER_STRONG)
    rounded("btn_secondary_hover", 32, 32, 8, SOFT, "#9DB7F0")
    rounded("btn_secondary_pressed", 32, 32, 8, SOFT_2, PRIMARY)
    rounded("btn_secondary_disabled", 32, 32, 8, "#F6F7F9", BORDER)
    rounded("btn_ghost", 32, 32, 8, None)
    rounded("btn_ghost_hover", 32, 32, 8, SOFT)
    rounded("btn_ghost_pressed", 32, 32, 8, SOFT_2)
    # fields (entries, comboboxes)
    rounded("field", 32, 32, 7, WHITE, BORDER_STRONG)
    rounded("field_focus", 32, 32, 7, WHITE, PRIMARY, width=2)
    rounded("field_disabled", 32, 32, 7, "#F6F7F9", BORDER)
    # cards and soft panels
    rounded("card", 48, 48, 12, WHITE, "#E3E8F0")
    rounded("soft", 48, 48, 12, "#F5F8FF", "#C9D8F8")
    rounded("success", 48, 48, 12, "#F0FAF4", "#BFE5CC")
    # pill tabs (inner tabs, e.g. Problems / Readers)
    rounded("tab", 32, 32, 8, None)
    rounded("tab_hover", 32, 32, 8, "#E8EDF6")
    rounded("tab_selected", 32, 32, 8, WHITE, "#D5DCE8")
    # scrollbar thumbs
    rounded("thumb_v", 10, 32, 5, "#CBD3DF", inset=2)
    rounded("thumb_v_hover", 10, 32, 5, "#A8B3C4", inset=2)
    rounded("thumb_h", 32, 10, 5, "#CBD3DF", inset=2)
    rounded("thumb_h_hover", 32, 10, 5, "#A8B3C4", inset=2)
    # checkboxes / radios / chevron
    check("check_off", False)
    check("check_on", True)
    check("check_off_disabled", False, True)
    check("check_on_disabled", True, True)
    radio("radio_off", False)
    radio("radio_on", True)
    radio("radio_off_disabled", False, True)
    radio("radio_on_disabled", True, True)
    chevron("chevron")
    icons()
    print("UI images written to", OUT)


if __name__ == "__main__":
    main()
