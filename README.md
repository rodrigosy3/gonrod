# gonrod — Sistema POS, Gestión Operativa y Servidor MCP

Monolito modular para operación diaria de pizzería artesanal con PWA instalable (Windows y Android), sincronización en tiempo real por WebSockets, impresión térmica de 58 mm mediante CSS `@media print`, reportes automáticos salientes por Telegram y servidor MCP (`gonrod-mcp`) integrado en `/mcp`.

## Arquitectura y Stack

- **Backend:** Python 3.12+, FastAPI, FastMCP, SQLAlchemy 2 (asyncpg), Alembic, WebSockets nativos autenticados por ticket efímero y *scheduler* en memoria (`uvicorn --workers 1`, ver `docs/adr/001-modular-monolith-single-worker.md`).
- **Base de datos:** PostgreSQL 16.
- **Frontend PWA:** React 19, TypeScript, Vite 8, Tailwind CSS v4, `vite-plugin-pwa`, IndexedDB para borradores offline e impresión térmica 58 mm por CSS.
- **Infraestructura:** Docker Compose, Caddy 2 (TLS automático Let's Encrypt, proxy `/api/*`, `/ws*`, `/mcp*` y estáticos PWA empaquetados sin volúmenes compartidos) y respaldos cifrados AES-256 hacia Google Drive con `rclone` (retención rotativa de 10 copias).

---

## Requisitos Previos

- **Ejecución contenerizada (recomendada):** Docker Engine 24+ y Docker Compose v2.
- **Desarrollo nativo sin Docker (opcional):** Python 3.12+, Node.js 22 LTS (`>= 22.12`) y PostgreSQL 16.
- **Producción (Oracle Cloud Free Tier):** VPS Ubuntu/Debian con Docker, `rclone`, `openssl` y puertos `80`/`443` abiertos en Security Lists y firewall del SO.

---

## Arranque Local con Docker Compose

1. Copia la plantilla de variables de entorno y completa los valores locales:
   ```bash
   cp .env.example .env
   ```
   Asegúrate de definir al menos `POSTGRES_PASSWORD`, `JWT_SECRET_KEY` (mínimo 32 bytes aleatorios) y las credenciales iniciales de `BOOTSTRAP_OWNER_*`.

2. Construye y levanta PostgreSQL, backend (ejecuta migraciones Alembic automáticamente antes de Uvicorn) y frontend (Caddy + PWA):
   ```bash
   docker compose up --build -d
   ```

3. Verifica estado y salud del stack:
   ```bash
   docker compose ps
   curl http://127.0.0.1:8080/api/v1/health
   ```
   - PWA y proxy unificado: `http://127.0.0.1:8080`
   - Backend directo (solo loopback): `http://127.0.0.1:8000`
   - PostgreSQL (solo loopback para desarrollo/QA): `127.0.0.1:5432`

4. Para detener los contenedores conservando los datos locales:
   ```bash
   docker compose down
   ```

---

## Migraciones y Pruebas

### Backend (Python 3.12)
```bash
pip install "./backend[dev]"
ruff check backend tests migrations
alembic -c backend/alembic.ini upgrade head
pytest tests/unit
```

### Frontend PWA (Node 22 LTS)
```bash
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run typecheck:tests
npm --prefix frontend run build
npm --prefix frontend test
```

### Validación de Infraestructura
```bash
docker compose --env-file .env.example config --quiet
docker compose -f docker-compose.prod.yml --env-file .env.example config --quiet
```

---

## Despliegue en Oracle Cloud Free Tier (DuckDNS + Caddy HTTPS)

1. **DNS (DuckDNS o dominio propio):**
   - Crea un subdominio (por ejemplo `tu-local.duckdns.org`) apuntando a la IP pública estática de la instancia Oracle Cloud.
   - Abre únicamente los puertos TCP `80`, `443` y UDP `443` en la *Ingress Rule* de Oracle Cloud y en el firewall local (`ufw`/`iptables`). No expongas los puertos `5432` ni `8000`.

2. **Configuración de `.env` en el servidor:**
   - Copia `.env.example` a `.env` con permisos estrictos (`chmod 600 .env`).
   - Ajusta obligatoriamente:
     - `APP_ENV=production`
     - `APP_DOMAIN=tu-local.duckdns.org`
     - `APP_CORS_ORIGINS=["https://tu-local.duckdns.org"]`
     - `REFRESH_COOKIE_SECURE=true`
     - Secretos fuertes en `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `BOOTSTRAP_OWNER_PASSWORD` y `BACKUP_ENCRYPTION_PASSPHRASE`.
     - Tokens opcionales de `DECOLECTA_API_TOKEN` y `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`.

3. **Construcción y despliegue:**
   ```bash
   docker compose -f docker-compose.prod.yml up --build -d
   docker compose -f docker-compose.prod.yml ps
   ```
   Caddy obtendrá y renovará automáticamente el certificado TLS de Let's Encrypt para `APP_DOMAIN`.

   > **Nota sobre `--workers 1`:** `Dockerfile.backend` fija `--workers 1` en Uvicorn. No incrementes el número de workers mientras el hub WebSocket, los tickets efímeros `/ws` y el *scheduler* operen en memoria (`docs/adr/001-modular-monolith-single-worker.md`).

4. **Respaldos nocturnos cifrados a Google Drive (`rclone`):**
   - Configura el remoto `gdrive` ejecutando `rclone config` en el servidor.
   - Da permisos de ejecución a los scripts:
     ```bash
     chmod +x deploy/backup/backup.sh deploy/backup/restore.sh
     ```
   - Programa la ejecución nocturna en `crontab -e` (ejemplo diario a las 03:30 hora del servidor):
     ```cron
     30 3 * * * /ruta/al/repo/deploy/backup/backup.sh >> /var/log/gonrod-backup.log 2>&1
     ```

---

## Conexión de un Cliente MCP a `gonrod-mcp`

1. Inicia sesión en la PWA como `OWNER` (o `ADMIN` para emitir un token propio).
2. Ve a **Ajustes -> Tokens MCP**, verifica que el interruptor global de MCP esté activo y genera un nuevo *Personal Access Token* (`gonrod_pat_...`). Copia el valor en ese instante (se muestra una sola vez).
3. Configura tu cliente MCP compatible con Streamable HTTP / SSE apuntando a:
   - **URL:** `https://<tu-dominio>/mcp`
   - **Encabezado HTTP:** `Authorization: Bearer gonrod_pat_<tu_token>`
4. Las operaciones de consulta responden de forma directa según el rol RBAC del token; las operaciones de escritura solicitan confirmación explícita en el chat (vía `elicitation` o flujo `prepare_* -> confirm_action` con *cooldown* de seguridad).

---

## Documentación Relacionada

- Estado del proyecto: `docs/STATE.md`
- Runbook de contingencia, restauración y rotación de secretos: `docs/architecture/runbook.md`
- Decisiones de arquitectura (ADRs): `docs/adr/`
