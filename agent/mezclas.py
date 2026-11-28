"""mezclas.json: mezclas sugeridas (nombre + álbumes) a partir del índice y de buscar.json. La app las convierte en playlists."""
import json
from collections import defaultdict

AG = "_agente"
MIN = 4
MAX = 12


def _alb(e):
    return {"artista": e["artista"], "titulo": e["titulo"]}


def construir(cloud, indice, buscar):
    extra = {(b.get("artista"), b.get("titulo")): b for b in buscar}
    grupos = defaultdict(list)
    for e in indice:
        if not e.get("temas"):
            continue
        a = e.get("año")
        if isinstance(a, int) and 1900 < a < 2100:
            grupos[("dec", a // 10 * 10)].append(e)
        if e.get("idioma"):
            grupos[("idi", e["idioma"])].append(e)
        for g in (extra.get((e["artista"], e["titulo"])) or {}).get("generos") or []:
            grupos[("gen", str(g).title())].append(e)
    out = []
    for (tipo, clave), es in sorted(grupos.items(), key=lambda kv: -len(kv[1])):
        if len(es) < MIN:
            continue
        es = sorted(es, key=lambda e: (e.get("año") or 0, e["artista"]))
        paso = max(1, len(es) // MAX)
        sel = es[::paso][:MAX]
        if tipo == "dec":
            nombre, desc = f"Años {clave}", f"{len(es)} álbumes de los {clave}"
        elif tipo == "idi":
            nombre, desc = f"En {clave}", f"{len(es)} álbumes en {clave}"
        else:
            nombre, desc = f"Mezcla {clave}", f"{len(es)} álbumes de {clave}"
        out.append({"id": f"{tipo}:{clave}", "nombre": nombre, "descripcion": desc, "albums": [_alb(e) for e in sel]})
    out = out[:30]
    cloud.put(f"{AG}/mezclas.json", json.dumps({"mezclas": out}, ensure_ascii=False, separators=(",", ":")).encode(),
              "application/json", overwrite=True)
    return len(out)
