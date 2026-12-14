"""Clasificador de idioma: carpetas de artista (o de álbum) que quedaron sueltas en la raíz de la música
(p. ej. subidas con Folder Sync) se mueven a <raíz>/Español/ o <raíz>/Inglés/.
El idioma sale de los nombres (artista, álbum y temas); si no alcanza, de una letra de LRCLIB.
Lo dudoso NO se mueve: queda en _agente/idioma.json (la app lo muestra). Nada se borra salvo la carpeta
de origen si quedó totalmente vacía. Uso: python idioma.py [--prueba]"""
import datetime as dt
import json
import re
import sys
import unicodedata

import requests

import organizar

AG = "_agente"
MAX_MOVER = 25
IDIOMAS = {"espanol": "Español", "spanish": "Español", "ingles": "Inglés", "english": "Inglés"}
RESERVADAS = {"varios", "variosartistas", "various", "variousartists", "compilado", "recopilatorio", "soundtracks",
              "bandassonoras", "instrumental", "instrumentales", "otros", "otro", "clasica", "clasicas", "classical",
              "duplicados", "descargas", "downloads", "casete", "casetes", "cassette", "cd", "vinilo", "vinilos"}
UA = {"User-Agent": "MiBiblioteca/1.0 (https://github.com/pytngdfv1-ai/mi-biblioteca-agentes)"}

# Palabras que solo (o casi solo) existen en un idioma. Se evitan las ambiguas (no, me, a, son, he, in...).
ES = set("el la los las del y que en un una unos unas por con para mi tu su sus mis tus nos vos ya mas todo todos toda "
         "todas como pero sin sobre cuando donde amor vida noche corazon tiempo mundo cielo sol luna mar tierra "
         "hoy ayer manana siempre nunca quiero eres soy esta este esto estoy hay muy bien mal casa calle ciudad "
         "sueno suenos dias dia esta ella ellos nosotros fuego sangre gente cancion baila baile rock-y "
         "uno dos tres cuatro cinco".split())
EN = set("the of and you your to is it we are im dont love with for on all be this that when night time heart world "
         "sky sun moon sea land today yesterday tomorrow always never want am was have has very good bad house street "
         "city dream dreams day days she they us fire blood people song dance one two three four five my us "
         "down up out over under from baby girl boy man woman".split())
# «my», «one»… repetidos arriba: el set los deduplica; las palabras de ambos conjuntos se descartan:
AMBIG = ES & EN
ES -= AMBIG
EN -= AMBIG


def norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def _tokens(s):
    return re.findall(r"[a-z]+", norm(s.replace("'", "")))


def puntaje(textos, artista=False):
    """(es, en): palabras de cada idioma. Letras con ñ, ¿, ¡ o tildes suman al español."""
    es = en = 0
    for t in textos:
        if re.search(r"[ñ¿¡]", t.lower()):
            es += 3
        elif re.search(r"[áéíóúü]", t.lower()):
            es += 1
        for w in _tokens(t):
            if w in ES:
                es += 1
            elif w in EN:
                en += 1
    return es, en


def decidir(es, en, minimo=3):
    """'es' / 'en' / None. Pide una ventaja clara."""
    if es >= minimo and es >= 2 * en + 1:
        return "es"
    if en >= minimo and en >= 2 * es + 1:
        return "en"
    return None


def _titulo_tema(f):
    base = f.rsplit(".", 1)[0]
    base = re.sub(r"^\s*\d{1,3}\s*[-.)_]*\s*", "", base)
    return base.split(" - ", 1)[1] if " - " in base else base


def _letra_idioma(artista, titulo):
    """Idioma según la letra en LRCLIB (None si no hay o no es claro)."""
    try:
        r = requests.get("https://lrclib.net/api/search", params={"artist_name": artista, "track_name": titulo},
                         headers=UA, timeout=15)
        for it in (r.json() if r.status_code == 200 else [])[:3]:
            t = it.get("plainLyrics") or ""
            if len(t) > 80:
                return decidir(*puntaje([t]), minimo=6)
    except Exception:
        pass
    return None


def _json(cloud, p, defecto):
    try:
        return json.loads(cloud.get(p)) if cloud.exists(p) else defecto
    except Exception:
        return defecto


def _es_audio(n):
    return n.lower().endswith(organizar.AUDIO)


