import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { formatRelative } from "../dates";
import { ErrorBanner } from "../components/ErrorBanner";
import { RunPauseButtons } from "../components/RunPause";
import { Spinner } from "../components/Spinner";
import { StateBadge } from "../components/StateBadge";
import { WaitReason } from "../components/WaitReason";
import { IconSettings } from "../components/icons";
import { defineMessages, useMessages } from "../i18n";
import type { ActiveRun, ActiveSandbox, ActivityReport } from "../types";

/**
 * System → Active now: what the lab has running, and a stop button for each.
 *
 * Sandboxes (a Play game, a terminal or a desktop opened from a run) come first:
 * they stay up until someone stops them. Runs in the queue or executing come
 * second; cancelling one grades the work it left (ADR-0080), as on the run page.
 * The list is what the lab's database says, refreshed every few seconds. On
 * open (and on *Check containers*) the worker first matches the sandbox rows to
 * the containers docker really has, so a sandbox that died stops showing as up.
 */

const REFRESH_MS = 5000;
// The worker's check takes a moment; read again once it is likely done.
const AFTER_CHECK_MS = 3000;

const MESSAGES = defineMessages({
  en: {
    system: "System",
    title: "Active now",
    lede: "Sandboxes left open and runs in the queue or executing. Refreshes every 5 s.",
    check: "Check containers",
    checking: "Checking…",
    checkHint: "Asks docker which sandboxes are really up and clears the ones that are gone.",
    sandboxes: "Sandboxes",
    sandboxesHint: "Play games, terminals and desktops opened from a run. They stay up until stopped.",
    runs: "Runs",
    runsHint: "Waiting in the queue or executing in a container.",
    colRun: "Run",
    colKind: "Kind",
    colStatus: "Status",
    colSince: "Since",
    colCase: "Case",
    colModel: "Model",
    colLane: "Lane",
    kinds: { play: "play", web: "web game", terminal: "terminal", desktop: "desktop" } as Record<ActiveSandbox["kind"], string>,
    statuses: { starting: "starting", running: "up" } as Record<ActiveSandbox["status"], string>,
    open: "Open",
    stop: "Stop",
    stopAll: (count: number) => `Stop all ${count}`,
    stopping: "Stopping…",
    cancel: "Cancel",
    cancelling: "Cancelling…",
    cancelConfirm: (runId: string) =>
      `Cancel run "${runId}"? It is graded on the work it left, as from the run page.`,
    noSandboxes: "No sandbox is open.",
    noRuns: "No run is queued or executing.",
    errors: {
      load: "Could not read what is running.",
      stop: "Could not stop it."
    }
  },
  es: {
    system: "Sistema",
    title: "Activo ahora",
    lede: "Sandboxes que quedaron abiertos y corridas en cola o ejecutándose. Se actualiza cada 5 s.",
    check: "Revisar contenedores",
    checking: "Revisando…",
    checkHint: "Le pregunta a docker qué sandboxes siguen prendidos y limpia los que ya no están.",
    sandboxes: "Sandboxes",
    sandboxesHint: "Juegos de Play, terminales y escritorios abiertos desde una corrida. Siguen prendidos hasta que los parás.",
    runs: "Corridas",
    runsHint: "Esperando en la cola o ejecutándose en un contenedor.",
    colRun: "Corrida",
    colKind: "Tipo",
    colStatus: "Estado",
    colSince: "Desde",
    colCase: "Caso",
    colModel: "Modelo",
    colLane: "Carril",
    kinds: { play: "play", web: "juego web", terminal: "terminal", desktop: "escritorio" } as Record<ActiveSandbox["kind"], string>,
    statuses: { starting: "arrancando", running: "prendido" } as Record<ActiveSandbox["status"], string>,
    open: "Abrir",
    stop: "Parar",
    stopAll: (count: number) => `Parar los ${count}`,
    stopping: "Parando…",
    cancel: "Cancelar",
    cancelling: "Cancelando…",
    cancelConfirm: (runId: string) =>
      `¿Cancelar la corrida "${runId}"? Se califica con el trabajo que dejó, igual que desde la página de la corrida.`,
    noSandboxes: "No hay ningún sandbox abierto.",
    noRuns: "No hay corridas en cola ni ejecutándose.",
    errors: {
      load: "No se pudo leer qué está corriendo.",
      stop: "No se pudo parar."
    }
  }
});

function sandboxKey(sandbox: ActiveSandbox): string {
  return `${sandbox.run_id}:${sandbox.kind}`;
}

