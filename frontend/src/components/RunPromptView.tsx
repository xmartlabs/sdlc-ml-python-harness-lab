import { useEffect, useState } from "react";
import { api } from "../api";
import { defineMessages, useMessages } from "../i18n";
import type { RunPrompts } from "../types";
import { Markdown } from "./Markdown";

const messages = defineMessages({
  en: {
    loading: "Loading the prompts…",
    missing: "This run's prompts could not be read.",
    instruction: "Your instruction",
    instructionNote: (parent: string) =>
      `What you asked when you continued ${parent}. It is the one input that differs from that run.`,
    first: "Prompt at step 1",
    firstNote:
      "Exactly what the agent received to start, as the runner wrote it: the lab's preamble, then the case's prompt or your instruction.",
    noPrompt: "The runner has not written this run's prompt yet.",
    later: "Later steps",
    laterNote: "From step 2 on, each step gets a short message; the agent goes on from the workspace and its own notes.",
    step: (n: number) => `Step ${n}`,
    cut: "Cut here: the file is longer than the page shows.",
    copy: "Copy",
    copied: "Copied",
  },
  es: {
    loading: "Cargando los prompts…",
    missing: "No se pudieron leer los prompts de esta corrida.",
    instruction: "Tu instrucción",
    instructionNote: (parent: string) =>
      `Lo que pediste al continuar ${parent}. Es lo único que cambia respecto de esa corrida.`,
    first: "Prompt del paso 1",
    firstNote:
      "Exactamente lo que recibió el agente para empezar, tal como lo escribió el runner: el preámbulo del lab y después el prompt del caso o tu instrucción.",
    noPrompt: "El runner todavía no escribió el prompt de esta corrida.",
    later: "Pasos siguientes",
    laterNote:
      "Desde el paso 2, cada paso recibe un mensaje corto; el agente sigue a partir del workspace y de sus propias notas.",
    step: (n: number) => `Paso ${n}`,
    cut: "Cortado acá: el archivo es más largo de lo que muestra la página.",
    copy: "Copiar",
    copied: "Copiado",
  },
});

function CopyButton({ text }: { text: string }) {
  const m = useMessages(messages);
  const [done, setDone] = useState(false);
  return (
    <button
      className="run-prompt-copy"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1500);
        });
      }}
      type="button"
    >
      {done ? m.copied : m.copy}
    </button>
  );
}

/** What a run was told: the operator's instruction, step 1's prompt, later steps. */
export function RunPromptView({ runId, parentRunId }: { runId: string; parentRunId?: string | null }) {
  const m = useMessages(messages);
  const [prompts, setPrompts] = useState<RunPrompts | null>(null);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let alive = true;
    setPrompts(null);
    setLoadError("");
    api
      .getRunPrompts(runId)
      .then((value) => alive && setPrompts(value))
      .catch(() => alive && setLoadError(m.missing));
    return () => {
      alive = false;
    };
  }, [runId, m.missing]);

  if (loadError) return <p className="muted">{loadError}</p>;
  if (!prompts) return <p className="muted">{m.loading}</p>;

  return (
    <div className="run-prompts">
      {prompts.continuation_prompt ? (
        <section className="panel run-prompt-block">
          <div className="panel-head">
            <h3>{m.instruction}</h3>
            <CopyButton text={prompts.continuation_prompt} />
          </div>
          <p className="muted small">{m.instructionNote(parentRunId || "—")}</p>
          <div className="run-prompt-body">
            <Markdown>{prompts.continuation_prompt}</Markdown>
          </div>
        </section>
      ) : null}
      <section className="panel run-prompt-block">
        <div className="panel-head">
          <h3>{m.first}</h3>
          {prompts.prompt ? <CopyButton text={prompts.prompt} /> : null}
        </div>
        <p className="muted small">{m.firstNote}</p>
        {prompts.prompt ? (
          <pre className="run-prompt-text">{prompts.prompt}</pre>
        ) : (
          <p className="muted">{m.noPrompt}</p>
        )}
        {prompts.prompt_truncated ? <p className="muted small">{m.cut}</p> : null}
      </section>
      {prompts.steps.length > 0 ? (
        <section className="panel run-prompt-block">
          <div className="panel-head">
            <h3>{m.later}</h3>
          </div>
          <p className="muted small">{m.laterNote}</p>
          {prompts.steps.map((item) => (
            <details className="run-prompt-step" key={item.step}>
              <summary>{m.step(item.step)}</summary>
              <pre className="run-prompt-text">{item.prompt}</pre>
              {item.truncated ? <p className="muted small">{m.cut}</p> : null}
            </details>
          ))}
        </section>
      ) : null}
    </div>
  );
}