def _audios(cloud, ruta, prof=0):
    """Nombres de audio de la carpeta y sus subcarpetas (hasta 3 niveles)."""
    out, directo = [], 0
    try:
        items = cloud.list(ruta)
    except Exception:
        return out, directo
    for n, d in items:
        if not d and _es_audio(n):
            out.append(n)
    directo = len(out)
    if prof < 3:
        for n, d in items[:60]:
            if d and not n.startswith(("_", ".")):
                out += _audios(cloud, f"{ruta}/{n}", prof + 1)[0]
    return out, directo


def _ficha(cloud, base, nombre):
    """(audio_directo, subcarpetas_con_audio_directo, todos_los_temas). Es carpeta de ARTISTA si sus subcarpetas
    tienen el audio; de ÁLBUM si el audio está en ella o más abajo (CD1, Disc 2…)."""
    items = cloud.list(f"{base}/{nombre}")
    audio = [n for n, d in items if not d and _es_audio(n)]
    subs = [n for n, d in items if d and not n.startswith(("_", "."))]
    albums = {}
    for s in subs[:30]:
        try:
            its = cloud.list(f"{base}/{nombre}/{s}")
        except Exception:
            continue
        a = [n for n, d in its if not d and _es_audio(n)]
        if a:
            albums[s] = a
    todos = _audios(cloud, f"{base}/{nombre}")[0]
    return audio, subs, albums, todos


def _mover_carpeta(cloud, orig, dest, conflictos):
    """Mueve una carpeta; si el destino existe, fusiona hijo por hijo sin pisar. True si quedó todo movido."""
    if not cloud.exists(dest):
        return cloud.move(orig, dest)
    ok = True
    for n, d in cloud.list(orig):
        if n.startswith("."):
            continue
        if cloud.exists(f"{dest}/{n}"):
            conflictos.append(f"{dest}/{n}")
            ok = False
        elif not cloud.move(f"{orig}/{n}", f"{dest}/{n}"):
            ok = False
    return ok


