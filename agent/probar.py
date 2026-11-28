"""Prueba una fuente por una: python probar.py "AC/DC" "Back in Black" -> muestra qué devuelve cada fuente."""
import json
import sys

import sources as s

artist, album = sys.argv[1], sys.argv[2]
print(f"== {artist} – {album} ==")
fns = [("Wikipedia es", lambda a, b: s.wikipedia_meta(a, b, "es")), ("TheAudioDB", s.theaudiodb_meta),
       ("Wikipedia en", lambda a, b: s.wikipedia_meta(a, b, "en")), ("MusicBrainz(mb_meta)", s.mb_meta),
       ("MusicBrainz(release)", lambda a, b: s.musicbrainz(a, b)), ("iTunes", s.itunes_meta), ("Deezer", s.deezer_meta)]
for n, f in fns:
    try:
        r = f(artist, album)
        print(f"- {n}:", json.dumps({k: r.get(k) for k in ("año", "sello", "generos", "fuente")}, ensure_ascii=False) if r else "NADA")
    except Exception as e:
        print(f"- {n}: ERROR {type(e).__name__}: {e}")
d = []
print("completar ->", json.dumps(s.completar(artist, album, (), d), ensure_ascii=False), "| dudosos:", json.dumps(d, ensure_ascii=False))
