"""IA gratuita para resolver dudas de datos entre fuentes (GitHub Models, sin clave nueva: usa el GITHUB_TOKEN
del workflow con permiso `models: read`). No busca en la web: solo elige entre los valores que ya dieron
las fuentes y únicamente si está seguro; si no, la duda queda para el usuario."""
import json
import os
import urllib.request

URL = "https://models.github.ai/inference/chat/completions"
MODELO = os.environ.get("IA_MODELO", "openai/gpt-4o-mini")
MAX_POR_CORRIDA = 15
CAMPOS = ("año", "sello", "generos")


def _preguntar(artista, album, campo, opciones, token):
    ops = "\n".join(f"- {f}: {v}" for f, v in opciones)
    msg = (
        f"Disco: «{album}» de {artista}.\nCampo: {campo}.\nLas fuentes dan valores distintos:\n{ops}\n\n"
        "Elige cuál corresponde a la EDICIÓN ORIGINAL del disco (año de la primera edición; sello de la primera "
        "edición; géneros principales). Solo si lo sabes con seguridad; no inventes. Responde SOLO JSON: "
        '{"valor": <copia exacta de uno de los valores o null>, "confianza": "alta"|"media"|"baja"}'
    )
    body = json.dumps({
        "model": MODELO, "temperature": 0, "max_tokens": 120,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": msg}],
    }).encode()
    req = urllib.request.Request(URL, body, {
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=40) as r:
        out = json.loads(r.read())
    return json.loads(out["choices"][0]["message"]["content"])


def respuestas(st, log=print):
    """Devuelve respuestas {id, accion:"manual", valor} para las dudas entre fuentes que la IA resuelve con confianza alta."""
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        return []
    visto = st.setdefault("ia_visto", {})
    res, n = [], 0
    for path, d in sorted((st.get("dudosos") or {}).items()):
        for c in d.get("campos", []):
            campo = c.get("campo")
            _id = f"{path}|{campo}"
            vals = [(f, v) for f, v in c.get("valores", [])]
            if campo not in CAMPOS or len({json.dumps(v, ensure_ascii=False) for _, v in vals}) < 2 or _id in visto:
                continue
            if n >= MAX_POR_CORRIDA:
                return res
            n += 1
            visto[_id] = "consultada"
            try:
                r = _preguntar(d.get("artista", ""), d.get("album", ""), campo, vals, token)
            except Exception as e:  # sin permiso, límite de uso o red: se reintenta en otra corrida
                visto.pop(_id, None)
                log("  IA no disponible:", str(e)[:120])
                return res
            v = r.get("valor")
            if r.get("confianza") == "alta" and any(json.dumps(v, ensure_ascii=False) == json.dumps(x, ensure_ascii=False) for _, x in vals):
                res.append({"id": _id, "accion": "manual", "valor": v})
                visto[_id] = "decidida"
                log(f"  IA decide {path} {campo} = {v}")
            else:
                log(f"  IA no está segura: {path} {campo} → queda en Dudas")
    return res