def clasificar(cloud, root, prueba=False, log=print, solo=None):
    """Devuelve (movidos, dudas)."""
    base = root.rstrip("/")
    top = [(n, d) for n, d in cloud.list(base) if d and not n.startswith(("_", "."))]
    log(f"Raíz: {len(top)} carpetas: " + ", ".join(n for n, _ in top[:40]))
    solo = {"es": "es", "espanol": "es", "español": "es", "en": "en", "ingles": "en", "inglés": "en"}.get(norm(solo or "").replace(" ", "") or "", None) if solo else None
    langs = {}
    for n, _ in top:
        if norm(n).replace(" ", "") in IDIOMAS:
            langs[IDIOMAS[norm(n).replace(" ", "")]] = n
    if not langs:
        log("Sin carpetas Español/Inglés en la raíz: nada que clasificar.")
        return [], []
    nombre_lang = {"es": langs.get("Español", "Español"), "en": langs.get("Inglés", "Inglés")}
    existentes = {"es": {}, "en": {}}
    for k in ("es", "en"):
        if nombre_lang[k] in langs.values():
            try:
                existentes[k] = {organizar.norm(n): n for n, d in cloud.list(f"{base}/{nombre_lang[k]}")
                                 if d and not n.startswith(("_", "."))}
            except Exception:
                pass
    movidos, dudas = [], []
    for nombre, _ in top:
        nn = norm(nombre).replace(" ", "")
        if nn in IDIOMAS or re.sub(r"[^a-z]", "", nn) in RESERVADAS:
            continue
        if len(movidos) >= MAX_MOVER:
            break
        try:
            audio, subs, albums, temas = _ficha(cloud, base, nombre)
        except Exception as e:
            log("  no se pudo leer", nombre, e)
            continue
        log(f"  {nombre}: {len(temas)} temas, {len(audio)} directos, subcarpetas con audio: {list(albums)[:4]}")
        if not temas:
            continue
        # ¿carpeta de artista (sus subcarpetas llevan el audio) o de álbum (audio en ella o más abajo)?
        if audio and albums:
            dudas.append({"ruta": nombre, "artista": nombre, "motivo": "Mezcla temas sueltos y álbumes"})
            continue
        discos = bool(albums) and all(re.match(r"(?i)^(cd|disc|disco|dvd|vol|volume|lado|side|bonus)\s*\d*\b", a) for a in albums)
        if audio or not albums or discos:
            audio = audio or temas
            arts = [organizar.artist_of(f) for f in audio]
            arts = [a for a in arts if a]
            artista = max(set(arts), key=arts.count) if arts and arts.count(max(set(arts), key=arts.count)) >= max(2, len(audio) // 2) else None
            if not artista:
                try:
                    import sources
                    artista = sources.artista_de_album(nombre)
                except Exception:
                    artista = None
            album = nombre
            titulos = [_titulo_tema(f) for f in audio]
            textos = [nombre] + titulos + ([artista] if artista else [])
        else:
            artista, album = nombre, None
            textos = [nombre] + list(albums) + [_titulo_tema(f) for f in temas]
        clave = organizar.norm(artista or nombre)
        en_es, en_en = clave in existentes["es"], clave in existentes["en"]
        idioma, motivo = None, ""
        if en_es != en_en:
            idioma, motivo = ("es" if en_es else "en"), "El artista ya está en esa carpeta"
        elif en_es and en_en:
            motivo = "El artista existe en Español e Inglés"
        else:
            es, en = puntaje(textos)
            es2, en2 = puntaje([nombre])           # el nombre propio del artista pesa un poco más
            idioma = decidir(es + es2, en + en2)
            motivo = f"Nombres: {es + es2} palabras en español, {en + en2} en inglés"
            if not idioma:
                tema = _titulo_tema(temas[0])
                li = _letra_idioma(artista or nombre, tema)
                if li:
                    idioma, motivo = li, "Letra de LRCLIB"
        if not idioma:
            dudas.append({"ruta": nombre, "artista": artista or nombre, "motivo": motivo or "Sin pistas claras"})
            continue
        if solo and idioma != solo:
            dudas.append({"ruta": nombre, "artista": artista or nombre,
                          "motivo": "Es " + ("español" if idioma == "es" else "inglés") + ": va en la otra nube (muévela a mano)"})
            continue
        carpeta_l = nombre_lang[idioma]
        orig = f"{base}/{nombre}"
        if album:   # álbum suelto: <Idioma>/<Artista>/<Álbum> si se conoce el artista, si no <Idioma>/<Álbum>
            art_dir = existentes[idioma].get(organizar.norm(artista), artista) if artista else None
            dest = f"{base}/{carpeta_l}/{art_dir}/{album}" if art_dir else f"{base}/{carpeta_l}/{album}"
        else:
            dest = f"{base}/{carpeta_l}/{existentes[idioma].get(clave, nombre)}"
        log(f"{nombre} -> {dest[len(base) + 1:]}  ({motivo})" + ("  [prueba]" if prueba else ""))
        reg = {"de": nombre, "a": dest[len(base) + 1:], "idioma": "Español" if idioma == "es" else "Inglés", "motivo": motivo}
        if prueba:
            movidos.append(reg)
            continue
        try:
            if album and art_dir:
                cloud.mkdir(f"{base}/{carpeta_l}/{art_dir}")
            conflictos = []
            ok = _mover_carpeta(cloud, orig, dest, conflictos)
            if conflictos:
                dudas.append({"ruta": nombre, "artista": artista or nombre,
                              "motivo": "Ya existe en destino: " + ", ".join(c.rsplit("/", 1)[-1] for c in conflictos[:3])})
            if ok:
                movidos.append(reg)
                existentes[idioma][clave] = nombre
            elif not conflictos:
                dudas.append({"ruta": nombre, "artista": artista or nombre, "motivo": "No se pudo mover (la nube lo rechazó)"})
            try:   # carpeta de origen vacía: se quita (nada más se borra)
                if not cloud.list(orig):
                    cloud.delete(orig)
            except Exception:
                pass
        except Exception as e:
            dudas.append({"ruta": nombre, "artista": artista or nombre, "motivo": f"Error: {e}"})
    return movidos, dudas


def guardar(cloud, movidos, dudas):
    p = f"{AG}/idioma.json"
    prev = _json(cloud, p, {})
    hist = (movidos + (prev.get("movidos") or []))[:100]
    cloud.put(p, json.dumps({"actualizado": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z",
                             "movidos": hist, "dudas": dudas}, ensure_ascii=False, indent=1).encode(),
              "application/json", overwrite=True)


def main(prueba=False):
    import agent
    import clouds
    for cfg in agent.load_configs():
        print("== Nube:", cfg["name"])
        try:
            cloud = clouds.make(cfg)
            root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
            movidos, dudas = clasificar(cloud, root, prueba, solo=cfg.get("idioma"))
            print(f"Movidos: {len(movidos)} · Dudosos: {len(dudas)}")
            if not prueba:
                guardar(cloud, movidos, dudas)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)


if __name__ == "__main__":
    main("--prueba" in sys.argv)
