"""Pedidos en texto libre desde la app: _agente/ordenes_texto.json
{"items":[{"id","texto","fecha","estado","nota"}]}. Estados: pendiente, en_cola (el agente lo atiende vía prioridad.json),
claude (lo resuelve Claude al revisar), resuelto. El agente solo toma lo que reconoce: revisar/ordenar/numerar/completar
un disco concreto del índice. Eliminar/mover/otros quedan para Claude."""
import json
import re
import unicodedata

AG = "_agente"
VERBOS = ("ordena", "organiza", "numera", "revisa", "corrige", "arregla", "completa", "actualiza", "portada",
          "letra", "ficha", "renombra", "contraportada", "tapa")
RIESGO = ("elimina", "borra", "borrar", "mueve", "mover", "quita", "suprime")


def _n(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    return re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def _album(texto, indice):
    t = " " + _n(texto) + " "
    mejor, pts = None, 0
    for a in indice:
        tit = _n(a.get("titulo", ""))
        if len(tit) < 4 or f" {tit} " not in t:
            continue
        p = len(tit) + (len(_n(a.get("artista", ""))) if f" {_n(a.get('artista', ''))} " in t else 0)
        if p > pts:
            mejor, pts = a, p
    return mejor


def procesar(cloud, root, indice, log=print):
    p = f"{AG}/ordenes_texto.json"
    try:
        if not cloud.exists(p):
            return 0
        data = json.loads(cloud.get(p))
    except Exception:
        return 0
    items, cambios, cola = data.get("items", []), 0, []
    for it in items:
        if it.get("estado", "pendiente") != "pendiente":
            continue
        txt = _n(it.get("texto", ""))
        a = _album(it.get("texto", ""), indice)
        if a and a.get("ruta") and any(v in txt for v in VERBOS) and not any(v in txt for v in RIESGO):
            cola.append(a["ruta"])
            it["estado"], it["nota"] = "en_cola", f"Agente: revisará «{a.get('titulo')}»."
        else:
            it["estado"], it["nota"] = "claude", "Pendiente para Claude (pídele «revisa pedidos»)."
        cambios += 1
        log("  orden texto:", it["estado"], it.get("texto", "")[:60])
    if cola:
        pp = f"{AG}/prioridad.json"
        try:
            pr = json.loads(cloud.get(pp)) if cloud.exists(pp) else {}
        except Exception:
            pr = {}
        its = pr.get("items", [])
        ya = {str(i.get("ruta", "")).strip("/") for i in its}
        import datetime as dt
        for r in cola:
            if r.strip("/") not in ya:
                its.append({"ruta": r, "pedido": dt.datetime.utcnow().isoformat() + "Z"})
        cloud.put(pp, json.dumps({"items": its}, ensure_ascii=False).encode(), "application/json", overwrite=True)
    if cambios:
        cloud.put(p, json.dumps({"items": items}, ensure_ascii=False).encode(), "application/json", overwrite=True)
    return cambios
