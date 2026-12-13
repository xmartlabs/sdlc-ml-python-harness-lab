// What each case group is called, in the *Which case?* step and the run list's
// type filter. The groups themselves come from caseGroups.mjs.

import type { CaseGroup } from "./caseGroups.mjs";
import { defineMessages } from "./i18n";

export const CASE_GROUP_MESSAGES = defineMessages<Record<CaseGroup, { title: string; hint: string }>>({
  en: {
    code: { title: "Code", hint: "Build, fix and SWE-bench tasks graded by tests" },
    review: { title: "Review & audit", hint: "Read code and report findings, without changing it" },
    game_3d: { title: "3D games", hint: "Godot builds in their own image, 30 to 75 min per run" },
    gameplay: { title: "Gameplay", hint: "The model plays a fixed game, decision by decision" },
    healthtech: { title: "Healthtech", hint: "Interviews a synthetic patient, writes a summary or answers health questions" }
  },
  es: {
    code: { title: "Código", hint: "Construir, corregir y SWE-bench, evaluados con tests" },
    review: { title: "Revisión y auditoría", hint: "Leer código y reportar hallazgos, sin modificarlo" },
    game_3d: { title: "Juegos 3D", hint: "Builds de Godot en su propia imagen, 30 a 75 min por corrida" },
    gameplay: { title: "Gameplay", hint: "El modelo juega un juego fijo, decisión por decisión" },
    healthtech: { title: "Healthtech", hint: "Entrevista a un paciente sintético, escribe un resumen o responde preguntas de salud" }
  }
});
