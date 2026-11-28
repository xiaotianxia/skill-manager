#!/usr/bin/env python3
"""Lynx 全套图标：以 design/logo.svg 为唯一来源，按使用场景出一批。输出到 design/app-icons/。

  01-app       应用主图标 1024 + 各尺寸 + icns/ico + linux
  02-tray      菜单栏模板图（默认/空闲/运行/等待/错误）+ Windows 托盘
  03-small     16~64px 简化版（去掉投影，lynx 放大）
  04-variants  深色、着色（灰度）、分层（背景/前景）
  05-dist      App Store 1024（全出血无透明）、DMG 背景
  06-web       favicon、apple-touch-icon、分享图

依赖本机 Chrome + PIL；icns 需要 macOS 的 iconutil。
用法：python3 tools/make_icon_set.py
"""
import os
import re
import shutil
import struct
import subprocess
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = os.path.join(ROOT, "design", "logo.svg")
OUT = os.path.join(ROOT, "design", "app-icons")
TMP = "/tmp/lynx-set"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

SRC = open(LOGO, encoding="utf-8").read()
INNER = re.search(r"<svg[^>]*>(.*)</svg>", SRC, re.S).group(1)
# logo 内容范围约 x64-448 / y24-462，裁成正方形视口，四周留一点呼吸
VB = "30 20 452 452"
EYE_NOSE = re.findall(r'<polygon points="(?:156,264|356,264|240,318)[^>]*/>', INNER)


def P(*a):
    p = os.path.join(OUT, *a)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def shot(page, w, h, out):
    os.makedirs(TMP, exist_ok=True)
    html = os.path.join(TMP, "p.html")
    open(html, "w", encoding="utf-8").write(page)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.exists(out):
        os.remove(out)
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         "--default-background-color=00000000",
         "--window-size=%d,%d" % (w, h), "--screenshot=" + out, "file://" + html],
        capture_output=True, text=True, timeout=120)
    if not os.path.exists(out):
        raise SystemExit("渲染失败: " + out)
    im = Image.open(out)
    if im.size != (w, h):
        im.crop((0, 0, w, h)).save(out)
    return out


def resized(src, px, out):
    im = Image.open(src).convert("RGBA")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im.resize((px, px), Image.LANCZOS).save(out)
    return out


# ───────── 配色 ─────────
# 浅色是主图标（logo 的深海军蓝耳朵在浅底上最清楚）；深色把最深的两档提亮，免得耳朵糊进底板。
LIGHT = dict(
    bg="linear-gradient(160deg,#F7FAFF 0%,#DCE9FF 100%)",
    glow="rgba(47,107,255,.16)",
    remap={},
    dshadow="drop-shadow(0 6px 10px rgba(11,31,77,.22))",
    hl="inset 0 0 0 1.5px rgba(11,31,77,.08),inset 0 2px 0 rgba(255,255,255,.95)")
DARK = dict(
    bg="radial-gradient(120% 90% at 50% 0%,#1D3A80 0%,#0E1E4A 55%,#060D24 100%)",
    glow="rgba(0,194,255,.30)",
    remap={"#0B1F4D": "#2A4FA6", "#13307A": "#2459D6"},
    dshadow="drop-shadow(0 0 12px rgba(0,194,255,.35))",
    hl="inset 0 0 0 1.5px rgba(255,255,255,.14),inset 0 2px 0 rgba(255,255,255,.26)")

FULL = dict(scale=.80, dy=0.0, glow=True)
SM = dict(scale=.90, dy=0.0, glow=False)
XS = dict(scale=.98, dy=0.0, glow=False)


def lynx_svg(pal=LIGHT, extra_style=""):
    inner = INNER
    for a, b in pal["remap"].items():
        inner = inner.replace(a, b)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s" width="100%%" height="100%%" '
            'style="display:block;%s">%s</svg>' % (VB, extra_style, inner))


