"""Pedidos del usuario desde la app («Enviar pedido al agente»): _agente/prioridad.json
{"items":[{"ruta":"Español/Artista/Álbum","pedido":"…"}]}. Se atienden primero en la próxima corrida, todos, sin pisarse."""
import json

import nombres
import organizar

AG = "_agente"
ULTIMOS = []   # pedidos leídos en esta corrida (atendidos o no encontrados)


def leer(cloud, root):
    p = f"{AG}/prioridad.json"
    try:
        if not cloud.exists(p):
            return []
        items = json.loads(cloud.get(p)).get("items", [])
    except Exception:
        return []
    out, vistos = [], set()
    for it in items:
        ruta = str(it.get("ruta", "")).strip("/")
        if ruta and ruta not in vistos:
            vistos.add(ruta)
            out.append(f"{root}/{ruta}")
    return out


def preparar(cloud, albums, root, state, log=print, pedidos=None):
    """Renombra (sin artista en el nombre, numeración según discografía), refresca la ficha y deja el álbum
    listo para reprocesarse. Devuelve [(ruta, archivos)] en el orden pedido."""
    pedidos = pedidos if pedidos is not None else leer(cloud, root)
    ULTIMOS[:] = pedidos
    if not pedidos:
        return []
    por_ruta = dict(albums)
    out = []
    for p in pedidos:
        files = por_ruta.get(p)
        if files is None:
            if p in (state.get("sueltos") or {}):
                state["sueltos"][p]["hechos"] = {}    # vuelve a ubicar sus temas sueltos
                log(f"  prioridad: temas sueltos {p}")
            else:
                log(f"  prioridad: no encuentro {p}")
            continue
        tmp = {"dudas_resueltas": {}}
        try:
            nombres.detectar(cloud, [(p, files)], root, tmp)
            if (tmp.get("nombres") or {}).get(p):
                nombres.renombrar(cloud, p, tmp["nombres"][p], log)
                files = [n for n, es in cloud.list(p) if not es]
            tmp2 = {"dudas_resueltas": {}, "nombres": {}}
            nombres.detectar_numeracion(cloud, [(p, files)], root, tmp2)
            if (tmp2.get("numeracion") or {}).get(p):
                nombres.renombrar(cloud, p, tmp2["numeracion"][p], log)
                files = [n for n, es in cloud.list(p) if not es]
            nombres.refrescar_ficha(cloud, p, root, log)
        except Exception as e:
            log("  prioridad falló", p, e)
        state["albums"].pop(p, None)
        out.append((p, files))
        log(f"  prioridad: {p}")
    return out


def terminar(cloud, root, hechos):
    """Quita de prioridad.json lo atendido; conserva lo que se haya pedido mientras corría el agente."""
    p = f"{AG}/prioridad.json"
    rel = {h[len(root):].strip("/") for h in hechos}
    try:
        items = json.loads(cloud.get(p)).get("items", []) if cloud.exists(p) else []
        resto = [i for i in items if str(i.get("ruta", "")).strip("/") not in rel]
        cloud.put(p, json.dumps({"items": resto}, ensure_ascii=False).encode(), "application/json", overwrite=True)
    except Exception:
        pass
