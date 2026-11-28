# Mi Biblioteca · Agentes

Repo privado con todos los agentes de la nube (GitHub Actions + tu nube Koofr). La app (APK) los maneja desde
Ajustes → Centro de agentes: deja un pedido en `_agente/orden.json` y el orquestador lo toma en la próxima
revisión (cada 3 h) o al instante con token.

- `agent/` – código (ver `agent/README.md`).
- `.github/workflows/agent.yml` – corrida diaria (03:17 y 15:17 Uruguay hasta el 3-dic-2026), revisión de pedidos cada 3 h y ejecución manual.
- `probar.yml`, `prueba-traseras.yml` – pruebas de fuentes y contraportadas.

Secrets (Settings → Secrets → Actions): `KOOFR_EMAIL`, `KOOFR_APP_PASSWORD`, `KOOFR_FOLDER`, `DISCOGS_TOKEN`, `CLOUDS`.
El agente 3D sigue en `mi-biblioteca-3d`.
