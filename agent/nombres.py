"""Nombres de temas con el artista dentro: «Artista - Tema» o «Tema - Artista» dentro de la carpeta del propio artista.
El agente solo PROPONE (dudas.json, campo «nombres»); renombra cuando el usuario acepta desde la app."""
import difflib
import json
import os
import re

import organizar

_NUM = re.compile(r"^(\s*\d{1,3}\s*[-.)_]*\s*)")
MAX_ALBUMS = 60


def _nuevo(fname, artista):
    ext = "." + fname.rsplit(".", 1)[1] if "." in fname else ""
    base = fname[: len(fname) - len(ext)]
    m = _NUM.match(base)
    pre = m.group(1) if m else ""
    cuerpo = base[len(pre):]
    if " - " not in cuerpo:
        return None
    izq, der = cuerpo.split(" - ", 1)[0].strip(), None
    if norm_eq(izq, artista):
        t = cuerpo.split(" - ", 1)[1].strip()
    else:
        izq2, der = cuerpo.rsplit(" - ", 1)
        if not norm_eq(der.strip(), artista):
            return None
        t = izq2.strip()
    return f"{pre}{t}{ext}" if t else None


def norm_eq(a, b):
    return organizar.norm(a) == organizar.norm(b) and organizar.norm(a) != ""


def detectar(cloud, albums, root, state):
    """Rellena state['nombres'][path] = [[viejo, nuevo], ...] para álbumes dentro de <Idioma>/<Artista>/<Álbum>."""
    props = {}
    resueltas = state.get("dudas_resueltas") or {}
    for path, files in albums:
        if len(props) >= MAX_ALBUMS:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 3 or f"{path}|nombres" in resueltas:
            continue
        artista = parts[-2]
        if organizar.norm(artista) in organizar.VARIOS:
            continue
        audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
        pares = []
        for f in audio:
            n = _nuevo(f, artista)
            if n and n != f and n not in files:
                pares.append([f, n])
        if pares and len(pares) * 2 >= len(audio) and len({p[1] for p in pares}) == len(pares):
            props[path] = pares
    state["nombres"] = props
    return len(props)


MAX_AUTO_N = 20


def quitar_artista_auto(cloud, albums, root, state, log=print):
    """Quita «Artista - » / « - Artista» del nombre de cada tema dentro de <Idioma>/<Artista>/<Álbum>/ (también si es
    un tema suelto de un álbum incompleto). Renombra solo, acompaña a la letra, y nunca pisa un archivo existente."""
    n = 0
    resueltas = state.get("dudas_resueltas") or {}
    for path, files in albums:
        if n >= MAX_AUTO_N:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 3 or f"{path}|nombres" in resueltas:
            continue
        artista = parts[-2]
        if organizar.norm(artista) in organizar.VARIOS:
            continue
        pares, nuevos = [], set()
        for f in files:
            if not f.lower().endswith(organizar.AUDIO):
                continue
            nn = _nuevo(f, artista)
            if nn and nn != f and nn not in files and nn not in nuevos:
                nuevos.add(nn)
                pares.append([f, nn])
        if not pares:
            continue
        try:
            r = renombrar(cloud, path, pares, log)
            if r:
                refrescar_ficha(cloud, path, root, log)
                state.get("albums", {}).pop(path, None)
                n += 1
                log(f"  nombres corregidos {path}: {r} temas")
        except Exception as e:
            log("  quitar artista falló", path, e)
    return n


def _sim(a, b):
    a, b = organizar.norm(a), organizar.norm(b)
    return bool(a and b) and (a == b or difflib.SequenceMatcher(None, a, b).ratio() >= .9)


