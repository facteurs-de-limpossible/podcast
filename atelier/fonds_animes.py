"""Fabrique les fonds animés en boucle parfaite (24 s), un par arc, en 16:9 et en 9:16.

À lancer une seule fois, pas à chaque publication. Dépendances : opencv, pillow, numpy, ffmpeg.
Usage : python fonds_animes.py <dossier_images_arcs> <dossier_sortie> [arc] [apercu]
"""
import json, math, subprocess, sys
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont

ICI = Path(__file__).resolve().parent.parent
FPS, T = 24, 24
N = FPS * T
IW, IH = 2336, 1752
# cx : centre du cadrage vertical ; y : haut du cadrage 16:9 (fractions de l'image)
# lueur : (x, y, rayon, couleur) ; sens : -1 monte, +1 tombe
R = {
    "1": dict(cx=.459, y=.06, lueur=(.541, .488, .16, (255, 205, 120)), sens=-1, grain=(255, 214, 130)),
    "2": dict(cx=.50, y=.04, sens=-1, grain=(255, 190, 130)),
    "bis": dict(cx=.72, y=.14, sens=-1, grain=(255, 245, 215)),
    "3": dict(cx=.50, y=.01, lueur=(.44, .80, .15, (255, 205, 100)), sens=-1, grain=(255, 205, 110)),
    "4": dict(cx=.58, y=.04, sens=1, grain=(150, 200, 70)),
    "5": dict(cx=.50, y=.08, lueur=(.563, .69, .17, (120, 200, 255)), sens=-1, grain=(255, 220, 110)),
    "6": dict(cx=.515, y=.05, lueur=(.37, .69, .10, (255, 215, 140)), sens=1, grain=(215, 220, 228)),
    "7": dict(cx=.48, y=.14, lueur=(.83, .69, .09, (255, 225, 130)), sens=-1, grain=(170, 235, 230)),
    "8": dict(cx=.50, y=.12, lueur=(.51, .36, .22, (255, 215, 130)), sens=-1, grain=(255, 225, 150)),
}


def police(t):
    return ImageFont.truetype(str(ICI / "ressources/BreeSerif.ttf"), t)


def habillage(W, H, arc):
    """Renvoie (multiplicateur, ajout) : dégradés sombres et textes fixes."""
    y = np.arange(H, dtype=np.float32)
    if W > H:
        a = np.clip((y - H * .68) / (H * .32), 0, 1) * .78
    else:
        a = np.maximum(np.clip((y - 1150) / 500, 0, 1) * .68, np.clip((480 - y) / 480, 0, 1) * .85)
    nuit = np.array((14, 16, 40), np.float32)
    a = np.repeat(a[:, None], W, 1)[..., None]
    mul, add = 1 - a, nuit * a
    t = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(t)
    if W > H:
        d.text((70, H - 150), "Les Facteurs de l'Impossible", font=police(62), fill="#FFD98A")
        d.text((72, H - 76), arc["titre"], font=police(34), fill="#E9E2FF")
        d.text((W - 70, H - 72), "Voix et images réalisées avec l'IA", font=police(26), fill="#C9C4E6", anchor="ra")
    else:
        d.text((W / 2, 190), "Les Facteurs de l'Impossible", font=police(66), fill="#FFD98A", anchor="ma")
        d.text((W / 2, 1600), "Voix et images réalisées avec l'IA", font=police(28), fill="#C9C4E6", anchor="ma")
    t = np.asarray(t).astype(np.float32)
    ta = t[..., 3:] / 255
    mul, add = mul * (1 - ta), add * (1 - ta) + t[..., :3] * ta
    return np.repeat(mul * 255, 3, 2).astype(np.uint8), add.astype(np.uint8)


