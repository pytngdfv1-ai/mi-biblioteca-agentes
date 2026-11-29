"""Temas sueltos en la carpeta del artista (Música/<Inglés|Español>/<Artista>/tema.mp3):
busca en MusicBrainz a qué álbum pertenece cada tema y lo COPIA a <Artista>/<Álbum>/.
Nunca mueve ni borra. Estructura esperada: Música/Idioma/Artista/Álbum/Tema."""
import json
import re

import organizar
import sources as src

IDIOMAS = {"ingles", "espanol", "english", "spanish"}
MAX_TEMAS = 15      # por carpeta y por corrida (MusicBrainz admite 1 consulta por segundo)


def es_idioma(nombre):
    return organizar.norm(nombre) in IDIOMAS


def _titulo(f, artista):
    base = f.rsplit(".", 1)[0]
    base = re.sub(r"^\s*\d{1,3}\s*[-.)_]*\s*", "", base)
    if " - " in base and src.similar(base.split(" - ", 1)[0], artista):
        base = base.split(" - ", 1)[1]
    return re.sub(r"\s+", " ", base).strip()


def es_carpeta_artista(files, nombre):
    """True si la carpeta Idioma/<nombre> es un artista con temas sueltos."""
    audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
    arts = {organizar.norm(organizar.artist_of(f) or "") for f in audio}
    arts.discard("")
    if len(arts) == 1:
        return next(iter(arts)) == organizar.norm(nombre)
    d = src._json("https://musicbrainz.org/ws/2/artist", {"query": f'artist:"{nombre}"', "fmt": "json", "limit": 3}, mb=True)
    for a in (d or {}).get("artists", []):
        if a.get("score", 0) >= 95 and src.similar(a.get("name"), nombre):
            return True
    return False


def album_de(artista, titulo):
    d = src._json("https://musicbrainz.org/ws/2/recording",
                  {"query": f'recording:"{titulo}" AND artist:"{artista}"', "fmt": "json", "limit": 10}, mb=True)
    mejor = None
    for r in (d or {}).get("recordings", []):
        if r.get("score", 0) < 90 or not src.similar(r.get("title"), titulo):
            continue
        if not any(src.similar(c.get("name"), artista) for c in r.get("artist-credit", []) if isinstance(c, dict)):
            continue
        for rel in r.get("releases", []):
            rg = rel.get("release-group") or {}
            if rg.get("primary-type") != "Album" or rg.get("secondary-types"):
                continue
            clave = (rel.get("status") != "Official", rel.get("date") or "9999")
            if mejor is None or clave < mejor[0]:
                mejor = (clave, rel.get("title"))
    return mejor[1] if mejor else None


def album_disco(cloud, carpeta, titulo, cache):
    """Discografía del artista (la arma el agente 3D en <Artista>/discografia.json): busca el tema en la lista
    de temas de cada disco y prefiere el álbum de estudio más antiguo."""
    if carpeta not in cache:
        try:
            cache[carpeta] = json.loads(cloud.get(f"{carpeta}/discografia.json")) if cloud.exists(f"{carpeta}/discografia.json") else {}
        except Exception:
            cache[carpeta] = {}
    mejor = None
    for a in (cache[carpeta] or {}).get("albumes", []):
        if a.get("tipo") not in (None, "Album", "Álbum", "album"):
            continue
        if any(src.similar(t, titulo) for t in a.get("temas", [])):
            clave = (a.get("año") or 9999)
            if mejor is None or clave < mejor[0]:
                mejor = (clave, a.get("titulo"))
    return mejor[1] if mejor else None


def _variantes(t):
    v = [t]
    a = re.sub(r"\s*[\(\[].*?[\)\]]", "", t)
    a = re.sub(r"\s*(feat\.?|ft\.?|con|with)\s.*$", "", a, flags=re.I).strip(" -")
    if a and a != t:
        v.append(a)
    return v


def album_wiki(artista, titulo):
    """Plan B: ficha de la canción en Wikipedia (campo álbum del infobox)."""
    for lang, pal in (("es", "canción"), ("en", "song")):
        api = f"https://{lang}.wikipedia.org/w/api.php"
        d = src._json(api, {"action": "query", "list": "search", "srsearch": f"{titulo} {artista} {pal}", "srlimit": 3, "format": "json"})
        for r in ((d or {}).get("query") or {}).get("search", []):
            if not src.similar(r.get("title", "").split(" (")[0], titulo):
                continue
            p = src._json(api, {"action": "parse", "page": r["title"], "prop": "wikitext", "section": 0, "format": "json"})
            txt = (((p or {}).get("parse") or {}).get("wikitext") or {}).get("*", "")
            if not txt or src.norm(artista) not in src.norm(txt):
                continue
            m = re.search(r"\|\s*(?:[aá]lbum|album)\s*=\s*(.*?)(?=\n\s*\||\n\}\})", txt, re.I | re.S)
            alb = src._wiki_clean(m.group(1)).split(",")[0].strip() if m else ""
            if 1 < len(alb) < 80 and not re.search(r"[|=:{}<>]", alb):
                return alb
    return None


def procesar(cloud, albums, root, state, dry):
    """Devuelve [(carpeta artista, álbum, n copiados)]. Registra en state['sueltos']."""
    reg = state.setdefault("sueltos", {})
    acciones = []
    cache_disco = {}
    for path, files in albums:
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) != 2 or not es_idioma(parts[0]):
            continue
        lang, artista = parts
        r = reg.get(path)
        if r is not None and r.get("v") != 2:
            r["sin"], r["v"] = [], 2     # reintenta los que no se encontraron con las nuevas fuentes
        if r is None:
            if not es_carpeta_artista(files, artista):
                continue
            r = reg[path] = {"hechos": {}, "sin": [], "v": 2}
        pend = [f for f in files if f.lower().endswith(organizar.AUDIO) and f not in r["hechos"] and f not in r["sin"]]
        copiados = {}
        for f in pend[:MAX_TEMAS]:
            t = _titulo(f, artista)
            alb = None
            for tv in _variantes(t):
                alb = album_disco(cloud, path, tv, cache_disco)
                if alb:
                    break
            for tv in ([] if alb else _variantes(t)):
                alb = album_de(artista, tv)
                if alb:
                    break
            alb = alb or album_wiki(artista, _variantes(t)[-1])
            if not alb:
                r["sin"].append(f)
                continue
            alb = re.sub(r'[\\/:*?"<>|]', " ", alb).strip()
            if not dry and cloud.copy(f"{path}/{f}", f"{path}/{alb}/{f}"):
                r["hechos"][f] = alb
                copiados[alb] = copiados.get(alb, 0) + 1
        acciones += [(path, a, n) for a, n in copiados.items()]
    return acciones


def informe(state):
    md = ["# Temas sueltos ordenados por álbum", "", "Se copiaron a <Artista>/<Álbum>/; los originales no se tocaron.", ""]
    reg = state.get("sueltos", {})
    for path, r in sorted(reg.items()):
        porAlb = {}
        for f, a in r["hechos"].items():
            porAlb.setdefault(a, []).append(f)
        md.append(f"## {path.rsplit('/', 1)[-1]}")
        for a, fs in sorted(porAlb.items()):
            md.append(f"- **{a}**: {len(fs)} temas")
        if r["sin"]:
            md.append(f"- Sin álbum encontrado: {len(r['sin'])} temas")
        md.append("")
    if not reg:
        md.append("Nada por revisar.")
    return "\n".join(md).encode()
