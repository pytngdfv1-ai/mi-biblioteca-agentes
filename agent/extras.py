"""Extras del agente (todo gratis): versiones livianas, texto de libretos, portada HD,
libreto armado, letras (LRCLIB). Nunca borra ni sobrescribe."""
import io
import os
import re
import shutil
import subprocess
import tempfile
import time

import requests

import organizar
import sources as src

try:
    from PIL import Image
except Exception:  # sin Pillow no hay extras de imagen
    Image = None

LITE_PREFIX = "Libreto liviano - "
IMG = (".jpg", ".jpeg", ".png", ".webp")
from imagenes_nombre import FRONT, BACK
UA = {"User-Agent": "MiBiblioteca-Agente/1.0 (https://github.com/pytngdfv1-ai/vinyl-solutions)"}


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _webp(im, height=1600, q=78):
    im = im.convert("RGB")
    if im.height > height:
        im = im.resize((round(im.width * height / im.height), height), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "WEBP", quality=q, method=4)
    return b.getvalue()


def ligeras(cloud, path, files, dry, log):
    """Imágenes pesadas → WebP liviano en 'Libreto liviano - imagenes/'."""
    if Image is None:
        return 0
    n = 0
    folder = f"{path}/{LITE_PREFIX}imagenes"
    have = {f.rsplit(".", 1)[0] for _, f in [(0, x) for x in _listnames(cloud, folder)]}
    for f in sorted(files, key=natural):
        if not f.lower().endswith(IMG) or FRONT.match(f) or BACK.match(f):
            continue
        stem = f.rsplit(".", 1)[0]
        if stem in have:
            continue
        try:
            data = cloud.get(f"{path}/{f}")
            im = Image.open(io.BytesIO(data))
            if len(data) < 900_000 and im.height <= 1800:
                continue  # ya es liviana
            if not dry:
                n += bool(cloud.put(f"{folder}/{stem}.webp", _webp(im), "image/webp"))
        except Exception as e:
            log(f"  imagen liviana falló {f}: {e}")
    return n


def _listnames(cloud, folder):
    try:
        return [n for n, d in cloud.list(folder) if not d]
    except Exception:
        return []


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, timeout=kw.pop("timeout", 240), **kw)


def pdfs(cloud, path, files, dry, log):
    """PDF → páginas WebP livianas (misma convención que la app) y texto buscable (OCR si hace falta)."""
    if Image is None or not shutil.which("pdftoppm"):
        return 0, 0
    lites = texts = 0
    for f in sorted(files, key=natural):
        if not f.lower().endswith(".pdf") or f.startswith(("Libreto armado",)):
            continue
        stem = f.rsplit(".", 1)[0]
        folder = f"{path}/{LITE_PREFIX}{stem}"
        txt = f"{path}/Texto - {stem}.txt"
        need_lite = not _listnames(cloud, folder)
        need_txt = not cloud.exists(txt)
        if not (need_lite or need_txt) or dry:
            continue
        try:
            with tempfile.TemporaryDirectory() as d:
                pdf = os.path.join(d, "a.pdf")
                data = cloud.get(f"{path}/{f}")
                if len(data) > 80_000_000:
                    log(f"  PDF muy grande, se omite: {f}")
                    continue
                open(pdf, "wb").write(data)
                if need_lite:
                    _run(["pdftoppm", "-jpeg", "-jpegopt", "quality=85", "-scale-to-y", "1600", "-scale-to-x", "-1", "-l", "60", pdf, os.path.join(d, "p")], timeout=600)
                    pages = sorted(x for x in os.listdir(d) if x.startswith("p") and x.endswith(".jpg"))
                    for i, pg in enumerate(pages, 1):
                        im = Image.open(os.path.join(d, pg))
                        cloud.put(f"{folder}/p{i:03d}.webp", _webp(im), "image/webp")
                    lites += bool(pages)
                if need_txt:
                    t = _run(["pdftotext", "-layout", pdf, "-"]).stdout.decode("utf-8", "ignore").strip()
                    if len(t) < 120 and shutil.which("tesseract"):
                        t = _ocr(pdf, d)
                    if t:
                        texts += bool(cloud.put(txt, t.encode(), "text/plain"))
        except Exception as e:
            log(f"  PDF falló {f}: {e}")
    return lites, texts


