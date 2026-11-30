import { useEffect, useState } from "react";
import { api } from "../api";
import { formRows, topicLabel, turnOffsets } from "../interview.mjs";
import type { InterviewRecord } from "../types";
import { defineMessages, useMessages } from "../i18n";

const messages = defineMessages({
  en: {
    loading: "Loading the interview…",
    missing: "No graded interview for this run.",
    eyebrow: "INTERVIEW / GRADED EPISODE",
    note: "Every question the grader accepted, with the synthetic patient's reply as the lab's simulator gave it, in order.",
    interviewer: "Model",
    patient: "Patient",
    asks: (asks: number, par: number | null | undefined) => `${asks} asks${par ? ` · par ${par}` : ""}`,
    coverage: (c: number) => `coverage ${Math.round(c * 100)}%`,
    items: (a: number) => `items right ${Math.round(a * 100)}%`,
    invalid: (why: string) => `Episode not valid: ${why}. Turns are shown up to where it broke.`,
    noTurns: "The model asked nothing.",
    form: "Form handed in",
    noForm: "No form was handed in.",
    yes: "yes",
    no: "no",
  },
  es: {
    loading: "Cargando la entrevista…",
    missing: "Este run no tiene una entrevista calificada.",
    eyebrow: "ENTREVISTA / EPISODIO CALIFICADO",
    note: "Cada pregunta que aceptó el grader, con la respuesta del paciente sintético tal como la dio el simulador del lab, en orden.",
    interviewer: "Modelo",
    patient: "Paciente",
    asks: (asks: number, par: number | null | undefined) => `${asks} preguntas${par ? ` · par ${par}` : ""}`,
    coverage: (c: number) => `cobertura ${Math.round(c * 100)}%`,
    items: (a: number) => `ítems correctos ${Math.round(a * 100)}%`,
    invalid: (why: string) => `Episodio no válido: ${why}. Se muestran los turnos hasta donde se rompió.`,
    noTurns: "El modelo no hizo ninguna pregunta.",
    form: "Formulario entregado",
    noForm: "No entregó formulario.",
    yes: "sí",
    no: "no",
  },
});

/** Read a graded patient interview turn by turn, and the form handed in. */
export function InterviewView({ runId }: { runId: string }) {
  const m = useMessages(messages);
  const [record, setRecord] = useState<InterviewRecord | null>(null);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let alive = true;
    api
      .getInterview(runId)
      .then((value) => alive && setRecord(value))
      .catch(() => alive && setLoadError(m.missing));
    return () => {
      alive = false;
    };
  }, [runId, m.missing]);

  if (loadError) return <p className="muted">{loadError}</p>;
  if (!record) return <p className="muted">{m.loading}</p>;

  const offsets = turnOffsets(record.turns);
  const rows = formRows(record.submission);
  const facts = [
    typeof record.asks === "number" ? m.asks(record.asks, record.par_asks) : null,
    typeof record.coverage === "number" ? m.coverage(record.coverage) : null,
    typeof record.item_accuracy === "number" ? m.items(record.item_accuracy) : null,
  ].filter(Boolean);

  return (
    <div className="interview">
      <p className="interview-eyebrow">{m.eyebrow}</p>
      <p className="muted small">
        {m.note} {facts.join(" · ")}
      </p>
      {!record.valid && record.invalid_reason ? (
        <p className="interview-invalid" role="status">
          {m.invalid(record.invalid_reason)}
        </p>
      ) : null}
      <div className="interview-layout">
        <ol className="interview-turns" aria-label={m.eyebrow}>
          {record.turns.length === 0 ? <li className="muted">{m.noTurns}</li> : null}
          {record.turns.map((turn, index) => (
            <li className="interview-turn" key={index}>
              <div className="interview-meta">
                <span className="interview-index">#{index + 1}</span>
                <span className="interview-topic">{topicLabel(turn.topic)}</span>
                {offsets[index] !== null ? (
                  <span className="interview-time">+{offsets[index]!.toFixed(1)} s</span>
                ) : null}
              </div>
              <div className="interview-bubble interview-bubble--model">
                <span className="interview-who">{m.interviewer}</span>
                <p>{turn.wording || "—"}</p>
              </div>
              <div className="interview-bubble interview-bubble--patient">
                <span className="interview-who">{m.patient}</span>
                <p>{turn.reply}</p>
              </div>
            </li>
          ))}
        </ol>
        <aside className="interview-form">
          <h3>{m.form}</h3>
          {rows.length === 0 ? <p className="muted small">{m.noForm}</p> : null}
          <dl>
            {rows.map((row) => (
              <div className="interview-form-row" key={row.key}>
                <dt>{row.label}</dt>
                <dd>
                  {row.list ? (
                    <ul>
                      {row.list.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  ) : row.flag !== null ? (
                    <span className={row.flag ? "interview-flag interview-flag--on" : "interview-flag"}>
                      {row.flag ? m.yes : m.no}
                    </span>
                  ) : (
                    row.value
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </aside>
      </div>
    </div>
  );
}
