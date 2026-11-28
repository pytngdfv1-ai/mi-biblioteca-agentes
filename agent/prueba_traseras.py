"""Prueba de fuentes de contraportadas. NO escribe nada en la nube: solo lee y deja un informe.
Toma N álbumes al azar (sin contraportada propia) y consulta cada fuente."""
import os
import random
import sys
import time

import agent as ag
import clouds
import sources as src

N = int(os.environ.get("N_ALBUMS") or 10)


def commons(artist, album):
    """Wikimedia Commons: busca archivos de portada trasera."""
    d = src._json("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "generator": "search", "gsrnamespace": 6, "gsrlimit": 5,
        "gsrsearch": f"{artist} {album} back cover", "prop": "imageinfo", "iiprop": "url", "format": "json"})
    out = []
    for p in ((d or {}).get("query") or {}).get("pages", {}).values():
        t = p.get("title", "")
        if src.similar(t, album) or src.norm(album) in src.norm(t):
            for ii in p.get("imageinfo", []):
                out.append(ii.get("url"))
    return out[:3]


def mercadolibre(artist, album):
    d = src._json("https://api.mercadolibre.com/sites/MLU/search", {"q": f"{artist} {album} vinilo", "limit": 5})
    out = []
    for r in (d or {}).get("results", []):
        if src.similar(r.get("title", ""), album) or src.norm(album) in src.norm(r.get("title", "")):
            out.append(r.get("thumbnail"))
    return [u for u in out if u][:3]


def main():
    cfg = ag.load_configs()[0]
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    albums = ag.scan(cloud, root)
    cand = [(p, f) for p, f in albums if not any(ag.BACK.match(x) for x in f)]
    random.shuffle(cand)
    cand = cand[:N]
    print(f"Álbumes en la nube: {len(albums)} · sin contraportada: {len(cand)} de la muestra\n")
    stats = {}
    rows = []

    def hit(name, ok):
        s = stats.setdefault(name, [0, 0])
        s[1] += 1
        s[0] += 1 if ok else 0

    for p, files in cand:
        artist, album = ag.names(p, root)
        album = ag.clean_album(album)
        row = {"album": f"{artist} – {album}"}
        t = time.time()
        try:
            mb = src.musicbrainz(artist, album)
        except Exception as e:
            mb = None
            row["mb_error"] = str(e)[:80]
        c = {}
        if mb:
            try:
                c = src.caa(mb.get("mbid"), mb.get("rgid"))
            except Exception:
                c = {}
        row["Cover Art Archive"] = c.get("back")
        hit("Cover Art Archive", bool(c.get("back")))
        try:
            d = src.discogs(artist, album)
        except Exception:
            d = None
        extra = (d or {}).get("extra") or []
        row["Discogs (imágenes extra)"] = extra[0] if extra else None
        hit("Discogs (imágenes extra)", bool(extra))
        for nombre, fn in (("Wikimedia Commons", commons), ("MercadoLibre", mercadolibre)):
            try:
                r = fn(artist, album)
            except Exception:
                r = []
            row[nombre] = r[0] if r else None
            hit(nombre, bool(r))
        row["seg"] = round(time.time() - t, 1)
        rows.append(row)
        print(f"- {row['album']}: " + " | ".join(f"{k}: {'SÍ' if row.get(k) else 'no'}" for k in
              ("Cover Art Archive", "Discogs (imágenes extra)", "Wikimedia Commons", "MercadoLibre")))

    out = ["# Prueba de fuentes de contraportadas", "", "| Fuente | Aciertos |", "|---|---|"]
    for k, (a, b) in stats.items():
        out.append(f"| {k} | {a} de {b} |")
    out += ["", "## Por álbum", ""]
    for r in rows:
        out.append(f"**{r['album']}** ({r['seg']} s)")
        for k in ("Cover Art Archive", "Discogs (imágenes extra)", "Wikimedia Commons", "MercadoLibre"):
            out.append(f"- {k}: {r.get(k) or 'no encontró'}")
        out.append("")
    txt = "\n".join(out)
    print("\n" + txt)
    sm = os.environ.get("GITHUB_STEP_SUMMARY")
    if sm:
        open(sm, "a", encoding="utf-8").write(txt)


if __name__ == "__main__":
    sys.exit(main())
