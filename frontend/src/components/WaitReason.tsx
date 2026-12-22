import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { formatRelative } from "../dates";
import { defineMessages, useMessages } from "../i18n";
import type { RunWait } from "../types";

// Why a pending run has not started. "Pending" alone reads as stuck, and the
// run in the way may already show as completed while the worker grades it.

const REFRESH_MS = 5000;

const MESSAGES = defineMessages({
  en: {
    waitingFor: "Waiting for ",
    executing: ", which is running",
    paused: ", which is paused: continue or cancel it and the queue moves on",
    grading: ", which has finished and is being graded",
    step: (step: number, total: number) => ` (step ${step} of ${total})`,
    queuedToo: ", which is waiting too",
    since: (age: string) => ` · ${age}`,
    task: (name: string) => `another task of the lab (${name})`,
    ahead: (n: number) => (n === 1 ? " · 1 more ahead in the queue" : ` · ${n} more ahead in the queue`),
    sharedTree: " · one of the two changes the lab's skills, so they cannot run together",
    next: "It is next: it starts in a moment.",
    nextAfter: (n: number) => (n === 1 ? "1 task goes first." : `${n} tasks go first.`),
    noWorker: (lane: string) => `No worker is answering for the "${lane}" queue. Check System → Health.`,
    notQueued: "It is in no queue, so it will not start by itself. Cancel it and retry it.",
    noNeed: "It starts by itself. Cancelling and creating it again does not make it start sooner."
  },
  es: {
    waitingFor: "Esperando a ",
    executing: ", que está corriendo",
    paused: ", que está en pausa: continuala o cancelala y la cola sigue",
    grading: ", que ya terminó y se está corrigiendo",
    step: (step: number, total: number) => ` (paso ${step} de ${total})`,
    queuedToo: ", que también está esperando",
    since: (age: string) => ` · ${age}`,
    task: (name: string) => `otra tarea del lab (${name})`,
    ahead: (n: number) => (n === 1 ? " · hay 1 más adelante en la cola" : ` · hay ${n} más adelante en la cola`),
    sharedTree: " · una de las dos cambia las skills del lab, así que no pueden correr juntas",
    next: "Es la próxima: arranca en un momento.",
    nextAfter: (n: number) => (n === 1 ? "Hay 1 tarea antes." : `Hay ${n} tareas antes.`),
    noWorker: (lane: string) => `Ningún worker responde por la cola "${lane}". Revisá Sistema → Estado.`,
    notQueued: "No está en ninguna cola, así que no va a arrancar sola. Cancelala y reintentala.",
    noNeed: "Arranca sola. Cancelarla y crearla de nuevo no la adelanta."
  }
});

export function WaitReason({ wait }: { wait: RunWait }) {
  const m = useMessages(MESSAGES);
  if (wait.kind === "no_worker") {
    return <>{m.noWorker(wait.lane)}</>;
  }
  if (wait.kind === "not_queued") {
    return <>{m.notQueued}</>;
  }
  const blocker = wait.blocker;
  if (!blocker) {
    return <>{wait.ahead > 0 ? m.nextAfter(wait.ahead) : m.next}</>;
  }
  const isRun = blocker.task === "execute_run" && blocker.subject;
  let doing: ReactNode = null;
  if (blocker.phase === "executing") {
    doing = m.executing;
  } else if (blocker.phase === "paused") {
    doing = m.paused;
  } else if (blocker.phase === "waiting") {
    doing = m.queuedToo;
  } else if (blocker.phase === "grading") {
    doing = (
      <>
        {m.grading}
        {blocker.step !== null && blocker.total !== null ? m.step(blocker.step, blocker.total) : null}
      </>
    );
  }
  return (
    <>
      {m.waitingFor}
      {isRun ? (
        <Link to={`/advanced/runs/${blocker.subject}`}>{blocker.subject}</Link>
      ) : (
        m.task(blocker.task)
      )}
      {doing}
      {blocker.since ? m.since(formatRelative(blocker.since)) : null}
      {wait.kind === "shared_tree" ? m.sharedTree : null}
      {wait.ahead > 0 ? m.ahead(wait.ahead) : null}
    </>
  );
}

/** The reason on the run's own page, refreshed while the run is pending. */
export function RunWaitNotice({ runId }: { runId: string }) {
  const m = useMessages(MESSAGES);
  const [wait, setWait] = useState<RunWait | null>(null);

  useEffect(() => {
    let active = true;
    setWait(null);
    const load = () => {
      api
        .getRunWaiting(runId)
        .then((result) => active && setWait(result.waiting))
        .catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [runId]);

  if (!wait) {
    return null;
  }
  const stuck = wait.kind === "no_worker" || wait.kind === "not_queued";
  return (
    <div className={stuck ? "callout callout--warning" : "callout"} role="status">
      <div>
        <p>
          <WaitReason wait={wait} />
        </p>
        {/* Behind a paused run it does not start by itself: someone has to act. */}
        {stuck || wait.blocker?.phase === "paused" ? null : (
          <p className="muted small">{m.noNeed}</p>
        )}
      </div>
    </div>
  );
}
