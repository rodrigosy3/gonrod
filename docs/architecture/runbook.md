# Runbook Operativo — gonrod

Guía de procedimientos verificables para restauración de respaldos, contingencia ante caídas de red/servidor y rotación segura de secretos en producción (`docker-compose.prod.yml`).

---

## 1. Restauración de Respaldo desde Google Drive y Verificación Post-Restauración

### 1.1 Prerrequisitos
- Acceso al servidor de producción en el directorio raíz del proyecto.
- Archivo `.env` vigente con `BACKUP_ENCRYPTION_PASSPHRASE`, `RCLONE_REMOTE_NAME`, `RCLONE_GDRIVE_FOLDER`, `POSTGRES_DB` y `POSTGRES_USER`.
- Servicio `postgres` activo y saludable.

### 1.2 Procedimiento paso a paso

1. **Listar respaldos cifrados disponibles en Google Drive:**
   ```bash
   rclone lsf --files-only --include "gonrod_backup_*.dump.enc" "${RCLONE_REMOTE_NAME:-gdrive}:${RCLONE_GDRIVE_FOLDER:-gonrod-backups}" | sort
   ```

2. **Detener el backend para evitar escrituras y bloqueos de sesiones activas en PostgreSQL:**
   ```bash
   docker compose -f docker-compose.prod.yml stop backend
   ```

3. **Ejecutar el script de restauración:**
   - Para restaurar la copia más reciente automáticamente:
     ```bash
     ./deploy/backup/restore.sh
     ```
   - Para restaurar una copia específica:
     ```bash
     ./deploy/backup/restore.sh gonrod_backup_YYYYMMDD_HHMMSS.dump.enc
     ```
   El script descarga el archivo `.dump.enc`, lo descifra en un directorio temporal `0700` sin exponer la clave en argumentos CLI, valida la integridad con `pg_restore --list` antes de tocar la base de datos y solicita escribir literalmente `RESTAURAR` para confirmar.

4. **Reiniciar el backend (ejecutará `alembic upgrade head` automáticamente si el respaldo corresponde a una revisión anterior) y verificar el stack:**
   ```bash
   docker compose -f docker-compose.prod.yml up -d backend
   docker compose -f docker-compose.prod.yml ps
   ```

### 1.3 Verificación obligatoria post-restauración

1. **Salud de la API y conexión a base de datos:**
   ```bash
   docker compose -f docker-compose.prod.yml exec -T backend \
     python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=5).read().decode())"
   ```
   Salida esperada: `{"status":"ok","db":"connected"}`.

2. **Conteo de órdenes y última fecha operativa (`business_date`):**
   ```bash
   docker compose -f docker-compose.prod.yml exec -T postgres \
     psql -U "${POSTGRES_USER:-gonrod}" -d "${POSTGRES_DB:-gonrod}" -c \
     "SELECT COUNT(*) AS total_orders, MAX(business_date) AS last_business_date FROM orders;"
   ```

3. **Cuadre monetario del último `business_date` con pagos activos:**
   ```bash
   docker compose -f docker-compose.prod.yml exec -T postgres \
     psql -U "${POSTGRES_USER:-gonrod}" -d "${POSTGRES_DB:-gonrod}" -c \
     "SELECT business_date, payment_method, COUNT(*) AS payments_count, SUM(amount) AS total_amount, SUM(change_via_yape) AS total_change_yape FROM payments WHERE status = 'ACTIVE' AND business_date = (SELECT MAX(business_date) FROM payments) GROUP BY business_date, payment_method ORDER BY payment_method;"
   ```

4. **Validación rápida en la PWA:** iniciar sesión con usuario `OWNER`, abrir **Caja diaria** y confirmar que los totales y la lista de pedidos coinciden con los valores consultados en SQL.

---

## 2. Contingencia ante Caída de Internet o Caída del VPS

### 2.1 Escenario A: Corte temporal de internet en el local (VPS operativo)
1. **Operación inmediata en la PWA (Windows / Android):**
   - La PWA mantiene el catálogo en caché local (`IndexedDB`) para seguir armando pedidos sin conexión.
   - Al confirmar un pedido sin red, el borrador se encola localmente con un `client_operation_id` UUID persistido.
   - Imprime la Comanda de Cocina y la Nota de Cliente si la impresora térmica local sigue operativa, o registra el folio temporal en libreta física como respaldo de cocina.
2. **Restablecimiento de internet:**
   - Al volver la conectividad, la PWA sincroniza los borradores pendientes enviando el mismo `client_operation_id` (idempotente en backend, evitando pedidos duplicados).
   - Verifica en **Pedidos en vivo** que no queden borradores con error y confirma el cuadre de efectivo y Yape del turno en **Caja diaria**.

### 2.2 Escenario B: Caída prolongada del VPS Oracle Cloud
1. **Diagnóstico inicial en el VPS (si responde SSH):**
   ```bash
   docker compose -f docker-compose.prod.yml ps
   docker compose -f docker-compose.prod.yml logs --tail=100 backend frontend postgres
   ```
   Si algún contenedor está en estado `unhealthy` o detenido, reinícialo con:
   ```bash
   docker compose -f docker-compose.prod.yml up -d
   ```
