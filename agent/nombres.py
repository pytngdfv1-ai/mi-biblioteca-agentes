"""Nombres de temas con el artista dentro: «Artista - Tema» o «Tema - Artista» dentro de la carpeta del propio artista.
El agente solo PROPONE (dudas.json, campo «nombres»); renombra cuando el usuario acepta desde la app."""
import difflib
import json
import re

import organizar

_NUM = re.compile(r"^(\s*\d{1,3}\s*[-.)_]*\s*)")
MAX_ALBUMS = 60


def _nuevo(fname, artista):
    ext = "." + fname.rsplit(".", 1)[1] if "." in fname else ""
    base = fname[: len(fname) - len(ext)]
    m = _NUM.match(base)
    pre = m.group(1) if m else ""
    cuerpo = base[len(pre):]
    if " - " not in cuerpo:
        return None
    izq, der = cuerpo.split(" - ", 1)[0].strip(), None
    if norm_eq(izq, artista):
        t = cuerpo.split(" - ", 1)[1].strip()
    else:
        izq2, der = cuerpo.rsplit(" - ", 1)
        if not norm_eq(der.strip(), artista):
            return None
        t = izq2.strip()
    return f"{pre}{t}{ext}" if t else None


def norm_eq(a, b):
    return organizar.norm(a) == organizar.norm(b) and organizar.norm(a) != ""


def detectar(cloud, albums, root, state):
    """Rellena state['nombres'][path] = [[viejo, nuevo], ...] para álbumes dentro de <Idioma>/<Artista>/<Álbum>."""
    props = {}
    resueltas = state.get("dudas_resueltas") or {}
    for path, files in albums:
        if len(props) >= MAX_ALBUMS:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 3 or f"{path}|nombres" in resueltas:
            continue
        artista = parts[-2]
        if organizar.norm(artista) in organizar.VARIOS:
            continue
        audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
        pares = []
        for f in audio:
            n = _nuevo(f, artista)
            if n and n != f and n not in files:
                pares.append([f, n])
        if pares and len(pares) * 2 >= len(audio) and len({p[1] for p in pares}) == len(pares):
            props[path] = pares
    state["nombres"] = props
    return len(props)


def _sim(a, b):
    a, b = organizar.norm(a), organizar.norm(b)
    return bool(a and b) and (a == b or difflib.SequenceMatcher(None, a, b).ratio() >= .9)


def detectar_numeracion(cloud, albums, root, state):
    """Álbumes completos cuyos temas coinciden todos con la discografía: propone «NN-Tema.ext» en el orden del disco."""
    props, cache = {}, {}
    resueltas = state.get("dudas_resueltas") or {}
    nom = state.get("nombres") or {}
    for path, files in albums:
        if len(props) >= MAX_ALBUMS:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 3 or path in nom or f"{path}|numeracion" in resueltas:
            continue
        carpeta = f"{root}/{'/'.join(parts[:-1])}"
        if carpeta not in cache:
            try:
                cache[carpeta] = json.loads(cloud.get(f"{carpeta}/discografia.json")) if cloud.exists(f"{carpeta}/discografia.json") else {}
            except Exception:
                cache[carpeta] = {}
        disco = next((a for a in (cache[carpeta] or {}).get("albumes", [])
                      if a.get("tipo") in (None, "Album", "Álbum", "album") and a.get("temas") and _sim(a.get("titulo", ""), parts[-1])), None)
        audio = sorted(f for f in files if f.lower().endswith(organizar.AUDIO))
        if not disco or not audio or len(audio) != len(disco["temas"]):
            continue
        pares, usados = [], set()
        for f in audio:
            ext = "." + f.rsplit(".", 1)[1]
            base = f[: -len(ext)]
            m = _NUM.match(base)
            titulo = base[len(m.group(1)) if m else 0:].strip()
            idx = next((i for i, t in enumerate(disco["temas"]) if i not in usados and _sim(t, titulo)), None)
            if idx is None:
                pares = []
                break
            usados.add(idx)
            if m and re.match(r"\d+", m.group(1).strip()) and int(re.match(r"\d+", m.group(1).strip()).group(0)) == idx + 1:
                continue   # ya tiene su número correcto
            nuevo = f"{idx + 1:02d}-{titulo}{ext}"
            if nuevo != f:
                pares.append([f, nuevo])
        nuevos = {p[1] for p in pares}
        if pares and len(nuevos) == len(pares) and not (nuevos & set(files)):
            props[path] = pares
    state["numeracion"] = props
    return len(props)


def aplicar(cloud, state, path, log=print, clave="nombres"):
    """Renombra (copia con el nombre nuevo, verifica tamaño y borra el viejo) los temas propuestos y sus .lrc/.txt."""
    pares = (state.get(clave) or {}).get(path) or []
    hechos = 0
    try:
        existentes = [n for n, d in cloud.list(path) if not d]
    except Exception:
        return 0
    for viejo, nuevo in pares:
        stem_v, stem_n = viejo.rsplit(".", 1)[0], nuevo.rsplit(".", 1)[0]
        for f in existentes:
            if f != viejo and not (f.rsplit(".", 1)[0] == stem_v and f.lower().endswith((".lrc", ".txt"))):
                continue
            dst = nuevo if f == viejo else stem_n + "." + f.rsplit(".", 1)[1]
            try:
                so = cloud.size(f"{path}/{f}")
                if so and cloud.copy(f"{path}/{f}", f"{path}/{dst}") and cloud.size(f"{path}/{dst}") == so:
                    cloud.delete(f"{path}/{f}")
                    if f == viejo:
                        hechos += 1
            except Exception as e:
                log("  renombrar falló", f, e)
    if hechos:
        state.get("albums", {}).pop(path, None)  # se vuelve a procesar con los nombres nuevos
    return hechos