def icon_page(cv, pal=LIGHT, cfg=FULL, m=50, radius=.2234, shadow=True, parts=("bg", "glow", "lynx", "hl"), tfilter=""):
    """m = 底板四周留白（按 512 单位）。m=50 是标准 macOS 圆角板；m=0 且 radius=0 是全出血。"""
    T = cv * (512 - 2 * m) / 512.0
    left = (cv - T) / 2.0
    L = cfg["scale"] * T
    lx = (T - L) / 2.0
    ly = (T - L) / 2.0 + cfg["dy"] * T
    sh = ("box-shadow:0 %.1fpx %.1fpx rgba(0,0,0,.30),0 %.1fpx %.1fpx rgba(0,0,0,.22);"
          % (cv * 14 / 512, cv * 28 / 512, cv * 3 / 512, cv * 6 / 512)) if shadow else ""
    css = ("html,body{margin:0;background:transparent}"
           ".w{position:relative;width:%(cv)spx;height:%(cv)spx;overflow:hidden}"
           ".t{position:absolute;left:%(left).2fpx;top:%(left).2fpx;width:%(T).2fpx;height:%(T).2fpx;"
           "border-radius:%(r).2fpx;overflow:hidden;%(sh)s%(tf)s}"
           ".t>*{position:absolute}"
           ".bg{inset:0;background:%(bg)s}"
           ".glow{left:10%%;top:6%%;width:80%%;height:80%%;background:radial-gradient(closest-side,%(glow)s,transparent 75%%);filter:blur(%(bl).1fpx)}"
           ".ly{left:%(lx).2fpx;top:%(ly).2fpx;width:%(L).2fpx;height:%(L).2fpx}"
           ".hl{inset:0;border-radius:%(r).2fpx;box-shadow:%(hl)s}"
           % dict(cv=cv, left=left, T=T, r=radius * T, sh=sh, tf=tfilter, bg=pal["bg"], glow=pal["glow"],
                  bl=cv * 8 / 512, lx=lx, ly=ly, L=L, hl=pal["hl"]))
    s = ""
    if "bg" in parts:
        s += "<div class=bg></div>"
    if "glow" in parts and cfg["glow"]:
        s += "<div class=glow></div>"
    if "lynx" in parts:
        flt = "filter:%s" % pal["dshadow"] if cfg["glow"] else ""
        s += "<div class=ly style='%s'>%s</div>" % (flt, lynx_svg(pal))
    if "hl" in parts and radius > 0:
        s += "<div class=hl></div>"
    return "<!doctype html><meta charset=utf-8><style>" + css + "</style><div class=w><div class=t>" + s + "</div></div>"


def render_icon(cv, out, **kw):
    return shot(icon_page(cv, **kw), cv, cv, out)


# ───────── 菜单栏模板图 ─────────
# 模板图只用 alpha：整张脸实心黑，眼睛/鼻子镂空，瞳孔留实心，保证 22px 下还认得出猞猁。
def tray_svg(opacity=1.0, badge="", halo=False):
    cut = "".join(re.sub(r'fill="[^"]*"', 'fill="#000"', re.sub(r'stroke="[^"]*"', 'stroke="#000"', p)) for p in EYE_NOSE)
    pupils = ('<ellipse cx="194" cy="268" rx="7" ry="13" fill="#fff"/>'
              '<ellipse cx="318" cy="268" rx="7" ry="13" fill="#fff"/>')
    halo_c = '<circle cx="394.7" cy="386.7" r="98" fill="#000"/>' if halo else ""
    mask = ('<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="512" height="512">'
            '<rect width="512" height="512" fill="#fff"/>' + cut + pupils + halo_c + '</mask>')
    solid = re.sub(r'fill="#[0-9A-Fa-f]{6}"', 'fill="#000" stroke="#000" stroke-width="1.2" stroke-linejoin="round"',
                   re.search(r"<g>.*?</g>", INNER, re.S).group(0))
    b = ('<g transform="translate(30 20) scale(10.2727)">%s</g>' % badge) if badge else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s" width="100%%" height="100%%" '
            'style="position:absolute;left:0;top:0">'
            '<defs>%s</defs><g mask="url(#m)" opacity="%s">%s</g>%s</svg>' % (VB, mask, opacity, solid, b))


BADGES = {
    "default": "",
    "idle": "",
    "running": '<circle cx="35.5" cy="35.5" r="6.5" fill="#000"/>',
    "waiting": '<circle cx="35.5" cy="35.5" r="5" fill="none" stroke="#000" stroke-width="2.6"/>',
    "error": ('<defs><mask id=bm><rect width="44" height="44" fill="#fff"/>'
              '<path d="M35.5 31.4v4.2" stroke="#000" stroke-width="2.2" stroke-linecap="round"/>'
              '<circle cx="35.5" cy="39" r="1.35" fill="#000"/></mask></defs>'
              '<circle cx="35.5" cy="35.5" r="7.5" fill="#000" mask="url(#bm)"/>'),
}


