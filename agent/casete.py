"""Discogs: busca las ediciones en casete, vinilo y CD de cada álbum y guarda TODAS sus imágenes (frente, contratapa,
interior, etiqueta…) en <álbum>/Casete|Vinilo|CD/01.jpg, 02.jpg… con info.json. Discogs no dice cuál es cada una:
el usuario las clasifica en la app (roles.json). Si no está seguro de la edición, no baja nada."""
FORMATOS = [("Cassette", "Casete"), ("Vinyl", "Vinilo"), ("CD", "CD")]
import json
import os
import time

import organizar
import sources as src

MAX_POR_CORRIDA = 8
REINTENTO_DIAS = 30


def _manual():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "casete_manual.json")
    try:
        return {k.lower(): v for k, v in json.load(open(p, encoding="utf-8")).items()}
    except Exception:
        return {}


def _hdr():
    tok = os.environ.get("DISCOGS_TOKEN", "")
    return {"Authorization": f"Discogs token={tok}"} if tok else None


def buscar(artista, album, manual, formato="Cassette", clave="Casete"):
    h = _hdr()
    if not h:
        return None
    rid = manual.get(f"{artista}|{album}|{clave}".lower()) or (manual.get(f"{artista}|{album}".lower()) if formato == "Cassette" else None)
    if rid is None:
        d = src._json("https://api.discogs.com/database/search",
                      {"artist": artista, "release_title": album, "type": "release", "format": formato, "per_page": 5}, headers=h)
        for r in (d or {}).get("results", []):
            t = r.get("title", "")
            if " - " in t:
                a, b = t.split(" - ", 1)
                if src.similar(a, artista) and src.similar(b, album):
                    rid = r["id"]
                    break
    if rid is None:
        return None
    rel = src._json(f"https://api.discogs.com/releases/{rid}", headers=h)
    imgs = [i["uri"] for i in (rel or {}).get("images", []) if i.get("uri")]
    if not imgs:
        return None
    return {"release": rid, "pagina": (rel or {}).get("uri") or f"https://www.discogs.com/release/{rid}", "imagenes": imgs[:8]}


def completar(cloud, albums, root, state, log=print):
    h = _hdr()
    if not h:
        return 0
    manual = _manual()
    reg = state.setdefault("casete", {})
    hoy = time.time()
    n = lookups = 0
    def _es_manual(path):
        p = [x for x in path[len(root):].split("/") if x]
        return len(p) >= 2 and any(k.startswith(f"{p[-2]}|{p[-1]}".lower()) for k in manual)

    for path, files in sorted(albums, key=lambda a: (not _es_manual(a[0]), min([reg.get(f"{a[0]}|{c}", 0) for _, c in FORMATOS]), a[0])):
        if lookups >= MAX_POR_CORRIDA:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
        if len(parts) < 3 or len(audio) < 4:
            continue
        for formato, carpeta in FORMATOS:
            if lookups >= MAX_POR_CORRIDA:
                break
            k = f"{path}|{carpeta}"
            ult = reg.get(k) or (reg.get(path) if carpeta == "Casete" else None)
            man = f"{parts[-2]}|{parts[-1]}|{carpeta}".lower() in manual
            if ult and (hoy - ult) < REINTENTO_DIAS * 86400 and not man:
                continue
            lookups += 1
            reg[k] = hoy
            try:
                if any(not es for _, es in (cloud.list(f"{path}/{carpeta}") or [])):
                    continue
            except Exception:
                pass
            r = buscar(parts[-2], parts[-1], manual, formato, carpeta)
            if not r:
                continue
            guardadas = 0
            for i, u in enumerate(r["imagenes"], 1):
                try:
                    got = src.S.get(u, headers=h, timeout=40)
                    if got.status_code == 200 and len(got.content) > 4000:
                        guardadas += bool(cloud.put(f"{path}/{carpeta}/{i:02d}.jpg", got.content, "image/jpeg"))
                except Exception as e:
                    log("  discogs: imagen falló", u, e)
                time.sleep(1)
            if guardadas:
                cloud.put(f"{path}/{carpeta}/info.json", json.dumps({"fuente": "Discogs", "formato": formato, "release": r["release"],
                          "pagina": r["pagina"], "imagenes": guardadas}, ensure_ascii=False).encode(), "application/json", overwrite=True)
                n += 1
                log(f"  {carpeta} {path}: {guardadas} imágenes ({r['pagina']})")
    return n
