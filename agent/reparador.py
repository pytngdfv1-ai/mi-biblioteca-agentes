"""Agentes reparadores: uno de LETRAS y otro de DATOS (año, sello, géneros, portada, contraportada).
Uso: python reparador.py letras|datos
Cada uno toma, de a pocos, los discos del índice que tienen ese faltante, intenta resolverlo con todos los puentes,
refresca la ficha y el índice (lo resuelto sale de Pendientes) y deja lo que no logró en _agente/sin_resolver.json
(la app lo muestra en «Sin resolver» para copiarlo a Gemini)."""
import datetime as dt
import json
import sys

import agent
import clouds
import extras
import ficha
import lote
import nombres

AG = "_agente"
CAP = {"letras": 6, "datos": 15}
DATOS = ("año", "sello", "generos", "portada", "contraportada")
ESPERA_DIAS = 2     # no reintenta el mismo disco antes de este plazo
MOTIVO = {"letras": "Sin letra en LRCLIB, letras.com, letras.mus.br, lyrics.ovh ni Genius",
          "datos": "Sin ese dato en MusicBrainz, Wikipedia, TheAudioDB, Coveralia ni Discogs"}


def _json(cloud, p, defecto):
    try:
        return json.loads(cloud.get(p)) if cloud.exists(p) else defecto
    except Exception:
        return defecto


def _falta(it, modo):
    f = it.get("falta") or []
    return ["letras"] if modo == "letras" and "letras" in f else [x for x in f if x in DATOS] if modo == "datos" else []


def _intentar(cloud, root, it, modo, st):
    path = f"{root}{it['ruta']}"
    its = cloud.list(path)
    files = [n for n, es in its if not es]
    artist, album = it.get("artista", ""), it.get("titulo", "")
    if modo == "letras":
        n = extras.letras(cloud, path, files, artist, album, False, print, maxn=40)
        nombres.refrescar_ficha(cloud, path, root, print)
        return n
    pend = []
    r = agent.process(cloud, path, files, root, st, pend, False)
    st.setdefault("albums", {})[path] = {"ok": False, "next": (agent.now() + dt.timedelta(days=7)).strftime("%Y-%m-%d"),
                                         "cover": r["cover"], "back": r["back"], "meta": r["meta"],
                                         "extras": agent.now().strftime("%Y-%m-%d"), "intento": 0}
    nombres.refrescar_ficha(cloud, path, root, print)
    return len(r.get("nota") or [])


def _una(cfg, modo):
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    hoy = agent.now()
    sp = f"{AG}/reparador_{modo}.json"
    mio = _json(cloud, sp, {"intentos": {}})
    estado = _json(cloud, f"{AG}/estado.json", {}) if modo == "datos" else {}
    estado.setdefault("albums", {})
    estado.setdefault("pendientes", {})
    prev = agent.AgentFiles_read(cloud)
    cand = [it for it in prev if _falta(it, modo) and not it.get("parcial")]
    def tocado(it):
        return mio["intentos"].get(it["ruta"], {}).get("fecha", "")
    plazo = (hoy - dt.timedelta(days=ESPERA_DIAS)).strftime("%Y-%m-%d")
    cand = sorted([it for it in cand if tocado(it) <= plazo], key=tocado)[:CAP[modo]]
    print(f"[{modo}] candidatos: {len(cand)}")
    hechos = []
    for it in cand:
        try:
            n = _intentar(cloud, root, it, modo, estado)
            print(f"  {it['ruta']}: {n} cambios")
        except Exception as e:
            print("  falló", it["ruta"], e)
        h = mio["intentos"].setdefault(it["ruta"], {"n": 0})
        h["fecha"], h["n"] = hoy.strftime("%Y-%m-%d"), h["n"] + 1
        hechos.append(it["ruta"])
    if hechos:
        print("Índice parcheado:", lote._parchear_indice(cloud, root, hechos))
    if modo == "datos" and hechos:
        cloud.put(f"{AG}/estado.json", json.dumps(estado, ensure_ascii=False).encode(), "application/json", overwrite=True)
    cloud.put(sp, json.dumps(mio, ensure_ascii=False).encode(), "application/json", overwrite=True)
    # --- sin resolver: lo ya intentado que sigue faltando (lo resuelto desaparece solo) ---
    idx = agent.AgentFiles_read(cloud)
    lista = []
    for it in idx:
        f = _falta(it, modo)
        if f and not it.get("parcial") and mio["intentos"].get(it["ruta"], {}).get("n", 0) >= 1:
            lista.append({"ruta": it["ruta"], "artista": it.get("artista"), "titulo": it.get("titulo"),
                          "año": it.get("año"), "falta": f, "motivo": MOTIVO[modo],
                          "intentos": mio["intentos"][it["ruta"]]["n"]})
    sr = _json(cloud, f"{AG}/sin_resolver.json", {})
    sr[modo] = lista
    sr["actualizado"] = hoy.isoformat()
    cloud.put(f"{AG}/sin_resolver.json", json.dumps(sr, ensure_ascii=False).encode(), "application/json", overwrite=True)
    print(f"Sin resolver ({modo}): {len(lista)}")


def main(modo):
    for cfg in agent.load_configs():
        print("== Nube:", cfg["name"])
        try:
            _una(cfg, modo)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "letras")
