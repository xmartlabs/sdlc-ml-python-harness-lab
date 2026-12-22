import { useEffect, useState } from "react";

import { api } from "../api";
import { formatRelative } from "../dates";
import { defineMessages, useMessages } from "../i18n";
import type { RunRecord } from "../types";

// Pause and continue (ADR-0122). Pausing freezes the run's container in the
// middle of its step, so the computer can be closed and moved; continuing lets
// it go on from there. Continue is only enabled while the run is paused.

const CONFIRM_MS = 1500;

const MESSAGES = defineMessages({
  en: {
    pause: "Pause",
    pausing: "Pausing…",
    unpause: "Continue",
    continuing: "Continuing…",
    pauseHint: "Freezes the run where it is. You can close the computer and continue later.",
    unpauseHint: "The run goes on from the exact point where it was paused.",
    notPausedHint: "Enabled while the run is paused.",
    paused: (age: string) => `Paused ${age}.`,
    advice:
      "You can close the computer and move. Restarting it or Docker loses the step in progress; the finished steps are kept.",
    queue: "The runs behind it wait until you continue or cancel this one."
  },
  es: {
    pause: "Pausar",
    pausing: "Pausando…",
    unpause: "Continuar",
    continuing: "Continuando…",
    pauseHint: "Congela la corrida donde está. Podés cerrar la compu y continuar después.",
    unpauseHint: "La corrida sigue desde el punto exacto donde se pausó.",
    notPausedHint: "Se activa cuando la corrida está en pausa.",
    paused: (age: string) => `En pausa ${age}.`,
    advice:
      "Podés cerrar la compu y moverte. Si reiniciás la compu o Docker se pierde el paso en curso; los pasos terminados quedan.",
    queue: "Las corridas de atrás esperan hasta que continúes o canceles esta."
  }
});

type Pausable = Pick<
  RunRecord,
  "run_id" | "state" | "cancel_requested" | "pause_requested" | "paused_at"
>;

type Props = {
  run: Pausable;
  className?: string;
  onChange: () => void;
  onError: (message: string) => void;
};

export function RunPauseButtons({ run, className, onChange, onError }: Props) {
  const m = useMessages(MESSAGES);
  const [sending, setSending] = useState(false);
  const paused = Boolean(run.paused_at);
  // The worker acts on a request about a second after it is made.
  const pausing = Boolean(run.pause_requested) && !paused;
  const continuing = paused && !run.pause_requested;
  const unsettled = run.state === "running" && (pausing || continuing);

  useEffect(() => {
    if (!unsettled) {
      return undefined;
    }
    const timer = window.setInterval(onChange, CONFIRM_MS);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unsettled, run.run_id]);

  if (run.state !== "running") {
    return null;
  }

  const send = (request: Promise<RunRecord>) => {
    setSending(true);
    request
      .then(onChange)
      .catch((error: Error) => onError(error.message))
      .finally(() => setSending(false));
  };
  const locked = sending || unsettled || Boolean(run.cancel_requested);

  return (
    <>
      <button
        className={className}
        disabled={locked || paused}
        onClick={() => send(api.pauseRun(run.run_id))}
        title={m.pauseHint}
        type="button"
      >
        {pausing ? m.pausing : m.pause}
      </button>
      <button
        className={className}
        disabled={locked || !paused}
        onClick={() => send(api.unpauseRun(run.run_id))}
        title={paused ? m.unpauseHint : m.notPausedHint}
        type="button"
      >
        {continuing ? m.continuing : m.unpause}
      </button>
    </>
  );
}

/** Says, on the run's page, that it is paused and what is safe meanwhile. */
export function RunPausedNotice({ pausedAt }: { pausedAt: string }) {
  const m = useMessages(MESSAGES);
  return (
    <div className="callout" role="status">
      <div>
        <p>
          <strong>{m.paused(formatRelative(pausedAt))}</strong> {m.advice}
        </p>
        <p className="muted small">{m.queue}</p>
      </div>
    </div>
  );
}
