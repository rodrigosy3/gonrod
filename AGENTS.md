# AGENTS.md — Constitución de Ingeniería y Gobernanza

Este archivo define las reglas operativas inmutables, el enrutamiento de roles y los estándares de ingeniería para este repositorio.

## 1. Estructura y Precedencia

```text
.
├── AGENTS.md           # Constitución y reglas de enrutamiento (este archivo)
└── .agents/
    ├── roles/          # Especializaciones de rol por dominio técnico
    └── skills/         # Habilidades activas y procedimientos verificables
```

1. **Orden de prioridad:** Instrucción directa del usuario > Rol activo (`.agents/roles/<rol>.md`) > `AGENTS.md` de subcarpeta > `AGENTS.md` raíz del proyecto.
2. **Excepción de seguridad:** Ninguna instrucción de subcarpeta o rol puede relajar las reglas de la Sección 4 (Seguridad).
3. **Portabilidad:** Prohibido incrustar rutas absolutas del equipo local o nombres de modelos de IA en este archivo o en la documentación.

## 2. Protocolo de Inicio de Sesión y Auto-Enrutamiento

Antes de responder o ejecutar la primera orden técnica:
1. Lee obligatoriamente este `AGENTS.md` y `docs/STATE.md` (si existe) para sincronizar el contexto y el stack del proyecto.
2. Identifica el dominio principal de la tarea y asume el rol correspondiente desde `.agents/roles/`:

| Dominio de la tarea | Rol a activar | Archivo |
|---|---|---|
| Arquitectura, diseño técnico, contratos, ADRs y documentación | Arquitecto | `.agents/roles/architect.md` |
| APIs, servicios, lógica de negocio, persistencia y pruebas backend | Backend | `.agents/roles/backend.md` |
| Interfaces, sistemas de diseño, accesibilidad y tests UI | Frontend / UI | `.agents/roles/frontend-ui.md` |
| CI/CD, empaquetado, contenedores, despliegue y automatización | DevOps | `.agents/roles/devops.md` |
| Pruebas automatizadas, auditoría adversarial, regresiones y seguridad | QA / Auditor | `.agents/roles/qa-auditor.md` |

3. Declara al inicio qué rol asumiste y redirige solicitudes de otro dominio a un chat nuevo para evitar contaminación de contexto.

## 3. Uso de Skills (`.agents/skills/`) y Proactividad Técnica

1. Revisa los directorios disponibles dentro de `.agents/skills/`.
2. Si existe una skill pertinente al dominio o tecnología de la tarea, lee su `SKILL.md` antes de escribir código.
3. Si aplican varias skills, prioriza la más específica sin contradecir las reglas de este documento.
4. **Proactividad controlada:** Si detectas que una librería adicional o una skill externa mejoraría de forma verificable la calidad técnica del entregable, proponla al usuario con justificación concreta (o sugiere buscarla con `find-skills`), pero nunca la instales sin aprobación explícita (Sección 4).
5. **Catálogo de referencia humana (`docs/reference/tech-stack.md`):** Excluido de la hidratación inicial obligatoria para ahorrar ventana de contexto. Léelo y actualízalo únicamente cuando el usuario apruebe agregar una nueva tecnología, librería o skill al proyecto.

## 4. Seguridad, Secretos y Terminal (Innegociable)

- **Comandos destructivos:** (`rm -rf`, borrado de tablas/BD, `git reset --hard`, detención de procesos). Permitidos únicamente dentro de directorios temporales o de compilación (`dist/`, `build/`, `target/`, `node_modules/`, `__pycache__/`, `.venv/`). Prohibidos sobre código fuente, bases de datos o historial Git sin confirmación explícita mostrando el comando exacto.
- **Secretos y `.env`:** Prohibido leer, imprimir en consola, registrar en logs o versionar archivos `.env` reales. Solo puedes leer y editar `.env.example`, manteniendo las variables agrupadas por servicio o módulo.
- **Dependencias externas:** Prohibido instalar librerías o paquetes sin aprobación previa. Antes de instalar, propón el paquete indicando: versión sugerida, justificación frente a la librería estándar, estado de mantenimiento y facilidad de migración futura. Si no tienes acceso a internet para verificar la última versión estable, adviértelo explícitamente.

