import { useEffect, useState } from "react";

import { api } from "../api";
import { defineMessages, useMessages } from "../i18n";

/**
 * The run page's ★ toggle for the library (ADR-0112). A kept run is never
 * purged, so it can still be played, continued or exported.
 */

const MESSAGES = defineMessages({
  en: {
    keep: "☆ Keep in library",
    kept: "★ In library",
    keepTitle: "Keep this run: its workspace is never purged, and it shows in the Library.",
    keptTitle: "In the Library. Click to remove it; the run itself stays.",
    saving: "Saving…"
  },
  es: {
    keep: "☆ Guardar en librería",
    kept: "★ En la librería",
    keepTitle: "Guardar esta corrida: su workspace nunca se purga y aparece en la Librería.",
    keptTitle: "Está en la Librería. Click para sacarla; la corrida en sí queda.",
    saving: "Guardando…"
  }
});

type Props = {
  runId: string;
  // Only a finished run with its workspace can be kept; the API says why not.
  onError: (message: string) => void;
};

export function KeepInLibrary({ runId, onError }: Props) {
  const m = useMessages(MESSAGES);
  const [kept, setKept] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);

  // Ad hoc runs follow their own retention, which the library cannot hold back.
  const adhoc = runId.startsWith("adhoc-");

  useEffect(() => {
    if (adhoc) return;
    let active = true;
    setKept(null);
    api
      .getLibraryItem(runId)
      .then(() => active && setKept(true))
      .catch(() => active && setKept(false));
    return () => {
      active = false;
    };
  }, [adhoc, runId]);

  const toggle = () => {
    setBusy(true);
    const action = kept ? api.removeFromLibrary(runId) : api.keepRun(runId);
    action
      .then(() => setKept(!kept))
      .catch((error: Error) => onError(error.message))
      .finally(() => setBusy(false));
  };

  if (adhoc || kept === null) {
    return null;
  }
  return (
    <button
      className={kept ? "primary" : undefined}
      disabled={busy}
      onClick={toggle}
      title={kept ? m.keptTitle : m.keepTitle}
      type="button"
    >
      {busy ? m.saving : kept ? m.kept : m.keep}
    </button>
  );
}
