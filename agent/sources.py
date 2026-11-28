"""Fuentes gratuitas: MusicBrainz, Cover Art Archive, iTunes, Deezer, Discogs."""
import difflib
import os
import re
import time

import requests

UA = "MiBibliotecaAgente/1.0 (https://github.com/pytngdfv1-ai/vinyl-solutions)"
S = requests.Session()
S.headers["User-Agent"] = UA
_last_mb = [0.0]


def norm(s):
    import unicodedata
    s = re.sub(r"[\(\[].*?[\)\]]", " ", (s or "").lower())
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = s.replace("&", " and ")
    s = re.sub(r"[^\w ]", " ", s)
    s = re.sub(r"^(the|los|las|el|la|a) ", "", re.sub(r"\s+", " ", s).strip())
    s = re.sub(r"\b(y)\b", "and", s)
    return s.strip()


def similar(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    return a == b or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.82


def _json(url, params=None, headers=None, mb=False):
    if mb:
        wait = 1.1 - (time.time() - _last_mb[0])
        if wait > 0:
            time.sleep(wait)
    try:
        r = S.get(url, params=params, headers=headers, timeout=20)
        if mb:
            _last_mb[0] = time.time()
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def year_of(s):
    m = re.search(r"(19|20)\d{2}", s or "")
    return int(m.group(0)) if m else 0


NOISE = re.compile(r"\b(bonus tracks?|deluxe|remaster(ed)?( \d{4})?|edition|edicion|expanded|live|en vivo|special|anniversary|\d+th)\b", re.I)


def album_variants(album):
    """Variantes del nombre del álbum para reintentar la búsqueda."""
    out = [album]
    a = re.sub(r"[\(\[].*?[\)\]]", " ", album)
    for v in (a, NOISE.sub(" ", a), re.split(r"\s[-–:]\s", a)[0], re.sub(r"^\d+\s*[-.]\s*", "", a)):
        v = re.sub(r"\s+", " ", v).strip(" -–,.")
        if len(v) >= 2 and v not in out:
            out.append(v)
    return out


def musicbrainz(artist, album, alt_artists=()):
    """Datos del lanzamiento: mbid, año, sello, géneros, pistas. Prueba variantes y búsquedas más flexibles."""
    artists = [a for a in dict.fromkeys([artist, *alt_artists]) if a]
    for alb in album_variants(album)[:4]:
        for art in artists[:3]:
            for q in (f'release:"{alb}" AND artist:"{art}"', f'releasegroup:"{alb}" AND artist:"{art}"', f"release:{alb} AND artist:{art}"):
                r = _mb_try(q, alb, art)
                if r:
                    return r
        r = _mb_try(f'release:"{alb}"', alb, artists[0] if artists else "", limit=15)
        if r:
            return r
    return None


def _mb_try(q, album, artist, limit=5):
    d = _json("https://musicbrainz.org/ws/2/release", {"query": q, "fmt": "json", "limit": limit}, mb=True)
    cands = []
    for r in (d or {}).get("releases", []):
        credit = " ".join(c.get("name", "") for c in r.get("artist-credit", []))
        if similar(r.get("title"), album) and (similar(credit, artist) or not artist):
            cands.append((r.get("status") != "Official", r.get("date") or "9999", r, credit))
    cands.sort(key=lambda x: (x[0], x[1]))   # primero ediciones oficiales y las más antiguas
    full, elegido = None, None
    for _no_oficial, _f, r, credit in cands[:3]:
        f = _json(
            f"https://musicbrainz.org/ws/2/release/{r['id']}",
            {"inc": "labels+recordings+genres+release-groups", "fmt": "json"},
            mb=True,
        ) or r
        if full is None:
            full, elegido = f, (r, credit)
        if any(l.get("label") for l in f.get("label-info", [])):   # la primera con sello cargado
            full, elegido = f, (r, credit)
            break
    if full is not None:
        r, credit = elegido
        if True:
            labels = [l["label"]["name"] for l in full.get("label-info", []) if l.get("label")]
            genres = [g["name"] for g in full.get("genres", [])]
            rg = full.get("release-group") or {}
            if not genres:
                genres = [g["name"] for g in rg.get("genres", [])]
            tracks = []
            detalle = []
            for m in full.get("media", []):
                for t in m.get("tracks", []):
                    tracks.append(t.get("title"))
                    detalle.append({"n": len(detalle) + 1, "titulo": t.get("title"), "duracion_ms": t.get("length") or (t.get("recording") or {}).get("length")})
            return {
                "fecha": full.get("date"),
                "pais": full.get("country"),
                "estado": full.get("status"),
                "codigo_barras": full.get("barcode") or None,
                "formato": ", ".join(sorted({m.get("format") for m in full.get("media", []) if m.get("format")})) or None,
                "temas_mb": detalle,
                "mbid": r["id"],
                "rgid": rg.get("id"),
                "titulo": full.get("title"),
                "artista": credit,
                "año": year_of(rg.get("first-release-date")) or year_of(full.get("date")),
                "sello": labels[0] if labels else None,
                "generos": genres,
                "pistas": tracks,
            }
    return None


def caa(mbid, rgid=None):
    """Portada y contraportada desde Cover Art Archive: {'front': url, 'back': url}."""
    out = {}
    for kind, ident in (("release", mbid), ("release-group", rgid)):
        if not ident:
            continue
        d = _json(f"https://coverartarchive.org/{kind}/{ident}")
        for im in (d or {}).get("images", []):
            types = [t.lower() for t in im.get("types", [])]
            url = (im.get("thumbnails") or {}).get("1200") or im.get("image")
            if "front" in types and "front" not in out:
                out["front"] = im.get("image") or url
            if "back" in types and "back" not in out:
                out["back"] = im.get("image") or url
        if "front" in out:
            break
    if "back" not in out and rgid:
        d = _json("https://musicbrainz.org/ws/2/release", {"release-group": rgid, "status": "official", "limit": 5, "fmt": "json"}, mb=True)
        for r in (d or {}).get("releases", [])[:5]:
            if r.get("id") == mbid:
                continue
            c = _json(f"https://coverartarchive.org/release/{r['id']}")
            for im in (c or {}).get("images", []):
                if "back" in [t.lower() for t in im.get("types", [])]:
                    out["back"] = im.get("image")
                    break
            if "back" in out:
                break
    return out


def caa_all(mbid, rgid=None):
    """Imágenes de Cover Art Archive por tipo: {'medium': url, 'spine': url, 'poster': url, ...}."""
    out = {}
    for kind, ident in (("release", mbid), ("release-group", rgid)):
        if not ident:
            continue
        d = _json(f"https://coverartarchive.org/{kind}/{ident}")
        for im in (d or {}).get("images", []):
            for t in im.get("types", []):
                out.setdefault(t.lower(), (im.get("thumbnails") or {}).get("1200") or im.get("image"))
        if out:
            break
    return out


def itunes(artist, album):
    d = _json("https://itunes.apple.com/search", {"term": f"{artist} {album}", "entity": "album", "limit": 5})
    for r in (d or {}).get("results", []):
        if similar(r.get("artistName"), artist) and similar(r.get("collectionName"), album):
            u = r.get("artworkUrl100", "")
            return re.sub(r"\d+x\d+bb", "1200x1200bb", u)
    return None


def itunes_meta(artist, album):
    """Respaldo de metadatos (año y género) desde iTunes."""
    for alb in album_variants(album)[:3]:
        d = _json("https://itunes.apple.com/search", {"term": f"{artist} {alb}", "entity": "album", "limit": 5})
        for r in (d or {}).get("results", []):
            if similar(r.get("artistName"), artist) and similar(r.get("collectionName"), alb):
                return {"titulo": r.get("collectionName"), "artista": r.get("artistName"),
                        "año": year_of(r.get("releaseDate")), "sello": None,
                        "generos": [r["primaryGenreName"]] if r.get("primaryGenreName") else [],
                        "pistas": [], "nota": f"{r.get('trackCount', 0)} temas"}
    return None


def deezer_meta(artist, album):
    d = _json("https://api.deezer.com/search/album", {"q": f'artist:"{artist}" album:"{album}"'})
    for r in (d or {}).get("data", []):
        if similar((r.get("artist") or {}).get("name"), artist) and similar(r.get("title"), album):
            full = _json(f"https://api.deezer.com/album/{r['id']}") or {}
            return {"titulo": r.get("title"), "artista": r["artist"]["name"], "año": year_of(full.get("release_date")),
                    "sello": full.get("label"), "generos": [g["name"] for g in (full.get("genres") or {}).get("data", [])],
                    "pistas": [t["title"] for t in (full.get("tracks") or {}).get("data", [])]}
    return None


def deezer(artist, album):
    d = _json("https://api.deezer.com/search/album", {"q": f'artist:"{artist}" album:"{album}"'})
    for r in (d or {}).get("data", []):
        if similar((r.get("artist") or {}).get("name"), artist) and similar(r.get("title"), album):
            return r.get("cover_xl") or r.get("cover_big")
    return None


def discogs(artist, album):
    """Con DISCOGS_TOKEN: {'page': url, 'front': url, 'extra': [urls]}."""
    tok = os.environ.get("DISCOGS_TOKEN", "")
    if not tok:
        return None
    h = {"Authorization": f"Discogs token={tok}"}
    d = _json("https://api.discogs.com/database/search",
              {"artist": artist, "release_title": album, "type": "release", "per_page": 3}, headers=h)
    for r in (d or {}).get("results", []):
        title = r.get("title", "")
        if " - " in title:
            a, t = title.split(" - ", 1)
            if not (similar(a, artist) and similar(t, album)):
                continue
        rel = _json(f"https://api.discogs.com/releases/{r['id']}", headers=h)
        imgs = (rel or {}).get("images", [])
        prim = [i["uri"] for i in imgs if i.get("type") == "primary" and i.get("uri")]
        sec = [i["uri"] for i in imgs if i.get("type") == "secondary" and i.get("uri")]
        return {
            "page": (rel or {}).get("uri") or f"https://www.discogs.com/release/{r['id']}",
            "front": prim[0] if prim else None,
            "extra": sec[:4],
        }
    return None


def download(url):
    """Descarga una imagen; None si falla o no parece imagen."""
    try:
        r = S.get(url, timeout=40)
        if r.status_code == 200 and len(r.content) > 4000 and r.headers.get("content-type", "").startswith("image"):
            return r.content, r.headers["content-type"]
    except Exception:
        pass
    return None


def ext_of(ctype):
    return "png" if "png" in ctype else "jpg"


# ---------- Fuentes extra para completar año / sello / géneros ----------
def theaudiodb_meta(artist, album):
    for alb in album_variants(album)[:3]:
        d = _json("https://www.theaudiodb.com/api/v1/json/2/searchalbum.php", {"s": artist, "a": alb})
        for r in (d or {}).get("album") or []:
            if similar(r.get("strArtist"), artist) and similar(r.get("strAlbum"), alb):
                gen = [x for x in (r.get("strGenre"), r.get("strStyle")) if x]
                return {"año": year_of(str(r.get("intYearReleased") or "")), "sello": r.get("strLabel") or None,
                        "generos": list(dict.fromkeys(gen)), "fuente": "TheAudioDB"}
    return None


def _wiki_clean(t):
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"<ref[^>]*?/>|<ref[^>]*?>.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"\{\{\s*(?:hlist|flatlist|plainlist|ubl|lista plana|lista horizontal)\s*\|", "{{L|", t, flags=re.I)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\{\{L\|(.*?)\}\}", lambda m: m.group(1).replace("|", ","), t, flags=re.S)
    t = re.sub(r"\{\{[^{}]*\}\}", lambda m: " ".join(re.findall(r"\d{4}", m.group(0))[:1]), t)
    t = re.sub(r"<br\s*/?>|</?li>|</?ul>|</?small>", ",", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\{\{L\||\{\{|\}\}", ",", t)
    return t.replace("'''", "").replace("''", "").strip()


def _wiki_field(text, names):
    m = re.search(r"\|\s*(?:" + "|".join(names) + r")\s*=\s*(.*?)(?=\n\s*\||\n\}\})", text, re.I | re.S)
    return _wiki_clean(m.group(1)) if m else ""


def parse_infobox(text, lang):
    nombres = {
        "es": (("publicación|publicacion|lanzamiento|fecha de lanzamiento|lanzado"), ("discográfica|discografica|sello"), ("género|genero|estilo")),
        "en": (("released|release date"), ("label"), ("genre")),
    }[lang]
    fecha = _wiki_field(text, nombres[0].split("|"))
    sello = _wiki_field(text, nombres[1].split("|"))
    gen = _wiki_field(text, nombres[2].split("|"))
    ys = re.findall(r"\b(19[0-9]{2}|20[0-9]{2})\b", fecha)
    gens = [g.strip(" *·•\n") for g in re.split(r"[,\n/;*•·]", gen) if 1 < len(g.strip(" *·•\n")) < 40 and not re.search(r"[|=:{}<>]", g) and g.strip().lower() not in ROLES]
    sello = re.sub(r"\([^)]*\)?", ",", sello)          # (1992-1999, 2012-2020) y similares
    sellos = [s.strip(" *·•\n") for s in re.split(r"[,\n/;*•·]", sello) if 1 < len(s.strip(" *·•\n")) < 50 and not re.search(r"[|=:{}<>]|video", s, re.I)]
    return {"año": int(ys[0]) if ys else None, "sello": ", ".join(sellos[:2]) or None, "generos": list(dict.fromkeys(gens))[:4]}


ROLES = {"guitar", "vocals", "bass", "drums", "keyboards", "piano", "instruments", "guitars", "lead vocals"}
ALIAS_WIKI = {("metallica", "black"): "Metallica (album)", ("metallica", "the black album"): "Metallica (album)"}


# Grafías del artista que usa Wikipedia y que difieren de las carpetas.
ALIAS_ARTISTA = {
    "attaque 77": ["Ataque 77"], "cafe tacvba": ["Café Tacuba", "Café Tacvba"], "la beriso": ["La Beriso"],
    "patricio rey y sus redonditos de ricota": ["Patricio Rey y sus Redonditos de Ricota", "Los Redonditos de Ricota"],
    "los redonditos de ricota": ["Patricio Rey y sus Redonditos de Ricota"], "soda stereo": ["Soda Stereo"],
    "no te va a gustar": ["No te va a gustar"], "ntvg": ["No te va a gustar"], "acdc": ["AC/DC"], "ac dc": ["AC/DC"],
    "r e m": ["R.E.M."], "rem": ["R.E.M."], "him": ["HIM (banda)", "HIM"],
}


def variantes_artista(artist):
    v = [artist]
    v += ALIAS_ARTISTA.get(norm(artist), [])
    sin = re.sub(r"\s*[\(\[].*?[\)\]]", "", artist).strip()
    if sin and sin not in v:
        v.append(sin)
    if artist.lower().startswith("the "):
        v.append(artist[4:])
    return list(dict.fromkeys(v))


def wikipedia_meta(artist, album, lang="es"):
    album = ALIAS_WIKI.get((norm(artist), norm(album)), album)
    api = f"https://{lang}.wikipedia.org/w/api.php"
    arts = variantes_artista(artist)
    vistos = set()
    for ar in arts[:3]:
        for q in (f"{album} {ar} {'álbum' if lang == 'es' else 'album'}", f'intitle:"{album}" {ar}', f"{album} {ar}"):
            d = _json(api, {"action": "query", "list": "search", "srsearch": q, "srlimit": 6, "format": "json"})
            for r in ((d or {}).get("query") or {}).get("search", []):
                titulo = r.get("title", "")
                if titulo in vistos:
                    continue
                vistos.add(titulo)
                if not (similar(titulo, album) or re.search(r"(?<![a-z0-9])" + re.escape(norm(album)) + r"(?![a-z0-9])", norm(titulo))):
                    continue
                p = _json(api, {"action": "parse", "page": titulo, "prop": "wikitext", "section": 0, "format": "json"})
                text = (((p or {}).get("parse") or {}).get("wikitext") or {}).get("*", "")
                if not text or not any(norm(x) in norm(text) for x in arts):
                    continue
                m = parse_infobox(text, lang)
                if m["año"] or m["sello"] or m["generos"]:
                    m["fuente"] = f"Wikipedia ({lang})"
                    return m
    return None


def mb_meta(artist, album):
    """Una sola consulta a MusicBrainz (año, sello, géneros) para no gastar tiempo."""
    for alb in album_variants(album)[:2]:
        r = _mb_try(f'release:"{alb}" AND artist:"{artist}"', alb, artist)
        if r:
            return {"año": r.get("año"), "sello": r.get("sello"), "generos": r.get("generos") or [], "fuente": "MusicBrainz"}
    return None


def artista_de_album(album):
    """Artista de un álbum cuando solo se conoce el título (carpeta Idioma/Álbum).
    Solo responde si MusicBrainz da un único artista claro; si hay duda, None."""
    for alb in album_variants(album)[:2]:
        d = _json("https://musicbrainz.org/ws/2/release-group", {"query": f'releasegroup:"{alb}"', "fmt": "json", "limit": 10}, mb=True)
        cand = {}
        for r in (d or {}).get("release-groups", []):
            if r.get("score", 0) < 95 or not similar(r.get("title"), alb):
                continue
            credit = "".join((c.get("name", "") + c.get("joinphrase", "")) for c in r.get("artist-credit", []) if isinstance(c, dict)).strip()
            if credit:
                cand[norm(credit)] = credit
        if len(cand) == 1:
            return next(iter(cand.values()))
    # Plan B: iTunes tolera la búsqueda solo por título del álbum.
    d = _json("https://itunes.apple.com/search", {"term": album, "entity": "album", "limit": 10})
    cand = {}
    for r in (d or {}).get("results", []):
        if similar(r.get("collectionName", ""), album) and r.get("artistName"):
            cand[norm(r["artistName"])] = r["artistName"]
    if len(cand) == 1:
        return next(iter(cand.values()))
    return None


def _vacio(v):
    return v in (None, "", [], 0)


def _coincide(campo, a, b):
    if campo == "año":
        return a == b
    if campo == "sello":
        return similar(a, b)
    return any(similar(x, y) for x in a for y in b)


def completar(artist, album, alts=(), dudosos=None):
    """Junta año / sello / géneros de varias fuentes gratis (Wikipedia, TheAudioDB, MusicBrainz, iTunes, Deezer).
    Escribe un dato si 2 fuentes coinciden, o si solo una lo tiene y es fiable (Wikipedia / MusicBrainz).
    Si hay desacuerdo o solo lo dice iTunes/Deezer, no lo escribe: lo anota en [dudosos]."""
    fns = [
        ("Wikipedia (es)", lambda a, b: wikipedia_meta(a, b, "es"), True),
        ("TheAudioDB", theaudiodb_meta, False),
        ("Wikipedia (en)", lambda a, b: wikipedia_meta(a, b, "en"), True),
        ("MusicBrainz", mb_meta, True),
        ("iTunes", itunes_meta, False),
        ("Deezer", deezer_meta, False),
    ]
    fuentes = []
    for art in [a for a in dict.fromkeys([artist, *alts]) if a][:2]:
        for nombre, fn, fiable in fns:
            try:
                m = fn(art, album)
            except Exception:
                m = None
            if m:
                fuentes.append((nombre, m, fiable))
        if fuentes:
            break
    out = {}
    nombres = []
    for campo in ("año", "sello", "generos"):
        cands = [(n, m.get(campo), f) for n, m, f in fuentes if not _vacio(m.get(campo))]
        if not cands:
            continue
        mejor = None
        for i, (_, v, _) in enumerate(cands):
            grupo = [c for j, c in enumerate(cands) if j == i or _coincide(campo, v, c[1])]
            if mejor is None or len(grupo) > len(mejor):
                mejor = grupo
        if len(mejor) >= 2 or (len(cands) == 1 and cands[0][2]):
            elegido = next((c for c in mejor if c[2]), mejor[0])
            out[campo] = elegido[1]
            nombres += [c[0] for c in mejor]
        elif dudosos is not None:
            dudosos.append({"campo": campo, "valores": [[n, v] for n, v, _ in cands]})
    if out:
        out["fuente"] = " + ".join(dict.fromkeys(nombres))
    return out