def render_tray(state):
    px = 132
    page = ("<!doctype html><meta charset=utf-8><style>html,body{margin:0;background:transparent}"
            ".w{position:relative;width:%dpx;height:%dpx}</style><div class=w>%s</div>"
            % (px, px, tray_svg(.5 if state == "idle" else 1.0, BADGES[state], halo=state in ("running", "waiting", "error"))))
    big = shot(page, px, px, os.path.join(TMP, "tray-%s.png" % state))
    resized(big, 44, P("02-tray", "tray-%s@2x.png" % state))
    resized(big, 22, P("02-tray", "tray-%s.png" % state))


def render_tray_win(px):
    page = ("<!doctype html><meta charset=utf-8><style>html,body{margin:0;background:transparent}"
            "div{width:512px;height:512px}</style><div>%s</div>" % lynx_svg(LIGHT))
    big = shot(page, 512, 512, os.path.join(TMP, "tray-win-big.png"))
    resized(big, px, P("02-tray", "tray-win-%d.png" % px))


# ───────── 容器：icns / ico ─────────
def write_ico(entries, out):
    n = len(entries)
    hdr = struct.pack("<HHH", 0, 1, n)
    off = 6 + 16 * n
    dirs, data = b"", b""
    for px, b in entries:
        w = px if px < 256 else 0
        dirs += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(b), off + len(data))
        data += b
    open(out, "wb").write(hdr + dirs + data)


def png_bytes(path):
    return open(path, "rb").read()


def build_icns(pick, out):
    if not shutil.which("iconutil"):
        print("没有 iconutil，跳过 icns")
        return False
    d = os.path.join(TMP, "lynx.iconset")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    names = {"icon_16x16": 16, "icon_16x16@2x": 32, "icon_32x32": 32, "icon_32x32@2x": 64,
             "icon_128x128": 128, "icon_128x128@2x": 256, "icon_256x256": 256,
             "icon_256x256@2x": 512, "icon_512x512": 512, "icon_512x512@2x": 1024}
    for n, px in names.items():
        shutil.copyfile(pick(px), os.path.join(d, n + ".png"))
    r = subprocess.run(["iconutil", "-c", "icns", d, "-o", out], capture_output=True, text=True)
    if r.returncode:
        print("iconutil 失败:", r.stderr)
    return r.returncode == 0


# ───────── 网页 / 分发 ─────────
def favicon_svg():
    inner = INNER
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#F7FAFF"/>'
            '<stop offset="1" stop-color="#DCE9FF"/></linearGradient></defs>'
            '<rect width="32" height="32" rx="7.3" fill="url(#g)"/>'
            '<g transform="translate(1.6 1.6) scale(.0664) translate(-30 -20)">' + inner + "</g></svg>")


def dmg_page():
    return ("<!doctype html><meta charset=utf-8><style>html{zoom:2}html,body{margin:0}"
            "body{width:660px;height:400px;position:relative;overflow:hidden;font-family:system-ui,'PingFang SC',sans-serif;"
            "background:linear-gradient(160deg,#F7FAFF 0%,#DCE9FF 100%)}"
            ".mk{position:absolute;left:50%;top:26px;width:46px;height:46px;margin-left:-23px}"
            ".h{position:absolute;left:0;right:0;top:78px;text-align:center;color:#0B1F4D;font-weight:700;font-size:22px;letter-spacing:.02em}"
            ".s{position:absolute;left:0;right:0;bottom:34px;text-align:center;color:#4C6AA8;font-size:13px}"
            ".ar{position:absolute;left:250px;top:150px}"
            "</style><div class=mk>" + lynx_svg(LIGHT) + "</div><div class=h>Lynx</div>"
            "<svg class=ar width=160 height=40 viewBox='0 0 160 40' fill=none stroke-linecap=round stroke-linejoin=round>"
            "<path d='M10 20H140M122 6l18 14-18 14' stroke='#2F6BFF' stroke-width=4 stroke-opacity=.55 /></svg>"
            "<div class=s>将 Lynx 拖入 Applications 完成安装</div>")


