"""Etiqueta original del disco (CD/vinilo): detecta entre las imágenes de Discogs (<álbum>/CD|Vinilo/NN.jpg) la
que es un disco redondo (fondo uniforme en las esquinas, círculo lleno al centro) y la guarda como 'Sello.jpg'
(el reproductor CD de la app la usa como diseño del disco). No pisa un Sello.jpg que ya exista."""
import io
import json
import re
import time

import organizar

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

SELLO = re.compile(r"^sello\.", re.I)
CARPETAS = ("CD", "Vinilo")
MAX_POR_CORRIDA = 40
REINTENTO_DIAS = 30


def _px(im, x, y):
    return im.getpixel((x, y))


def puntaje_disco(im):
    """0..1: cuánto parece un disco redondo sobre fondo uniforme (0 = no lo parece)."""
    w, h = im.size
    if not (.85 <= w / h <= 1.18) or min(w, h) < 200:
        return 0.0
    im = im.convert("RGB").resize((160, 160))
    n = 160
    esq = [_px(im, x, y) for x, y in ((3, 3), (n - 4, 3), (3, n - 4), (n - 4, n - 4), (8, 8), (n - 9, 8), (8, n - 9), (n - 9, n - 9))]
    bg = tuple(sorted(c[i] for c in esq)[len(esq) // 2] for i in range(3))
    if any(max(abs(c[i] - bg[i]) for i in range(3)) > 30 for c in esq):
        return 0.0                     # esquinas no uniformes: no hay fondo liso
    dentro = fuera = nd = nf = 0
    cx = cy = n / 2
    for y in range(0, n, 2):
        for x in range(0, n, 2):
            r = ((x - cx) ** 2 + (y - cy) ** 2) ** .5 / (n / 2)
            d = max(abs(_px(im, x, y)[i] - bg[i]) for i in range(3)) > 28
            if r < .70:
                nd += 1
                dentro += d
            elif r > 1.05:
                nf += 1
                fuera += d
    if not nd or not nf:
        return 0.0
    a, b = dentro / nd, fuera / nf
    return round(a, 3) if a > .72 and b < .08 else 0.0


def _recortar(im):
    """Recorta al cuadrado del disco (bounding box de lo que difiere del fondo) y devuelve JPEG ≤1000 px."""
    im = im.convert("RGB")
    w, h = im.size
    esq = [im.getpixel(p) for p in ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3))]
    bg = tuple(sorted(c[i] for c in esq)[2] for i in range(3))
    xs, ys = [], []
    for y in range(0, h, 4):
        for x in range(0, w, 4):
            p = im.getpixel((x, y))
            if max(abs(p[i] - bg[i]) for i in range(3)) > 28:
                xs.append(x)
                ys.append(y)
    if xs and ys:
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        s = max(x1 - x0, y1 - y0)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        im = im.crop((max(0, cx - s // 2), max(0, cy - s // 2), min(w, cx + s // 2), min(h, cy + s // 2)))
    if max(im.size) > 1000:
        im.thumbnail((1000, 1000))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return b.getvalue()


def completar(cloud, albums, root, state, log=print, cap=MAX_POR_CORRIDA):
    if Image is None:
        return 0
    reg = state.setdefault("etiquetas", {})
    hoy = time.time()
    n = vistos = 0
    for path, files in sorted(albums, key=lambda a: (reg.get(a[0], 0), a[0])):
        if vistos >= cap:
            break
        if any(SELLO.match(f) for f in files):
            continue
        ult = reg.get(path)
        if ult and hoy - ult < REINTENTO_DIAS * 86400:
            continue
        carpetas = [c for c in CARPETAS if cloud.exists(f"{path}/{c}")]
        if not carpetas:
            continue
        vistos += 1
        reg[path] = hoy
        mejor, mp = None, 0.0
        for c in carpetas:
            try:
                for f, es in cloud.list(f"{path}/{c}"):
                    if es or not f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                        continue
                    im = Image.open(io.BytesIO(cloud.get(f"{path}/{c}/{f}")))
                    im.load()
                    p = puntaje_disco(im)
                    if p > mp:
                        mejor, mp = im, p
            except Exception as e:
                log("  etiquetas: falló", path, c, e)
        if mejor is not None:
            try:
                if cloud.put(f"{path}/Sello.jpg", _recortar(mejor), "image/jpeg"):
                    n += 1
                    log(f"  etiqueta original guardada: {path} ({mp})")
            except Exception as e:
                log("  etiquetas: no se pudo guardar", path, e)
    return n
