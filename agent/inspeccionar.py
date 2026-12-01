"""Solo lectura: lista una carpeta, muestra un archivo de texto pequeño o busca por nombre. Imprime en el registro."""
import json
import sys

import clouds
from agent import load_configs

MAX = 400


def main():
    accion, arg = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    cfg = load_configs()[0]
    cloud = clouds.make(cfg)
    root = "/" + cfg.get("folder", "").strip("/") if cfg.get("folder") else ""
    ruta = f"{root}/{arg.strip('/')}" if arg.strip("/") else root
    if accion == "ls":
        for n, d in sorted(cloud.list(ruta))[:MAX]:
            print(("[D] " if d else "    ") + n + ("" if d else f"  ({cloud.size(f'{ruta}/{n}')} B)"))
    elif accion == "ver":
        t = cloud.get(ruta)
        print((t.decode("utf-8", "replace") if isinstance(t, bytes) else str(t))[:20000])
    elif accion == "buscar":
        q = arg.lower()
        def rec(p, depth=0):
            if depth > 5:
                return
            for n, d in cloud.list(p):
                if n.startswith("_"):
                    continue
                if q in n.lower():
                    print(f"{p}/{n}")
                if d:
                    rec(f"{p}/{n}", depth + 1)
        rec(root)
    else:
        print("acciones: ls | ver | buscar")


if __name__ == "__main__":
    main()