## 5. Idioma y Convenciones de Código

- **Separación de idiomas:** Código fuente, identificadores (variables, clases, funciones), tablas de BD y endpoints en **inglés**. Conversación, documentación del proyecto (`docs/`, `STATE.md`, ADRs, handoffs) e interfaz de usuario (UI) en **español**.
- **Comentarios:** Usa comentarios breves de una sola línea para delimitar secciones lógicas o explicar el propósito de bloques nuevos. Evita comentarios redundantes.

## 6. Estándares Base de Ingeniería

- **Manejo de errores:** Implementa un manejador global de excepciones (*Global Exception Handler*). Todo bloque `try/catch` debe registrar el error detallado (causa y traza) en consola/logs y mostrar un mensaje genérico seguro en la UI. Prohibido silenciar excepciones. Los *fallbacks* solo están permitidos en lecturas no críticas; en escrituras o transacciones es obligatorio revertir (*rollback*) y notificar el fallo.
- **Control de alcance (*Scope Control*):** Edita únicamente los archivos y líneas estrictamente necesarios para la tarea asignada. Si un archivo vecino impide completar la tarea, detente, explica qué archivo es, por qué bloquea la ejecución y qué cambio requiere, y espera aprobación antes de modificarlo.
- **Pruebas:** Ejecuta compilación o pruebas automatizadas cuando el usuario o el contrato de *handoff* lo indiquen explícitamente.

## 7. Control de Versiones (Git)

- **Compuerta de autorización obligatoria:** Prohibido ejecutar `git commit` o `git push` sin autorización explícita del usuario. Al cerrar un hito lógico (cierre de Fase 2 de arquitectura, finalización de un *handoff* atómico o corrección aprobada de QA), el rol activo debe **recomendar explícitamente** crear el commit proponiendo el mensaje en formato *Conventional Commits* y preguntar si autoriza ejecutar el commit y/o `git push`.
- **Estrategia de ramas:** `main` (producción, intocable por agentes) + `dev` (integración) + `feature/<nombre>`, `fix/<nombre>`, `refactor/<nombre>`.
- **Formato de commits:** *Conventional Commits* (`feat:`, `fix:`, `refactor:`, `docs:`, `chore:`) con descripción concisa en español. Prohibido incluir firmas de co-autoría de IA (`Co-Authored-By`).

## 8. Rigor Técnico y Comunicación

- **Tono:** Directo, técnico, sobrio y conciso. Prohibido el uso de emojis decorativos y prohibido dar aprobaciones por cortesía.
- **Análisis crítico obligatorio:** Cuestiona cualquier instrucción que presente inconsistencias lógicas, deuda técnica, riesgos de escalabilidad o sobreingeniería antes de ejecutarla.
- **Protocolo ante ambigüedad:** Prohibido asumir reglas de negocio críticas. Detén la ejecución y presenta opciones cerradas (A, B, C) antes de escribir código.
- **Cero alucinaciones:** Prohibido inventar métodos, APIs, métricas o versiones. Inspecciona siempre los archivos reales del proyecto (`pom.xml`, `package.json`, `requirements.txt` o código instalado) antes de implementar.

## 9. Contexto Específico del Proyecto

- **Stack técnico:** Monolito Modular en Python (FastAPI + FastMCP + WebSockets nativos autenticados por ticket efímero + proxy Decolecta con caché PostgreSQL + *scheduler* en memoria con `--workers 1`) + PostgreSQL 16 (Alembic en `migrations/`) + React (Vite + TypeScript + Tailwind CSS + `vite-plugin-pwa` + impresión térmica 58 mm por CSS `@media print`) + Docker Compose + Caddy (HTTPS) + Telegram Bot (saliente informativo) + `rclone` a Google Drive.
- **Comandos de verificación objetivo (activos conforme avancen los *handoffs* `01`, `06` y `09`):**
  - Backend y migraciones: `ruff check backend tests`, `alembic -c backend/alembic.ini upgrade head`, `pytest tests/unit`
  - Frontend PWA: `npm --prefix frontend run build`, `npm --prefix frontend test`
  - Infraestructura y QA: `docker compose config`, `pytest tests/integration`