def _ocr(pdf, d):
    out = []
    _run(["pdftoppm", "-r", "150", "-l", "12", "-png", pdf, os.path.join(d, "o")], timeout=300)
    for pg in sorted(x for x in os.listdir(d) if x.startswith("o") and x.endswith(".png")):
        r = _run(["tesseract", os.path.join(d, pg), "-", "-l", "spa+eng"], timeout=120)
        out.append(r.stdout.decode("utf-8", "ignore"))
    return "\n\n".join(out).strip()


def portada_hd(cloud, path, files, imgs_caa, artist, album, dry, log):
    """Si la portada es chica, guarda 'Portada HD.jpg' (nunca pisa la original)."""
    if Image is None or dry or any(f.lower().startswith("portada hd.") for f in files):
        return False
    front = next((f for f in files if FRONT.match(f) and not re.search(r"hd\.", f, re.I)), None)
    if not front:
        return False
    try:
        cur = Image.open(io.BytesIO(cloud.get(f"{path}/{front}")))
    except Exception:
        return False
    small = min(cur.size)
    if small >= 900:
        return False
    cands = [imgs_caa.get("front"), src.itunes(artist, album), src.deezer(artist, album)]
    for u in [c for c in cands if c]:
        got = src.download(u)
        if not got:
            continue
        try:
            im = Image.open(io.BytesIO(got[0]))
        except Exception:
            continue
        if min(im.size) >= max(800, small * 1.4):
            b = io.BytesIO()
            im.convert("RGB").save(b, "JPEG", quality=92)
            return bool(cloud.put(f"{path}/Portada HD.jpg", b.getvalue(), "image/jpeg"))
    return False


def libreto_armado(cloud, path, files, dry, log):
    """Portada + contraportada + extras → 'Libreto armado.pdf' (si hay al menos 3 imágenes)."""
    if Image is None or dry or "Libreto armado.pdf" in files:
        return False
    imgs = [f for f in files if f.lower().endswith(IMG)]
    front = next((f for f in imgs if re.search(r"hd\.", f, re.I)), None) or next((f for f in imgs if FRONT.match(f)), None)
    back = next((f for f in imgs if BACK.match(f)), None)
    extras = sorted((f for f in imgs if f not in (front, back) and not FRONT.match(f) and not BACK.match(f)), key=natural)
    pages = [x for x in (front, back, *extras) if x][:40]
    if len(pages) < 3 or not front:
        return False
    try:
        ims = []
        for f in pages:
            im = Image.open(io.BytesIO(cloud.get(f"{path}/{f}"))).convert("RGB")
            if im.height > 1600:
                im = im.resize((round(im.width * 1600 / im.height), 1600), Image.LANCZOS)
            ims.append(im)
        b = io.BytesIO()
        ims[0].save(b, "PDF", save_all=True, append_images=ims[1:], resolution=150)
        return bool(cloud.put(f"{path}/Libreto armado.pdf", b.getvalue(), "application/pdf"))
    except Exception as e:
        log(f"  libreto armado falló: {e}")
        return False


def _track_name(fname, artist):
    base = fname.rsplit(".", 1)[0]
    if not (artist and organizar.norm(base).startswith(organizar.norm(artist)) and artist[:1].isdigit()):
        base = re.sub(r"^\s*\d{1,3}\s*[-.)_]*\s*", "", base)   # no quitar el «2» de «2 Minutos - …»
    if " - " in base and organizar.norm(base.split(" - ", 1)[0]) == organizar.norm(artist):
        base = base.split(" - ", 1)[1]
    # «Tema - Artista - Álbum»: quita los segmentos finales que son artista o álbum
    parts = [x.strip() for x in base.split(" - ")]
    if len(parts) >= 2:
        keep = [parts[0]]
        for x in parts[1:]:
            nx = organizar.norm(x)
            if nx and nx not in (organizar.norm(artist), organizar.norm(_ALB[0])) and not _es_art_alb(nx):
                keep.append(x)
        base = " - ".join(keep)
    return base.strip()


_ALB = [""]


def _es_art_alb(nx):
    """Segmento que parece artista/álbum ya conocido en esta carpeta (se llena desde letras())."""
    return any(nx == k or (len(nx) > 5 and (nx in k or k in nx) and abs(len(nx) - len(k)) < 12) for k in _CONOCIDOS)


_CONOCIDOS = set()


