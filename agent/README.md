# Agente de la nube (gratis)
Corre cada día en GitHub Actions (`.github/workflows/agent.yml`) y también a mano.
Por cada álbum (`Artista/Álbum/audio`): completa metadatos (`album.json`), descarga `Portada` y `Contraportada`
si faltan y deja en `_agente/pendientes.md` los enlaces que no pudo descargar. Nunca sobrescribe; solo borra carpetas totalmente vacías. Los originales mal ubicados ya copiados (verificados) quedan en `_agente/mal_ubicados.json` y se borran desde la app.
También escribe `_agente/informe.md` y `_agente/estado.json`.

Secrets del repo: `KOOFR_EMAIL`, `KOOFR_APP_PASSWORD`, `KOOFR_FOLDER` (opcional, por defecto `Música`), `DISCOGS_TOKEN` (opcional).
Varias nubes: secret `CLOUDS` con una lista JSON, p. ej.
`[{"name":"koofr","type":"webdav","url":"https://app.koofr.net/dav/Koofr","user":"...","password":"...","folder":"Música"}]`.
Para sumar otro tipo de nube: nueva clase en `clouds.py`.

## Completar datos (v1.90)
`sources.completar` junta año / sello / géneros de Wikipedia (es/en), TheAudioDB, MusicBrainz, iTunes y Deezer.
Escribe un dato si 2 fuentes coinciden o si solo lo tiene una fuente fiable (Wikipedia / MusicBrainz);
lo demás queda en `_agente/dudosos.md`. Reintenta cada 7 días (hasta 8 veces) por álbum.
Para carpetas `Idioma/Álbum` sin carpeta de artista, el artista se deduce (nombres de archivo o MusicBrainz) solo para buscar.
Las carpetas de temas sueltos no cuentan como pendientes de año/sello/géneros/portada.
