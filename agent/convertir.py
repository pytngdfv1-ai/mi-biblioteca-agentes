"""Convierte audio pesado a FLAC normal para ahorrar espacio.
 - FLAC de alta resolución (más de 16 bits o más de 48 kHz) -> FLAC 16 bits (44,1 o 48 kHz).
 - WAV -> FLAC (sin pérdida; si además es de alta resolución, igual que arriba).
 No toca M4A/MP4/AAC/MP3/OGG/OPUS (ya están comprimidos con pérdida: pasarlos a FLAC los haría crecer).
Por defecto SOLO PRUEBA: lista candidatos y ahorro estimado en _agente/convertir.json. Con --real convierte
hasta --max archivos: sube el nuevo, comprueba duración y tamaño, y recién entonces reemplaza el original.
Uso: python convertir.py [--real] [--max 30]"""
import datetime as dt
import json
import os
import struct
import subprocess
import sys
import tempfile
import time

import agent
import clouds

AG = "_agente"
TOPE_SEG = 100 * 60   # tiempo máximo por corrida


def _json(cloud, p, defecto):
    try:
        return json.loads(cloud.get(p)) if cloud.exists(p) else defecto
    except Exception:
        return defecto


def info_flac(h):
    """(rate, bits, canales) desde STREAMINFO, o None."""
    if len(h) < 42 or h[:4] != b"fLaC":
        return None
    v = int.from_bytes(h[18:26], "big")
    return v >> 44, ((v >> 36) & 31) + 1, ((v >> 41) & 7) + 1


def info_wav(h):
    if len(h) < 36 or h[:4] != b"RIFF" or h[8:12] != b"WAVE" or h[12:16] != b"fmt ":
        return None
    ch, rate = struct.unpack("<HI", h[22:28])
    bits = struct.unpack("<H", h[34:36])[0]
    return rate, bits, ch


def objetivo(rate, bits):
    """(rate, bits) de salida: 16 bits y como máximo 48 kHz."""
    if rate % 44100 == 0:
        r = 44100 if rate > 48000 else rate
    elif rate % 48000 == 0:
        r = 48000
    else:
        r = min(rate, 48000)
    return r, min(bits, 16)


def es_candidato(ext, rate, bits):
    return ext == ".wav" or bits > 16 or rate > 48000


def ahorro(ext, size, rate, bits):
    r, b = objetivo(rate, bits)
    nuevo = size * (b / bits) * (r / rate) * (0.6 if ext == ".wav" else 1.0)
    return max(0, int(size - nuevo))


def _dur(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=120).stdout.strip()
        return float(out)
    except Exception:
        return None


def _ffmpeg(src, dst, rate, bits, soxr=True, video=True):
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", src, "-map", "0:a:0"]
    if video:
        cmd += ["-map", "0:v?", "-c:v", "copy"]
    cmd += ["-map_metadata", "0", "-c:a", "flac", "-compression_level", "8"]
    if bits > 16:
        cmd += ["-sample_fmt", "s16"]
    af = f"aresample={rate}" + (":resampler=soxr:dither_method=triangular" if soxr else "")
    cmd += ["-af", af, dst]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    return r.returncode == 0 and os.path.exists(dst), r.stderr[-300:]


def convertir(cloud, p, ext, rate, bits):
    """Convierte un archivo de la nube. Devuelve (ruta_nueva, MB_antes, MB_despues) o lanza/None si no conviene."""
    r, b = objetivo(rate, bits)
    stem = p[: -len(ext)]
    nuevo = stem + ".flac"
    if ext == ".wav" and cloud.exists(nuevo):
        print("   ya existe", nuevo.rsplit("/", 1)[-1], "- se omite")
        return None
    tmp = tempfile.mkdtemp()
    src, dst = os.path.join(tmp, "in" + ext), os.path.join(tmp, "out.flac")
    with open(src, "wb") as f:
        f.write(cloud.get(p))
    ok, err = _ffmpeg(src, dst, r, bits)
    if not ok:
        ok, err = _ffmpeg(src, dst, r, bits, soxr=False)
    if not ok:
        ok, err = _ffmpeg(src, dst, r, bits, soxr=False, video=False)
    if not ok:
        print("   ffmpeg falló:", err)
        return None
    d_in, d_out = _dur(src), _dur(dst)
    s_in, s_out = os.path.getsize(src), os.path.getsize(dst)
    if not d_in or not d_out or abs(d_in - d_out) > 1.0:
        print(f"   duración distinta ({d_in} vs {d_out}): se omite")
        return None
    if s_out >= s_in * 0.85:
        print("   no ahorra lo suficiente: se omite")
        return None
    tmpn = stem + ".__conv.flac"
    if not cloud.put(tmpn, open(dst, "rb").read(), "audio/flac", overwrite=True) or cloud.size(tmpn) != s_out:
        print("   la subida no se verificó: se omite")
        cloud.delete(tmpn)
        return None
    if ext == ".flac":
        orig = stem + ".__orig.flac"
        if not cloud.move(p, orig):
            cloud.delete(tmpn)
            return None
        if not cloud.move(tmpn, p):
            cloud.move(orig, p)      # vuelve el original
            cloud.delete(tmpn)
            return None
        cloud.delete(orig)
        final = p
    else:
        if not cloud.move(tmpn, nuevo):
            cloud.delete(tmpn)
            return None
        cloud.delete(p)
        final = nuevo
    return final, round(s_in / 1e6, 1), round(s_out / 1e6, 1)