def _lrclib(art, title, album):
    """LRCLIB: get con álbum -> get sin álbum -> búsqueda. Devuelve dict o None."""
    for params in ({"artist_name": art, "track_name": title, "album_name": album}, {"artist_name": art, "track_name": title}):
        r = requests.get("https://lrclib.net/api/get", params=params, headers=UA, timeout=20)
        time.sleep(.4)
        if r.status_code == 200:
            return r.json()
    r = requests.get("https://lrclib.net/api/search", params={"q": f"{art} {title}"}, headers=UA, timeout=20)
    time.sleep(.4)
    if r.status_code == 200:
        for j in r.json() or []:
            if (j.get("syncedLyrics") or j.get("plainLyrics")) and src_similar(j.get("trackName", ""), title) and _art_ok(j.get("artistName", ""), art):
                return j
    # solo por título (el artista puede estar escrito distinto: «Patricio Rey y sus Redonditos…» / «Los Redonditos…»)
    r = requests.get("https://lrclib.net/api/search", params={"track_name": title}, headers=UA, timeout=20)
    time.sleep(.4)
    if r.status_code == 200:
        for j in r.json() or []:
            if (j.get("syncedLyrics") or j.get("plainLyrics")) and src_similar(j.get("trackName", ""), title) and _art_ok(j.get("artistName", ""), art):
                return j
    return None


def _palabras(t):
    import unicodedata
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 2 and w not in ("los", "las", "the", "and")}


def _art_ok(a, b):
    """Artistas equivalentes: ratio alto o comparten la mitad (o más) de las palabras significativas."""
    if src_similar(a, b):
        return True
    wa, wb = _palabras(a), _palabras(b)
    return bool(wa and wb) and len(wa & wb) * 2 >= min(len(wa), len(wb)) + 1


def src_similar(a, b):
    import difflib
    return difflib.SequenceMatcher(None, organizar.norm(a), organizar.norm(b)).ratio() >= .8


