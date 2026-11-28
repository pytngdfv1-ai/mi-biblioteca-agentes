"""buscar.json: índice para la búsqueda global de la app (sello, géneros, país y texto de las letras).
Incremental: solo vuelve a leer las letras de un álbum si cambió su lista de archivos."""
import json
import re
import time

import ficha

AG = "_agente"
MAX_LETRA = 2500


def _plano(txt):
    t = re.sub(r"\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]", "", txt)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:MAX_LETRA]


def construir(cloud, albums, root, nombres, limite_seg=420):
    path = f"{AG}/buscar.json"
    try:
        previo = json.loads(cloud.get(path)) if cloud.exists(path) else {}
    except Exception:
        previo = {}
    viejo = {a["ruta"]: a for a in previo.get("albums", [])}
    t0 = time.time()
    out = []
    for p, files in albums:
        ruta = p[len(root):]
        j = ficha._leer(cloud, f"{p}/album.json") if "album.json" in files else {}
        try:
            letras = sorted(n for n, d in cloud.list(f"{p}/Letras") if not d)
        except Exception:
            letras = []
        firma = "|".join(letras)
        old = viejo.get(ruta)
        if old and old.get("firma") == firma:
            textos = old.get("letras", [])
        elif time.time() - t0 > limite_seg:
            textos = old.get("letras", []) if old else []
            firma = old.get("firma", "") if old else ""
        else:
            textos = []
            tomadas = set()
            for n in letras:                       # prefiere .txt (texto limpio); si no hay, la .lrc
                stem = n.rsplit(".", 1)[0]
                if stem in tomadas:
                    continue
                if n.endswith(".lrc") and f"{stem}.txt" in letras:
                    continue
                try:
                    txt = _plano(cloud.get(f"{p}/Letras/{n}").decode("utf-8", "ignore"))
                except Exception:
                    continue
                if txt:
                    textos.append({"tema": stem, "texto": txt})
                    tomadas.add(stem)
        art, alb = nombres(p, root)
        out.append({
            "ruta": ruta, "firma": firma,
            "artista": j.get("artista") or art, "titulo": j.get("titulo") or alb,
            "sello": j.get("sello"), "generos": j.get("generos") or [], "pais": j.get("pais"),
            "letras": textos,
        })
    data = json.dumps({"albums": out}, ensure_ascii=False, separators=(",", ":")).encode()
    cloud.put(path, data, "application/json", overwrite=True)
    return len(out), len(data), out
