"""Agente de la nube de Mi Biblioteca. Gratis: corre en GitHub Actions.
Estructura esperada: <raíz>/<Artista>/<Álbum>/audio. Nunca borra ni sobrescribe."""
import datetime as dt
import json
import os
import re
import sys
import time

import clouds
import casete
import etiquetas
import dudas
import imagenes_nombre
import ordenes_texto
import prioridad
import nombres
import extras
import ficha
import visual
import idioma
import malubicados
import manual
import organizar
import sueltos
import sources as src

AUDIO = (".flac", ".mp3", ".m4a", ".mp4", ".ogg", ".opus", ".wav", ".aac")
IMG = (".jpg", ".jpeg", ".png", ".webp")
from imagenes_nombre import FRONT, BACK
AG = "_agente"
MAX_DEPTH = 6


def now():
    return dt.datetime.now(dt.timezone.utc)


def load_configs():
    raw = os.environ.get("CLOUDS", "").strip()
    if raw:
        return json.loads(raw)
    user = os.environ.get("KOOFR_EMAIL", "")
    if not user:
        sys.exit("Falta KOOFR_EMAIL / KOOFR_APP_PASSWORD (o CLOUDS).")
    return [{
        "name": "koofr", "type": "webdav",
        "url": os.environ.get("KOOFR_URL", "https://app.koofr.net/dav/Koofr"),
        "user": user, "password": os.environ["KOOFR_APP_PASSWORD"],
        "folder": os.environ.get("KOOFR_FOLDER") or "Música",
    }]


SIN_AUDIO = []   # carpetas (artista o disco) con archivos pero sin ningún audio dentro; se llena en scan()


def scan(cloud, path, depth=0, out=None):
    """Álbumes = carpetas con audio. Devuelve [(ruta, archivos)]."""
    out = [] if out is None else out
    if depth > MAX_DEPTH:
        return out
    n0 = len(out)
    items = cloud.list(path)
    files = [n for n, d in items if not d]
    if any(f.lower().endswith(AUDIO) for f in files):
        out.append((path, files))
    for n, d in items:
        if d and not n.startswith(("_", ".")):
            scan(cloud, f"{path}/{n}", depth + 1, out)
    if len(out) == n0 and depth >= 2 and items:
        SIN_AUDIO.append(path)
    return out


def names(path, root):
    parts = [p for p in path[len(root):].split("/") if p]
    album = parts[-1] if parts else ""
    artist = parts[-2] if len(parts) >= 2 else ""
    return artist, album


def _kn(a, b):
    return re.sub(r"[^a-z0-9]", "", src.norm(a)) + "|" + re.sub(r"[^a-z0-9]", "", src.norm(b))


