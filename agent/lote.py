"""Cadena de agentes: cada pasada atiende un lote chico de pedidos de la app (prioridad.json) y, si no hay pedidos,
revisa un lote de pendientes (los que ya quedaron cubiertos salen de la lista). Si queda trabajo escribe CONTINUAR
para que el flujo se vuelva a lanzar; si no hay nada, enciende, mira y se apaga."""
import datetime as dt
import json
import os
import sys

import agent
import clouds
import ficha
import etiquetas
import nombres
import ordenes_texto
import prioridad

LOTE = 5
RECON = 80
AG = "_agente"


def _formatos_pendientes(state):
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "formatos_manual.json")
    try:
        lista = json.load(open(ruta, encoding="utf-8"))
    except Exception:
        return []
    return [r for r in lista if r not in (state.get("formatos_hecho") or [])]


def _parchear_indice(cloud, root, rutas):
    """Actualiza falta/completo en indice.json con lo que dice el album.json de cada disco procesado."""
    ip = f"{AG}/indice.json"
    try:
        base = json.loads(cloud.get(ip))
    except Exception as e:
        print("índice:", e)
        return 0
    n = 0
    rel = {r.strip("/") for r in rutas}
    for it in base.get("albums", []):
        if it.get("ruta", "").strip("/") not in rel:
            continue
        try:
            v = ficha._leer(cloud, f"{root}{it['ruta']}/album.json")
            c = v.get("completitud") or {}
            if c:
                it["falta"], it["completo"] = c.get("falta") or [], c.get("completo")
                n += 1
        except Exception:
            pass
    cloud.put(ip, json.dumps(base, ensure_ascii=False).encode(), "application/json", overwrite=True)
    return n