def _slug(t):
    import unicodedata
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[\u2019'`]", "", t)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def letras_com(artist, title):
    """Letra de letras.com (texto plano) o None. Página: /artista/tema/, contenedor lyric-original / cnt-letra."""
    import html as _h
    try:
        r = requests.get(f"https://www.letras.com/{_slug(artist)}/{_slug(title)}/", headers=UA, timeout=20)
        time.sleep(.6)
        if r.status_code != 200:
            return None
        m = re.search(r'<div[^>]+class="[^"]*(?:lyric-original|cnt-letra)[^"]*"[^>]*>(.*?)</div>', r.text, re.S)
        if not m:
            return None
        t = re.sub(r"</p>\s*<p[^>]*>", "\n\n", m.group(1))
        t = re.sub(r"<br\s*/?>", "\n", t)
        t = _h.unescape(re.sub(r"<[^>]+>", "", t)).strip()
        return t if len(t) > 40 else None
    except Exception:
        return None


def letras_mus(artist, title):
    """Mismo sitio que letras.com (dominio letras.mus.br): otro índice de temas."""
    import html as _h
    try:
        r = requests.get(f"https://www.letras.mus.br/{_slug(artist)}/{_slug(title)}/", headers=UA, timeout=20)
        time.sleep(.6)
        if r.status_code != 200:
            return None
        m = re.search(r'<div[^>]+class="[^"]*(?:lyric-original|cnt-letra)[^"]*"[^>]*>(.*?)</div>', r.text, re.S)
        if not m:
            return None
        t = re.sub(r"</p>\s*<p[^>]*>", "\n\n", m.group(1))
        t = re.sub(r"<br\s*/?>", "\n", t)
        t = _h.unescape(re.sub(r"<[^>]+>", "", t)).strip()
        return t if len(t) > 40 else None
    except Exception:
        return None


def lyrics_ovh(artist, title):
    """API gratuita lyrics.ovh: /v1/<artista>/<tema> -> {'lyrics': ...}."""
    import urllib.parse as up
    try:
        r = requests.get(f"https://api.lyrics.ovh/v1/{up.quote(artist, safe='')}/{up.quote(title, safe='')}", headers=UA, timeout=20)
        time.sleep(.6)
        if r.status_code != 200:
            return None
        t = (r.json().get("lyrics") or "").replace("\r\n", "\n").strip()
        return t if len(t) > 40 else None
    except Exception:
        return None


def genius(artist, title):
    """Genius sin clave: búsqueda pública + contenedores data-lyrics-container. Solo acepta artista y tema parecidos."""
    import html as _h
    try:
        r = requests.get("https://genius.com/api/search/song", params={"q": f"{artist} {title}"}, headers=UA, timeout=20)
        time.sleep(.6)
        if r.status_code != 200:
            return None
        url = None
        for sec in (r.json().get("response", {}).get("sections") or []):
            for h in sec.get("hits", []):
                x = h.get("result", {})
                if src_similar(x.get("title", ""), title) and _art_ok(x.get("primary_artist", {}).get("name", ""), artist):
                    url = x.get("url")
                    break
            if url:
                break
        if not url:
            return None
        p = requests.get(url, headers=UA, timeout=25)
        time.sleep(.6)
        if p.status_code != 200:
            return None
        partes = re.findall(r'<div[^>]+data-lyrics-container="true"[^>]*>(.*?)</div>', p.text, re.S)
        if not partes:
            return None
        t = "\n".join(partes)
        t = re.sub(r"<br\s*/?>", "\n", t)
        t = _h.unescape(re.sub(r"<[^>]+>", "", t)).strip()
        return t if len(t) > 40 else None
    except Exception:
        return None


def letra_externa(artist, title, art2=None):
    """Cadena de puentes de letras (texto plano), del más al menos fiable."""
    for a in [artist] + ([art2] if art2 and art2 != artist else []):
        for fn in (letras_com, letras_mus, lyrics_ovh, genius):
            t = fn(a, title)
            if t:
                return t
    return None


def letras(cloud, path, files, artist, album, dry, log, maxn=20):
    """Letras gratis de LRCLIB junto a los temas: Letras/<tema>.lrc (sincronizada) o .txt."""
    if dry:
        return 0
    n = 0
    have = set(_listnames(cloud, f"{path}/Letras"))
    _CONOCIDOS.clear()
    _CONOCIDOS.update(x for x in (organizar.norm(artist), organizar.norm(album)) if x)
    _ALB[0] = album or ""
    for f in sorted(files, key=natural)[:80]:
        if not f.lower().endswith(organizar.AUDIO) or n >= maxn:
            continue
        art = organizar.artist_of(f) or artist
        title = _track_name(f, art)
        stem = f.rsplit(".", 1)[0]
        if f"{stem}.lrc" in have or f"{stem}.txt" in have or not title:
            continue
        try:
            j = _lrclib(art, title, album)
            if j is None and organizar.norm(art) != organizar.norm(artist):
                j = _lrclib(artist, title, album)
            if j and j.get("syncedLyrics"):
                n += bool(cloud.put(f"{path}/Letras/{stem}.lrc", j["syncedLyrics"].encode(), "text/plain"))
            elif j and j.get("plainLyrics"):
                n += bool(cloud.put(f"{path}/Letras/{stem}.txt", j["plainLyrics"].encode(), "text/plain"))
            else:
                t = letra_externa(art, title, artist)
                if t:
                    n += bool(cloud.put(f"{path}/Letras/{stem}.txt", t.encode(), "text/plain"))
        except Exception as e:
            log(f"  letra falló {title}: {e}")
    return n


def acentos(cloud, path, files, root, artist, album, mb, st, dry, log):
    """Si la carpeta del artista solo difiere en acentos/mayúsculas del nombre oficial,
    COPIA el álbum a la carpeta con el nombre correcto y lo avisa en duplicados."""
    if dry or not mb or not mb.get("artista"):
        return False
    canon = mb["artista"].strip()
    if canon == artist or organizar.norm(canon) != organizar.norm(artist) or "/" in canon:
        return False
    parts = path[len(root):].strip("/").split("/")
    if len(parts) < 3:
        return False
    dest = f"{root}/{'/'.join(parts[:-2])}/{canon}/{parts[-1]}".replace("//", "/")
    if dest == path:
        return False
    hechos = st.setdefault("duplicados", {})
    if path in hechos:
        return False
    copied = 0
    for f in files:
        try:
            copied += bool(cloud.copy(f"{path}/{f}", f"{dest}/{f}"))
        except Exception as e:
            log(f"  copia falló {f}: {e}")
    hechos[path] = {"destinos": [{"dest": dest, "artista": canon, "temas": copied, "nueva_carpeta": True, "motivo": "nombre corregido"}], "completo": True}
    return bool(copied)