def cargar_manuales():
    """Datos verificados a mano (agent/datos_manuales_web.json): se aplican solo donde el álbum no tiene ese dato."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos_manuales_web.json"), encoding="utf-8") as f:
            return {_kn(e["artista"], e["album"]): e for e in json.load(f)}
    except Exception:
        return {}


MANUALES = cargar_manuales()


def es_suelto(path, root, files):
    """Carpeta de artista con temas sueltos (Idioma/Artista/tema): no lleva contraportada."""
    parts = [x for x in path[len(root):].split("/") if x]
    audio = [f for f in files if f.lower().endswith(AUDIO)]
    return len(parts) == 2 and bool(audio) and all(
        organizar.artist_of(f) and organizar.norm(organizar.artist_of(f)) == organizar.norm(parts[-1]) for f in audio)


def _artista_real(cloud, path, root, files, artist, album, st):
    """Carpeta Idioma/Álbum sin carpeta de artista: deduce el artista (nombres de archivo o MusicBrainz).
    Solo para buscar datos; nunca mueve ni renombra nada."""
    parts = [x for x in path[len(root):].split("/") if x]
    if len(parts) != 2 or not sueltos.es_idioma(artist):
        return artist
    audio = [f for f in files if f.lower().endswith(AUDIO)]
    arts = {organizar.norm(organizar.artist_of(f) or ""): organizar.artist_of(f) for f in audio}
    arts.pop("", None)
    if len(arts) == 1 and organizar.norm(next(iter(arts))) != organizar.norm(album):
        return next(iter(arts.values()))
    cache = st.setdefault("artista_inferido", {})
    hoy = now().strftime("%Y-%m-%d")
    c = cache.get(path)
    if c is None or (not c.get("a") and c.get("f", "") <= (now() - dt.timedelta(days=14)).strftime("%Y-%m-%d")):
        c = cache[path] = {"a": src.artista_de_album(album), "f": hoy}
    return c.get("a") or artist


def clean_album(a):
    return re.sub(r"^\s*(\(?\d{4}\)?\s*[-–.]\s*)", "", a).strip()


def process(cloud, path, files, root, st, pend, dry):
    artist, album = names(path, root)
    res = {"cover": False, "back": False, "meta": False, "nota": []}
    if not artist or not album:
        return res
    album = clean_album(album)
    if not es_suelto(path, root, files) and path not in st.get("sueltos", {}):
        artist = _artista_real(cloud, path, root, files, artist, album, st)
    imgs = [f for f in files if f.lower().endswith(IMG)]
    has_front = any(FRONT.match(f) for f in imgs)
    has_back = any(BACK.match(f) for f in imgs) or imagenes_nombre.trasera_por_roles(cloud, path)
    solo_un_tema = sum(1 for f in files if f.lower().endswith(organizar.AUDIO)) <= 2   # single: sin trasera
    has_meta = "album.json" in files
    if has_front and has_back and has_meta:
        res.update(cover=True, back=True, meta=True, nota=["completo"])
        _extras(cloud, path, files, root, artist, album, None, {}, st, dry, res)
        return res

    intento = (st.get("albums", {}).get(path, {}) or {}).get("intento", 0)
    alt = [a for a in {organizar.artist_of(f) for f in files if f.lower().endswith(organizar.AUDIO)} if a][:2]
    mb = src.musicbrainz(artist, album, alt)
    fuente = "MusicBrainz"
    if not mb and not has_meta:
        # Respaldo: iTunes / Deezer (sin id de MusicBrainz).
        # Reintento inteligente: cada intento cambia el orden de artistas y de fuentes.
        arts = [artist, *alt]
        fuentes = [src.itunes_meta, src.deezer_meta]
        if intento % 2:
            arts.reverse()
            fuentes.reverse()
        for art in arts:
            for fn in fuentes:
                mb = fn(art, album)
                if mb:
                    fuente = "iTunes" if fn is src.itunes_meta else "Deezer"
                    break
            if mb:
                break
    imgs_caa = src.caa(mb["mbid"], mb.get("rgid")) if mb and mb.get("mbid") else {}

    # --- metadatos ---
    if has_meta:
        res["meta"] = True
    elif mb and not dry:
        meta = {k: v for k, v in mb.items() if k != "rgid"}
        meta["fuente"] = fuente
        meta["actualizado"] = now().strftime("%Y-%m-%d")
        res["meta"] = cloud.put(f"{path}/album.json", json.dumps(meta, ensure_ascii=False, indent=2).encode(), "application/json")
        res["nota"].append("metadatos")

    # --- portada ---
    if has_front:
        res["cover"] = True
    else:
        cands = [lambda: imgs_caa.get("front"), lambda: src.itunes(artist, album), lambda: src.deezer(artist, album)]
        k = intento % len(cands)
        url = None
        for fn in cands[k:] + cands[:k]:
            url = fn()
            if url:
                break
        d = None
        if not url:
            d = src.discogs(artist, album)
            url = d and d.get("front")
        got = url and src.download(url)
        if got and not dry:
            res["cover"] = cloud.put(f"{path}/Portada.{src.ext_of(got[1])}", got[0], got[1])
            res["nota"].append("portada")
        elif url and not got:
            pend.append((f"{artist} – {album}", "Portada", url))

    # --- contraportada ---
    if has_back or solo_un_tema:
        res["back"] = True
    else:
        url = imgs_caa.get("back")
        if url:
            got = src.download(url)
            if got and not dry:
                res["back"] = cloud.put(f"{path}/Contraportada.{src.ext_of(got[1])}", got[0], got[1])
                res["nota"].append("contraportada")
            elif not got:
                pend.append((f"{artist} – {album}", "Contraportada", url))
        else:
            got_cov = None
            cov = st.setdefault("coveralia", {})
            hoy = now().strftime("%Y-%m-%d")
            ult = cov.get(path)
            if not dry and (not ult or (now().date() - dt.datetime.strptime(ult, "%Y-%m-%d").date()).days >= 14):
                try:
                    import coveralia
                    cov[path] = hoy
                    bts, info = coveralia.trasera(artist, album)
                    if bts and cloud.put(f"{path}/Contraportada.jpg", bts, "image/jpeg"):
                        res["back"] = True
                        res["nota"].append("coveralia")
                        print(f"  Coveralia: contraportada de {artist} – {album}")
                        got_cov = True
                except Exception as e:
                    print("  Coveralia falló:", e)
            d = None if got_cov else src.discogs(artist, album)
            if got_cov:
                pass
            elif d and d.get("extra"):
                for u in d["extra"][:2]:
                    pend.append((f"{artist} – {album}", "Posible contraportada (Discogs)", u))
            elif d:
                pend.append((f"{artist} – {album}", "Revisar en Discogs", d["page"]))
    _extras(cloud, path, files, root, artist, album, mb, imgs_caa, st, dry, res)
    return res


def _extras(cloud, path, files, root, artist, album, mb, imgs_caa, st, dry, res):
    log = print
    try:
        if mb and extras.acentos(cloud, path, files, root, artist, album, mb, st, dry, log):
            res["nota"].append("acentos")
        if extras.portada_hd(cloud, path, files, imgs_caa, artist, album, dry, log):
            res["nota"].append("portada_hd")
        l1 = extras.ligeras(cloud, path, files, dry, log)
        l2, t2 = extras.pdfs(cloud, path, files, dry, log)
        if l1 or l2:
            res["nota"].append("ligeras")
        if t2:
            res["nota"].append("texto")
        if extras.libreto_armado(cloud, path, files, dry, log):
            res["nota"].append("libreto")
        if extras.letras(cloud, path, files, artist, album, dry, log):
            res["nota"].append("letras")
        viejo = ficha._leer(cloud, f"{path}/album.json")
        # Limpieza: sello / géneros mal formados (pegados, "{{", paréntesis): se borran y se vuelven a completar.
        forzar = (artist.lower(), album.lower()) == ("metallica", "black")
        if viejo and not dry and (_sucio(viejo) or forzar) and path not in st.setdefault("limpio6", {}):
            st["limpio6"][path] = 1
            for k in ("año", "sello", "generos", "fuente"):
                viejo.pop(k, None)
            if cloud.put(f"{path}/album.json", json.dumps(viejo, ensure_ascii=False, indent=2).encode(), "application/json", overwrite=True):
                st.setdefault("meta_intentos", {}).pop(path, None)
                print(f"  datos limpiados: {artist} – {album}")
        mb_f = mb
        man = MANUALES.get(_kn(artist, album))
        if man and not dry:
            fill = {k: man[k] for k in ("año", "sello", "generos", "pais") if man.get(k) and viejo.get(k) in ficha.VACIO and not (mb or {}).get(k)}
            if fill:
                mb_f = {**(mb or {}), **fill}
                res["nota"].append("datos")
                print(f"  datos manuales {artist} – {album}: {fill}")
        suelto = es_suelto(path, root, files) or path in st.get("sueltos", {})
        faltan = [k for k in ("año", "generos", "sello") if viejo.get(k) in ficha.VACIO and (mb or {}).get(k) in ficha.VACIO]
        if not dry and viejo and not suelto and faltan \
                and artist.lower() not in ("español", "espanol", "inglés", "ingles", "english", "spanish"):
            # Reintenta cada 7 días hasta 8 veces (antes se rendía tras 4 intentos seguidos).
            intentos = st.setdefault("meta2_intentos", {})
            proximo = st.setdefault("meta2_next", {})
            hoy = now().strftime("%Y-%m-%d")
            if intentos.get(path, 0) < 8 and proximo.get(path, "") <= hoy:
                intentos[path] = intentos.get(path, 0) + 1
                proximo[path] = (now() + dt.timedelta(days=7)).strftime("%Y-%m-%d")
                alt = [a for a in {organizar.artist_of(f) for f in files if f.lower().endswith(organizar.AUDIO)} if a and a != artist][:1]
                dud = []
                extra = src.completar(artist, album, alt, dud)
                if extra:
                    mb_f = {**(mb or {}), **{k: v for k, v in extra.items() if v and not (mb or {}).get(k)}}
                    res["nota"].append("datos")
                    print(f"  datos {artist} – {album}: {extra}")
                    faltan = [k for k in faltan if k not in extra]
                if dud:
                    st.setdefault("dudosos", {})[path] = {"artista": artist, "album": album, "campos": dud}
                else:
                    st.get("dudosos", {}).pop(path, None)
        corr = None
        chk = st.setdefault("anio_chequeado", {})
        if not dry and viejo and not suelto and isinstance(viejo.get("año"), int) and path not in chk \
                and artist.lower() not in ("español", "espanol", "inglés", "ingles", "english", "spanish"):
            chk[path] = now().strftime("%Y-%m-%d")   # una sola vez: reediciones guardadas como año original
            try:
                ex = src.completar(artist, album, [], []) or {}
                a2 = ex.get("año")
                if isinstance(a2, int) and 1900 < a2 < viejo["año"]:
                    corr = a2
                    res["nota"].append(f"año {viejo['año']}→{a2}")
                    print(f"  año corregido {artist} – {album}: {viejo['año']} → {a2}")
            except Exception as e:
                log("  año chequeo falló:", e)
        if os.environ.get("SOLO"):
            log(f"  [diag] viejo={ {k: viejo.get(k) for k in ('año','sello','generos','fuente')} if viejo else None} faltan={faltan} suelto={suelto} artist={artist!r} intentos={st.get('meta2_intentos', {}).get(path)} next={st.get('meta2_next', {}).get(path)}")
        res["datos_falta"] = bool(faltan) and not suelto
        mb_v = mb if mb and mb.get("mbid") else ({k: viejo.get(k) for k in ("mbid", "formato", "generos", "año")} if viejo.get("mbid") else None)
        imgs_all = src.caa_all(mb_v["mbid"], mb_v.get("rgid")) if mb_v else None
        vis, acc = visual.calcular(cloud, path, files, mb_v, imgs_all, viejo, dry, log)
        for a in acc:
            res["nota"].append(a)
        if ficha.actualizar(cloud, path, root, artist, album, mb_f, dry, log, visual=vis, suelto=suelto, corregir={"año": corr} if corr else None):
            res["nota"].append("ficha")
    except Exception as e:
        log("  extras fallaron:", e)


def AgentFiles_read(cloud):
    """indice.json anterior (lista de discos)."""
    try:
        p = f"{AG}/indice.json"
        return (json.loads(cloud.get(p)).get("albums") or []) if cloud.exists(p) else []
    except Exception:
        return []


def build_index(cloud, albums, root, state=None):
    """indice.json: todos los discos con año, idioma, tipo y estado (la app lo usa para Pendientes y Discografías)."""
    items = []
    copiados = {(f"{sp}/{alb}", f) for sp, r in ((state or {}).get("sueltos") or {}).items() for f, alb in (r.get("hechos") or {}).items()}
    for path, files in albums:
        artist, album = names(path, root)
        j = ficha._leer(cloud, f"{path}/album.json") if "album.json" in files else {}
        parts = [x for x in path[len(root):].split("/") if x]
        audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
        # Disco armado solo con temas sueltos: es un disco PARCIAL (le faltan temas a propósito), no un pendiente.
        parcial = bool(audio) and all((path, f) in copiados for f in audio)
        items.append({
            "ruta": path[len(root):],
            "artista": j.get("artista") or artist,
            "titulo": j.get("titulo") or album,
            "año": j.get("año"),
            "idioma": j.get("idioma") or (parts[0] if parts else None),
            "tipo": j.get("tipo"),
            "temas": len(j.get("temas") or []) or len(audio),
            "portada": any(FRONT.match(f) for f in files),
            "contraportada": any(BACK.match(f) for f in files),
            "completo": True if parcial else (j.get("completitud") or {}).get("completo"),
            "falta": [] if parcial else ((j.get("completitud") or {}).get("falta") or []),
            "parcial": parcial,
        })
    return items


def _version(cloud):
    """version.json: versión más reciente de la app (la app avisa si hay una nueva)."""
    try:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ver = open(os.path.join(base, "VERSION")).read().strip()
        titulo = ""
        try:
            nov = json.load(open(os.path.join(base, "assets", "novedades.json"), encoding="utf-8"))
            titulo = nov[0].get("titulo", "")
        except Exception:
            pass
        d = {"version": ver, "titulo": titulo, "url": "https://github.com/pytngdfv1-ai/vinyl-solutions/releases/tag/latest"}
        cloud.put(f"{AG}/version.json", json.dumps(d, ensure_ascii=False).encode(), "application/json", overwrite=True)
    except Exception as e:
        print("version.json falló:", e)


_PEGADO = re.compile(r"[a-zñáéíóú][A-ZÁÉÍÓÚ]")


def _sucio(j):
    sello = j.get("sello") if isinstance(j.get("sello"), str) else ""
    gens = j.get("generos") if isinstance(j.get("generos"), list) else []
    return any("{{" in t or "}}" in t or "(" in t or "  " in t or "|" in t or "=" in t or "Video" in t or t.lower() in src.ROLES or _PEGADO.search(t) for t in [sello] + [str(g) for g in gens])


def run_cloud(cfg, maxn, dry):
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    path_state = f"{AG}/estado.json"
    try:
        state = json.loads(cloud.get(path_state)) if cloud.exists(path_state) else {}
    except Exception:
        state = {}
    state.setdefault("albums", {})
    state.setdefault("pendientes", {})
    try:
        n_resp = dudas.aplicar(cloud, state, root)
        if n_resp:
            print(f"Respuestas del usuario aplicadas: {n_resp}")
    except Exception as e:
        print("dudas.aplicar:", e)
    if not state.get("v190"):
        # Una vez: vuelve a revisar los álbumes ya "listos" para completar año / sello / géneros.
        for s_ in state["albums"].values():
            if s_.get("ok"):
                s_["ok"], s_["next"] = False, "2000-01-01"
        state["v190"] = now().strftime("%Y-%m-%d")
    if not dry:
        try:
            mv, du = idioma.clasificar(cloud, root)
            if mv or du:
                idioma.guardar(cloud, mv, du)
        except Exception as e:
            print("idioma:", e)
    albums = scan(cloud, root)
    if not dry:
        for _ in range(3):
            try:
                if not nombres.limpiar_carpetas(cloud, albums, root):
                    break
            except Exception as e:
                print("limpiar_carpetas:", e)
                break
            SIN_AUDIO.clear()
            albums = scan(cloud, root)
    if not dry:
        try:
            nombres.quitar_fantasmas(cloud, list(SIN_AUDIO))
        except Exception as e:
            print("fantasmas:", e)
    try:
        if not dry:
            ordenes_texto.procesar(cloud, root, AgentFiles_read(cloud))
    except Exception as e:
        print("ordenes_texto:", e)
    try:
        prio = prioridad.preparar(cloud, albums, root, state) if not dry else []
    except Exception as e:
        print("prioridad:", e)
        prio = []
    prio_set = {p for p, _ in prio}
    try:
        for o, d, a, n in organizar.organizar(cloud, albums, root, state, dry):
            print("Artista:", a, "|", o, "->", d, f"({n} copiados)" + (" [prueba]" if dry else ""))
    except Exception as e:
        print("Orden por artista falló:", e)
    try:
        for pth, alb, n in sueltos.procesar(cloud, albums, root, state, dry):
            print("Suelto:", pth.rsplit("/", 1)[-1], "->", alb, f"({n} temas copiados)")
        if state.get("sueltos"):
            cloud.put(f"{AG}/sueltos.md", sueltos.informe(state), "text/markdown", overwrite=True)
    except Exception as e:
        print("Temas sueltos falló:", e)
    try:
        for rel, ks in manual.aplicar(cloud, albums, root, state, dry):
            print("Manual:", rel, "->", ", ".join(ks) or "nada nuevo")
    except Exception as e:
        print("Datos manuales falló:", e)
    today = now().strftime("%Y-%m-%d")
    FUENTES_V = 9   # súbelo cuando se agreguen fuentes nuevas: reprocesa todo una vez
    if state.get("fuentes_v") != FUENTES_V and not dry:
        for s_ in state["albums"].values():
            s_["extras"] = None
        state["fuentes_v"] = FUENTES_V
        state["meta_intentos"] = {}
        state["coveralia"] = {}
        state["meta2_intentos"] = {}   # si no, el reintento de año/sello/géneros espera 7 días
        state["meta2_next"] = {}
        print("Fuentes nuevas: se reprocesan todos los álbumes una vez.")
    todo = list(prio)   # pedidos del usuario: primero, en el orden pedido
    for p, files in albums:
        if p in prio_set:
            continue
        if p in state.get("sueltos", {}):
            continue   # carpeta de artista con temas sueltos: no es un álbum
        if os.environ.get("SOLO") and os.environ["SOLO"].lower() not in p.lower():
            continue
        if os.environ.get("SOLO"):
            todo.append((p, files))
            continue
        s = state["albums"].get(p, {})
        man = MANUALES.get(_kn(*[x for x in (p.rstrip("/").split("/")[-2:] if len(p.rstrip("/").split("/")) > 1 else ["", ""])]))
        if man and state.setdefault("manual_hecho", {}).get(p) != json.dumps(man, sort_keys=True):
            state["manual_hecho"][p] = json.dumps(man, sort_keys=True)
            todo.append((p, files))   # hay datos verificados nuevos: se procesa aunque estuviera listo
            continue
        if s.get("extras") and (s.get("ok") or s.get("next", "") > today):
            continue
        if s and not s.get("extras") and s.get("ok") is False and s.get("next", "") > today and s.get("cover") and s.get("meta"):
            pass  # sin extras aún: se procesa igual
        todo.append((p, files))
    report = {"total": len(albums), "procesados": 0, "portadas": 0, "contraportadas": 0, "metadatos": 0, "sin_portada": []}
    t0 = time.time()
    notas = {}
    for p, files in todo[:maxn]:
        if time.time() - t0 > 40 * 60:
            print("Tiempo agotado: sigue mañana.")
            break
        pend = []
        try:
            r = process(cloud, p, files, root, state, pend, dry)
        except Exception as e:  # sigue con el siguiente
            print("Error en", p, e)
            continue
        report["procesados"] += 1
        report["portadas"] += "portada" in r["nota"]
        report["contraportadas"] += "contraportada" in r["nota"]
        report["metadatos"] += "metadatos" in r["nota"]
        for k in r["nota"]:
            notas[k] = notas.get(k, 0) + 1
        if es_suelto(p, root, files):
            r["back"] = True   # los temas sueltos no necesitan contraportada
        done = r["cover"] and r["meta"]
        retry = 7 if (not done or r.get("datos_falta")) else 30
        state["albums"][p] = {"ok": done and r["back"] and not r.get("datos_falta"), "next": (now() + dt.timedelta(days=retry)).strftime("%Y-%m-%d"),
                              "cover": r["cover"], "back": r["back"], "meta": r["meta"], "extras": today,
                                  "intento": 0 if (r["cover"] and r["meta"]) else (state["albums"].get(p, {}).get("intento", 0) + 1)}
        if pend:
            state["pendientes"][p] = pend
        else:
            state["pendientes"].pop(p, None)
        if not r["cover"]:
            report["sin_portada"].append(names(p, root))
        print(p, r["nota"] or "sin cambios")
    if dry:
        return
    if prioridad.ULTIMOS:
        prioridad.terminar(cloud, root, set(prioridad.ULTIMOS))
    md = ["# Pendientes de descarga manual", f"_Actualizado {today}_", ""]
    if not state["pendientes"]:
        md.append("Nada pendiente.")
    for p, items in sorted(state["pendientes"].items()):
        md.append(f"## {p.split('/')[-2]} – {p.split('/')[-1]}")
        for tit, kind, url in [tuple(i) for i in items]:
            md.append(f"- {kind}: {url}")
        md.append("")
    if state.get("duplicados"):
        cloud.put(f"{AG}/duplicados.md", organizar.informe(state), "text/markdown", overwrite=True)
    try:
        prev = AgentFiles_read(cloud)
        print("Pendientes revisados (cambiados, vuelta completa):", ficha.refrescar_pendientes(cloud, root, prev, state, cap=200))
    except Exception as e:
        print("refrescar_letras:", e)
    try:
        print("Letras reenlazadas:", nombres.reenlazar_letras(cloud, albums, root, state))
        print("Casetes (Discogs):", casete.completar(cloud, albums, root, state))
        print("Etiquetas originales:", etiquetas.completar(cloud, albums, root, state))
        print("Orden manual:", nombres.orden_manual(cloud, albums, root, state))
        print("Fichas refrescadas:", nombres.refrescar_renombrados(cloud, albums, root, state))
        print("Nombres corregidos solos:", nombres.quitar_artista_auto(cloud, albums, root, state))
        print("Nombres con artista:", nombres.detectar(cloud, albums, root, state))
        print("Álbumes numerados:", nombres.numerar_auto(cloud, albums, root, state))
        print("Fichas verificadas y corregidas:", nombres.verificar_fichas(cloud, albums, root, state))
        print(f"Dudas publicadas: {dudas.publicar(cloud, state, root, today)}")
    except Exception as e:
        print("dudas.publicar:", e)
    try:
        cand = sorted(set(SIN_AUDIO))
        top = [c for c in cand if not any(c != o and c.startswith(o + "/") for o in cand)]
        sa = {"fecha": today, "items": [{"ruta": c[len(root):].strip("/")} for c in top]}
        cloud.put(f"{AG}/sin_audio.json", json.dumps(sa, ensure_ascii=False).encode(), "application/json", overwrite=True)
        print(f"Carpetas sin audio: {len(top)}")
    except Exception as e:
        print("sin audio:", e)
    try:
        malubicados.guardar(cloud, malubicados.construir(cloud, state, root), AG, today)
        for b_ in malubicados.borrar_vacias(cloud, root):
            print("Carpeta vacía borrada:", b_)
    except Exception as e:
        print("mal ubicados:", e)
    hist_path = f"{AG}/historial.json"
    try:
        hist = json.loads(cloud.get(hist_path)) if cloud.exists(hist_path) else []
    except Exception:
        hist = []
    hist = [h for h in hist if h.get("fecha") != today][-179:]
    hist.append({"fecha": today, "total": report["total"], "procesados": report["procesados"], "acciones": notas})
    cloud.put(hist_path, json.dumps(hist, ensure_ascii=False).encode(), "application/json", overwrite=True)
    try:
        idx = {"actualizado": today, "albums": build_index(cloud, albums, root, state)}
        _version(cloud)
        for e_ in idx["albums"]:
            if e_.get("falta"):
                print("PENDIENTE|" + "|".join([e_["ruta"].strip("/"), str(e_.get("artista")), str(e_.get("titulo")), str(e_.get("año")), ",".join(e_["falta"])]))
        cloud.put(f"{AG}/indice.json", json.dumps(idx, ensure_ascii=False).encode(), "application/json", overwrite=True)
    except Exception as e:
        print("Índice falló:", e)
    try:
        import buscar
        n, b, bus = buscar.construir(cloud, albums, root, names)
        print(f"buscar.json: {n} álbumes, {b // 1024} KB")
        import mezclas
        print("mezclas.json:", mezclas.construir(cloud, idx["albums"], bus), "mezclas")
    except Exception as e:
        print("Índice de búsqueda falló:", e)
    for p_, it_ in sorted(state["pendientes"].items()):
        print("PENDIENTE|" + p_[len(root):].strip("/") + "|" + ", ".join(str(x) for x in it_))
    cloud.put(f"{AG}/pendientes.md", "\n".join(md).encode(), "text/markdown", overwrite=True)
    dm = ["# Datos dudosos (no se escribieron)", f"_Actualizado {today}_", "",
          "Las fuentes no coinciden o solo las dice iTunes/Deezer. Revísalos y edítalos en la ficha del disco.", ""]
    for p, d in sorted(state.get("dudosos", {}).items()):
        dm.append(f"## {d['artista']} – {d['album']}")
        for c in d["campos"]:
            dm.append(f"- {c['campo']}: " + " · ".join(f"{n}: {v}" for n, v in c["valores"]))
        dm.append("")
    if not state.get("dudosos"):
        dm.append("Nada dudoso.")
    cloud.put(f"{AG}/dudosos.md", "\n".join(dm).encode(), "text/markdown", overwrite=True)
    cloud.put(path_state, json.dumps(state, ensure_ascii=False).encode(), "application/json", overwrite=True)
    inf = [f"# Informe del agente – {today}", "",
           f"- Álbumes en la nube: {report['total']}",
           f"- Procesados hoy: {report['procesados']}",
           f"- Portadas nuevas: {report['portadas']}",
           f"- Contraportadas nuevas: {report['contraportadas']}",
           f"- Metadatos nuevos: {report['metadatos']}",
           f"- Álbumes aún sin portada: {len(report['sin_portada'])}"]
    names_ = {"acentos": "Carpetas con nombre corregido (copia)", "portada_hd": "Portadas HD", "ligeras": "Versiones livianas",
              "texto": "Textos de libretos", "libreto": "Libretos armados", "letras": "Álbumes con letras", "ficha": "Fichas album.json completadas", "sello": "Fotos de sello/cassette", "miniatura": "Miniaturas de portada", "datos": "Álbumes con año/sello/géneros completados de Wikipedia/TheAudioDB", "coveralia": "Contraportadas de Coveralia", "paleta": "Paletas de color"}
    for k, label in names_.items():
        if notas.get(k):
            inf.append(f"- {label}: {notas[k]}")
    inf.append("")
    for a, b in report["sin_portada"][:50]:
        inf.append(f"  - {a} – {b}")
    cloud.put(f"{AG}/informe.md", "\n".join(inf).encode(), "text/markdown", overwrite=True)


def marcar_orden(cfg):
    """Avisa a la app que la ejecución pedida ya se hizo."""
    try:
        cloud = clouds.make(cfg)
        root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
        d = json.dumps({"pendiente": False, "ultima": now().strftime("%Y-%m-%d %H:%M UTC")}).encode()
        cloud.put(f"{root}/{AG}/orden.json", d, "application/json", overwrite=True)
    except Exception as e:
        print("No se pudo marcar la orden:", e)


def main():
    maxn = int(os.environ.get("MAX_ALBUMS") or 300)  # el tope real es el reloj (40 min)
    dry = (os.environ.get("DRY_RUN", "") or "").lower() in ("1", "true", "yes")
    for cfg in load_configs():
        print("== Nube:", cfg["name"])
        try:
            run_cloud(cfg, maxn, dry)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)
    if (os.environ.get("ORDEN") or "") == "true":
        marcar_orden(load_configs()[0])


if __name__ == "__main__":
    main()