2. **Operación manual durante indisponibilidad total:**
   - Registrar ventas temporalmente en libreta física indicando: hora, modalidad (`Salón`/`Para llevar`/`Recojo`), detalle de pizzas/bebidas, método de pago (`Efectivo`/`Yape`), vuelto por Yape si aplica y egresos de caja.
   - Si el VPS quedó irrecuperable, aprovisiona una nueva instancia con Docker + `rclone`, clona el repositorio, configura `.env`, levanta únicamente `postgres` (`docker compose -f docker-compose.prod.yml up -d postgres`) y ejecuta el procedimiento de la Sección 1 (`./deploy/backup/restore.sh`).
3. **Regularización posterior:**
   - Una vez restablecido el servicio, regulariza los pedidos y egresos anotados manualmente en el `business_date` correspondiente y verifica el stock físico de masas, cajas y queso mediante reconciliación en **Inventario**.

---

## 3. Procedimiento Seguro de Rotación de Secretos

> **Regla general:** Nunca imprimas secretos en terminal ni los incluyas en commits. Edita `.env` directamente en el servidor con permisos `chmod 600 .env`.

### 3.1 Rotación de `JWT_SECRET_KEY` y revocación masiva de sesiones
1. Genera una nueva clave aleatoria de al menos 32 bytes (64 caracteres hex):
   ```bash
   openssl rand -hex 32
   ```
2. Actualiza `JWT_SECRET_KEY` en `.env`.
3. Revoca todos los `refresh_tokens` vigentes en PostgreSQL para forzar reautenticación inmediata en todos los dispositivos:
   ```bash
   docker compose -f docker-compose.prod.yml exec -T postgres \
     psql -U "${POSTGRES_USER:-gonrod}" -d "${POSTGRES_DB:-gonrod}" -c \
     "UPDATE refresh_tokens SET revoked_at = NOW() WHERE revoked_at IS NULL;"
   ```
4. Reinicia el backend (esto limpia también el almacén en memoria de tickets efímeros `/ws`):
   ```bash
   docker compose -f docker-compose.prod.yml up -d --force-recreate backend
   ```

### 3.2 Emergencia o rotación de tokens PAT MCP (`gonrod-mcp`)
- **Corte inmediato (*kill switch*):** desde la PWA (`OWNER`) en **Ajustes -> Tokens MCP**, desactiva **Habilitar servidor MCP**. Todas las peticiones a `/mcp` responderán `503 MCP_DISABLED` de inmediato.
- **Revocación puntual o masiva:** revoca los tokens comprometidos desde **Ajustes -> Tokens MCP** (o en emergencia vía SQL: `UPDATE mcp_api_tokens SET revoked_at = NOW() WHERE revoked_at IS NULL;`), emite nuevos PATs y actualiza los clientes MCP autorizados antes de reactivar el interruptor global.

### 3.3 Rotación de `TELEGRAM_BOT_TOKEN` y `DECOLECTA_API_TOKEN`
1. **Telegram:** revoca/regenera el token en `@BotFather`, reemplaza `TELEGRAM_BOT_TOKEN` en `.env` y recrea el backend:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --force-recreate backend
   ```
   Valida enviando un resumen manual desde la PWA o revisando los logs del contenedor `backend`.
2. **Decolecta:** genera el nuevo token en el panel de Decolecta, actualiza `DECOLECTA_API_TOKEN` en `.env` y recrea `backend`. Valida consultando un DNI/RUC de prueba en el POS.

### 3.4 Rotación de contraseña de PostgreSQL (`POSTGRES_PASSWORD`)
1. Genera una nueva contraseña fuerte y detén temporalmente el backend:
   ```bash
   docker compose -f docker-compose.prod.yml stop backend
   ```
2. Actualiza la contraseña del rol dentro de PostgreSQL (evitando exponerla en el historial de shell mediante prompt interactivo de `psql`):
   ```bash
   docker compose -f docker-compose.prod.yml exec postgres \
     psql -U "${POSTGRES_USER:-gonrod}" -d "${POSTGRES_DB:-gonrod}" -c "\password ${POSTGRES_USER:-gonrod}"
   ```
3. Actualiza `POSTGRES_PASSWORD` (y `DATABASE_URL` si la defines manualmente) en `.env`.
4. Recrea el backend y verifica salud:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --force-recreate backend
   docker compose -f docker-compose.prod.yml exec -T backend \
     python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=5).read().decode())"
   ```

### 3.5 Rotación de `BACKUP_ENCRYPTION_PASSPHRASE`
1. Genera una nueva frase de paso fuerte y guárdala en tu gestor de contraseñas seguro (conserva la clave anterior etiquetada con su fecha de vigencia mientras existan respaldos antiguos en Google Drive).
2. Actualiza `BACKUP_ENCRYPTION_PASSPHRASE` en `.env`.
3. Ejecuta inmediatamente un respaldo manual para verificar cifrado y subida con la nueva clave:
   ```bash
   ./deploy/backup/backup.sh
   ```
4. Una vez completadas 10 ejecuciones exitosas con la nueva clave, todos los respaldos cifrados con la clave anterior habrán sido rotados y eliminados automáticamente.