def detectar_numeracion(cloud, albums, root, state):
    """Álbumes completos cuyos temas coinciden todos con la discografía: propone «NN-Tema.ext» en el orden del disco."""
    props, cache = {}, {}
    resueltas = state.get("dudas_resueltas") or {}
    nom = state.get("nombres") or {}
    for path, files in albums:
        if len(props) >= MAX_ALBUMS:
            break
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 3 or path in nom or f"{path}|numeracion" in resueltas:
            continue
        carpeta = f"{root}/{'/'.join(parts[:-1])}"
        if carpeta not in cache:
            try:
                cache[carpeta] = json.loads(cloud.get(f"{carpeta}/discografia.json")) if cloud.exists(f"{carpeta}/discografia.json") else {}
            except Exception:
                cache[carpeta] = {}
        cand = [a for a in (cache[carpeta] or {}).get("albumes", [])
                if a.get("tipo") in (None, "Album", "Álbum", "album") and a.get("temas") and _sim(a.get("titulo", ""), parts[-1])]
        if len(cand) != 1 or path in (state.get("orden_manual_hecho") or {}):
            continue   # sin disco único en la discografía: no se adivina
        disco = cand[0]
        audio = sorted(f for f in files if f.lower().endswith(organizar.AUDIO))
        if not disco or not audio or len(audio) != len(disco["temas"]):
            continue
        pares, usados = [], set()
        for f in audio:
            ext = "." + f.rsplit(".", 1)[1]
            base = f[: -len(ext)]
            m = _NUM.match(base)
            titulo = base[len(m.group(1)) if m else 0:].strip()
            idx = next((i for i, t in enumerate(disco["temas"]) if i not in usados and _sim(t, titulo)), None)
            if idx is None:
                pares = []
                break
            usados.add(idx)
            if m and re.match(r"\d+", m.group(1).strip()) and int(re.match(r"\d+", m.group(1).strip()).group(0)) == idx + 1:
                continue   # ya tiene su número correcto
            nuevo = f"{idx + 1:02d}-{titulo}{ext}"
            if nuevo != f:
                pares.append([f, nuevo])
        nuevos = {p[1] for p in pares}
        if pares and len(nuevos) == len(pares) and not (nuevos & set(files)):
            props[path] = pares
    state["numeracion"] = props
    return len(props)


def renombrar(cloud, path, pares, log=print):
    """pares [[viejo, nuevo]] (audio). Renombra en dos fases (sin choques entre nombres) y acompaña
    a los .lrc/.txt del mismo tema, tanto junto al audio como en Letras/. Verifica tamaño antes de borrar."""
    def lista(d):
        try:
            return [n for n, es in cloud.list(d) if not es]
        except Exception:
            return []
    carpetas = [path, f"{path}/Letras"]
    ex = {c: lista(c) for c in carpetas}
    movs = []   # (carpeta, viejo, nuevo)
    for viejo, nuevo in pares:
        sv, sn = viejo.rsplit(".", 1)[0], nuevo.rsplit(".", 1)[0]
        for c in carpetas:
            for f in ex[c]:
                if f == viejo and c == path:
                    movs.append((c, f, nuevo))
                elif f.rsplit(".", 1)[0] == sv and f.lower().endswith((".lrc", ".txt")):
                    movs.append((c, f, sn + "." + f.rsplit(".", 1)[1]))
    def mover(c, a, b):
        so = cloud.size(f"{c}/{a}")
        if so and cloud.copy(f"{c}/{a}", f"{c}/{b}") and cloud.size(f"{c}/{b}") == so:
            cloud.delete(f"{c}/{a}")
            return True
        return False
    hechos, fase2 = 0, []
    for i, (c, a, b) in enumerate(movs):
        if a == b:
            continue
        tmp = f"~tmp{i}~" + a
        try:
            if mover(c, a, tmp):
                fase2.append((c, tmp, b, a))
        except Exception as e:
            log("  renombrar falló", a, e)
    for c, tmp, b, a in fase2:
        try:
            if mover(c, tmp, b):
                hechos += a.lower().endswith(organizar.AUDIO)
            else:
                mover(c, tmp, a)   # deja el nombre original si algo falla
        except Exception as e:
            log("  renombrar falló", b, e)
    return hechos


_LIMPIA = re.compile(r"^\s*[\(\[]?\s*\d{1,2}\s*[:.]\s*\d{2}\s*[\)\]]?\s*[-–.]*\s*")


def _titulo_archivo(f):
    base = f.rsplit(".", 1)[0]
    base = _LIMPIA.sub("", base)
    base = _NUM.sub("", base, count=1)
    base = _LIMPIA.sub("", base)
    return base.strip(" -–.()")


