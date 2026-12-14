"""Verificador de pendientes: recalcula seguido la completitud REAL de los discos que figuran con faltantes
(mira las carpetas en la nube: letras, portadas, datos), actualiza album.json e índice, y quita de
Pendientes y de «Sin resolver» lo que ya está completo. Liviano: no busca nada en la web."""
import json

import agent
import clouds
import ficha
import lote

AG = "_agente"
CAP = 150


def _una(cfg):
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    sp = f"{AG}/verificador.json"
    try:
        st = json.loads(cloud.get(sp)) if cloud.exists(sp) else {}
    except Exception:
        st = {}
    prev = agent.AgentFiles_read(cloud)
    antes = {it["ruta"]: set(it.get("falta") or []) for it in prev if it.get("falta") and not it.get("parcial")}
    print(f"Con faltantes: {len(antes)}")
    n, vuelta = ficha.refrescar_pendientes(cloud, root, prev, st, print, cap=CAP)
    print(f"Fichas recalculadas con cambios: {n} (vuelta completa: {vuelta})")
    print("Índice parcheado:", lote._parchear_indice(cloud, root, list(antes)))
    # Lo que ya no falta sale también de «Sin resolver».
    idx = {it["ruta"]: set(it.get("falta") or []) for it in agent.AgentFiles_read(cloud)}
    try:
        sr = json.loads(cloud.get(f"{AG}/sin_resolver.json")) if cloud.exists(f"{AG}/sin_resolver.json") else {}
    except Exception:
        sr = {}
    quitados = 0
    for k in ("letras", "datos"):
        nuevo = []
        for e in sr.get(k) or []:
            falta = [f for f in (e.get("falta") or []) if f in idx.get(e.get("ruta"), set())]
            if falta:
                e["falta"] = falta
                nuevo.append(e)
            else:
                quitados += 1
        sr[k] = nuevo
    if quitados:
        cloud.put(f"{AG}/sin_resolver.json", json.dumps(sr, ensure_ascii=False).encode(), "application/json", overwrite=True)
    print("Quitados de Sin resolver:", quitados)
    resueltos = [r for r, f in antes.items() if not idx.get(r)]
    print(f"Ya completos: {len(resueltos)}")
    cloud.put(sp, json.dumps(st, ensure_ascii=False).encode(), "application/json", overwrite=True)


def main():
    for cfg in agent.load_configs():
        print("== Nube:", cfg["name"])
        try:
            _una(cfg)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)


if __name__ == "__main__":
    main()
