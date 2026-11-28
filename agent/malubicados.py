"""Mal ubicados: originales que ya tienen copia verificada en su lugar correcto.
El agente NO borra música: deja la lista en _agente/mal_ubicados.json y la app
los borra cuando el usuario los elige. Aquí solo se borran carpetas totalmente vacías."""
import json

import organizar

MAX_VERIF = 400
MAX_LISTAS = 2500


def _rel(p, root):
    return p[len(root):].strip("/") if root and p.startswith(root) else p.strip("/")


def _audio(n):
    return n.lower().endswith(organizar.AUDIO)


def construir(cloud, state, root):
    """Items verificados (mismo tamaño en origen y destino)."""
    items, n = [], 0
    for path, r in (state.get("sueltos") or {}).items():
        for f, alb in (r.get("hechos") or {}).items():
            if n >= MAX_VERIF:
                break
            o, d = f"{path}/{f}", f"{path}/{alb}/{f}"
            so = cloud.size(o)
            if so is None:
                continue
            n += 1
            if so > 0 and cloud.size(d) == so:
                items.append({"tipo": "tema", "origen": _rel(o, root), "destino": _rel(d, root), "bytes": so})
    for path, r in (state.get("duplicados") or {}).items():
        if not r.get("completo") or n >= MAX_VERIF:
            continue
        try:
            fs = [a for a, e in cloud.list(path) if not e and _audio(a)]
        except Exception:
            continue
        dests = [x["dest"] for x in (r.get("destinos") or []) if x.get("dest")]
        if not fs or not dests:
            continue
        ok, total = True, 0
        for f in fs:
            n += 1
            so = cloud.size(f"{path}/{f}")
            if not so or not any(cloud.size(f"{d}/{f}") == so for d in dests):
                ok = False
                break
            total += so
        if ok:
            items.append({"tipo": "carpeta", "origen": _rel(path, root), "destino": _rel(dests[0], root),
                          "temas": len(fs), "bytes": total})
    return items


def guardar(cloud, items, ag, today):
    data = {"fecha": today, "items": items}
    cloud.put(f"{ag}/mal_ubicados.json", json.dumps(data, ensure_ascii=False).encode(), "application/json", overwrite=True)
    md = ["# Mal ubicados (ya copiados a su lugar)", "",
          "Se borran desde la app: Agente → Duplicados → «Mal ubicados». El agente no los borra.", ""]
    md += [f"- {i['origen']}  →  {i['destino']}" for i in items] or ["Nada por borrar."]
    cloud.put(f"{ag}/mal_ubicados.md", "\n".join(md).encode(), "text/markdown", overwrite=True)


def borrar_vacias(cloud, root):
    """Borra carpetas sin ningún archivo. Nunca _agente*, nunca la raíz."""
    borradas, listas = [], [0]

    def rec(path, prof):
        if listas[0] >= MAX_LISTAS or prof > 4:
            return True
        listas[0] += 1
        try:
            ents = cloud.list(path)
        except Exception:
            return True
        vivo = False
        for n, es in ents:
            if n.startswith("_agente") or not es or rec(f"{path}/{n}", prof + 1):
                vivo = True
        if not vivo and prof > 0 and cloud.delete(path):
            borradas.append(path)
            return False
        return vivo or prof == 0

    rec(root, 0)
    return borradas