def orden_manual(cloud, albums, root, state, log=print):
    """Orden de temas dado por el usuario (agent/orden_manual.json: {album: [temas en orden]}): renombra a NN-Tema.ext."""
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "orden_manual.json")
    if not os.path.exists(ruta):
        return 0
    datos = json.load(open(ruta, encoding="utf-8"))
    hecho = state.setdefault("orden_manual_hecho", {})
    total = 0
    for path, files in albums:
        parts = [p for p in path[len(root):].split("/") if p]
        for alb, temas in datos.items():
            if len(parts) < 3 or organizar.norm(parts[-1]) != organizar.norm(alb):
                continue
            firma = json.dumps([temas, sorted(files)], ensure_ascii=False)
            if hecho.get(path) == firma:
                continue
            audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
            pares, usados = [], set()
            for f in audio:
                cands = {_titulo_archivo(f), _LIMPIA.sub("", f.rsplit(".", 1)[0]).strip(" -–.()")}
                for c0 in list(cands):   # también sin el «Artista - » del nombre
                    if " - " in c0 and _afin(c0.split(" - ", 1)[0], parts[-2]):
                        cands.add(c0.split(" - ", 1)[1].strip())
                i = next((k for k, x in enumerate(temas) if k not in usados and any(_sim(x, t) for t in cands)), None)
                if i is None:
                    log(f"  orden manual: no reconozco «{f}» en {path}")
                    continue
                usados.add(i)
                nuevo = f"{i + 1:02d}-{temas[i]}.{f.rsplit('.', 1)[1]}"
                if nuevo != f:
                    pares.append([f, nuevo])
            n = renombrar(cloud, path, pares, log) if len(usados) >= max(1, len(temas) - 3) else 0
            if len(usados) < max(1, len(temas) - 3):
                log(f"  orden manual: solo reconozco {len(usados)} de {len(temas)} en {path}")
            else:
                state.get("albums", {}).pop(path, None)
                hecho[path] = "ok"
                if n:
                    refrescar_ficha(cloud, path, root, log)
            log(f"  orden manual {path}: {n} renombrados")
            total += n
    return total


def refrescar_ficha(cloud, path, root, log=print):
    """Reescribe los temas de album.json (orden, números y títulos) tras renombrar archivos."""
    import ficha
    try:
        v = ficha._leer(cloud, f"{path}/album.json")
        parts = [p for p in path[len(root):].split("/") if p]
        ficha.actualizar(cloud, path, root, v.get("artista") or (parts[-2] if len(parts) > 1 else ""),
                         v.get("titulo") or parts[-1], None, False, log, suelto=v.get("tipo") == "temas sueltos", force=True)
    except Exception as e:
        log("  refrescar_ficha falló", path, e)


def aplicar(cloud, state, path, log=print, clave="nombres", root=""):
    pares = (state.get(clave) or {}).get(path) or []
    n = renombrar(cloud, path, pares, log) if pares else 0
    if n:
        state.get("albums", {}).pop(path, None)
        refrescar_ficha(cloud, path, root, log)
    return n


def _afin(a, b):
    na, nb = organizar.norm(a), organizar.norm(b)
    return _sim(a, b) or (len(na) > 3 and len(nb) > 3 and (nb.endswith(na) or na.endswith(nb)))


