"""Reconoce por el nombre del archivo si una imagen es el frente o la trasera de un disco, en español e inglés
(portada, carátula, frente, frontal, delantera, tapa · contraportada, contratapa, trasera, back, rear, reverso…).
También cuenta la clasificación que hace el usuario en Casete/Vinilo/CD (roles.json)."""
import json
import re
import unicodedata

_FRENTE = {"cover", "folder", "front", "frontcover", "coverfront", "album", "albumart", "albumartsmall", "albumartlarge",
           "artwork", "portada", "caratula", "caratulafrontal", "caratuladelantera", "portadafrontal", "portadadelantera",
           "frente", "frontal", "delantera", "tapa", "tapafrontal", "tapadelantera", "folderjpg", "front1", "cd1front"}
_TRASERA = {"back", "backcover", "coverback", "contraportada", "contratapa", "contra", "trasera", "traseras",
            "caratulatrasera", "portadatrasera", "tapatrasera", "rear", "rearcover", "reverso", "dorso", "atras", "detras",
            "contracaratula", "back1", "cd1back", "contraportadacd"}


def _clave(nombre):
    base = nombre.rsplit(".", 1)[0] if "." in nombre else nombre
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]", "", base)
    base = re.sub(r"(hd|small|large|grande|chica|thumb|min|\d+)$", "", base)   # «Portada HD», «Back 2», «cover1»
    return base


def es_frente(nombre):
    return _clave(nombre) in _FRENTE


def es_trasera(nombre):
    return _clave(nombre) in _TRASERA


class _M:
    """Compatible con re.Pattern.match(nombre)."""
    def __init__(self, fn):
        self.fn = fn

    def match(self, nombre):
        return self.fn(nombre) and nombre.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))


FRONT = _M(es_frente)
BACK = _M(es_trasera)


def trasera_por_roles(cloud, path):
    """True si el usuario marcó alguna imagen de Casete/Vinilo/CD como «Contraportada»."""
    for c in ("Casete", "Vinilo", "CD"):
        try:
            t = f"{path}/{c}/roles.json"
            if cloud.exists(t) and "Contraportada" in json.loads(cloud.get(t)).values():
                return True
        except Exception:
            pass
    return False