def _una(cfg, real, maxn):
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    sp = f"{AG}/convertir.json"
    st = _json(cloud, sp, {})
    ok_set = set(st.get("ok") or [])
    hist = st.get("historial") or []
    t0 = time.time()
    cands, revisados = [], 0
    for ruta, files in agent.scan(cloud, root):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext not in (".flac", ".wav"):
                continue
            p = f"{ruta}/{f}"
            if p in ok_set:
                continue
            if time.time() - t0 > TOPE_SEG:
                break
            revisados += 1
            try:
                h = cloud.head(p, 128)
                inf = info_flac(h) if ext == ".flac" else info_wav(h)
                if not inf or inf[1] < 8:
                    ok_set.add(p)
                    continue
                rate, bits, _ = inf
                if not es_candidato(ext, rate, bits):
                    ok_set.add(p)
                    continue
                size = cloud.size(p) or 0
                cands.append({"ruta": p, "ext": ext, "rate": rate, "bits": bits, "mb": round(size / 1e6, 1),
                              "ahorro_mb": round(ahorro(ext, size, rate, bits) / 1e6, 1)})
            except Exception as e:
                print("  no se pudo leer", p, e)
    cands.sort(key=lambda c: -c["ahorro_mb"])
    total = sum(c["ahorro_mb"] for c in cands)
    print(f"Revisados {revisados} · candidatos {len(cands)} · ahorro estimado {total / 1000:.1f} GB")
    hechos = []
    if real:
        for c in cands:
            if len(hechos) >= maxn or time.time() - t0 > TOPE_SEG:
                break
            print(f"Convirtiendo {c['ruta'].rsplit('/', 1)[-1]} ({c['bits']} bits, {c['rate']} Hz, {c['mb']} MB)")
            try:
                res = convertir(cloud, c["ruta"], c["ext"], c["rate"], c["bits"])
            except Exception as e:
                print("   error:", e)
                res = None
            if res:
                final, antes, despues = res
                hechos.append({"ruta": final, "antes_mb": antes, "despues_mb": despues,
                               "fecha": dt.datetime.utcnow().strftime("%Y-%m-%d")})
                print(f"   {antes} MB -> {despues} MB")
        cands = [c for c in cands if c["ruta"] not in {h["ruta"] for h in hechos}]
    out = {"actualizado": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z", "modo": "real" if real else "prueba",
           "candidatos": cands[:150], "n_candidatos": len(cands), "ahorro_estimado_mb": round(sum(c["ahorro_mb"] for c in cands), 1),
           "historial": (hechos + hist)[:200], "ok": sorted(ok_set)[-20000:]}
    cloud.put(sp, json.dumps(out, ensure_ascii=False).encode(), "application/json", overwrite=True)
    print(f"Convertidos en esta corrida: {len(hechos)} · ahorrado {sum(h['antes_mb'] - h['despues_mb'] for h in hechos):.1f} MB")


def main():
    real = "--real" in sys.argv
    maxn = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 30
    for cfg in agent.load_configs():
        print("== Nube:", cfg["name"], "(REAL)" if real else "(prueba)")
        try:
            _una(cfg, real, maxn)
        except Exception as e:
            print("Falló la nube", cfg["name"], e)


if __name__ == "__main__":
    main()