def boucle(img, W, H, arc, r, sortie, apercu=False):
    rn = np.random.default_rng(5)
    if W > H:
        cw, ch, cx, cy = IW, IW * H / W, IW / 2, (r["y"] + .375) * IH
    else:
        cw, ch, cx, cy = IH * W / H, IH, r["cx"] * IW, IH / 2
    mul, add = habillage(W, H, arc)
    # brume : texture qui se répète à l'horizontale
    b = cv2.GaussianBlur(np.tile(rn.random((H // 4, W // 4), np.float32), (1, 3)), (0, 0), 34)
    b = b[:, W // 4:W // 2]
    b = np.clip((b - b.mean()) / b.std() * .5 + .35, 0, 1) * np.clip((np.arange(H // 4) / (H // 4) - .35) / .4, .12, 1)[:, None]
    brume = (b[..., None] * np.array((58, 66, 88), np.float32)).astype(np.uint8)
    n = 90 if W > H else 75
    G = [(rn.uniform(0, W), rn.uniform(0, H), rn.integers(1, 3), rn.uniform(1.2, 3.2), rn.uniform(0, 6.28), rn.integers(2, 6)) for _ in range(n)]
    lu = r.get("lueur")
    if lu:
        k = int(lu[2] * IW * W / cw)
        yy, xx = np.mgrid[-k:k, -k:k] / k
        halo = (np.clip(1 - np.hypot(xx, yy), 0, 1) ** 2)[..., None] * np.array(lu[3], np.float32)
    if not apercu:
        ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                               "-c:v", "libx264", "-threads", "2", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-g", "48", str(sortie)], stdin=subprocess.PIPE)
    for i in ([100] if apercu else range(N)):
        p = 2 * math.pi * i / N
        z = 1.045 - .035 * math.cos(p)
        w, h = cw / z, ch / z
        jeu = (cw - w) / 2
        x0 = cx + math.sin(p) * min(jeu, 14) - w / 2
        y0 = min(max(cy - h / 2, 0), IH - h)
        s = W / w
        im = cv2.warpAffine(img, np.float32([[s, 0, -x0 * s], [0, s, -y0 * s]]), (W, H), flags=cv2.INTER_LINEAR)
        if lu:
            ex, ey = int((lu[0] * IW - x0) * s), int((lu[1] * IH - y0) * s)
            xa, xb, ya, yb = max(ex - k, 0), min(ex + k, W), max(ey - k, 0), min(ey + k, H)
            if xb > xa and yb > ya:
                f = .34 + .14 * math.sin(6 * p)
                im[ya:yb, xa:xb] = cv2.add(im[ya:yb, xa:xb], (halo[ya - ey + k:yb - ey + k, xa - ex + k:xb - ex + k] * f).astype(np.uint8))
        fo = np.roll(brume, -round(i / N * brume.shape[1]), 1)
        im = cv2.add(im, cv2.resize(fo, (W, H), interpolation=cv2.INTER_LINEAR))
        pt = np.zeros_like(im)
        for x, y, v, t, ph, q in G:
            py = (y + r["sens"] * v * H * i / N) % H
            px = x + 24 * math.sin(p * q + ph)
            a = .55 + .45 * math.sin(p * q * 2 + ph)
            c = np.array(r["grain"]) * a
            o = (int(px * 8), int(py * 8))
            cv2.circle(pt, o, int(t * 2.3 * 8), (c * .28).tolist(), -1, cv2.LINE_AA, 3)
            cv2.circle(pt, o, int(t * 8), c.tolist(), -1, cv2.LINE_AA, 3)
        im = cv2.add(cv2.multiply(cv2.add(im, pt), mul, scale=1 / 255), add)
        if apercu:
            Image.fromarray(im).save(sortie.with_suffix(".jpg"), quality=88)
        else:
            ff.stdin.write(im.tobytes())
    if not apercu:
        ff.stdin.close()
        if ff.wait():
            raise SystemExit("ffmpeg a échoué")


if __name__ == "__main__":
    cv2.setNumThreads(1)
    images, sortie = Path(sys.argv[1]), Path(sys.argv[2])
    sortie.mkdir(parents=True, exist_ok=True)
    seul = sys.argv[3] if len(sys.argv) > 3 else "tous"
    for a in json.loads((ICI / "donnees/arcs.json").read_text("utf8")):
        if seul not in ("tous", a["num"]):
            continue
        img = np.asarray(Image.open(images / f"arc_{a['num']}.jpg").convert("RGB"))
        img = cv2.resize(img, (IW, IH)) if img.shape[:2] != (IH, IW) else img
        for nom, W, H in (("long", 1920, 1080), ("court", 1080, 1920)):
            boucle(img, W, H, a, R[a["num"]], sortie / f"arc_{a['num']}_{nom}.mp4", "apercu" in sys.argv)
            print(a["num"], nom, flush=True)
