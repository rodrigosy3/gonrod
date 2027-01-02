# Catálogo de Tecnologías, Skills y Conceptos — gonrod

> **Nota para agentes:** Este archivo es una referencia educativa para el propietario del proyecto. Está excluido de la hidratación inicial. Solo debe editarse cuando el usuario apruebe añadir una nueva tecnología, librería o skill.

---

## 1. Backend, Tiempo Real y MCP

<details>
<summary><strong>Python + FastAPI</strong> — Framework web del monolito modular</summary>

- **Qué es:** Framework web asíncrono de alto rendimiento en Python basado en tipado estándar y validación automática con Pydantic.
- **Propósito en gonrod:** Expone la API REST consumida por la PWA, gestiona la autenticación, los WebSockets en tiempo real y orquesta las reglas de negocio (pedidos, caja, lotes FIFO, reportes).
- **Documentación oficial:** [FastAPI Docs](https://fastapi.tiangolo.com/)
</details>

<details>
<summary><strong>FastMCP</strong> — Servidor del protocolo MCP embebido</summary>

- **Qué es:** Librería Python para construir servidores MCP (*Model Context Protocol*), el estándar que conecta clientes de IA (Gemini, ChatGPT, Claude) con herramientas y datos propios.
- **Propósito en gonrod:** Implementa `gonrod-mcp` dentro del mismo backend para consultar resúmenes de caja/stock, conciliar pagos Yape y registrar pedidos/egresos con confirmación explícita.
- **Documentación oficial:** [FastMCP Docs](https://gofastmcp.com/)
</details>

<details>
<summary><strong>Uvicorn + WebSockets</strong> — Servidor ASGI y comunicación en tiempo real</summary>

- **Qué es:** Uvicorn es el servidor que ejecuta FastAPI; WebSockets es un canal bidireccional persistente entre navegador y servidor.
- **Propósito en gonrod:** Reflejar pedidos nuevos, estado de caja, apertura/cierre de tienda y alertas sutiles de stock en vivo entre la laptop, el celular y tu acceso remoto. Corre con `--workers 1` en el MVP para compartir memoria entre WebSockets y el *scheduler*.
- **Documentación oficial:** [Uvicorn](https://www.uvicorn.org/) | [FastAPI WebSockets](https://fastapi.tiangolo.com/advanced/websockets/)
</details>

<details>
<summary><strong>Telegram Bot API</strong> — Canal informativo saliente</summary>

- **Qué es:** API HTTP oficial y gratuita de Telegram para enviar mensajes automatizados desde un bot.
- **Propósito en gonrod:** Enviar reportes diarios, resumen mensual extendido y alertas operativas (stock negativo, cajas bajas, masas por vencer) a costo S/ 0.
- **Documentación oficial:** [Telegram Bot API](https://core.telegram.org/bots/api)
</details>

<details>
<summary><strong>API Decolecta (RENIEC / SUNAT)</strong> — Consulta de DNI y RUC vía proxy backend</summary>

- **Qué es:** API externa para consultar nombres por DNI y razón social por RUC en Perú (capa gratuita de 1,000 consultas/mes).
- **Propósito en gonrod:** Autocompletar opcionalmente datos del cliente en pedidos y recordatorios de boleta/factura a través de FastAPI (evitando problemas de CORS y protegiendo el token), respaldado por caché local en PostgreSQL y *fallback* manual tras timeout de 3–4 s.
- **Documentación oficial:** [Decolecta](https://decolecta.com/)
</details>

<details>
<summary><strong>PyJWT + pwdlib[argon2]</strong> — Tokens de acceso y hashing de contraseñas</summary>

- **Qué es:** `PyJWT` firma y verifica JSON Web Tokens según RFC 7519; `pwdlib[argon2]` (sobre `argon2-cffi`) aplica hashing criptográfico Argon2id a contraseñas.
- **Propósito en gonrod:** Emitir Access Tokens JWT de 60 minutos para la PWA y almacenar hashes seguros de credenciales de usuario compatibles con Python moderno.
- **Documentación oficial:** [PyJWT](https://pyjwt.readthedocs.io/) | [pwdlib](https://frankie567.github.io/pwdlib/)
</details>

<details>
<summary><strong>pydantic-settings + httpx + tzdata</strong> — Configuración tipada, cliente HTTP asíncrono y zonas IANA</summary>

- **Qué es:** `pydantic-settings` valida variables de entorno; `httpx` realiza peticiones HTTP asíncronas con timeouts estrictos; `tzdata` provee la base de zonas horarias IANA oficial (PEP 615) en entornos como Windows o contenedores mínimos.
- **Propósito en gonrod:** Cargar configuración segura al arranque, integrar APIs salientes (Decolecta, Telegram) sin bloquear el *event loop* y garantizar el cálculo determinista de `business_date` en `America/Lima`.
- **Documentación oficial:** [Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) | [HTTPX](https://www.python-httpx.org/) | [tzdata](https://tzdata.readthedocs.io/)
</details>

<details>
<summary><strong>pytest + pytest-asyncio + Ruff</strong> — Pruebas automatizadas y análisis estático Python</summary>

- **Qué es:** `pytest` y `pytest-asyncio` ejecutan pruebas unitarias e integración asíncronas; `ruff` verifica estilo, tipado de imports y errores estáticos.
- **Propósito en gonrod:** Validar reglas críticas (RBAC, tickets WebSocket, cálculo de fechas operativas, contabilidad e inventario) y mantener calidad uniforme de código en `backend/` y `tests/`.
- **Documentación oficial:** [pytest](https://docs.pytest.org/) | [Ruff](https://docs.astral.sh/ruff/)
</details>

<details>
<summary><strong>Playwright (Python)</strong> — Pruebas automatizadas E2E de navegador real</summary>

- **Qué es:** Librería de automatización de navegadores reales (Chromium / Edge) con API en Python, declarada bajo el grupo opcional `e2e` en `backend/pyproject.toml`.
- **Propósito en gonrod:** Verificar de extremo a extremo sobre el stack vivo el flujo crítico POS -> WebSocket por ticket efímero -> impresión térmica CSS `@media print` 58 mm vs. reporte A4 -> cuadre diario de caja e inventario en `tests/e2e/`.
- **Documentación oficial:** [Playwright Python Docs](https://playwright.dev/python/)
</details>

---

## 2. Base de Datos y Persistencia

<details>
<summary><strong>PostgreSQL</strong> — Motor relacional principal</summary>

- **Qué es:** Sistema gestor de bases de datos relacional open-source con cumplimiento estricto de propiedades ACID (transacciones seguras).
- **Propósito en gonrod:** Almacenamiento único de catálogo, pedidos, pagos, lotes FIFO de masas, cajas, sesiones de tienda, usuarios/roles y tokens revocables.
- **Documentación oficial:** [PostgreSQL Docs](https://www.postgresql.org/docs/)
</details>

<details>
<summary><strong>Alembic</strong> — Migraciones versionadas de base de datos</summary>

- **Qué es:** Herramienta oficial de migraciones para SQLAlchemy/Python (equivalente a Flyway o Liquibase en Java/Spring Boot).
- **Propósito en gonrod:** Registra cada cambio de tablas, columnas o índices como un archivo Python versionado en Git. Permite actualizar o revertir la base de datos en desarrollo y en Oracle Cloud de forma repetible sin editar tablas a mano ni borrar datos.
- **Documentación oficial:** [Alembic Docs](https://alembic.sqlalchemy.org/)
</details>

<details>
<summary><strong>SQLAlchemy (ORM / Core) + asyncpg</strong> — Capa de acceso a datos asíncrona en Python</summary>

- **Qué es:** `SQLAlchemy` mapea tablas relacionales, construye consultas parametrizadas y gestiona transacciones con *rollback*; `asyncpg` es el driver binario asíncrono de alto rendimiento para PostgreSQL.
- **Propósito en gonrod:** Implementa la capa `Repository` del monolito sobre `AsyncSession` evitando SQL concatenado y garantizando bloqueos pesimistas (`FOR UPDATE`) e integridad transaccional.
- **Documentación oficial:** [SQLAlchemy Docs](https://docs.sqlalchemy.org/) | [asyncpg Docs](https://magicstack.github.io/asyncpg/)
</details>

---

## 3. Frontend y PWA

<details>
<summary><strong>React + Vite + TypeScript</strong> — Interfaz web, tipado estático y empaquetador</summary>

- **Qué es:** React construye interfaces basadas en componentes; TypeScript aporta verificación estática de tipos alineada a los DTOs del backend; Vite es el servidor de desarrollo rápido y empaquetador de producción.
- **Propósito en gonrod:** Interfaz única *responsive* para laptop y móvil enfocada en baja fricción operativa con contratos tipados frente a la API FastAPI.
- **Documentación oficial:** [React](https://react.dev/) | [Vite](https://vite.dev/) | [TypeScript](https://www.typescriptlang.org/)
</details>

<details>
<summary><strong>React Router (`react-router-dom`)</strong> — Enrutamiento SPA y guardias RBAC</summary>

- **Qué es:** Librería estándar de enrutamiento declarativo en React para navegación del lado cliente, rutas anidadas y redirecciones.
- **Propósito en gonrod:** Gestiona rutas protegidas por rol (`OWNER`, `ADMIN`, `CASHIER`, `WAITER`), redirección limpia tras autenticación y navegación del *App Shell* entre escritorio y móvil.
- **Documentación oficial:** [React Router Docs](https://reactrouter.com/)
</details>

<details>
<summary><strong>Tailwind CSS</strong> — Sistema de estilos utilitario</summary>

- **Qué es:** Framework CSS basado en clases utilitarias que facilita consistencia visual y soporte nativo para tema claro y tema oscuro.
- **Propósito en gonrod:** Construir una interfaz limpia, legible y sobria con alternador de tema claro/oscuro y soporte CSS `@media print`.
- **Documentación oficial:** [Tailwind CSS Docs](https://tailwindcss.com/docs)
</details>

<details>
<summary><strong>Lucide React (`lucide-react`)</strong> — Iconografía SVG con tree-shaking</summary>

- **Qué es:** Colección de iconos SVG accesibles y ligeros para React donde el empaquetador incluye únicamente los iconos importados.
- **Propósito en gonrod:** Provee iconografía consistente y de alto contraste en el *App Shell*, indicadores de estado en vivo, tema claro/oscuro y controles táctiles sin cargar fuentes de iconos externas.
- **Documentación oficial:** [Lucide Docs](https://lucide.dev/)
</details>

<details>
<summary><strong>vite-plugin-pwa (PWA + Service Worker)</strong> — Aplicación web instalable</summary>

- **Qué es:** Plugin que genera el manifiesto y *Service Worker* necesarios para instalar la web como app en escritorio y Android.
- **Propósito en gonrod:** Permite instalar `gonrod` en la pantalla de inicio del celular/laptop y mantener caché de interfaz y borradores locales breves si cae el internet.
- **Documentación oficial:** [Vite PWA](https://vite-pwa-org.netlify.app/)
</details>

<details>
<summary><strong>Vitest + Testing Library + jsdom</strong> — Pruebas automatizadas de componentes UI</summary>

- **Qué es:** `Vitest` es el ejecutor de pruebas nativo de Vite; `@testing-library/react`, `@testing-library/jest-dom` y `@testing-library/user-event` validan interfaces desde la perspectiva real del usuario y accesibilidad sobre un DOM simulado por `jsdom`.
- **Propósito en gonrod:** Verificar flujos de autenticación en memoria, clientes HTTP/WebSocket por ticket, filtrado RBAC, accesibilidad de formularios/modales y los 4 estados obligatorios de interfaz en `tests/ui/`.
- **Documentación oficial:** [Vitest](https://vitest.dev/) | [Testing Library](https://testing-library.com/docs/react-testing-library/intro/)
</details>

---

## 4. Infraestructura, Despliegue y Respaldos

<details>
<summary><strong>Docker + Docker Compose</strong> — Empaquetado y orquestación de contenedores</summary>

- **Qué es:** Plataforma para ejecutar cada servicio (`backend`, `postgres`, `caddy`) aislado y reproducible con un solo comando.
- **Propósito en gonrod:** Garantizar que el entorno local en tu PC y el servidor de Oracle Cloud ejecuten exactamente las mismas versiones y dependencias.
- **Documentación oficial:** [Docker Docs](https://docs.docker.com/)
</details>

<details>
<summary><strong>Caddy</strong> — Reverse Proxy con HTTPS automático</summary>

- **Qué es:** Servidor web moderno que actúa como puerta de entrada (reverse proxy) y solicita/renueva certificados TLS/HTTPS de Let's Encrypt automáticamente.
- **Propósito en gonrod:** Sirve el frontend estático, enruta `/api`, `/ws` y `/mcp` hacia FastAPI y provee HTTPS obligatorio para PWA y MCP remoto con configuración mínima.
- **Documentación oficial:** [Caddy Docs](https://caddyserver.com/docs/)
</details>

<details>
<summary><strong>rclone + pg_dump</strong> — Respaldos nocturnos cifrados en Google Drive</summary>

- **Qué es:** `pg_dump` exporta la base de datos PostgreSQL; `rclone` sincroniza archivos por línea de comandos con servicios en la nube como Google Drive.
- **Propósito en gonrod:** Respaldo automático diario comprimido y cifrado con retención rotativa de las últimas 10 copias a costo S/ 0.
- **Documentación oficial:** [rclone Docs](https://rclone.org/docs/)
</details>

---

## 5. Skills Activas en `.agents/skills/`

<details>
<summary><strong>clean-architecture</strong> — Arquitectura y separación de capas</summary>

- **Propósito:** Refuerza la separación estricta entre entrada (`Router`/MCP), reglas de negocio (`Service`) y persistencia (`Repository`).
</details>

<details>
<summary><strong>docker-deploy</strong> — Empaquetado y despliegue en contenedores</summary>

- **Propósito:** Guía buenas prácticas de `Dockerfile` y `docker-compose.yml`, subordinada a las compuertas de seguridad de `devops.md`.
</details>

<details>
<summary><strong>git-workflow</strong> — Flujo de ramas y commits</summary>

- **Propósito:** Estandariza trabajo en ramas y *Conventional Commits*, subordinada a las reglas de autorización de `AGENTS.md` Sec. 7.
</details>

<details>
<summary><strong>workspace-hygiene</strong> — Higiene del repositorio</summary>

- **Propósito:** Mantiene el espacio de trabajo libre de archivos temporales, cachés sueltos o basura fuera de estructura.
</details>

<details>
<summary><strong>find-skills</strong> — Descubrimiento bajo demanda</summary>

- **Propósito:** Se usa únicamente cuando se detecta una brecha técnica real que justifica evaluar una nueva skill.
</details>

---

## 6. Conceptos Clave de Ingeniería en este Proyecto

<details>
<summary><strong>CI/CD (GitHub Actions)</strong> — Integración y entrega controlada</summary>

- **Qué es:** Automatización que ejecuta verificaciones (`pytest`, linters y compilación de frontend) cada vez que abres un *Pull Request* hacia `dev`. En este MVP solo automatizamos **CI** (verificación); el despliegue (**CD**) permanece manual por SSH/`docker compose pull` para mantener control total.
- **Documentación oficial:** [GitHub Actions Docs](https://docs.github.com/en/actions)
</details>

<details>
<summary><strong>JWT Access Token + Refresh Token (HttpOnly) vs. PAT</strong></summary>

- **Qué es:** En la PWA, el Access Token (60 min) autentica cada petición rápido y el Refresh Token en cookie `HttpOnly` lo renueva en segundo plano sin pedir login, permitiendo revocar sesiones desde BD. En MCP se usa un PAT (*Personal Access Token*) opaco hasheado en BD porque los clientes de IA no manejan cookies de navegador.
</details>

<details>
<summary><strong>Lotes FIFO (First-In, First-Out)</strong></summary>

- **Qué es:** Política de inventario donde las unidades producidas primero (lote más antiguo) se descuentan primero al registrar ventas, permitiendo detectar con precisión cuándo un lote de masas está por vencer.
</details>

<details>
<summary><strong>Idempotencia</strong></summary>

- **Qué es:** Propiedad que garantiza que ejecutar una misma operación varias veces (ej. un reintento de MCP o un ciclo del *scheduler* de reportes) produce exactamente el mismo efecto que ejecutarla una sola vez, evitando pedidos o reportes duplicados.
</details>