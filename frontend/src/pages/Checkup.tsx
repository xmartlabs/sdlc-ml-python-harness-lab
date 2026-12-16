import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../api";
import { ErrorBanner } from "../components/ErrorBanner";
import { Spinner } from "../components/Spinner";
import { IconSearch } from "../components/icons";
import { defineMessages, useLang, useMessages } from "../i18n";
import type {
  Checkup as CheckupReport,
  CheckupAnswer,
  CheckupExport,
  CheckupFinding,
  CheckupKind,
  CheckupObjective,
  ModelOption,
  TargetRecord
} from "../types";

/**
 * The harness checkup of a repository (ADR-0115). The check comes first and
 * the decisions after: it runs without a model, shows each finding in plain
 * words with its kind, and only then asks what to optimize and what to do
 * with what was marked. Everything shown as a fact here is decided by code;
 * the assistant explains and suggests, and never changes anything.
 */

const OBJECTIVES: CheckupObjective[] = ["tokens", "speed", "quality", "security"];
const KIND_BADGE: Record<CheckupKind, string> = { safe: "ok", measure: "warn", team: "neutral" };
const LOCAL_WINDOW_TOKENS = 32000;

type Output = "" | "issue" | "prompt" | "apply" | "measure";

const MESSAGES = defineMessages({
  en: {
    eyebrow: "Your repo",
    title: "Repo check",
    lede: "See what to improve in a repository's agent harness: its rules files, skills, hooks, permissions and tools. The check is decided by code, with no model and no runs.",
    pickTitle: "Which repository?",
    pickEmpty: "No repository is registered yet.",
    pickAnother: "Point at another repository",
    check: "Check it",
    notPinned: "not pinned",
    back: "All repositories",
    whoLabel: "I am",
    whoNoDev: "Not a developer",
    whoDev: "A developer",
    optimizeLabel: "Optimize",
    general: "General check",
    several: "You can choose several.",
    objective: { tokens: "Token use", speed: "Speed", quality: "Quality", security: "Security" },
    forLabel: "For",
    decidedLabel: "Decided by",
    rule: {
      tokens: "A change is accepted if tokens per task go down and success does not.",
      speed: "A change is accepted if minutes and turns per task go down and success does not. It measures the agent on a task, not the team's speed.",
      quality: "A change is accepted if the cases' success goes up and the interval does not cross 0. Cost may rise; it is shown beside it.",
      security: "A change is accepted if it removes or weakens no check that stops the agent. Loosening one is always a team decision.",
      several: "With several objectives, a change is accepted if it improves at least one of them and worsens none. If it improves one and worsens another, both results are shown and a person decides."
    },
    floor: "floor: success does not drop",
    headline: (name: string, ok: number, improve: number) =>
      `${name}: ${ok} fine, ${improve} to improve`,
    headlineHint: (commit: string) =>
      `Read at commit ${commit}. Decided by code: no model, no runs.`,
    unpinned: "This repository is not pinned, so the check reads its default branch as it is now.",
    fine: "Fine",
    notChecked: (n: number) => `${n} check(s) had nothing to look at.`,
    loadTitle: "What the agent reads before every task",
    loadHint: (budget: string) =>
      `The line marks today's threshold (~${budget} tokens), the same for every tool. Tokens are estimated at 4 characters each.`,
    tokens: (n: string) => `~${n} tokens`,
    localShare: (pct: string) => `${pct}% of a 32k local model's window`,
    kind: { safe: "Safe fix", measure: "Worth measuring", team: "Team decision" },
    kindHelp: {
      safe: "Hygiene decided by code. It does not change what the agent reads or may do.",
      measure: "It changes what the agent reads. Compare before and after.",
      team: "It changes what stops the agent or what it may do."
    },
    tension: "tension between objectives",
    privateFinding: "never goes into an issue",
    todo: "What to do",
    seen: "Seen",
    fix: "Fix",
    why: "Why does it matter?",
    askAbout: "Ask about this",
    effect: { "+": "improves", "-": "worsens", "?": "to measure" },
    noEffect: (names: string) => `No effect on: ${names}.`,
    noFindings: "Nothing to improve: every check that applies passes.",
    withMarked: (n: number) => `With what is marked (${n})`,
    outIssue: "Send to the team",
    outPrompt: "Prompt for an agent",
    outApply: "Apply to my copy",
    outMeasure: "Measure first",
    outHint: "“Send to the team” builds a sanitized issue. “Prompt for an agent” is a text to paste into Claude Code or Codex inside the repository.",
    markOne: "Mark at least one finding.",
    issueTitle: "Sanitized issue",
    issueHint: "It opens as a prefilled issue on GitHub; the lab never publishes it. Your private context is not part of it.",
    issueNoGithub: "This repository's remote is not on GitHub, so there is no prefilled link. Copy the text.",
    issuePaste: "The text is too long for a link: the issue opens with its title only. Copy the text and paste it.",
    issueRemoved: (parts: string) => `Removed before showing it: ${parts}.`,
    issueNothingRemoved: "Nothing had to be removed.",
    issuePrivate: (n: number) =>
      `${n} finding(s) about credentials are left out on purpose. Report them privately.`,
    removedKind: {
      hidden_term: "your hidden terms",
      lab_host: "lab hosts",
      home_path: "local paths",
      loopback_or_private_ip: "private addresses",
      private_repo_link: "private repository links",
      credential: "credentials"
    },
    openGithub: "Open on GitHub (prefilled)",
    copy: "Copy",
    copied: "Copied.",
    copyFailed: "Could not copy: select the text.",
    promptTitle: "Prompt for an agent",
    promptHint: "Paste it into Claude Code, Codex or OpenCode inside the repository. It does not go through the lab and is not sanitized: it stays on your machine.",
    applyTitle: "Apply to my copy",
    applyHint: "The lab runs an agent on a frozen copy of the repository with this prompt. You pick the folder in the next screen, review the diff, and Apply writes it to your folder as uncommitted changes, with Undo. The branch and the PR are yours.",
    applyOpen: "Create the ad hoc task",
    measureTitle: "Measure first",
    measureHint: "A change that alters what the agent reads is compared on the repository's own cases, with the same model on both sides.",
    measureToday: "What the lab can compare on this repository today:",
    measureCases: "Set up a case and run it: the repository as it is, or against the lab's harness",
    measurePresets: "The repository as it is against extra skills, or against the lab's harness",
    measureGap: "Comparing the repository against itself without one of its own pieces (a rule section, a skill, a hook) is not built yet. Until then, apply the change on a branch and compare the two commits as two repositories.",
    privacyTitle: "Private context and terms to hide",
    contextLabel: "Tell the assistant about this repository",
    contextPlaceholder: "A client's payments API in FastAPI. The team uses Claude Code and some Codex.",
    contextHint: "Sent to the assistant's model with your question, through the lab's gateway, and not traced. It never goes into an issue or an export. The lab stores it only in this browser.",
    termsLabel: "Terms to hide in everything that leaves the lab",
    termsPlaceholder: "Client name, product, host…",
    add: "Add",
    remove: (term: string) => `Remove ${term}`,
    assistantTitle: "Ask the assistant",
    assistantHint: "It sees the findings, the opening of the rules files and your context. It explains and suggests what to mark; it does not run or change anything.",
    model: "Model",
    modelDefault: "Lab default",
    questionPlaceholder: "What would you fix first in this repository?",
    questionAbout: (title: string) => `About: ${title}`,
    clearAbout: "Clear",
    send: "Ask",
    asking: "Asking…",
    answeredBy: (model: string) => `Answered by ${model}.`,
    suggestion: (n: number) => `It suggests marking ${n} finding(s).`,
    suggestionGoals: (names: string) => `It suggests optimizing: ${names}.`,
    applySuggestion: "Apply the suggestion",
    errors: { load: "Could not read the repositories." }
  },
  es: {
    eyebrow: "Tu repo",
    title: "Chequeo de repo",
    lede: "Mirá qué mejorar en el harness de agentes de un repositorio: sus archivos de reglas, skills, hooks, permisos y herramientas. El chequeo lo decide el código, sin modelo y sin corridas.",
    pickTitle: "¿Qué repositorio?",
    pickEmpty: "Todavía no hay ningún repositorio registrado.",
    pickAnother: "Apuntar a otro repositorio",
    check: "Chequear",
    notPinned: "sin fijar",
    back: "Todos los repositorios",
    whoLabel: "Soy",
    whoNoDev: "No programo",
    whoDev: "Programo",
    optimizeLabel: "Optimizar",
    general: "Chequeo general",
    several: "Podés elegir varios.",
    objective: { tokens: "Uso de tokens", speed: "Velocidad", quality: "Calidad", security: "Seguridad" },
    forLabel: "Para",
    decidedLabel: "Se decide",
    rule: {
      tokens: "Un cambio se acepta si bajan los tokens por tarea y el éxito no baja.",
      speed: "Un cambio se acepta si bajan los minutos y los turnos por tarea y el éxito no baja. Mide al agente en una tarea, no la velocidad del equipo.",
      quality: "Un cambio se acepta si sube el éxito de los casos y el intervalo no cruza 0. El costo puede subir; se muestra al lado.",
      security: "Un cambio se acepta si no quita ni debilita un control que frena al agente. Aflojar uno es siempre decisión del equipo.",
      several: "Con varios objetivos, un cambio se acepta si mejora al menos uno y no empeora ninguno. Si mejora uno y empeora otro, se muestran los dos resultados y decide una persona."
    },
    floor: "piso: el éxito no baja",
    headline: (name: string, ok: number, improve: number) =>
      `${name}: ${ok} bien, ${improve} para mejorar`,
    headlineHint: (commit: string) =>
      `Leído en el commit ${commit}. Lo decide el código: sin modelo y sin corridas.`,
    unpinned: "Este repositorio no está fijado, así que el chequeo lee su rama por defecto como está ahora.",
    fine: "Bien",
    notChecked: (n: number) => `${n} chequeo(s) no tenían nada que mirar.`,
    loadTitle: "Lo que el agente lee antes de cada tarea",
    loadHint: (budget: string) =>
      `La línea marca el umbral de hoy (~${budget} tokens), el mismo para todas las herramientas. Los tokens se estiman a 4 caracteres cada uno.`,
    tokens: (n: string) => `~${n} tokens`,
    localShare: (pct: string) => `${pct} % de la ventana de un modelo local de 32k`,
    kind: { safe: "Arreglo seguro", measure: "Conviene medir", team: "Decisión del equipo" },
    kindHelp: {
      safe: "Higiene que decide el código. No cambia lo que el agente lee ni lo que puede hacer.",
      measure: "Cambia lo que el agente lee. Conviene comparar antes y después.",
      team: "Cambia lo que frena al agente o lo que puede hacer."
    },
    tension: "tensión entre objetivos",
    privateFinding: "nunca va a un issue",
    todo: "Qué hacer",
    seen: "Visto",
    fix: "Arreglo",
    why: "¿Por qué importa?",
    askAbout: "Preguntar sobre esto",
    effect: { "+": "mejora", "-": "empeora", "?": "se mide" },
    noEffect: (names: string) => `Sin efecto en: ${names}.`,
    noFindings: "Nada para mejorar: pasan todos los chequeos que aplican.",
    withMarked: (n: number) => `Con lo marcado (${n})`,
    outIssue: "Mandar al equipo",
    outPrompt: "Prompt para un agente",
    outApply: "Aplicar en mi copia",
    outMeasure: "Medir antes",
    outHint: "«Mandar al equipo» arma un issue saneado. «Prompt para un agente» es un texto para pegar en Claude Code o Codex dentro del repositorio.",
    markOne: "Marcá al menos un hallazgo.",
    issueTitle: "Issue saneado",
    issueHint: "Se abre como issue prellenado en GitHub; el lab nunca lo publica. Tu contexto privado no forma parte.",
    issueNoGithub: "El remoto de este repositorio no está en GitHub, así que no hay link prellenado. Copiá el texto.",
    issuePaste: "El texto es muy largo para un link: el issue se abre solo con el título. Copiá el texto y pegalo.",
    issueRemoved: (parts: string) => `Se quitó antes de mostrarlo: ${parts}.`,
    issueNothingRemoved: "No hubo nada que quitar.",
    issuePrivate: (n: number) =>
      `${n} hallazgo(s) sobre credenciales se dejan afuera a propósito. Avisalos por un canal privado.`,
    removedKind: {
      hidden_term: "tus términos ocultos",
      lab_host: "hosts del lab",
      home_path: "rutas locales",
      loopback_or_private_ip: "direcciones privadas",
      private_repo_link: "links a repositorios privados",
      credential: "credenciales"
    },
    openGithub: "Abrir en GitHub (prellenado)",
    copy: "Copiar",
    copied: "Copiado.",
    copyFailed: "No se pudo copiar: seleccioná el texto.",
    promptTitle: "Prompt para un agente",
    promptHint: "Pegalo en Claude Code, Codex u OpenCode dentro del repositorio. No pasa por el lab ni se sanea: queda en tu máquina.",
    applyTitle: "Aplicar en mi copia",
    applyHint: "El lab corre un agente sobre una copia congelada del repositorio con este prompt. En la pantalla siguiente elegís la carpeta, revisás el diff, y Apply lo escribe en tu carpeta como cambios sin commitear, con Undo. La rama y el PR los hacés vos.",
    applyOpen: "Crear la tarea ad hoc",
    measureTitle: "Medir antes",
    measureHint: "Un cambio que altera lo que lee el agente se compara sobre los casos del propio repositorio, con el mismo modelo de los dos lados.",
    measureToday: "Lo que el lab puede comparar hoy en este repositorio:",
    measureCases: "Armar un caso y correrlo: el repositorio tal cual, o contra el harness del lab",
    measurePresets: "El repositorio tal cual contra skills extra, o contra el harness del lab",
    measureGap: "Comparar el repositorio contra sí mismo sin una pieza propia (una sección de reglas, una skill, un hook) todavía no está construido. Hasta entonces, aplicá el cambio en una rama y compará los dos commits como dos repositorios.",
    privacyTitle: "Contexto privado y términos a ocultar",
    contextLabel: "Contale al asistente sobre este repositorio",
    contextPlaceholder: "API de pagos de un cliente en FastAPI. El equipo usa Claude Code y algo de Codex.",
    contextHint: "Se manda al modelo del asistente junto con tu pregunta, por el gateway del lab, sin dejar traza. Nunca entra a un issue ni a un export. El lab lo guarda solo en este navegador.",
    termsLabel: "Términos a ocultar en todo lo que sale del lab",
    termsPlaceholder: "Nombre del cliente, producto, host…",
    add: "Agregar",
    remove: (term: string) => `Quitar ${term}`,
    assistantTitle: "Preguntale al asistente",
    assistantHint: "Ve los hallazgos, el comienzo de los archivos de reglas y tu contexto. Explica y sugiere qué marcar; no corre ni cambia nada.",
    model: "Modelo",
    modelDefault: "El del lab",
    questionPlaceholder: "¿Qué arreglarías primero en este repositorio?",
    questionAbout: (title: string) => `Sobre: ${title}`,
    clearAbout: "Quitar",
    send: "Preguntar",
    asking: "Preguntando…",
    answeredBy: (model: string) => `Respondió ${model}.`,
    suggestion: (n: number) => `Sugiere marcar ${n} hallazgo(s).`,
    suggestionGoals: (names: string) => `Sugiere optimizar: ${names}.`,
    applySuggestion: "Aplicar la sugerencia",
    errors: { load: "No se pudieron leer los repositorios." }
  }
});

