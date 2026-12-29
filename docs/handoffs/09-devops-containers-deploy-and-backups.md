# Handoff 09 — DevOps: Contenedores (`--workers 1`), Caddy HTTPS, Backups Cifrados a Google Drive, CI y Runbook

- **Rol asignado:** `devops` (`.agents/roles/devops.md`)
- **Dependencias previas:** Manifiestos y puntos de entrada reales creados en `docs/handoffs/01-backend-core-auth-and-store.md` (`backend/pyproject.toml`, `backend/app/main.py`) y `docs/handoffs/06-frontend-foundation-auth-and-shell.md` (`frontend/package.json`)
- **ADRs aplicables:** `docs/adr/001-modular-monolith-single-worker.md`, `docs/adr/002-tri-channel-auth-rbac-and-audit.md`

## 1. Objetivo y Alcance
Empaquetar el monolito modular y la PWA para ejecución local reproducible y despliegue en VPS Oracle Cloud Free Tier (costo S/ 0), configurar Caddy como *reverse proxy* con TLS automático, ruteo WebSocket/MCP y servicio de estáticos PWA, automatizar los respaldos nocturnos cifrados hacia Google Drive con retención rotativa de 10 copias, y redactar `README.md` y `docs/architecture/runbook.md` respetando estrictamente las fronteras de archivos y compuertas de autorización de `.agents/roles/devops.md`.

### Archivos dentro de alcance (estrictamente dentro de `write` de `devops.md`)
- `.dockerignore`
- `.env.example` (secciones `INFRA_CADDY`, `POSTGRES_DOCKER`, `BACKUP_RCLONE`)
- `Dockerfile.backend`
- `Dockerfile.frontend`
- `docker-compose.yml` (desarrollo/validación local)
- `docker-compose.prod.yml` (VPS Oracle Cloud, sujeto a compuerta de endurecimiento)
- `deploy/caddy/Caddyfile`
- `deploy/backup/backup.sh` y `deploy/backup/restore.sh`
- `.github/workflows/ci.yml` *(crear únicamente tras autorización explícita del usuario según `devops.md` Sec. 4)*
- `README.md`
- `docs/architecture/runbook.md`

> **Frontera dura (`devops.md` Sec. 3):** Prohibido crear o modificar archivos dentro de `backend/`, `frontend/`, `migrations/` o `docs/adr/`, y prohibido ejecutar conexiones SSH, `docker push` o despliegues reales a servidor sin confirmación paso a paso del usuario.

---

## 2. Compuertas Obligatorias de Autorización (`devops.md` Sec. 4)

Al iniciar la sesión de este *handoff*, tras inspeccionar `backend/pyproject.toml` y `frontend/package.json`, el agente `devops` debe:
1. Generar la base local con `.dockerignore` obligatorio (excluyendo `.env`, `.env.*` salvo `.env.example`, `.git`, `node_modules`, `.venv`, `__pycache__`, `dist`).
2. **Preguntar explícitamente al usuario** antes de aplicar las tres optimizaciones bajo compuerta:
   - **Compuerta 1 (Endurecimiento de Producción):** Autorización para estructurar *multi-stage builds* ligeros y ejecución bajo usuario `non-root` en `Dockerfile.backend` / `Dockerfile.frontend` para Oracle Cloud.
   - **Compuerta 2 (Observabilidad):** Autorización para añadir directivas `HEALTHCHECK` apuntando a `GET /api/v1/health` y configuración de rotación de logs JSON por `stdout`/`stderr` en `docker-compose.prod.yml`.
   - **Compuerta 3 (CI en GitHub Actions):** Autorización para generar `.github/workflows/ci.yml` (ejecutando linter Python `ruff`, `pytest` y `npm run build` en *Pull Requests* hacia `dev`, sin despliegue automático a producción).

---

## 3. Especificaciones Técnicas de Infraestructura

### 3.1 Backend (`Dockerfile.backend` y restricción `--workers 1`)
- Comando de arranque obligatorio:
  `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers`
- Incluir comentario explícito en `Dockerfile.backend` y `docker-compose*.yml` advirtiendo que `--workers` **debe permanecer en `1`** mientras el hub WebSocket, el almacén `ws_tickets` y el *scheduler* operen en memoria (`ADR-001`).
- Separar o secuenciar limpiamente `alembic -c backend/alembic.ini upgrade head` antes de levantar Uvicorn una vez que PostgreSQL esté `healthy`.