export function ActiveNow() {
  const m = useMessages(MESSAGES);
  const [report, setReport] = useState<ActivityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Rows whose stop was sent; the worker clears them on its own time.
  const [stopping, setStopping] = useState<Set<string>>(new Set());
  const [checking, setChecking] = useState(false);

  const load = () => {
    api
      .getActivity()
      .then((next) => {
        setReport(next);
        setError(null);
      })
      .catch(() => setError(m.errors.load));
  };

  const check = () => {
    setChecking(true);
    api
      .reconcileActivity()
      .catch((checkError: Error) => setError(checkError.message))
      .finally(() =>
        window.setTimeout(() => {
          load();
          setChecking(false);
        }, AFTER_CHECK_MS)
      );
  };

  useEffect(() => {
    load();
    check();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const markStopping = (keys: string[]) =>
    setStopping((current) => new Set([...current, ...keys]));

  const stopSandboxes = async (sandboxes: ActiveSandbox[]) => {
    markStopping(sandboxes.map(sandboxKey));
    try {
      await Promise.all(sandboxes.map((item) => api.stopSandbox(item.run_id, item.kind)));
    } catch (stopError) {
      setError(stopError instanceof Error ? stopError.message : m.errors.stop);
    }
    load();
  };

  const cancelRun = async (run: ActiveRun) => {
    if (!window.confirm(m.cancelConfirm(run.run_id))) {
      return;
    }
    markStopping([run.run_id]);
    try {
      await api.cancelRun(run.run_id);
    } catch (stopError) {
      setError(stopError instanceof Error ? stopError.message : m.errors.stop);
    }
    load();
  };

  const sandboxes = report?.sandboxes ?? [];
  const runs = report?.runs ?? [];

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow hub-eyebrow">
            <IconSettings size={14} />
            {m.system}
          </p>
          <h1>{m.title}</h1>
          <p className="lede">{m.lede}</p>
        </div>
        <button className="ghost" disabled={checking} onClick={check} title={m.checkHint} type="button">
          {checking ? m.checking : m.check}
        </button>
      </header>

      {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}

      {report === null ? (
        <Spinner />
      ) : (
        <>
          <div className="card">
            <div className="row space-between">
              <div>
                <h2>
                  {m.sandboxes} ({sandboxes.length})
                </h2>
                <p className="muted small">{m.sandboxesHint}</p>
              </div>
              {sandboxes.length > 1 ? (
                <button className="ghost" onClick={() => void stopSandboxes(sandboxes)} type="button">
                  {m.stopAll(sandboxes.length)}
                </button>
              ) : null}
            </div>
            {sandboxes.length === 0 ? (
              <p className="muted">{m.noSandboxes}</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{m.colRun}</th>
                    <th>{m.colKind}</th>
                    <th>{m.colStatus}</th>
                    <th>{m.colSince}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {sandboxes.map((sandbox) => {
                    const key = sandboxKey(sandbox);
                    const busy = stopping.has(key);
                    return (
                      <tr key={key}>
                        <td>
                          <Link to={`/advanced/runs/${sandbox.run_id}`}>{sandbox.run_id}</Link>
                        </td>
                        <td>
                          <span className="badge neutral">{m.kinds[sandbox.kind] ?? sandbox.kind}</span>
                        </td>
                        <td>
                          <span className={`badge badge--${sandbox.status === "running" ? "running" : "pending"}`}>
                            {m.statuses[sandbox.status] ?? sandbox.status}
                          </span>
                        </td>
                        <td title={sandbox.updated_at}>{formatRelative(sandbox.updated_at)}</td>
                        <td>
                          <div className="row gap">
                            {sandbox.status === "running" && sandbox.url ? (
                              <a className="button-link" href={sandbox.url} rel="noreferrer" target="_blank">
                                {m.open}
                              </a>
                            ) : null}
                            <button
                              className="ghost"
                              disabled={busy}
                              onClick={() => void stopSandboxes([sandbox])}
                              type="button"
                            >
                              {busy ? m.stopping : m.stop}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          <div className="card">
            <h2>
              {m.runs} ({runs.length})
            </h2>
            <p className="muted small">{m.runsHint}</p>
            {runs.length === 0 ? (
              <p className="muted">{m.noRuns}</p>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{m.colRun}</th>
                    <th>{m.colCase}</th>
                    <th>{m.colModel}</th>
                    <th>{m.colStatus}</th>
                    <th>{m.colLane}</th>
                    <th>{m.colSince}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => {
                    const busy = run.cancel_requested || stopping.has(run.run_id);
                    const since = run.started_at ?? run.created_at;
                    return (
                      <tr key={run.run_id}>
                        <td>
                          <Link to={`/advanced/runs/${run.run_id}`}>{run.run_id}</Link>
                        </td>
                        <td>{run.case_id}</td>
                        <td>{run.model.replace(/^gateway\//, "")}</td>
                        <td>
                          <StateBadge pausedAt={run.paused_at} state={run.state} />
                          {run.waiting ? (
                            <p className="muted small">
                              <WaitReason wait={run.waiting} />
                            </p>
                          ) : null}
                        </td>
                        <td>{run.lane || run.waiting?.lane}</td>
                        <td title={since}>{formatRelative(since)}</td>
                        <td>
                          <div className="row gap">
                            <RunPauseButtons
                              className="ghost"
                              onChange={load}
                              onError={setError}
                              run={run}
                            />
                            <button
                              className="ghost"
                              disabled={busy}
                              onClick={() => void cancelRun(run)}
                              type="button"
                            >
                              {busy ? m.cancelling : m.cancel}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </section>
  );
}