def _una(cfg):
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    hoy = agent.now().strftime("%Y-%m-%d")
    sp = f"{AG}/estado.json"
    try:
        state = json.loads(cloud.get(sp)) if cloud.exists(sp) else {}
    except Exception:
        state = {}
    state.setdefault("albums", {})
    state.setdefault("pendientes", {})
    cambio, seguir = False, False
    try:
        ordenes_texto.procesar(cloud, root, agent.AgentFiles_read(cloud))
    except Exception as e:
        print("ordenes_texto:", e)
    if state.get("letras_reintento") != "v3":
        try:
            ids = agent.AgentFiles_read(cloud)
            rutas = [a["ruta"].strip("/") for a in ids if "letras" in (a.get("falta") or [])]
            pp = f"{AG}/prioridad.json"
            pr = json.loads(cloud.get(pp)) if cloud.exists(pp) else {}
            its = pr.get("items", [])
            ya = {str(i.get("ruta", "")).strip("/") for i in its}
            for r in rutas:
                if r not in ya:
                    its.append({"ruta": r, "pedido": agent.now().isoformat()})
            cloud.put(pp, json.dumps({"items": its}, ensure_ascii=False).encode(), "application/json", overwrite=True)
            state["letras_reintento"] = "v3"
            print(f"Reintento de letras: {len(rutas)} álbumes a la cola")
        except Exception as e:
            print("reintento letras:", e)
    if state.get("indice_letras") != "v1":
        try:
            ids = agent.AgentFiles_read(cloud)
            print("Índice de letras al día:", _parchear_indice(cloud, root, [a["ruta"] for a in ids if "letras" in (a.get("falta") or [])]))
            state["indice_letras"] = "v1"
            cambio = True
        except Exception as e:
            print("índice letras:", e)
    if state.get("swap_casete_cd") != "v1":
        p = f"{root}/Español/El Cuarteto De Nos/Otra navidad en las trincheras"
        try:
            if cloud.exists(f"{p}/Casete") and cloud.exists(f"{p}/CD"):
                ok = cloud.move(f"{p}/Casete", f"{p}/_tmp_fmt") and cloud.move(f"{p}/CD", f"{p}/Casete") and cloud.move(f"{p}/_tmp_fmt", f"{p}/CD")
                for carpeta, fmt in (("Casete", "Cassette"), ("CD", "CD")):
                    ip = f"{p}/{carpeta}/info.json"
                    if cloud.exists(ip):
                        d = json.loads(cloud.get(ip))
                        d["formato"] = fmt
                        cloud.put(ip, json.dumps(d, ensure_ascii=False).encode(), "application/json", overwrite=True)
                print("Casete/CD intercambiados:", ok)
                if not ok:
                    raise RuntimeError("move falló")
            state["swap_casete_cd"] = "v1"
        except Exception as e:
            print("swap casete/cd:", e)
    pedidos = prioridad.leer(cloud, root)
    if pedidos:
        lote = pedidos[:LOTE]
        albums = []
        for p in lote:
            try:
                its = cloud.list(p)
                if not its:
                    print("  prioridad: la carpeta no existe, se ignora:", p)
                    continue
                albums.append((p, [n for n, es in its if not es]))
            except Exception:
                pass
        prep = prioridad.preparar(cloud, albums, root, state, pedidos=lote)
        for p, files in prep:
            pend = []
            try:
                r = agent.process(cloud, p, files, root, state, pend, False)
            except Exception as e:
                print("Error en", p, e)
                continue
            if agent.es_suelto(p, root, files):
                r["back"] = True
            done = r["cover"] and r["meta"]
            retry = 7 if (not done or r.get("datos_falta")) else 30
            state["albums"][p] = {"ok": done and r["back"] and not r.get("datos_falta"),
                                  "next": (agent.now() + dt.timedelta(days=retry)).strftime("%Y-%m-%d"),
                                  "cover": r["cover"], "back": r["back"], "meta": r["meta"], "extras": hoy, "intento": 0}
            if pend:
                state["pendientes"][p] = pend
            else:
                state["pendientes"].pop(p, None)
            print(p, r["nota"] or "sin cambios")
        prioridad.terminar(cloud, root, set(lote))
        print("Índice parcheado:", _parchear_indice(cloud, root, [p[len(root):] for p in lote]))
        seguir = len(pedidos) > LOTE
        cambio = True
    elif state.get("recon_fin") != hoy:
        prev = agent.AgentFiles_read(cloud)
        n, vuelta = ficha.refrescar_pendientes(cloud, root, prev, state, cap=RECON)
        print(f"Pendientes revisados: {n} cambiados")
        if n:
            cambio = True
        if vuelta:
            state["recon_fin"] = hoy
        else:
            seguir = True
        # índice al día para los discos cambiados
        if n:
            idx = {it["ruta"]: it for it in prev}
            for it in prev:
                try:
                    v = ficha._leer(cloud, f"{root}{it['ruta']}/album.json")
                    c = v.get("completitud") or {}
                    if c:
                        it["falta"], it["completo"] = c.get("falta") or [], c.get("completo")
                except Exception:
                    pass
            ip = f"{AG}/indice.json"
            try:
                base = json.loads(cloud.get(ip))
                base["albums"] = prev
                cloud.put(ip, json.dumps(base, ensure_ascii=False).encode(), "application/json", overwrite=True)
            except Exception as e:
                print("índice:", e)
    elif _formatos_pendientes(state):
        hechos = state.setdefault("formatos_hecho", [])
        for rel in _formatos_pendientes(state):
            p = f"{root}/{rel}"
            artista = rel.split("/")[-2] if rel.count("/") >= 2 else ""
            try:
                m = nombres.unificar_formatos(cloud, p, artista)
                files = [x for x, es in cloud.list(p) if not es]
                nombres.orden_manual(cloud, [(p, files)], root, state)
                nombres.refrescar_ficha(cloud, p, root, print)
                state["albums"].pop(p, None)
                pp = f"{AG}/prioridad.json"
                pr = json.loads(cloud.get(pp)) if cloud.exists(pp) else {}
                its = pr.get("items", [])
                if not any(str(i.get("ruta", "")).strip("/") == rel for i in its):
                    its.append({"ruta": rel, "pedido": agent.now().isoformat()})
                    cloud.put(pp, json.dumps({"items": its}, ensure_ascii=False).encode(), "application/json", overwrite=True)
                hechos.append(rel)
                print(f"Formatos {rel}: {m} movidos")
            except Exception as e:
                print("formatos falló", rel, e)
        cambio, seguir = True, True
    elif state.get("limp_fin") != hoy:
        albums = agent.scan(cloud, root)
        n = nombres.limpiar_carpetas(cloud, albums, root)
        n += nombres.quitar_fantasmas(cloud, list(agent.SIN_AUDIO))
        print(f"Carpetas renombradas/limpiadas: {n}")
        try:
            print("Etiquetas originales:", etiquetas.completar(cloud, albums, root, state, cap=60))
        except Exception as e:
            print("etiquetas:", e)
        try:
            print("Orden manual:", nombres.orden_manual(cloud, agent.scan(cloud, root) if n else albums, root, state))
        except Exception as e:
            print("orden_manual:", e)
        if n:
            state["num_fin"] = None      # vuelve a numerar con las rutas nuevas
            seguir = True
        else:
            state["limp_fin"] = hoy
        cambio = True
    elif state.get("num_fin") != hoy:
        # Orden y numeración de temas según la discografía (hasta 15 álbumes por paso) y fichas al día.
        albums = agent.scan(cloud, root)
        n = nombres.numerar_auto(cloud, albums, root, state)
        v = nombres.verificar_fichas(cloud, albums, root, state)
        print(f"Álbumes numerados: {n} · fichas corregidas: {v}")
        cambio = True
        if n:
            seguir = True
        else:
            state["num_fin"] = hoy
    else:
        print("Nada que hacer.")
    if cambio or True:
        cloud.put(sp, json.dumps(state, ensure_ascii=False).encode(), "application/json", overwrite=True)
    if seguir:
        open("/tmp/continuar", "w").write("1")
        print("Queda trabajo: continúa la cadena.")


def main():
    for cfg in agent.load_configs():
        print("== Nube:", cfg["name"])
        try:
            _una(cfg)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)


if __name__ == "__main__":
    main()
