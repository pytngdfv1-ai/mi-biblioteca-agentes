"""Ordena por artista: si un álbum no tiene carpeta de artista pero el artista está en el
nombre de los temas ("Artista - Tema"), crea <Idioma>/<Artista>/ (o usa la existente) y COPIA
allí los temas. Nunca mueve ni borra: el original queda y se avisa en _agente/duplicados.md."""
import re
import unicodedata

AUDIO = (".flac", ".mp3", ".m4a", ".mp4", ".ogg", ".opus", ".wav", ".aac")
VARIOS = {"varios", "variosartistas", "artistasvarios", "various", "variousartists", "va", "compilado", "recopilatorio"}
MAX_COPIAS = 12


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


def artist_of(fname, invertido=False):
    """Artista del nombre del tema. invertido=True: el nombre es «Tema - Artista»."""
    base = fname.rsplit(".", 1)[0]
    base = re.sub(r"^\s*\d{1,3}\s*[-.)_]*\s*", "", base)
    if " - " not in base:
        return None
    a = (base.rsplit(" - ", 1)[1] if invertido else base.split(" - ", 1)[0]).strip()
    if not a or a.isdigit() or len(a) > 60:
        return None
    return a


def orden_invertido(audio, existentes):
    """True si los nombres vienen «Tema - Artista» en vez de «Artista - Tema».
    Pistas: qué lado coincide con una carpeta de artista existente; o un mismo lado repetido en varios temas."""
    izq = [artist_of(f) for f in audio]
    der = [artist_of(f, True) for f in audio]
    izq = {norm(x) for x in izq if x}
    der = {norm(x) for x in der if x}
    if not izq or not der:
        return False
    ni, nd = len(izq & set(existentes)), len(der & set(existentes))
    if ni != nd:
        return nd > ni
    return len(audio) >= 3 and len(der) == 1 and len(izq) > 1


def organizar(cloud, albums, root, state, dry):
    """Devuelve la lista de acciones hechas: (origen, destino, artista, n_temas)."""
    hechos = state.setdefault("duplicados", {})
    acciones = []
    for path, files in albums:
        parts = [p for p in path[len(root):].split("/") if p]
        if len(parts) < 2 or path in hechos and hechos[path].get("completo"):
            continue
        lang, album = parts[0], parts[-1]
        folder_artist = parts[-2] if len(parts) >= 3 else ""
        # Solo álbumes sin carpeta de artista (idioma/álbum) o dentro de "Varios".
        if not (len(parts) == 2 or (len(parts) == 3 and norm(folder_artist) in VARIOS)):
            continue
        audio = [f for f in files if f.lower().endswith(AUDIO)]
        existentes = {norm(n): n for n, d in cloud.list(f"{root}/{lang}") if d and not n.startswith(("_", "."))}
        inv = orden_invertido(audio, existentes)
        grupos = {}
        for f in audio:
            a = artist_of(f, inv)
            if a:
                grupos.setdefault(norm(a), (a, []))[1].append(f)
        if not grupos:
            continue
        if inv:
            print(f"  orden «Tema - Artista» detectado en {path}")
        # Carpeta de artista con temas sueltos ("Queen/Artista - Tema"): ya está bien colocada.
        if len(parts) == 2 and len(grupos) == 1 and next(iter(grupos)) == norm(album):
            continue
        lang_path = f"{root}/{lang}"
        destinos = []
        for key, (a, fs) in grupos.items():
            carpeta = existentes.get(key, a)
            dest = f"{lang_path}/{carpeta}/{album.strip()}"
            if dest == path:
                continue
            copiados = 0
            if not dry and len(acciones) < MAX_COPIAS:
                for f in fs:
                    try:
                        copiados += bool(cloud.copy(f"{path}/{f}", f"{dest}/{f}"))
                    except Exception as e:
                        print("No se pudo copiar", f, e)
            destinos.append({"dest": dest, "artista": carpeta, "temas": len(fs), "nueva_carpeta": key not in existentes})
            acciones.append((path, dest, carpeta, copiados))
        if destinos and not dry:
            hechos[path] = {"destinos": destinos, "completo": True}
    return acciones


def informe(state):
    h = state.get("duplicados", {})
    md = ["# Duplicados (álbumes copiados a su carpeta de artista)", "",
          "El agente no mueve ni borra nada: copió los temas a la carpeta correcta.", ""]
    if not h:
        md.append("Nada por revisar.")
    for orig, v in sorted(h.items()):
        md.append(f"## {orig.rsplit('/', 1)[-1]}")
        md.append(f"- ❌ Mal colocado (original): `{orig}`")
        for d in v["destinos"]:
            nuevo = " (carpeta de artista creada)" if d.get("nueva_carpeta") else ""
            md.append(f"- ✅ Bien colocado: `{d['dest']}` — {d['temas']} temas{nuevo}")
        md.append("")
    return "\n".join(md).encode()
