import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api, TerminalOpenError } from "../api";
import { ErrorBanner } from "../components/ErrorBanner";
import { Spinner } from "../components/Spinner";
import { IconStar } from "../components/icons";
import { defineMessages, useMessages } from "../i18n";
import type { LibraryExport, LibraryItem } from "../types";

/**
 * The library (ADR-0112): runs kept to play, continue or take away. A kept
 * run's workspace is never purged; everything else follows System → Storage.
 * Keep a run with the ★ on its page.
 */

const MESSAGES = defineMessages({
  en: {
    eyebrow: "Lab",
    title: "Library",
    lede: "Runs you keep: never purged, ready to play, continue or export. Keep one with ★ on its page.",
    summary: (count: number, size: string) => `${count} kept · ${size} on disk`,
    empty: "Nothing kept yet. Open a run and click ☆ Keep in library.",
    titleLabel: "Title",
    noteLabel: "Note",
    notePlaceholder: "Why you keep it, what to try next…",
    play: "Play",
    open: "Open run",
    newAdhocTask: "New ad hoc task",
    exportLabel: "Export to folder",
    exporting: "Exporting…",
    exported: (path: string, files: number, size: string) =>
      `Copied ${files} files (${size}) to ${path}`,
    openTerminal: "Open in terminal",
    openingTerminal: "Opening…",
    terminalOpened: "Opened in a new terminal window.",
    terminalNotRunning:
      "The terminal helper is not running. Start it with make terminal-helper-start (make app-up starts it too).",
    terminalUnreachable:
      "Could not reach the terminal helper on this computer. Start it with make terminal-helper-start.",
    terminalFailed: (detail: string) => `Could not open a terminal: ${detail}`,
    remove: "Remove",
    removeConfirm: (runId: string) =>
      `Remove ${runId} from the library? The run stays, but its workspace can be purged again.`,
    noWorkspace: "Its workspace is gone, so it cannot be played or exported.",
    builtBy: "Built by",
    errors: { load: "Could not read the library." }
  },
  es: {
    eyebrow: "Lab",
    title: "Librería",
    lede: "Las corridas que guardás: nunca se purgan y quedan listas para jugar, continuar o exportar. Guardá una con ★ en su página.",
    summary: (count: number, size: string) => `${count} guardadas · ${size} en disco`,
    empty: "Todavía no guardaste nada. Abrí una corrida y hacé click en ☆ Guardar en librería.",
    titleLabel: "Título",
    noteLabel: "Nota",
    notePlaceholder: "Por qué la guardás, qué probar después…",
    play: "Jugar",
    open: "Abrir corrida",
    newAdhocTask: "Nueva tarea ad hoc",
    exportLabel: "Exportar a carpeta",
    exporting: "Exportando…",
    exported: (path: string, files: number, size: string) =>
      `Se copiaron ${files} archivos (${size}) a ${path}`,
    openTerminal: "Abrir en terminal",
    openingTerminal: "Abriendo…",
    terminalOpened: "Se abrió en una ventana nueva de la terminal.",
    terminalNotRunning:
      "El helper de terminal no está corriendo. Arrancalo con make terminal-helper-start (make app-up también lo arranca).",
    terminalUnreachable:
      "No se pudo contactar al helper de terminal en esta computadora. Arrancalo con make terminal-helper-start.",
    terminalFailed: (detail: string) => `No se pudo abrir una terminal: ${detail}`,
    remove: "Sacar",
    removeConfirm: (runId: string) =>
      `¿Sacar ${runId} de la librería? La corrida queda, pero su workspace vuelve a poder purgarse.`,
    noWorkspace: "Ya no tiene workspace, así que no se puede jugar ni exportar.",
    builtBy: "Hecha por",
    errors: { load: "No se pudo leer la librería." }
  }
});

function formatBytes(size: number): string {
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KiB`;
  if (size < 1024 * 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(0)} MiB`;
  return `${(size / (1024 * 1024 * 1024)).toFixed(1)} GiB`;
}

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * The terminal helper opens a window on the computer that runs the lab, so the
 * button is offered only to a page open on that same computer.
 */
function onLabComputer(): boolean {
  return LOOPBACK_HOSTS.has(window.location.hostname);
}

