# Plan de Gobernanza de Skills y MCP

## 1. Resumen de Criterios Aplicados
- Validación de no colisión contra `AGENTS.md` y `.agents/roles/`.
- Validación de seguridad (sin exposición de secretos, sin comandos destructivos no controlados).
- Validación de efectividad y control de contexto (evitar sobrecarga de instrucciones innecesarias).

## 2. Matriz de Skills por Categoría
| Categoría | Skill | Origen | Colisiones | Seguridad | Veredicto | Justificación |
|---|---|---|---|---|---|---|
| Arquitectura y Diseño | `clean-architecture` | Existente | Bajo (alineada a `backend.md`) | Segura | **Aprobado** | Refuerza separación Router / Service / Repository en el monolito modular. |
| DevOps y Despliegue | `docker-deploy` | Existente | Bajo (respetar compuertas de `devops.md`) | Verificar ausencia de despliegue directo/secretos | **Aprobado con verificación** | Guía `Dockerfile` y `docker-compose.yml` para Oracle Cloud sin saltarse aprobaciones. |
| Control de Versiones | `git-workflow` | Existente | Medio (solapamiento potencial con `AGENTS.md` Sec. 7) | Verificar bloqueo de `commit`, `push` y `reset --hard` | **Aprobado con precedencia** | Prevalece siempre `AGENTS.md` Sec. 7 en estrategia de ramas y *Conventional Commits*. |
| Mantenimiento de Repo | `workspace-hygiene` | Existente | Bajo | Segura | **Aprobado** | Mantiene higiene de archivos temporales y estructura del repositorio. |
| Meta-herramientas | `find-skills` | Existente | Ninguno | Segura | **Aprobado (bajo demanda)** | Uso puntual únicamente para descubrir skills nuevas si surge una brecha real. |
| Meta-herramientas | `skill-creator` | Retirada | Ninguno | Segura | **Descartado del repo** | Retirada de `.agents/skills/` por no pertenecer al desarrollo del producto (mantener en bóveda global). |
| Backend y Dominio | `fastapi-fastmcp-standards` | Nueva / Opcional | Bajo | Segura | **Crear si aplica en Fase 2** | Útil para estandarizar separación de *tools* de lectura/escritura y confirmación obligatoria en FastMCP. |

## 3. Evaluación de Servidores MCP
| MCP | Propósito | Nivel de Acceso | Riesgo | Veredicto |
|---|---|---|---|---|
| **Context7 MCP** (Desarrollo) | Consultar documentación actualizada de FastMCP, FastAPI, Tailwind y `vite-plugin-pwa` | Solo lectura (externo) | Bajo | **Aprobado** |
| **PostgreSQL MCP** (Desarrollo) | Inspeccionar esquema real e índices en contenedor local durante arquitectura y QA | Solo lectura (solo BD local Docker) | Bajo (prohibido en producción) | **Aprobado solo local** |
| **Docker / SSH / Cloud MCP** (Desarrollo) | Gestión remota de contenedores o servidores | Lectura/Escritura destructiva | Crítico | **Descartado** |
| **`gonrod-mcp`** (Producto) | Interfaz conversacional MCP (Gemini, ChatGPT, Claude) para consultas de caja/stock/reporte mensual, conciliación Yape, pedidos, egresos, mermas y recordatorios | Lectura y Escritura controlada vía API/Service | Crítico (mitigado con auth + confirmación explícita) | **Aprobado (núcleo MVP)** |

## 4. Acciones Pendientes antes de Implementar
- [x] Retirar `skill-creator` de `.agents/skills/` (completado).
- [ ] Verificar en `.agents/skills/docker-deploy/SKILL.md` y `.agents/skills/git-workflow/SKILL.md` que no contradigan `AGENTS.md` ni `devops.md`.
- [ ] Configurar Context7 MCP y PostgreSQL MCP (solo lectura local) en el entorno de desarrollo si se usarán durante arquitectura y QA.
- [ ] Evaluar creación de `fastapi-fastmcp-standards` una vez que `architect` cierre el contrato de `gonrod-mcp`.