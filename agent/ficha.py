"""album.json completo por carpeta (álbum o temas sueltos): metadatos, temas, archivos
relacionados (portadas, libreto, letras) y qué falta. Completa lo que falta sin pisar
lo que ya estaba (lo que editaste a mano se respeta)."""
import json
import re
from datetime import datetime, timezone

import extras
import imagenes_nombre
import organizar

ESQUEMA = 2
FV = "1.95"   # versión de las reglas de completitud (al cambiar, se recalcula una vez)
AGENT_KEYS = {"fv", "visual", "esquema", "temas", "archivos", "completitud", "revisado", "tipo", "idioma", "formatos_audio"}
VACIO = (None, "", [], {}, 0)   # año 0 = dato basura de MusicBrainz: cuenta como vacío


def _leer(cloud, path):
    try:
        if cloud.exists(path):
            d = json.loads(cloud.get(path))
            return d if isinstance(d, dict) else {}
    except Exception:
        pass
    return {}


def _lista(cloud, folder):
    try:
        return cloud.list(folder)
    except Exception:
        return []


def construir(cloud, path, root, artist, album, mb, suelto=False):
    entries = _lista(cloud, path)
    files = [n for n, d in entries if not d]
    dirs = [n for n, d in entries if d]
    audio = sorted((f for f in files if f.lower().endswith(organizar.AUDIO)), key=extras.natural)
    parts = [p for p in path[len(root):].split("/") if p]
    idioma = parts[0] if parts else None
    sueltos = suelto or len(parts) == 2 and bool(audio) and all((organizar.artist_of(f) and organizar.norm(organizar.artist_of(f)) == organizar.norm(parts[-1])) for f in audio)
    mbt = {organizar.norm(t.get("titulo") or ""): t for t in (mb or {}).get("temas_mb", [])}
    temas = []
    for i, f in enumerate(audio, 1):
        titulo = extras._track_name(f, artist)
        num = re.match(r"^\s*(\d{1,3})\s*[-._)]", f) or (re.match(r"^\s*(\d{2,3})\s", f) if not organizar.norm(f).startswith(organizar.norm(artist)) else None)
        t = mbt.get(organizar.norm(titulo)) or {}
        temas.append({
            "n": int(num.group(1)) if num else i,
            "archivo": f,
            "titulo": t.get("titulo") or titulo,
            "duracion_ms": t.get("duracion_ms"),
            "formato": f.rsplit(".", 1)[-1].lower(),
        })
    imgs = [f for f in files if f.lower().endswith(extras.IMG)]
    pdfs = [f for f in files if f.lower().endswith(".pdf")]
    letras = _lista(cloud, f"{path}/Letras") if "Letras" in dirs else []
    lnames = [n for n, d in letras if not d]
    archivos = {
        "portada": next((f for f in imgs if extras.FRONT.match(f) and not re.search(r"hd\.", f, re.I)), None),
        "portada_hd": next((f for f in imgs if re.search(r"hd\.", f, re.I) and extras.FRONT.match(f)), None),
        "contraportada": next((f for f in imgs if extras.BACK.match(f)), None),
        "libretos_pdf": pdfs,
        "imagenes_extra": [f for f in imgs if not extras.FRONT.match(f) and not extras.BACK.match(f)],
        "textos_libreto": [f for f in files if f.startswith("Texto - ") and f.endswith(".txt")],
        "letras": {"sincronizadas": sum(n.endswith(".lrc") for n in lnames), "texto": sum(n.endswith(".txt") for n in lnames), "de": len(audio)},
        "versiones_livianas": [d for d in dirs if d.startswith(extras.LITE_PREFIX)],
    }
    n = {
        "esquema": ESQUEMA,
        "tipo": "temas sueltos" if sueltos else "álbum",
        "idioma": idioma,
        "titulo": (mb or {}).get("titulo") or album,
        "artista": (mb or {}).get("artista") or artist,
        "temas": temas,
        "formatos_audio": sorted({t["formato"] for t in temas}),
        "archivos": archivos,
    }
    for k in ("mbid", "año", "fecha", "sello", "generos", "pais", "estado", "codigo_barras", "formato", "fuente", "pistas"):
        if (mb or {}).get(k) not in VACIO:
            n[k] = mb[k]
    falta = []
    # Una carpeta de temas sueltos no es un álbum: no necesita año, sello, géneros ni portada.
    for k in ("año", "generos", "sello"):
        if n.get(k) in VACIO and not sueltos:
            falta.append(k)
    if not archivos["portada"] and not archivos["portada_hd"] and not sueltos:
        falta.append("portada")
    # Un single (hasta 2 temas) o una carpeta de temas sueltos no necesita contraportada.
    if not archivos["contraportada"] and not sueltos and len(audio) > 2 and not imagenes_nombre.trasera_por_roles(cloud, path):
        falta.append("contraportada")
    # Instrumentales (título, o marcados por el usuario en album.json): no necesitan letra.
    instr = {str(x).lower() for x in (_leer(cloud, f"{path}/album.json").get("instrumentales") or [])}
    stems_l = {x.rsplit(".", 1)[0].lower() for x in lnames if x.lower().endswith((".lrc", ".txt"))}
    con_letra = [t for t in temas if t["archivo"].rsplit(".", 1)[0].lower() in stems_l]
    necesitan = [t for t in temas if "instrumental" not in t["titulo"].lower() and "karaoke" not in t["titulo"].lower()
                 and t["titulo"].lower() not in instr]
    archivos["letras"]["faltan"] = [t["titulo"] for t in necesitan if t not in con_letra]
    archivos["letras"]["instrumentales"] = len(temas) - len(necesitan)
    if audio and necesitan and not any(t in con_letra for t in necesitan) and archivos["letras"]["sincronizadas"] + archivos["letras"]["texto"] == 0:
        falta.append("letras")
    n["completitud"] = {"completo": not falta, "falta": falta}
    n["fv"] = FV
    n["revisado"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return n


def actualizar(cloud, path, root, artist, album, mb, dry, log, visual=None, suelto=False, corregir=None, force=False):
    """Escribe o completa album.json. Devuelve True si cambió."""
    if dry:
        return False
    ruta = f"{path}/album.json"
    viejo = _leer(cloud, ruta)
    if viejo.get("esquema") == ESQUEMA and viejo.get("fv") == FV and viejo.get("revisado", "") >= datetime.now(timezone.utc).strftime("%Y-%m-%d")[:8] + "00" and not mb and not corregir and not force:
        return False
    nuevo = construir(cloud, path, root, artist, album, mb, suelto=suelto)
    if visual:
        nuevo["visual"] = visual
    res = dict(viejo)
    for k, v in nuevo.items():
        if k in AGENT_KEYS or res.get(k) in VACIO:
            res[k] = v
    if corregir:
        res.update(corregir)
    if not suelto:   # año/sello/géneros ya guardados cuentan aunque esta pasada no los traiga
        falta = [f for f in res.get("completitud", {}).get("falta", []) if f not in ("año", "generos", "sello") or res.get(f) in VACIO]
        res["completitud"] = {"completo": not falta, "falta": falta}
    if res == viejo:
        return False
    try:
        cloud.put(ruta, json.dumps(res, ensure_ascii=False, indent=2).encode(), "application/json", overwrite=True)
        return True
    except Exception as e:
        log(f"  ficha falló {path}: {e}")
        return False


def refrescar_pendientes(cloud, root, indice_prev, state, log=print, cap=80):
    """Recalcula la completitud de los discos con algún faltante (año, sello, géneros, letras, portadas): si ya está
    cubierto (por ejemplo con Gemini) sale de Pendientes. Rota por `cap` discos por pasada; devuelve (cambiados, vuelta_completa)."""
    cand = [it for it in (indice_prev or []) if (it.get("falta") or []) and not it.get("parcial")]
    cand.sort(key=lambda it: it.get("ruta", ""))
    if not cand:
        return 0, True
    ini = state.get("recon_cursor", 0) % len(cand)
    lote = (cand + cand)[ini: ini + cap]
    state["recon_cursor"] = (ini + cap) % len(cand)
    n = 0
    for it in lote:
        path = f"{root}{it['ruta']}"
        try:
            if actualizar(cloud, path, root, it.get("artista", ""), it.get("titulo", ""), None, False, log,
                          suelto=it.get("tipo") == "temas sueltos", force=True):
                n += 1
        except Exception as e:
            log("  refrescar falló", path, e)
    return n, ini + cap >= len(cand)


refrescar_letras = lambda cloud, root, indice_prev, log=print: refrescar_pendientes(cloud, root, indice_prev, {}, log)[0]