/** The models that built the run, oldest first, without repeats in a row. */
function modelTrail(item: LibraryItem): string {
  const models = item.chain.map((step) => step.model.replace(/^gateway\//, "") || "?");
  return models.filter((model, index) => index === 0 || model !== models[index - 1]).join(" → ");
}

function LibraryCard({
  item,
  onChanged,
  onError
}: {
  item: LibraryItem;
  onChanged: () => void;
  onError: (message: string) => void;
}) {
  const m = useMessages(MESSAGES);
  const [title, setTitle] = useState(item.title);
  const [note, setNote] = useState(item.note);
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState<LibraryExport | null>(null);
  const [terminal, setTerminal] = useState<"idle" | "opening" | "opened">("idle");
  const [terminalError, setTerminalError] = useState<string | null>(null);

  const save = () => {
    if (title.trim() === item.title && note.trim() === item.note) return;
    api.keepRun(item.run_id, title, note).then(onChanged).catch((error: Error) => onError(error.message));
  };

  const exportRun = () => {
    setExporting(true);
    api
      .exportRun(item.run_id)
      .then((result) => {
        setExported(result);
        setTerminal("idle");
        setTerminalError(null);
      })
      .catch((error: Error) => onError(error.message))
      .finally(() => setExporting(false));
  };

  const openInTerminal = (folder: string) => {
    setTerminal("opening");
    setTerminalError(null);
    api
      .openExportInTerminal(folder)
      .then(() => setTerminal("opened"))
      .catch((error: Error) => {
        setTerminal("idle");
        if (error instanceof TerminalOpenError && error.reason === "not_running") {
          setTerminalError(m.terminalNotRunning);
        } else if (error instanceof TerminalOpenError && error.reason === "unreachable") {
          setTerminalError(m.terminalUnreachable);
        } else {
          setTerminalError(m.terminalFailed(error.message));
        }
      });
  };

  const remove = () => {
    if (!window.confirm(m.removeConfirm(item.run_id))) return;
    api.removeFromLibrary(item.run_id).then(onChanged).catch((error: Error) => onError(error.message));
  };

  return (
    <article className="card" style={{ display: "grid", gap: "var(--space-3)", padding: "var(--space-4)" }}>
      {item.has_cover ? (
        <img
          alt={item.title}
          src={api.libraryCoverUrl(item.run_id)}
          style={{ width: "100%", aspectRatio: "16 / 9", objectFit: "cover", borderRadius: "var(--radius-md)" }}
        />
      ) : (
        <div
          className="muted"
          style={{
            aspectRatio: "16 / 9",
            display: "grid",
            placeItems: "center",
            border: "1px dashed var(--line)",
            borderRadius: "var(--radius-md)"
          }}
        >
          {item.case_id}
        </div>
      )}
      <label className="field">
        <span>{m.titleLabel}</span>
        <input onBlur={save} onChange={(event) => setTitle(event.target.value)} value={title} />
      </label>
      <p className="muted small" style={{ margin: 0 }}>
        {m.builtBy} {modelTrail(item)} · <Link to={`/advanced/runs/${item.run_id}`}>{item.run_id}</Link>
      </p>
      <p className="small" style={{ margin: 0 }}>
        {item.grader ? <span className="badge neutral">{item.grader}</span> : null}{" "}
        <span className="badge neutral">{formatBytes(item.bytes)}</span>
      </p>
      <label className="field">
        <span>{m.noteLabel}</span>
        <textarea
          onBlur={save}
          onChange={(event) => setNote(event.target.value)}
          placeholder={m.notePlaceholder}
          rows={2}
          value={note}
        />
      </label>
      {item.has_workspace ? null : <p className="muted small">{m.noWorkspace}</p>}
      <div className="row gap" style={{ flexWrap: "wrap" }}>
        {item.playable && item.has_workspace ? (
          <Link className="primary" to={`/advanced/runs/${item.run_id}?tab=play`}>
            {m.play}
          </Link>
        ) : null}
        <Link className="secondary" to={`/advanced/runs/${item.run_id}`}>
          {m.open}
        </Link>
        {item.has_workspace ? (
          // The task starts from a fresh export, so it needs the workspace too.
          <Link className="secondary" to={`/adhoc?library_run=${encodeURIComponent(item.run_id)}`}>
            {m.newAdhocTask}
          </Link>
        ) : null}
        <button disabled={exporting || !item.has_workspace} onClick={exportRun} type="button">
          {exporting ? m.exporting : m.exportLabel}
        </button>
        <button className="ghost" onClick={remove} type="button">
          {m.remove}
        </button>
      </div>
      {exported ? (
        <div
          className="callout callout--ok small"
          style={{ flexDirection: "column", margin: 0, overflowWrap: "anywhere" }}
        >
          <p>{m.exported(exported.path, exported.files, formatBytes(exported.bytes))}</p>
          {onLabComputer() ? (
            <div className="row gap" style={{ alignItems: "center", flexWrap: "wrap" }}>
              <button
                className="secondary"
                disabled={terminal === "opening"}
                onClick={() => openInTerminal(exported.folder)}
                type="button"
              >
                {terminal === "opening" ? m.openingTerminal : m.openTerminal}
              </button>
              {terminal === "opened" ? <span className="muted">{m.terminalOpened}</span> : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {terminalError ? (
        <p className="callout callout--warning small" style={{ margin: 0, overflowWrap: "anywhere" }}>
          {terminalError}
        </p>
      ) : null}
    </article>
  );
}

export function Library() {
  const m = useMessages(MESSAGES);
  const [items, setItems] = useState<LibraryItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    api
      .listLibrary()
      .then(setItems)
      .catch(() => setError(m.errors.load));
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const total = (items ?? []).reduce((sum, item) => sum + item.bytes, 0);

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow hub-eyebrow">
            <IconStar filled size={14} />
            {m.eyebrow}
          </p>
          <h1>{m.title}</h1>
          <p className="lede">{m.lede}</p>
          {items && items.length > 0 ? (
            <p className="muted">{m.summary(items.length, formatBytes(total))}</p>
          ) : null}
        </div>
      </header>

      {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}

      {items === null ? (
        <Spinner />
      ) : items.length === 0 ? (
        <p className="muted">{m.empty}</p>
      ) : (
        <div
          style={{
            display: "grid",
            gap: "var(--space-4)",
            gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 340px), 1fr))"
          }}
        >
          {items.map((item) => (
            <LibraryCard item={item} key={item.run_id} onChanged={load} onError={setError} />
          ))}
        </div>
      )}
    </section>
  );
}