type Messages = ReturnType<typeof useMessages<(typeof MESSAGES)["en"]>>;

function formatNumber(value: number, lang: string): string {
  return value.toLocaleString(lang === "es" ? "es-AR" : "en-US");
}

/** Per-repository notes that never leave this browser. */
function loadPrivate(targetId: string): { context: string; terms: string[] } {
  try {
    const raw = window.localStorage.getItem(`harness-lab:checkup:${targetId}`);
    const parsed = raw ? (JSON.parse(raw) as { context?: string; terms?: string[] }) : {};
    return {
      context: typeof parsed.context === "string" ? parsed.context : "",
      terms: Array.isArray(parsed.terms) ? parsed.terms.filter((t) => typeof t === "string") : []
    };
  } catch {
    return { context: "", terms: [] };
  }
}

function savePrivate(targetId: string, context: string, terms: string[]): void {
  try {
    window.localStorage.setItem(
      `harness-lab:checkup:${targetId}`,
      JSON.stringify({ context, terms })
    );
  } catch {
    // A private window or blocked storage: the page works without it.
  }
}

function CopyButton({ text, m }: { text: string; m: Messages }) {
  const [state, setState] = useState<"" | "ok" | "failed">("");
  const copy = () => {
    navigator.clipboard
      .writeText(text)
      .then(() => setState("ok"))
      .catch(() => setState("failed"));
  };
  return (
    <span className="row gap" style={{ alignItems: "center" }}>
      <button className="secondary" onClick={copy} type="button">
        {m.copy}
      </button>
      {state ? <span className="muted small">{state === "ok" ? m.copied : m.copyFailed}</span> : null}
    </span>
  );
}