def reenlazar_letras(cloud, albums, root, state, log=print):
    """Letras/ cuyo nombre ya no coincide con ningún audio (por un renombrado): las renombra al nombre del audio
    del mismo tema. Se revisa una vez los discos renombrados (state['relink']) y los de la lista inicial de respuestas."""
    if not state.get("relink_sembrado"):
        state["relink_sembrado"] = True
        try:
            rc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "respuestas_claude.json")
            for r in json.load(open(rc, encoding="utf-8")).get("respuestas", []):
                if r["id"].endswith("|nombres") and r.get("accion") == "aceptar":
                    state.setdefault("relink", []).append(r["id"].rsplit("|", 1)[0])
        except Exception:
            pass
    pend = list(dict.fromkeys(state.get("relink") or []))
    por_ruta = dict(albums)
    n = 0
    for path in pend:
        files = por_ruta.get(path)
        if files is None:
            continue
        audio = [f for f in files if f.lower().endswith(organizar.AUDIO)]
        try:
            letras = [x for x, es in cloud.list(f"{path}/Letras") if not es and x.lower().endswith((".lrc", ".txt"))]
        except Exception:
            continue
        stems = {a.rsplit(".", 1)[0] for a in audio}
        con = {l.rsplit(".", 1)[0] for l in letras}
        for l in letras:
            sl = l.rsplit(".", 1)[0]
            if sl in stems:
                continue
            tl = _titulo_archivo(l)
            a = next((a for a in audio if a.rsplit(".", 1)[0] not in con and _afin(_titulo_archivo(a), tl)), None)
            if not a:
                continue
            nuevo = a.rsplit(".", 1)[0] + "." + l.rsplit(".", 1)[1]
            try:
                so = cloud.size(f"{path}/Letras/{l}")
                if so and cloud.copy(f"{path}/Letras/{l}", f"{path}/Letras/{nuevo}") and cloud.size(f"{path}/Letras/{nuevo}") == so:
                    cloud.delete(f"{path}/Letras/{l}")
                    con.add(nuevo.rsplit(".", 1)[0])
                    n += 1
            except Exception as e:
                log("  reenlazar falló", l, e)
        if n:
            state.get("albums", {}).pop(path, None)
    state["relink"] = []
    return n


def refrescar_renombrados(cloud, albums, root, state, log=print):
    """Una vez: reescribe album.json de los discos ya renombrados (nombres con artista, numeración, orden manual)."""
    if state.get("fichas_renombradas"):
        return 0
    state["fichas_renombradas"] = True
    ids = set(state.get("orden_manual_hecho") or {})
    try:
        rc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "respuestas_claude.json")
        for r in json.load(open(rc, encoding="utf-8")).get("respuestas", []):
            if r["id"].endswith(("|nombres", "|numeracion")) and r.get("accion") == "aceptar":
                ids.add(r["id"].rsplit("|", 1)[0])
    except Exception:
        pass
    n = 0
    for path, _ in albums:
        if path in ids:
            refrescar_ficha(cloud, path, root, log)
            n += 1
    return n


MAX_AUTO = 15
MAX_VERIF = 60


def numerar_auto(cloud, albums, root, state, log=print):
    """Cada corrida numera (NN-Tema) los álbumes completos que coinciden con su disco único de la discografía,
    hasta MAX_AUTO por corrida, y reescribe su ficha. Los temas sueltos no se numeran."""
    detectar_numeracion(cloud, albums, root, state)
    hechos = state.setdefault("numeracion_hecha", {})
    n = 0
    for path, pares in sorted((state.get("numeracion") or {}).items()):
        if n >= MAX_AUTO:
            break
        try:
            if "temas sueltos" in str(ficha_tipo(cloud, path)):
                continue
            r = renombrar(cloud, path, pares, log)
            if r:
                refrescar_ficha(cloud, path, root, log)
                state.get("albums", {}).pop(path, None)
                hechos[path] = len(pares)
                n += 1
                log(f"  numerado {path}: {r} temas")
        except Exception as e:
            log("  numerar falló", path, e)
    state["numeracion"] = {}   # nada que confirmar: se hace solo
    return n


def ficha_tipo(cloud, path):
    import ficha
    return ficha._leer(cloud, f"{path}/album.json").get("tipo")


def verificar_fichas(cloud, albums, root, state, log=print):
    """Compara la lista de temas de album.json con los archivos reales (MAX_VERIF discos por corrida, rotando)
    y reescribe las fichas que no coinciden."""
    import ficha
    lista = sorted(albums, key=lambda a: a[0])
    ini = state.get("verif_cursor", 0) % max(1, len(lista))
    lote = (lista + lista)[ini: ini + MAX_VERIF]
    state["verif_cursor"] = (ini + MAX_VERIF) % max(1, len(lista))
    n = 0
    for path, files in lote:
        if "album.json" not in files:
            continue
        audio = sorted(f for f in files if f.lower().endswith(organizar.AUDIO))
        try:
            v = ficha._leer(cloud, f"{path}/album.json")
            guardado = sorted(t.get("archivo") for t in (v.get("temas") or []))
            if guardado != audio and v.get("temas") is not None:
                refrescar_ficha(cloud, path, root, log)
                n += 1
        except Exception as e:
            log("  verificar falló", path, e)
    return n