def og_page(icon_path):
    return ("<!doctype html><meta charset=utf-8><style>html,body{margin:0}"
            "body{width:1200px;height:630px;position:relative;overflow:hidden;font-family:system-ui,'PingFang SC',sans-serif;"
            "background:radial-gradient(80% 140% at 20% 0%,#1D3A80 0%,#0E1E4A 55%,#060D24 100%)}"
            "img{position:absolute;left:80px;top:95px;width:440px}"
            ".h{position:absolute;left:560px;top:215px;color:#F2F7FF;font-weight:700;font-size:120px;letter-spacing:-.03em}"
            ".s{position:absolute;left:566px;top:362px;color:#00C2FF;font-size:36px;font-weight:500}"
            "</style><img src='file://" + icon_path + "'><div class=h>Lynx</div><div class=s>Agent Skill 治理</div>")


def main():
    if not os.path.exists(CHROME):
        raise SystemExit("没有 Chrome")
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)

    # —— 01 应用主图标 ——
    big = render_icon(1024, P("01-app", "icon-1024.png"))
    for px in (512, 256, 128):
        resized(big, px, P("01-app", "icon-%d.png" % px))

    # —— 03 小尺寸 ——
    xs = render_icon(256, os.path.join(TMP, "xs256.png"), cfg=XS, m=24, shadow=False)
    sm = render_icon(256, os.path.join(TMP, "sm256.png"), cfg=SM, m=24, shadow=False)
    for px in (16, 24, 32):
        resized(xs, px, P("03-small", "icon-%d.png" % px))
    for px in (48, 64):
        resized(sm, px, P("03-small", "icon-%d.png" % px))

    def pick(px):
        if px >= 128:
            return P("01-app", "icon-%d.png" % px) if px != 1024 else big
        return P("03-small", "icon-%d.png" % px)

    build_icns(pick, P("01-app", "icon.icns"))
    write_ico([(px, png_bytes(pick(px))) for px in (16, 24, 32, 48, 64, 128, 256)], P("01-app", "icon.ico"))
    for px in (16, 24, 32, 48, 64, 128, 256, 512):
        shutil.copyfile(pick(px), P("01-app", "linux", "%dx%d.png" % (px, px)))

    # —— 02 菜单栏 ——
    for st in BADGES:
        render_tray(st)
    for px in (16, 32):
        render_tray_win(px)

    # —— 04 变体 ——
    dark = render_icon(1024, P("04-variants", "icon-dark-1024.png"), pal=DARK)
    render_icon(1024, P("04-variants", "icon-tinted-1024.png"), pal=DARK, tfilter="filter:grayscale(1) contrast(1.05);")
    render_icon(1024, P("04-variants", "layers", "bg-1024.png"), m=0, radius=0, shadow=False, parts=("bg",))
    render_icon(1024, P("04-variants", "layers", "fg-1024.png"), m=0, radius=0, shadow=False,
                cfg=dict(scale=.66, dy=0.0, glow=False), parts=("lynx",))

    # —— 05 分发 ——
    store = render_icon(1024, os.path.join(TMP, "store.png"), m=0, radius=0, shadow=False)
    Image.open(store).convert("RGB").save(P("05-dist", "app-store-1024.png"))
    dm = shot(dmg_page(), 1320, 800, P("05-dist", "dmg-background@2x.png"))
    Image.open(dm).convert("RGB").resize((660, 400), Image.LANCZOS).save(P("05-dist", "dmg-background.png"))

    # —— 06 网页 ——
    open(P("06-web", "favicon.svg"), "w", encoding="utf-8").write(favicon_svg())
    for px in (16, 32, 48):
        shutil.copyfile(pick(px), P("06-web", "favicon-%d.png" % px))
    write_ico([(px, png_bytes(pick(px))) for px in (16, 32, 48)], P("06-web", "favicon.ico"))
    render_icon(180, P("06-web", "apple-touch-icon-180.png"), m=0, radius=0, shadow=False)
    shot(og_page(dark), 1200, 630, P("06-web", "og-image.png"))

    for root, _, files in os.walk(OUT):
        for f in sorted(files):
            p = os.path.join(root, f)
            print("%8d  %s" % (os.path.getsize(p), os.path.relpath(p, OUT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