function TargetPicker() {
  const m = useMessages(MESSAGES);
  const [targets, setTargets] = useState<TargetRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listTargets()
      .then(setTargets)
      .catch(() => setError(m.errors.load));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>{m.pickTitle}</h2>
        <Link className="secondary" to="/evaluate/audit">
          {m.pickAnother}
        </Link>
      </div>
      {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}
      {targets === null ? (
        <Spinner />
      ) : targets.length === 0 ? (
        <p className="muted">{m.pickEmpty}</p>
      ) : (
        <ul className="checkup-targets">
          {targets.map((target) => (
            <li key={target.target_id}>
              <div>
                <strong>{target.name}</strong>{" "}
                <span className="muted small">
                  {target.target_id}
                  {target.pinned_commit ? ` · ${target.pinned_commit.slice(0, 8)}` : ` · ${m.notPinned}`}
                </span>
                <div className="muted small" style={{ overflowWrap: "anywhere" }}>
                  {target.repository_url}
                </div>
              </div>
              <Link className="primary" to={`/evaluate/checkup/${target.target_id}`}>
                {m.check}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FindingCard({
  finding,
  objectives,
  developer,
  marked,
  open,
  onMark,
  onToggleWhy,
  onAsk
}: {
  finding: CheckupFinding;
  objectives: CheckupObjective[];
  developer: boolean;
  marked: boolean;
  open: boolean;
  onMark: () => void;
  onToggleWhy: () => void;
  onAsk: () => void;
}) {
  const m = useMessages(MESSAGES);
  const quiet = objectives.filter(
    (objective) =>
      finding.effects[objective].direction === "0" && !finding.effects[objective].note
  );
  return (
    <li className={`checkup-finding${marked ? " is-marked" : ""}`}>
      <button
        aria-label={finding.title}
        aria-pressed={marked}
        className="checkup-mark"
        onClick={onMark}
        type="button"
      >
        {marked ? "✓" : ""}
      </button>
      <div className="checkup-finding-body">
        <p className="checkup-finding-title">
          <strong>{finding.title}</strong>
          <span className={`badge ${KIND_BADGE[finding.kind]}`} title={m.kindHelp[finding.kind]}>
            {m.kind[finding.kind]}
          </span>
          {finding.tension ? <span className="badge error">{m.tension}</span> : null}
          {finding.private ? <span className="badge neutral">{m.privateFinding}</span> : null}
        </p>
        <p>{finding.plain}</p>
        <p className="muted">
          <strong>{m.todo}:</strong> {finding.todo}
        </p>
        {objectives
          .filter((objective) => !quiet.includes(objective))
          .map((objective) => {
            const effect = finding.effects[objective];
            return (
              <p className="muted" key={objective}>
                <strong>{m.objective[objective]}:</strong>{" "}
                {effect.direction !== "0" ? (
                  <span
                    className={`badge ${effect.direction === "+" ? "ok" : effect.direction === "-" ? "error" : "warn"}`}
                  >
                    {m.effect[effect.direction]}
                  </span>
                ) : null}{" "}
                {effect.note}
              </p>
            );
          })}
        {quiet.length > 0 ? (
          <p className="muted small">
            {m.noEffect(quiet.map((objective) => m.objective[objective].toLowerCase()).join(", "))}
          </p>
        ) : null}
        {finding.evidence ? (
          <p className="checkup-evidence">
            {m.seen}: {finding.evidence}
          </p>
        ) : null}
        {developer && finding.fix ? (
          <p className="checkup-evidence">
            {m.fix}: {finding.fix}
          </p>
        ) : null}
        <div className="row gap" style={{ flexWrap: "wrap" }}>
          <button aria-expanded={open} className="ghost small" onClick={onToggleWhy} type="button">
            {m.why}
          </button>
          <button className="ghost small" onClick={onAsk} type="button">
            {m.askAbout}
          </button>
        </div>
        {open ? <p className="callout small">{finding.why}</p> : null}
      </div>
    </li>
  );
}

function TargetCheckup({ targetId }: { targetId: string }) {
  const m = useMessages(MESSAGES);
  const { lang } = useLang();
  const navigate = useNavigate();

  const [report, setReport] = useState<CheckupReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [objectives, setObjectives] = useState<CheckupObjective[]>([]);
  const [developer, setDeveloper] = useState(false);
  const [runtimes, setRuntimes] = useState<string[] | null>(null);
  const [marked, setMarked] = useState<string[] | null>(null);
  const [whyOpen, setWhyOpen] = useState("");
  const [output, setOutput] = useState<Output>("");
  const [exported, setExported] = useState<CheckupExport | null>(null);
  const [exporting, setExporting] = useState(false);

  const [context, setContext] = useState(() => loadPrivate(targetId).context);
  const [terms, setTerms] = useState<string[]>(() => loadPrivate(targetId).terms);
  const [newTerm, setNewTerm] = useState("");

  const [models, setModels] = useState<ModelOption[]>([]);
  const [model, setModel] = useState("");
  const [question, setQuestion] = useState("");
  const [about, setAbout] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<CheckupAnswer | null>(null);

  useEffect(() => {
    let active = true;
    api
      .getCheckup(targetId, objectives, lang)
      .then((next) => {
        if (!active) return;
        setReport(next);
        setError(null);
        // First load: the safe fixes are marked, since they need no decision.
        setMarked((current) =>
          current ??
          next.findings.filter((item) => item.kind === "safe" && !item.private).map((item) => item.id)
        );
        setRuntimes((current) => current ?? next.context_load.map((row) => row.runtime));
      })
      .catch((cause: Error) => {
        if (active) setError(cause.message);
      });
    return () => {
      active = false;
    };
  }, [targetId, objectives, lang]);

  // The assistant's model menu. A catalog the lab cannot reach is not an error:
  // the question then goes to the lab's own default model.
  useEffect(() => {
    api
      .listModels(false)
      .then((catalog) => setModels(catalog.models))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    savePrivate(targetId, context, terms);
  }, [targetId, context, terms]);

  const markedIds = useMemo(() => marked ?? [], [marked]);

  // Only the answer to the latest request is shown: a slower, older one must
  // not put a previous selection behind the GitHub link or the ad hoc task.
  const exportRequest = useRef(0);
  const refreshExport = useCallback(() => {
    const request = ++exportRequest.current;
    setExporting(true);
    api
      .exportCheckup(targetId, {
        finding_ids: markedIds,
        objectives,
        hide_terms: terms,
        lang
      })
      .then((next) => {
        if (request !== exportRequest.current) return;
        setExported(next);
        setError(null);
      })
      .catch((cause: Error) => {
        if (request === exportRequest.current) setError(cause.message);
      })
      .finally(() => {
        if (request === exportRequest.current) setExporting(false);
      });
  }, [targetId, markedIds, objectives, terms, lang]);

  // The preview follows what is marked, the objectives and the hidden terms.
  useEffect(() => {
    if (output === "issue" || output === "prompt" || output === "apply") refreshExport();
  }, [output, refreshExport]);

  const toggleObjective = (objective: CheckupObjective) =>
    setObjectives((current) =>
      current.includes(objective)
        ? current.filter((item) => item !== objective)
        : [...current, objective]
    );

  const toggleMark = (id: string) =>
    setMarked((current) => {
      const list = current ?? [];
      return list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
    });

  const addTerm = () => {
    const term = newTerm.trim();
    if (term.length >= 2 && !terms.some((item) => item.toLowerCase() === term.toLowerCase())) {
      setTerms([...terms, term]);
    }
    setNewTerm("");
  };

  const ask = () => {
    const text = question.trim();
    if (!text) return;
    setAsking(true);
    setAnswer(null);
    api
      .askCheckup(targetId, {
        question: text,
        context,
        objectives,
        finding_id: about,
        model,
        lang
      })
      .then((next) => {
        setAnswer(next);
        setError(null);
      })
      .catch((cause: Error) => setError(cause.message))
      .finally(() => setAsking(false));
  };

  const applySuggestion = () => {
    if (!answer) return;
    if (answer.mark.length > 0) {
      setMarked((current) => Array.from(new Set([...(current ?? []), ...answer.mark])));
    }
    if (answer.objectives.length > 0) {
      setObjectives((current) => Array.from(new Set([...current, ...answer.objectives])));
    }
    setAnswer({ ...answer, mark: [], objectives: [] });
  };

  if (report === null) {
    return error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : <Spinner />;
  }

  const rule = report.decision_rule;
  const showLoad = objectives.length === 0 || objectives.includes("tokens");
  const loads = report.context_load.filter((row) => (runtimes ?? []).includes(row.runtime));
  const scale = Math.max(report.budget_tokens * 1.6, ...report.context_load.map((row) => row.tokens));
  const aboutFinding = report.findings.find((item) => item.id === about);
  const outputs: { id: Output; label: string; show: boolean }[] = [
    { id: "issue", label: m.outIssue, show: true },
    { id: "prompt", label: m.outPrompt, show: true },
    { id: "apply", label: m.outApply, show: developer },
    { id: "measure", label: m.outMeasure, show: developer }
  ];
  const removed = exported
    ? Object.entries(exported.issue.removed).map(([kind, count]) => {
        const label =
          (m.removedKind as Record<string, string>)[kind] ?? m.removedKind.credential;
        return `${count} × ${label}`;
      })
    : [];

  return (
    <>
      {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}

      <div className="panel checkup-intake">
        <div className="checkup-row">
          <span className="checkup-key">{m.whoLabel}</span>
          <div className="chip-row">
            <button className={`chip${developer ? "" : " active"}`} onClick={() => setDeveloper(false)} type="button">
              {m.whoNoDev}
            </button>
            <button className={`chip${developer ? " active" : ""}`} onClick={() => setDeveloper(true)} type="button">
              {m.whoDev}
            </button>
          </div>
        </div>
        <div className="checkup-row">
          <span className="checkup-key">{m.optimizeLabel}</span>
          <div>
            <div className="chip-row">
              <button
                className={`chip${objectives.length === 0 ? " active" : ""}`}
                onClick={() => setObjectives([])}
                type="button"
              >
                {m.general}
              </button>
              {OBJECTIVES.map((objective) => (
                <button
                  aria-pressed={objectives.includes(objective)}
                  className={`chip${objectives.includes(objective) ? " active" : ""}`}
                  key={objective}
                  onClick={() => toggleObjective(objective)}
                  type="button"
                >
                  {m.objective[objective]}
                </button>
              ))}
            </div>
            <p className="muted small" style={{ margin: "6px 0 0" }}>
              {m.several}
            </p>
          </div>
        </div>
        {report.context_load.length > 0 ? (
          <div className="checkup-row">
            <span className="checkup-key">{m.forLabel}</span>
            <div className="chip-row">
              {report.context_load.map((row) => {
                const on = (runtimes ?? []).includes(row.runtime);
                return (
                  <button
                    aria-pressed={on}
                    className={`chip${on ? " active" : ""}`}
                    key={row.runtime}
                    onClick={() =>
                      setRuntimes((current) => {
                        const list = current ?? [];
                        return on ? list.filter((item) => item !== row.runtime) : [...list, row.runtime];
                      })
                    }
                    type="button"
                  >
                    {row.name}
                  </button>
                );
              })}
            </div>
          </div>
        ) : null}
        {rule.kind !== "none" ? (
          <div className="checkup-row">
            <span className="checkup-key">{m.decidedLabel}</span>
            <p style={{ margin: 0 }}>
              {m.rule[rule.kind]} {rule.floor ? <span className="badge ok">{m.floor}</span> : null}
            </p>
          </div>
        ) : null}
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0 }}>
          {m.headline(report.name, report.summary.ok, report.summary.improve)}
        </h2>
        <p className="muted">{m.headlineHint(report.commit.slice(0, 12))}</p>
        {report.pinned ? null : <p className="callout callout--warning small">{m.unpinned}</p>}
        {report.passing.length > 0 ? (
          <p className="muted small">
            <strong>{m.fine}:</strong> {report.passing.map((item) => item.title).join(" · ")}
          </p>
        ) : null}
        {report.summary.not_applicable > 0 ? (
          <p className="muted small">{m.notChecked(report.summary.not_applicable)}</p>
        ) : null}
      </div>

      {showLoad && loads.length > 0 ? (
        <div className="panel">
          <h3 style={{ marginTop: 0 }}>{m.loadTitle}</h3>
          <div className="checkup-load">
            {loads.map((row) => (
              <div className="checkup-load-row" key={row.runtime}>
                <span>{row.name}</span>
                <span className="checkup-load-track">
                  <span
                    className={`checkup-load-fill${row.over_budget ? " is-over" : ""}`}
                    style={{ width: `${Math.min(100, (row.tokens / scale) * 100).toFixed(1)}%` }}
                  />
                  <span
                    className="checkup-load-mark"
                    style={{ left: `${((report.budget_tokens / scale) * 100).toFixed(1)}%` }}
                  />
                </span>
                <span className="muted small checkup-load-number">
                  {m.tokens(formatNumber(row.tokens, lang))}
                  {row.runtime === "opencode"
                    ? ` · ${m.localShare(((row.tokens / LOCAL_WINDOW_TOKENS) * 100).toFixed(0))}`
                    : ""}
                  {developer
                    ? ` · ${row.files.map((file) => `${file.path} ${formatNumber(file.tokens, lang)}`).join(", ")}`
                    : ""}
                </span>
              </div>
            ))}
          </div>
          <p className="muted small">{m.loadHint(formatNumber(report.budget_tokens, lang))}</p>
        </div>
      ) : null}

      {report.findings.length === 0 ? (
        <p className="callout callout--ok">{m.noFindings}</p>
      ) : (
        <ul className="checkup-findings">
          {report.findings.map((finding) => (
            <FindingCard
              developer={developer}
              finding={finding}
              key={finding.id}
              marked={markedIds.includes(finding.id)}
              objectives={report.objectives}
              onAsk={() => {
                setAbout(finding.id);
                document.getElementById("checkup-question")?.focus();
              }}
              onMark={() => toggleMark(finding.id)}
              onToggleWhy={() => setWhyOpen(whyOpen === finding.id ? "" : finding.id)}
              open={whyOpen === finding.id}
            />
          ))}
        </ul>
      )}

      <div className="panel">
        <div className="panel-head">
          <h3>{m.withMarked(markedIds.length)}</h3>
          <div className="chip-row">
            {outputs
              .filter((item) => item.show)
              .map((item) => (
                <button
                  aria-pressed={output === item.id}
                  className={`chip${output === item.id ? " active" : ""}`}
                  key={item.id}
                  onClick={() => setOutput(output === item.id ? "" : item.id)}
                  type="button"
                >
                  {item.label}
                </button>
              ))}
          </div>
        </div>
        {output === "" ? <p className="muted small">{m.outHint}</p> : null}
        {output !== "" && output !== "measure" && markedIds.length === 0 ? (
          <p className="callout callout--warning small">{m.markOne}</p>
        ) : null}

        {output === "issue" && exported && !exporting ? (
          <div className="checkup-output">
            <h4>{m.issueTitle}</h4>
            <p className="muted small">{m.issueHint}</p>
            <p>
              <strong>{exported.issue.title}</strong>
            </p>
            <pre className="checkup-pre">{exported.issue.body}</pre>
            <p className="muted small">
              {removed.length > 0 ? m.issueRemoved(removed.join(", ")) : m.issueNothingRemoved}
            </p>
            {exported.issue.excluded_private.length > 0 ? (
              <p className="callout callout--warning small">
                {m.issuePrivate(exported.issue.excluded_private.length)}
              </p>
            ) : null}
            {exported.issue.url === "" ? (
              <p className="muted small">{m.issueNoGithub}</p>
            ) : exported.issue.body_in_url ? null : (
              <p className="muted small">{m.issuePaste}</p>
            )}
            <div className="row gap" style={{ flexWrap: "wrap", alignItems: "center" }}>
              {exported.issue.url ? (
                <a className="primary" href={exported.issue.url} rel="noreferrer" target="_blank">
                  {m.openGithub}
                </a>
              ) : null}
              <CopyButton m={m} text={`# ${exported.issue.title}\n\n${exported.issue.body}`} />
            </div>
          </div>
        ) : null}

        {output === "prompt" && exported && !exporting ? (
          <div className="checkup-output">
            <h4>{m.promptTitle}</h4>
            <p className="muted small">{m.promptHint}</p>
            <pre className="checkup-pre">{exported.prompt}</pre>
            <CopyButton m={m} text={exported.prompt} />
          </div>
        ) : null}

        {output === "apply" && exported && !exporting ? (
          <div className="checkup-output">
            <h4>{m.applyTitle}</h4>
            <p className="muted small">{m.applyHint}</p>
            <pre className="checkup-pre">{exported.prompt}</pre>
            <button
              className="primary"
              disabled={markedIds.length === 0}
              onClick={() =>
                navigate(
                  `/adhoc?title=${encodeURIComponent(`${m.title}: ${report.name}`)}&prompt=${encodeURIComponent(exported.prompt)}`
                )
              }
              type="button"
            >
              {m.applyOpen}
            </button>
          </div>
        ) : null}

        {output === "measure" ? (
          <div className="checkup-output">
            <h4>{m.measureTitle}</h4>
            <p className="muted small">{m.measureHint}</p>
            <p>{m.measureToday}</p>
            <ul>
              <li>
                <Link to="/evaluate/audit">{m.measureCases}</Link>
              </li>
              <li>
                <Link to={`/evidence/repositories/${targetId}`}>{m.measurePresets}</Link>
              </li>
            </ul>
            <p className="callout small">{m.measureGap}</p>
          </div>
        ) : null}
        {exporting && output !== "measure" && output !== "" ? <Spinner /> : null}
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0 }}>{m.privacyTitle}</h3>
        <label className="field">
          <span>{m.contextLabel}</span>
          <textarea
            onChange={(event) => setContext(event.target.value)}
            placeholder={m.contextPlaceholder}
            rows={3}
            value={context}
          />
        </label>
        <p className="muted small">{m.contextHint}</p>
        <p style={{ marginBottom: 6 }}>
          <strong>{m.termsLabel}</strong>
        </p>
        <div className="chip-row">
          {terms.map((term) => (
            <button
              aria-label={m.remove(term)}
              className="chip active"
              key={term}
              onClick={() => setTerms(terms.filter((item) => item !== term))}
              type="button"
            >
              {term} ×
            </button>
          ))}
        </div>
        <div className="row gap" style={{ marginTop: 8, flexWrap: "wrap" }}>
          <input
            aria-label={m.termsLabel}
            onChange={(event) => setNewTerm(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") addTerm();
            }}
            placeholder={m.termsPlaceholder}
            style={{ flex: "1 1 220px" }}
            value={newTerm}
          />
          <button className="secondary" onClick={addTerm} type="button">
            {m.add}
          </button>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head">
          <h3>{m.assistantTitle}</h3>
          <label className="row gap small" style={{ alignItems: "center" }}>
            <span className="muted">{m.model}</span>
            <select onChange={(event) => setModel(event.target.value)} value={model}>
              <option value="">{m.modelDefault}</option>
              {models.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label || item.id}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="muted small">{m.assistantHint}</p>
        {aboutFinding ? (
          <p className="small">
            <span className="badge neutral">{m.questionAbout(aboutFinding.title)}</span>{" "}
            <button className="ghost small" onClick={() => setAbout("")} type="button">
              {m.clearAbout}
            </button>
          </p>
        ) : null}
        <div className="row gap" style={{ flexWrap: "wrap" }}>
          <input
            id="checkup-question"
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") ask();
            }}
            placeholder={m.questionPlaceholder}
            style={{ flex: "1 1 320px" }}
            value={question}
          />
          <button className="primary" disabled={asking || question.trim() === ""} onClick={ask} type="button">
            {asking ? m.asking : m.send}
          </button>
        </div>
        {answer ? (
          <div className="callout" style={{ marginTop: 12, flexDirection: "column" }}>
            <p style={{ whiteSpace: "pre-wrap" }}>{answer.answer}</p>
            <p className="muted small">{m.answeredBy(answer.model)}</p>
            {answer.mark.length > 0 || answer.objectives.length > 0 ? (
              <div className="row gap" style={{ flexWrap: "wrap", alignItems: "center" }}>
                <span className="small">
                  {answer.mark.length > 0 ? m.suggestion(answer.mark.length) : ""}{" "}
                  {answer.objectives.length > 0
                    ? m.suggestionGoals(answer.objectives.map((item) => m.objective[item]).join(", "))
                    : ""}
                </span>
                <button className="secondary" onClick={applySuggestion} type="button">
                  {m.applySuggestion}
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </>
  );
}

export function Checkup() {
  const m = useMessages(MESSAGES);
  const { targetId } = useParams();

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow hub-eyebrow">
            <IconSearch size={14} />
            {m.eyebrow}
          </p>
          <h1>{m.title}</h1>
          <p className="lede">{m.lede}</p>
        </div>
        {targetId ? (
          <Link className="secondary" style={{ whiteSpace: "nowrap" }} to="/evaluate/checkup">
            {m.back}
          </Link>
        ) : null}
      </header>
      {targetId ? <TargetCheckup key={targetId} targetId={targetId} /> : <TargetPicker />}
    </section>
  );
}
