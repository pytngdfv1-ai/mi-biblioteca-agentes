"""Visual del álbum (gratis): foto del sello/cassette (Cover Art Archive, tipo Medium), miniatura,
paleta de la portada, color de texto recomendado y tipografía sugerida."""
import io
import re
from datetime import datetime, timezone

import extras
import sources as src

try:
    from PIL import Image
except Exception:
    Image = None

THUMB_DIR = f"{extras.LITE_PREFIX}miniatura"
SELLO = re.compile(r"^(sello|cassette)\.", re.I)


def _hex(c):
    return "#%02X%02X%02X" % tuple(c[:3])


def paleta(im, n=5):
    """Colores dominantes (hex) y luminancia media."""
    p = im.convert("RGB").resize((96, 96)).quantize(colors=n, method=Image.MEDIANCUT)
    pal = p.getpalette()[: n * 3]
    cnt = sorted(p.getcolors() or [], reverse=True)
    cols = [tuple(pal[i * 3: i * 3 + 3]) for _, i in cnt][:n]
    lum = sum((0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) * k for (k, _), c in zip(cnt, cols)) / max(1, sum(k for k, _ in cnt)) / 255
    return [_hex(c) for c in cols], lum


def tipografia(generos, año):
    """Sugerencia según género y época (no detecta la letra de la portada)."""
    g = " ".join(generos or []).lower()
    if any(x in g for x in ("metal", "punk", "hardcore")):
        return "condensada en negrita"
    if any(x in g for x in ("tango", "folk", "folklore", "bolero", "country")):
        return "manuscrita / serif clásica"
    if any(x in g for x in ("electr", "techno", "house", "synth", "dance")):
        return "geométrica sin serif"
    if any(x in g for x in ("jazz", "blues", "soul")):
        return "serif de época"
    if año and año < 1975:
        return "serif de época"
    if año and año >= 2000:
        return "sans moderna"
    return "display (estilo Abril)"


def sello(cloud, path, files, mb, imgs_all, dry, log):
    """Guarda 'Sello.jpg' (vinilo/CD) o 'Cassette.jpg' si existe la foto del medio."""
    if Image is None or dry or any(SELLO.match(f) for f in files):
        return None
    url = (imgs_all or {}).get("medium")
    if not url:
        return None
    got = src.download(url)
    if not got:
        return None
    name = "Cassette.jpg" if "cassette" in ((mb or {}).get("formato") or "").lower() else "Sello.jpg"
    im = Image.open(io.BytesIO(got[0])).convert("RGB")
    if max(im.size) > 1000:
        im.thumbnail((1000, 1000))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    if cloud.put(f"{path}/{name}", b.getvalue(), "image/jpeg"):
        return name, im
    return None


def miniatura(cloud, path, cover_im, dry):
    """Miniatura de 300 px en 'Libreto liviano - miniatura/portada.webp'."""
    if Image is None or dry or cover_im is None:
        return False
    dest = f"{path}/{THUMB_DIR}/portada.webp"
    if cloud.exists(dest):
        return False
    im = cover_im.convert("RGB")
    im.thumbnail((300, 300))
    b = io.BytesIO()
    im.save(b, "WEBP", quality=80)
    return bool(cloud.put(dest, b.getvalue(), "image/webp"))


def calcular(cloud, path, files, mb, imgs_all, viejo, dry, log):
    """Devuelve (visual_dict | None, acciones). Solo hace trabajo la primera vez (o 1 vez al mes el sello)."""
    if Image is None or dry:
        return None, []
    acc = []
    vis = dict((viejo or {}).get("visual") or {})
    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _img = [f for f in files if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]   # "album.json" también calza con FRONT
    cover = next((f for f in _img if extras.FRONT.match(f) and re.search(r"hd\.", f, re.I)), None) or next((f for f in _img if extras.FRONT.match(f)), None)
    cover_im = None
    thumb_ok = f"{THUMB_DIR}" in [n for n, d in _dirs(cloud, path)]
    if cover and (not vis.get("paleta") or not thumb_ok):
        try:
            cover_im = Image.open(io.BytesIO(cloud.get(f"{path}/{cover}")))
            cover_im.load()
        except Exception as e:
            log(f"  visual: portada ilegible {cover}: {e}")
    if cover_im is not None:
        if not thumb_ok and miniatura(cloud, path, cover_im, dry):
            acc.append("miniatura")
        if not vis.get("paleta"):
            pal, lum = paleta(cover_im)
            vis["paleta"] = pal
            vis["texto_recomendado"] = "claro" if lum < 0.5 else "oscuro"
            vis["luminosidad"] = round(lum, 2)
            vis["tipografia_sugerida"] = tipografia((mb or {}).get("generos") or (viejo or {}).get("generos"), (mb or {}).get("año") or (viejo or {}).get("año"))
            acc.append("paleta")
    if not vis.get("sello_intentado") or vis["sello_intentado"][:7] != hoy[:7]:
        r = sello(cloud, path, files, mb, imgs_all, dry, log) if imgs_all is not None else None
        if imgs_all is not None:
            vis["sello_intentado"] = hoy
        if r:
            name, im = r
            pal, _ = paleta(im)
            vis["sello_archivo"] = name
            vis["sello_colores"] = pal
            acc.append("sello")
    return (vis or None), acc


def _dirs(cloud, path):
    try:
        return [(n, d) for n, d in cloud.list(path) if d]
    except Exception:
        return []
