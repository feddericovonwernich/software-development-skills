# Project Docs Guide

## Propósito

`obsidian-vault/docs/<project>/` es el hogar de la documentación técnica viva y durable de cada proyecto.

Usa esta carpeta para documentos que explican cómo está construido el sistema, cómo se conectan sus partes y qué decisiones técnicas siguen vigentes.

Principio anti-mega documento: la documentación debe ser proporcional al tamaño y riesgo del proyecto. Prefiere páginas pequeñas, enlazadas y mantenibles antes que un documento central gigante. Crea una página nueva solo cuando aporte navegación, ownership o actualización independiente.

## Límite con `tickets-system/`

`obsidian-vault/tickets-system/` gestiona trabajo planificable:

- intakes
- requisitos
- épicas
- tickets
- estado y trazabilidad de ejecución

La documentación de arquitectura **no vive en `tickets-system/`**. Si un ticket necesita contexto técnico, debe enlazar a documentos bajo `obsidian-vault/docs/<project>/` usando wikilinks de Obsidian.

Regla práctica:

- `tickets-system/<project>/`: qué trabajo se hará, por qué, con qué criterios de aceptación y en qué estado está.
- `docs/<project>/`: cómo funciona el sistema, qué interfaces existen, qué flujos importan y qué decisiones técnicas se tomaron.

## Qué documentar en `docs/<project>/`

Incluye documentación durable para:

- módulos y responsabilidades
- interfaces internas o externas
- flujos técnicos y secuencias importantes
- diagramas o mapas de componentes
- contratos de datos o APIs
- decisiones de arquitectura (ADRs)
- riesgos técnicos relevantes y mitigaciones
- guías de operación, diagnóstico o troubleshooting

Evita duplicar contenido de requisitos o tickets. Cuando un ticket requiere detalle técnico, enlaza al documento técnico correspondiente.

## Layout recomendado por proyecto

Estructura base:

```text
obsidian-vault/docs/<project>/
  README.md
  architecture/
    overview.md
    modules.md
    flows.md
  interfaces/
    api-contracts.md
    events.md
    data-models.md
  diagrams/
    system-context.md
    sequence-flows.md
  adr/
    ADR-001-short-title.md
  operations/
    runbook.md
    troubleshooting.md
```

Usa solo las carpetas necesarias. Para proyectos pequeños, un `README.md`, un `architecture/overview.md` y una carpeta `adr/` pueden ser suficientes.

### Ejemplo: proyecto pequeño / Small project

```text
obsidian-vault/docs/<project>/
  README.md
  architecture/
    overview.md
  adr/
    ADR-001-short-title.md
```

Útil cuando hay pocos módulos, una o dos interfaces y bajo riesgo operativo. Mantén los flujos principales dentro de `architecture/overview.md` hasta que necesiten página propia.

### Ejemplo: proyecto mediano / Medium project

```text
obsidian-vault/docs/<project>/
  README.md
  architecture/
    overview.md
    modules.md
    flows.md
  interfaces/
    api-contracts.md
    events.md
  diagrams/
    system-context.md
  adr/
    ADR-001-short-title.md
    ADR-007-onboarding-checkpoint-storage.md
```

Útil cuando hay varios módulos, contratos técnicos o decisiones que cambian con ritmos distintos. Divide por dominio solo si mejora la navegación.

## Convenciones de nombres

Recomendado:

- Archivos en kebab-case: `system-context.md`, `checkout-flow.md`.
- ADRs con numeración estable y tres dígitos: `ADR-001-short-title.md`, `ADR-007-onboarding-checkpoint-storage.md`.
- Títulos claros y estables para facilitar wikilinks y backlinks.
- Un `README.md` por proyecto como punto de entrada.

## Wikilinks desde tickets hacia docs

Los tickets pueden referenciar documentación técnica con wikilinks, siguiendo las convenciones de `OBSIDIAN-USAGE.md`.

Ejemplos dentro de un ticket:

```markdown
Project Note: [[ONB Project]]
Parent Epic Note: [[ONB-E-012-improve-first-time-onboarding-completion]]
Design Reference: [[docs/onboarding/architecture/overview]]
Flow Reference: [[docs/onboarding/architecture/flows#Persistencia de progreso]]
ADR: [[docs/onboarding/adr/ADR-001-store-progress-client-side]]
API Contract: [[docs/onboarding/interfaces/api-contracts]]
```

También se puede enlazar desde criterios de aceptación o notas técnicas:

```markdown
- Must follow the retry behavior defined in [[docs/payments/architecture/flows#Payment retry flow]].
- Implementation must not violate [[docs/payments/adr/ADR-003-tokenization-boundary]].
```

## Wikilinks desde docs hacia tickets

Los documentos técnicos pueden enlazar tickets o épicas cuando sea útil para trazabilidad histórica, pero no deben depender de tickets para explicar la arquitectura actual.

Ejemplos:

```markdown
Related Epic: [[ONB-E-012-improve-first-time-onboarding-completion]]
Originating Ticket: [[ONB-T-447-persist-onboarding-progress]]
```

## ADRs

Guarda las decisiones de arquitectura en `docs/<project>/adr/`.

Naming de archivo: `ADR-001-short-title.md`.

Disciplina de status:

- Un ADR `Accepted` debe contener sólo comportamiento/política aceptada.
- No mezcles sub-políticas propuestas dentro de un ADR aceptado.
- Si queda una política propuesta, sepárala en otro ADR con status `Proposed` o déjala explícitamente como pregunta abierta.

Formato sugerido dentro del archivo:

```markdown
# ADR-001: Short decision title

## Status
Accepted

## Context
<what problem or constraint led to this decision>

## Decision
<what was decided>

## Alternatives Considered
- Alternative: <another way to do it>
  - Why not chosen: <the reason>

## Consequences
- Positive: <what improves>
- Negative/tradeoff: <what it costs, follow-up work, and known risks>

## Related
- Epic: [[PROJECT-E-001-example-epic]]
- Ticket: [[PROJECT-T-002-example-ticket]]
```

## Consistencia con `OBSIDIAN-USAGE.md`

Este guide complementa `tickets-system/OBSIDIAN-USAGE.md`:

- Usa wikilinks para referencias internas del vault.
- Mantén links y títulos estables.
- Prefiere bullets breves y contenido fácil de extraer por LLMs.
- No agregues campos obligatorios nuevos a templates de tickets o épicas desde documentos técnicos.
- Mantén separadas las responsabilidades de gobernanza, templates, uso de Obsidian y documentación técnica.

## Checklist de adopción

- [ ] Existe `obsidian-vault/docs/<project>/README.md` como entrada principal.
- [ ] Los documentos de arquitectura viven bajo `docs/<project>/`, no en `tickets-system/`.
- [ ] Los tickets enlazan documentación técnica con wikilinks cuando necesitan contexto durable.
- [ ] Los ADRs viven en `docs/<project>/adr/`.
- [ ] No se duplican requisitos ni criterios de aceptación dentro de docs técnicos.
- [ ] Los nombres de archivos son estables y fáciles de enlazar.
