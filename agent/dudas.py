"""Dudas de los agentes: el agente publica lo que no pudo resolver (dudas.json) y aplica las respuestas
que el usuario deja desde la app (respuestas.json). Nunca borra datos: solo escribe campos de album.json."""
import json
import os

import ia
import nombres

AG = "_agente"
CAMPOS = ("año", "sello", "generos", "pais", "titulo", "artista")


def publicar(cloud, st, root, today):
    """Escribe _agente/dudas.json con los datos dudosos pendientes de decidir."""
    items = []
    for path, d in sorted((st.get("dudosos") or {}).items()):
        for c in d.get("campos", []):
            campo = c.get("campo")
            items.append({
                "id": f"{path}|{campo}",
                "agente": "datos",
                "ruta": path[len(root):].strip("/"),
                "artista": d.get("artista", ""),
                "album": d.get("album", ""),
                "campo": campo,
                "pregunta": f"¿Qué {campo} es el correcto para {d.get('artista', '')} – {d.get('album', '')}?",
                "opciones": [{"fuente": f, "valor": v} for f, v in c.get("valores", [])],
            })
    for path, pares in sorted((st.get("nombres") or {}).items()):
        partes = path[len(root):].strip("/").split("/")
        ej = "; ".join(f"{a} → {b}" for a, b in pares[:3])
        items.append({
            "id": f"{path}|nombres", "agente": "nombres", "ruta": "/".join(partes),
            "artista": partes[-2] if len(partes) >= 2 else "", "album": partes[-1], "campo": "nombres",
            "pregunta": f"¿Quitar el nombre del artista de {len(pares)} tema(s)?",
            "opciones": [{"fuente": "Renombrar", "valor": ej}],
        })
    for path, pares in sorted((st.get("numeracion") or {}).items()):
        partes = path[len(root):].strip("/").split("/")
        ej = "; ".join(f"{a} → {b}" for a, b in pares[:3])
        items.append({
            "id": f"{path}|numeracion", "agente": "nombres", "ruta": "/".join(partes),
            "artista": partes[-2] if len(partes) >= 2 else "", "album": partes[-1], "campo": "numeración",
            "pregunta": f"¿Numerar los {len(pares)} temas según el orden del disco (NN-Tema)?",
            "opciones": [{"fuente": "Numerar", "valor": ej}],
        })
    cloud.put(f"{AG}/dudas.json", json.dumps({"fecha": today, "items": items}, ensure_ascii=False).encode(), "application/json", overwrite=True)
    return len(items)


def aplicar(cloud, st, root, log=print):
    """Lee _agente/respuestas.json: [{id, accion: aceptar|manual|descartar, valor}] y las aplica."""
    ruta = f"{AG}/respuestas.json"
    resp = []
    try:
        if cloud.exists(ruta):
            resp = json.loads(cloud.get(ruta)).get("respuestas", [])
    except Exception as e:
        log("respuestas ilegibles:", e)
    # Correcciones que deja Claude en el repo (agent/respuestas_claude.json): se aplican una sola vez por duda.
    try:
        rc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "respuestas_claude.json")
        if os.path.exists(rc):
            ya = st.get("dudas_resueltas") or {}
            resp += [r for r in json.load(open(rc, encoding="utf-8")).get("respuestas", []) if r.get("id") not in ya]
    except Exception as e:
        log("respuestas_claude ilegibles:", e)
    try:
        resp += ia.respuestas(st, log)
    except Exception as e:
        log("ia:", e)
    if not resp:
        return 0
    hechas = 0
    for r in resp:
        _id = r.get("id", "")
        if "|" not in _id:
            continue
        path, campo = _id.rsplit("|", 1)
        accion, valor = r.get("accion"), r.get("valor")
        try:
            if campo in ("nombres", "numeracion"):
                if accion in ("aceptar", "manual"):
                    log(f"  renombrados {nombres.aplicar(cloud, st, path, log, campo, root)} temas en {path}")
            elif accion in ("aceptar", "manual") and campo in CAMPOS and valor not in (None, ""):
                aj = f"{path}/album.json"
                j = json.loads(cloud.get(aj)) if cloud.exists(aj) else {}
                if campo == "generos" and isinstance(valor, str):
                    valor = [g.strip() for g in valor.split(",") if g.strip()]
                if campo == "año":
                    valor = int(str(valor)[:4])
                j[campo] = valor
                cloud.put(aj, json.dumps(j, ensure_ascii=False, indent=2).encode(), "application/json", overwrite=True)
                log(f"  duda aplicada {path} {campo} = {valor}")
            # aceptar, manual o descartar: la duda deja de preguntarse
            d = (st.get("dudosos") or {}).get(path)
            if d:
                d["campos"] = [c for c in d.get("campos", []) if c.get("campo") != campo]
                if not d["campos"]:
                    st["dudosos"].pop(path, None)
            st.setdefault("dudas_resueltas", {})[_id] = accion
            hechas += 1
        except Exception as e:
            log(f"  respuesta falló {_id}: {e}")
    if hechas and cloud.exists(ruta):
        cloud.put(ruta, json.dumps({"respuestas": []}).encode(), "application/json", overwrite=True)
    return hechas