### 3.2 Reverse Proxy y Estáticos PWA (`deploy/caddy/Caddyfile`)
- Dominio parametrizado por variable de entorno `{$APP_DOMAIN:localhost}` (compatible con dominio propio o subdominio DuckDNS con Let's Encrypt automático).
- Reglas de ruteo obligatorias:
  1. `/api/*` -> `reverse_proxy backend:8000`
  2. `/ws*` -> `reverse_proxy backend:8000` (en los logs de acceso de Caddy, omitir o sanitizar `query` y encabezados `Authorization` / `Cookie` para no persistir tickets ni credenciales en disco).
  3. `/mcp*` -> `reverse_proxy backend:8000 { flush_interval -1 }` (indispensable para no amortiguar el streaming SSE / Streamable HTTP de `gonrod-mcp`).
  4. Resto de rutas -> servir estáticos compilados de la PWA (`root * /srv/pwa`, `try_files {path} /index.html`, caché inmutable en `/assets/*` y `Cache-Control: no-cache` en `index.html`, `sw.js` y `manifest.webmanifest` para actualización inmediata de la PWA).
- Encabezados de seguridad HTTP: `Strict-Transport-Security`, `X-Content-Type-Options nosniff`, `X-Frame-Options DENY`, `Referrer-Policy strict-origin-when-cross-origin`.

### 3.3 Respaldos Cifrados y Rotación de 10 Copias (`deploy/backup/`)
- **`deploy/backup/backup.sh` (`set -euo pipefail`):**
  1. Ejecuta `pg_dump -Fc --no-owner --no-acl` desde PostgreSQL generando archivo con marca temporal UTC/Lima `gonrod_backup_YYYYMMDD_HHMMSS.dump`.
  2. Comprime/cifra simétricamente con AES-256 usando `BACKUP_ENCRYPTION_PASSPHRASE` (vía `gpg --batch --yes --passphrase-fd ... --symmetric --cipher-algo AES256` o `openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt`) sin pasar jamás la clave en argumentos visibles de `ps`.
  3. Sube el archivo `.enc`/`.gpg` a la ruta remota configurada en `rclone` (`${RCLONE_REMOTE_NAME}:${RCLONE_GDRIVE_FOLDER}`).
  4. Lista los respaldos existentes en esa carpeta remota ordenados cronológicamente y elimina únicamente los más antiguos que excedan las **10 copias más recientes** (solo después de confirmar código de salida `0` en la subida actual).
  5. Limpia archivos temporales locales con `trap` al salir.
- **`deploy/backup/restore.sh` (`set -euo pipefail`):**
  - Descarga un respaldo específico (o el más reciente) vía `rclone`, descifra con `BACKUP_ENCRYPTION_PASSPHRASE`, verifica integridad del archivo con `pg_restore --list` antes de tocar la base destino y ejecuta `pg_restore --clean --if-exists` exigiendo confirmación interactiva explícita si se invoca manualmente.

### 3.4 Documentación Operativa (`README.md` y `docs/architecture/runbook.md`)
- **`README.md`:** Requisitos previos, copia de `.env.example` a `.env`, arranque local con Docker Compose, ejecución de migraciones y pruebas, configuración de DuckDNS/Caddy en Oracle Cloud Free Tier y conexión de un cliente IA a `gonrod-mcp` mediante PAT. (Cero rutas absolutas locales y cero nombres de modelos de agente).
- **`docs/architecture/runbook.md`:**
  1. Procedimiento paso a paso y comandos verificables para restaurar un backup desde Google Drive y validar integridad post-restauración (conteo de órdenes, cuadre del último `business_date` y `/api/v1/health`).
  2. Contingencia ante caída de internet en el local o caída del VPS Oracle Cloud (operación temporal, uso de borradores IndexedDB y regularización posterior).
  3. Procedimiento seguro de rotación de secretos (`JWT_SECRET_KEY`, revocación masiva de `refresh_tokens`, rotación/kill switch de PATs MCP, `TELEGRAM_BOT_TOKEN`, `DECOLECTA_API_TOKEN`, contraseña de PostgreSQL y `BACKUP_ENCRYPTION_PASSPHRASE`).

## 4. Criterios de Aceptación Verificables (Checklist QA)
- [ ] `docker compose config` valida sin errores ni advertencias de variables huérfanas usando `.env.example`.
- [ ] Ningún archivo creado por `devops` contiene credenciales reales ni modifica `backend/`, `frontend/` o `migrations/`.
- [ ] `Dockerfile.backend` fija `--workers 1` y `Caddyfile` configura `flush_interval -1` en `/mcp` y ocultamiento de credenciales en logs.
- [ ] `backup.sh` conserva exactamente las últimas 10 copias cifradas y `restore.sh` verifica el archivo con `pg_restore --list` antes de restaurar.