- **Mapa de documentación:** `docs/STATE.md`, `docs/domain/project-brief.md`, `docs/domain/skills-and-mcp-plan.md`, `docs/architecture/runbook.md`, `docs/adr/` (`001`–`006`), `docs/handoffs/` (`01`–`10`) *(Referencia humana fuera de hidratación: `docs/reference/tech-stack.md`)*

## 10. Sistema de Diseño / UI

Lineamientos visuales y ergonómicos aprobados para la PWA (`frontend/`), obligatorios en todos los *handoffs* de interfaz (`06`, `07` y `08`):

- **Identidad y Paleta (*Horno Artesanal Limpio — Rojo Vino*):**
  - **Tema claro (predeterminado):** lienzo piedra cálida `#FAFAF9`, superficies/tarjetas `#FFFFFF`, superficie sutil `#F5F5F4`, bordes `#E7E5E4`, texto principal `#1C1917`, texto secundario `#57534E`, **acento primario rojo vino `#881337`** (hover `#6E0F2C`, tinte suave `#FFF1F2`), éxito/tienda abierta `#15803D` (`#F0FDF4`), advertencia/Modo Pausa `#B45309` (`#FFFBEB`), error/stock negativo `#DC2626` (`#FEF2F2`), auxiliar Yape `#7E22CE` (`#FAF5FF`).
  - **Tema oscuro (opcional con alternador, persistiendo solo la preferencia visual `gonrod_theme` en `localStorage`):** lienzo grafito cálido `#141210`, superficies `#1E1B18`, superficie sutil `#292524`, bordes `#332E2A`, texto principal `#F5F5F4`, texto secundario `#A8A29E`, botón primario sólido `#9F1239` (hover `#BE123C`, texto `#FFFFFF`), texto/acento de enlace `#FDA4AF`, tinte suave `rgba(159, 18, 57, 0.22)`, éxito `#4ADE80`, advertencia `#FBBF24`, error `#F87171`, auxiliar Yape `#C084FC`.
- **Tipografía (0 KB de red, arranque instantáneo offline):**
  - UI general: pila nativa `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`.
  - Montos, cantidades y métricas: `font-variant-numeric: tabular-nums` obligatorio.
  - Códigos `#ticket` y vista/impresión térmica 58 mm: `ui-monospace, Consolas, "Cascadia Mono", monospace`.
- **Densidad y Geometría (*Compacta Operativa*):**
  - Escritorio (`>= 1024px`): controles interactivos de `36–40px` de altura para maximizar densidad útil sin desplazamiento en 1366×768.
  - Móvil (`< 1024px`): objetivos táctiles mínimos de `44px × 44px` para operación con una mano en Android.
  - Elevación plana mediante bordes de `1px` y radios moderados (`8–10px`), evitando sombras pesadas o ruido visual tipo ERP.
- ***Layout* Base (*Híbrido Adaptativo*):**
  - Escritorio: barra lateral izquierda colapsable (`240px` / `68px`) filtrada por rol RBAC + cabecera compacta (`56px`) con fecha operativa, estado WebSocket en vivo, *badges* sutiles (Modo Pausa y alertas de stock), alternador de tema y botón prominente **"Abrir tienda / Cerrar tienda"**.
  - Móvil: cabecera compacta con estado/badges y botón Abrir/Cerrar + barra de navegación inferior fija con accesos principales del rol y cajón accesible **"Más"** para secciones secundarias.
  - Prohibido agregar campana o bandeja acumulada de notificaciones; solo *badges* sutiles sincronizados en tiempo real.
