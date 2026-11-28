"""Datos verificados a mano (buscados en internet por Claude y puestos en agent/datos_manuales.json).
Formato: {"Idioma/Artista/Álbum": {"año": 1991, "sello": "...", "generos": ["..."], "pais": "...", "fuente": "url"}}
Solo rellena lo que está vacío en el album.json de la nube; nunca pisa lo que ya hay."""
import hashlib
import json
import os

import ficha

RUTA = os.path.join(os.path.dirname(__file__), "datos_manuales.json")
CLAVES = ("año", "sello", "generos", "pais")


def aplicar(cloud, albums, root, state, dry):
    try:
        datos = json.load(open(RUTA, encoding="utf-8"))
    except Exception:
        return []
    hechos = state.setdefault("manual", {})
    out = []
    for path, _files in albums:
        rel = path[len(root):].strip("/")
        d = datos.get(rel)
        if not d:
            continue
        h = hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if hechos.get(rel) == h:
            continue
        j = ficha._leer(cloud, f"{path}/album.json") or {}
        nuevo = {k: d[k] for k in CLAVES if k in d and j.get(k) in ficha.VACIO and d[k] not in ficha.VACIO}
        if nuevo and not dry:
            j.update(nuevo)
            j.setdefault("fuente", "Manual (web)")
            if not cloud.put(f"{path}/album.json", json.dumps(j, ensure_ascii=False, indent=2).encode(), "application/json", overwrite=True):
                continue
        hechos[rel] = h
        out.append((rel, sorted(nuevo)))
    return out