def limpiar_carpetas(cloud, albums, root, log=print):
    """Carpetas con espacios sobrantes al inicio/final o dobles («Álbum »): las renombra (MOVE de la carpeta).
    Devuelve cuántas renombró; quien llama vuelve a escanear."""
    import re
    vistos, hechos = set(), 0
    for p, _ in albums:
        rel = [s for s in p[len(root):].split("/") if s]
        acc = root
        for s in rel:
            ant, acc = acc, f"{acc}/{s}"
            limpio = re.sub(r"\s+", " ", s).strip()
            if limpio == s or acc in vistos:
                continue
            vistos.add(acc)
            try:
                if limpio and cloud.exists(f"{ant}/{limpio}"):
                    items = cloud.list(acc)
                    if not any(es for _, es in items) and all(f in FANTASMA for f, _ in items):
                        cloud.delete(acc)      # copia vacía (solo ficha/portada) de una carpeta que ya existe sin el espacio
                        hechos += 1
                        log(f"  carpeta duplicada vacía borrada: {acc!r}")
                    else:
                        log(f"  carpeta con espacio y con archivos, no se toca: {acc!r}")
                elif limpio and hasattr(cloud, "move") and cloud.move(acc, f"{ant}/{limpio}"):
                    hechos += 1
                    log(f"  carpeta renombrada: {acc!r} -> {limpio!r}")
                else:
                    log(f"  carpeta no renombrada: {acc!r}")
            except Exception as e:
                log("  limpiar_carpetas falló", acc, e)
            break   # los niveles siguientes cambian de ruta: se reintentan tras reescanear
    return hechos


FANTASMA = {"album.json", "Portada.jpg", "Contraportada.jpg", "objeto3d.json", "info.json"}


def quitar_fantasmas(cloud, sin_audio, log=print):
    """Carpetas de álbum sin audio, sin subcarpetas y solo con archivos que crea el agente (ficha/portada): se borran."""
    n = 0
    for p in list(sin_audio):
        try:
            items = cloud.list(p)
            if items and not any(es for _, es in items) and all(f in FANTASMA for f, _ in items):
                cloud.delete(p)
                n += 1
                log(f"  carpeta fantasma borrada: {p}")
        except Exception as e:
            log("  quitar_fantasmas falló", p, e)
    return n


def _base_tema(f, artista):
    import re
    b = f.rsplit(".", 1)[0]
    b = re.sub(r"^\s*\d{1,3}\s*[-.)_]+\s*", "", b)
    if " - " in b and organizar.norm(b.split(" - ", 1)[0]) == organizar.norm(artista):
        b = b.split(" - ", 1)[1]
    return organizar.norm(b)


PREF = [".flac", ".m4a"]


def unificar_formatos(cloud, path, artista, log=print):
    """Un tema con varios archivos (flac / m4a / mp4…): deja el de mejor formato (flac > m4a > resto)
    y mueve los otros a <álbum>/_duplicados (nada se borra). Devuelve cuántos movió."""
    items = [n for n, es in cloud.list(path) if not es and n.lower().endswith(organizar.AUDIO + (".mp4",))]
    grupos = {}
    for f in items:
        grupos.setdefault(_base_tema(f, artista), []).append(f)
    movidos = 0
    for base, fs in grupos.items():
        if len(fs) < 2:
            continue
        def rango(f):
            e = "." + f.rsplit(".", 1)[1].lower()
            return PREF.index(e) if e in PREF else len(PREF)
        fs.sort(key=rango)
        for f in fs[1:]:
            try:
                if not cloud.exists(f"{path}/_duplicados"):
                    cloud.mkdir(f"{path}/_duplicados")
                if cloud.move(f"{path}/{f}", f"{path}/_duplicados/{f}"):
                    movidos += 1
                    log(f"  formato: {f} -> _duplicados (queda {fs[0]})")
            except Exception as e:
                log("  unificar_formatos falló", f, e)
    return movidos
