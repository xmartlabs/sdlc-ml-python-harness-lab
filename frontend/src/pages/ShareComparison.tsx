import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { EmptyState } from "../components/EmptyState";
import { ErrorBanner } from "../components/ErrorBanner";
import { IconAlert } from "../components/icons";
import { defineMessages, useLang, useMessages } from "../i18n";
import { recordRun } from "../share/recorder";
import type { Caption, Recording } from "../share/recorder";
import { download, makeImage, makePdf, makeVideo } from "../share/shareFiles";
import type { Scene } from "../share/shareFiles";
import { buildPost, buildReport, defaultLabels } from "../share/shareReport.mjs";
import { comparePath } from "../share/sharePath";
import type { ShareFacts, ShareLang, ShareReport } from "../share/shareReport.mjs";

/**
 * A comparison ready to send (ADR-0124): the numbers of 2 to 4 runs of one case
 * as a page, a post to paste, an image, a PDF and, for a browser game with a
 * film route, a video. The report has its own language and no lab brand. Its
 * numbers come from the runs and cannot be typed over; its words can.
 */

const MESSAGES = defineMessages({
  en: {
    eyebrow: "Compare",
    title: "Share this comparison",
    lede: "A summary for people outside the lab. Pick its language, change any text, then download it or copy the post.",
    back: "Back to the comparison",
    loading: "Reading the runs…",
    pick: "Pick 2 to 4 runs to compare first.",
    pickTitle: "No comparison chosen",
    language: "Report language",
    pdf: "PDF",
    image: "Image",
    video: "Video",
    film: "Film the games",
    filmAgain: "Film again",
    filmHint: (runs: number) =>
      `Plays the same route in each of the ${runs} games and films it in this browser, with this computer's graphics. It takes about a minute per game; keep this tab in view.`,
    filmMissing: "A run's files are no longer in the lab, so its game cannot be filmed.",
    filming: (name: string, n: number, total: number) => `Filming ${name} (${n} of ${total})`,
    opening: "Opening the game…",
    cancel: "Cancel",
    makingVideo: "Making the video…",
    ownPictures: "Pictures",
    ownPicturesHint: "Add a screenshot of each result to show it beside the numbers.",
    choose: (name: string) => `Picture for ${name}`,
    names: "Names",
    reportTitle: "Title",
    summary: "Summary",
    findings: "Findings, one per line",
    edit: "Change the text",
    reset: "Back to the automatic text",
    post: "Text for the post",
    copy: "Copy text",
    copied: "Copied",
    copyFailed: "Select the text and copy it by hand: this browser did not allow it.",
    warnings: {
      case: "These runs are from different cases, so their numbers do not measure the same work.",
      differed: (fields: string) =>
        `More than the model changed between these runs (${fields}), so a difference may not be the model's.`,
      regrade: (run: string) =>
        `The final grade of ${run} does not match the one of its last step, on the same files. The grading may have been disturbed. Validate it again before sharing.`,
      ungraded: (run: string) => `${run} has no check results.`
    },
    fields: {
      case_id: "case",
      prompt_variant: "prompt",
      harness: "tool",
      harness_source: "harness",
      planner_model: "planner model",
      max_steps: "steps",
      target_repo_id: "repository",
      target_ref: "version of the repository",
      skills_disabled: "skills",
      skills_extra: "skills",
      skills_invoke: "skills",
      executor_effort: "effort"
    } as Record<string, string>
  },
  es: {
    eyebrow: "Comparar",
    title: "Compartir esta comparación",
    lede: "Un resumen para gente de afuera del lab. Elegí el idioma, cambiá el texto que quieras y descargalo, o copiá el posteo.",
    back: "Volver a la comparación",
    loading: "Leyendo las corridas…",
    pick: "Primero elegí de 2 a 4 corridas para comparar.",
    pickTitle: "No hay una comparación elegida",
    language: "Idioma del reporte",
    pdf: "PDF",
    image: "Imagen",
    video: "Video",
    film: "Filmar los juegos",
    filmAgain: "Filmar de nuevo",
    filmHint: (runs: number) =>
      `Juega el mismo recorrido en cada uno de los ${runs} juegos y lo filma en este navegador, con la placa de esta computadora. Tarda cerca de un minuto por juego; dejá esta pestaña a la vista.`,
    filmMissing: "Los archivos de una corrida ya no están en el lab, así que su juego no se puede filmar.",
    filming: (name: string, n: number, total: number) => `Filmando ${name} (${n} de ${total})`,
    opening: "Abriendo el juego…",
    cancel: "Cancelar",
    makingVideo: "Armando el video…",
    ownPictures: "Imágenes",
    ownPicturesHint: "Agregá una captura de cada resultado para mostrarla junto a los números.",
    choose: (name: string) => `Imagen de ${name}`,
    names: "Nombres",
    reportTitle: "Título",
    summary: "Resumen",
    findings: "Conclusiones, una por línea",
    edit: "Cambiar el texto",
    reset: "Volver al texto automático",
    post: "Texto para el posteo",
    copy: "Copiar texto",
    copied: "Copiado",
    copyFailed: "Seleccioná el texto y copialo a mano: este navegador no lo permitió.",
    warnings: {
      case: "Estas corridas son de casos distintos, así que sus números no miden el mismo trabajo.",
      differed: (fields: string) =>
        `Entre estas corridas cambió algo más que el modelo (${fields}), así que una diferencia puede no ser del modelo.`,
      regrade: (run: string) =>
        `La nota final de ${run} no coincide con la de su último paso, sobre los mismos archivos. Puede que algo haya afectado la corrección. Validala de nuevo antes de compartir.`,
      ungraded: (run: string) => `${run} no tiene resultados de chequeos.`
    },
    fields: {
      case_id: "caso",
      prompt_variant: "prompt",
      harness: "herramienta",
      harness_source: "harness",
      planner_model: "modelo planificador",
      max_steps: "pasos",
      target_repo_id: "repositorio",
      target_ref: "versión del repositorio",
      skills_disabled: "skills",
      skills_extra: "skills",
      skills_invoke: "skills",
      executor_effort: "esfuerzo"
    } as Record<string, string>
  }
});

type Edits = Partial<Pick<ShareReport, "title" | "lede" | "findings">> & { post?: string };
type Filming = { index: number; share: number };

const NO_EDITS: Record<ShareLang, Edits> = { en: {}, es: {} };

export function ShareComparison() {
  const m = useMessages(MESSAGES);
  const { lang: uiLang } = useLang();
  const [params] = useSearchParams();
  const runKey = params.getAll("run_id").join("\n");
  const runIds = useMemo(() => (runKey ? runKey.split("\n") : []), [runKey]);

  const [facts, setFacts] = useState<ShareFacts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lang, setLang] = useState<ShareLang>(uiLang);
  const [labels, setLabels] = useState<string[]>([]);
  const [edits, setEdits] = useState(NO_EDITS);
  const [recordings, setRecordings] = useState<Recording[] | null>(null);
  const [own, setOwn] = useState<(Blob | null)[]>([]);
  const [filming, setFilming] = useState<Filming | null>(null);
  const [busy, setBusy] = useState(false);
  const [video, setVideo] = useState<{ blob: Blob; url: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const cancel = useRef<AbortController | null>(null);

  useEffect(() => {
    let active = true;
    setFacts(null);
    setError(null);
    setEdits(NO_EDITS);
    setRecordings(null);
    setOwn([]);
    if (runIds.length < 2) return;
    api
      .getShareFacts(runIds)
      .then((result) => {
        if (!active) return;
        setFacts(result);
        setLabels(defaultLabels(result.runs));
      })
      .catch((err: Error) => active && setError(err.message));
    return () => {
      active = false;
      cancel.current?.abort();
    };
  }, [runIds]);

  const automatic = useMemo(
    () => (facts ? buildReport(facts, labels, lang, Boolean(recordings)) : null),
    [facts, labels, lang, recordings]
  );
  const report = useMemo(
    () => (automatic ? { ...automatic, ...edits[lang], findings: edits[lang].findings ?? automatic.findings } : null),
    [automatic, edits, lang]
  );
  const post = report ? edits[lang].post ?? buildPost(report, labels, lang) : "";

  const scenes: Scene[] = useMemo(() => {
    const chosen = own.some(Boolean) ? [{ caption: "", images: labels.map((_, i) => own[i] ?? null) }] : [];
    if (!recordings) return chosen;
    const count = Math.min(...recordings.map((item) => item.stills.length));
    const filmed = Array.from({ length: count }, (_, n) => ({
      caption: (recordings[0].stills[n].caption as Caption)[lang],
      images: recordings.map((item) => item.stills[n].blob)
    }));
    return [...chosen, ...filmed];
  }, [own, recordings, labels, lang]);

  // The names and the credit are drawn into the video, so it is made again when
  // they change, once the typing stops.
  const credit = report?.credit ?? "";
  useEffect(() => {
    setVideo(null);
    const films = recordings?.map((item) => item.frames);
    if (!films?.every((frames) => frames.length > 0)) return;
    let active = true;
    let url = "";
    const timer = window.setTimeout(() => {
      makeVideo(films, labels, credit)
        .then((blob) => {
          if (!active) return;
          url = URL.createObjectURL(blob);
          setVideo({ blob, url });
        })
        .catch((err: Error) => active && setError(err.message));
    }, 700);
    return () => {
      active = false;
      window.clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
    };
  }, [recordings, labels, credit]);

  if (runIds.length < 2) {
    return (
      <section className="page">
        <EmptyState description={m.pick} title={m.pickTitle} />
        <p><Link to={comparePath(runIds)}>{m.back}</Link></p>
      </section>
    );
  }

  const edit = (change: Edits) => setEdits((all) => ({ ...all, [lang]: { ...all[lang], ...change } }));
  const fileName = (kind: string) => `${facts?.case_id ?? "comparison"}-${labels.join("-vs-")}-${kind}`
    .toLowerCase()
    .replace(/[^a-z0-9.]+/g, "-");

  const save = async (kind: "pdf" | "png") => {
    if (!report) return;
    setBusy(true);
    setError(null);
    try {
      const blob = kind === "pdf" ? await makePdf(report, labels, scenes) : await makeImage(report, labels, scenes[0]);
      download(blob, `${fileName(lang)}.${kind}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const filmAll = async () => {
    if (!facts || !stage.current) return;
    const controller = new AbortController();
    cancel.current = controller;
    setError(null);
    const done: Recording[] = [];
    try {
      for (const [index, run] of facts.runs.entries()) {
        setFilming({ index, share: 0 });
        done.push(
          await recordRun(run.run_id, stage.current, (share) => setFilming({ index, share }), controller.signal)
        );
      }
      setRecordings(done);
    } catch (err) {
      if ((err as Error).name !== "AbortError") setError(`${labels[done.length]}: ${(err as Error).message}`);
    } finally {
      setFilming(null);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(post);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setError(m.copyFailed);
    }
  };

  const others = facts?.differed.filter((field) => !["executor_model", "case_id"].includes(field)) ?? [];
  const warnings = facts
    ? [
        ...(facts.same_case ? [] : [m.warnings.case]),
        ...(others.length ? [m.warnings.differed([...new Set(others.map((f) => m.fields[f] ?? f))].join(", "))] : []),
        ...facts.runs.filter((run) => run.final_disagrees).map((run) => m.warnings.regrade(run.run_id)),
        ...facts.runs.filter((run) => run.passed === null).map((run) => m.warnings.ungraded(run.run_id))
      ]
    : [];
  const kept = facts?.runs.every((run) => run.has_workspace) ?? false;

  return (
    <section className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">{m.eyebrow}</p>
          <h1>{m.title}</h1>
          <p className="lede">{m.lede}</p>
          <Link to={comparePath(runIds)}>{m.back}</Link>
        </div>
      </header>
      {error ? <ErrorBanner message={error} onDismiss={() => setError(null)} /> : null}
      {!facts && !error ? <p className="muted">{m.loading}</p> : null}
      {warnings.map((text) => (
        <div className="callout callout--warning" key={text}>
          <IconAlert size={16} />
          <p>{text}</p>
        </div>
      ))}

      {facts && report ? (
        <>
          <div className="share-bar">
            <div aria-label={m.language} className="share-langs" role="group">
              {(["es", "en"] as const).map((option) => (
                <button aria-pressed={lang === option} key={option} onClick={() => setLang(option)} type="button">
                  {option === "es" ? "Español" : "English"}
                </button>
              ))}
            </div>
            <span className="share-space" />
            {facts.recordable ? (
              <button disabled={!kept || filming !== null} onClick={() => void filmAll()} type="button">
                {recordings ? m.filmAgain : m.film}
              </button>
            ) : null}
            <button disabled={busy} onClick={() => void save("pdf")} type="button">{m.pdf}</button>
            <button disabled={busy} onClick={() => void save("png")} type="button">{m.image}</button>
            {video ? (
              <button onClick={() => download(video.blob, `${fileName("video")}.mp4`)} type="button">{m.video}</button>
            ) : null}
          </div>
          {facts.recordable && !recordings ? (
            <p className="muted small">{kept ? m.filmHint(facts.runs.length) : m.filmMissing}</p>
          ) : null}

          <article className="share-sheet" lang={lang}>
            <h2>{report.title}</h2>
            <p className="share-lede">{report.lede}</p>
            {scenes[0] ? <Pictures labels={labels} named scene={scenes[0]} /> : null}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <td />
                    {labels.map((label, i) => <th key={i} scope="col">{label}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {report.rows.map((row) => (
                    <tr key={row.key}>
                      <th scope="row">{row.label}</th>
                      {row.values.map((value, i) => (
                        <td className={row.best === i ? "share-best" : undefined} key={i}>{value}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ul>{report.findings.map((finding, i) => <li key={i}>{finding}</li>)}</ul>
            {scenes.slice(1).map((scene, i) => <Pictures key={i} labels={labels} scene={scene} />)}
            <p className="share-note">{report.note}</p>
            <p className="share-how">{report.how}</p>
          </article>

          {video ? <video className="share-video" autoPlay controls loop muted playsInline src={video.url} /> : null}
          {recordings && !video && !error ? <p className="muted">{m.makingVideo}</p> : null}

          <section className="card share-post">
            <h3>{m.post}</h3>
            <textarea
              aria-label={m.post}
              onChange={(e) => edit({ post: e.target.value })}
              rows={Math.min(24, post.split("\n").length + 6)}
              value={post}
            />
            <button className="primary" onClick={() => void copy()} type="button">{copied ? m.copied : m.copy}</button>
          </section>

          <details className="card share-edit">
            <summary>{m.edit}</summary>
            <fieldset>
              <legend>{m.names}</legend>
              {labels.map((label, i) => (
                <input
                  aria-label={`${m.names} ${i + 1}`}
                  key={i}
                  maxLength={60}
                  onChange={(e) => setLabels((all) => all.map((old, at) => (at === i ? e.target.value : old)))}
                  value={label}
                />
              ))}
            </fieldset>
            <label>
              {m.reportTitle}
              <input onChange={(e) => edit({ title: e.target.value })} value={report.title} />
            </label>
            <label>
              {m.summary}
              <textarea onChange={(e) => edit({ lede: e.target.value })} rows={3} value={report.lede} />
            </label>
            <label>
              {m.findings}
              <textarea
                onChange={(e) => edit({ findings: e.target.value ? e.target.value.split("\n") : [] })}
                rows={4}
                value={report.findings.join("\n")}
              />
            </label>
            <fieldset>
              <legend>{m.ownPictures}</legend>
              <p className="muted small">{m.ownPicturesHint}</p>
              {labels.map((label, i) => (
                <label key={i}>
                  {m.choose(label)}
                  <input
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => {
                      const file = e.target.files?.[0] ?? null;
                      setOwn((all) => labels.map((_, at) => (at === i ? file : all[at] ?? null)));
                    }}
                    type="file"
                  />
                </label>
              ))}
            </fieldset>
            <button className="ghost" onClick={() => setEdits((all) => ({ ...all, [lang]: {} }))} type="button">
              {m.reset}
            </button>
          </details>
        </>
      ) : null}

      <div className="share-stage" hidden={filming === null}>
        <p aria-live="polite">
          {filming ? m.filming(labels[filming.index], filming.index + 1, labels.length) : null}
        </p>
        <div className="share-screen" ref={stage} />
        {filming?.share ? <progress max={1} value={filming.share} /> : <p className="small">{m.opening}</p>}
        <button onClick={() => cancel.current?.abort()} type="button">{m.cancel}</button>
      </div>
    </section>
  );
}

function Pictures({ scene, labels, named = false }: { scene: Scene; labels: string[]; named?: boolean }) {
  const [urls, setUrls] = useState<(string | null)[]>([]);
  useEffect(() => {
    const made = scene.images.map((blob) => (blob ? URL.createObjectURL(blob) : null));
    setUrls(made);
    return () => made.forEach((url) => url && URL.revokeObjectURL(url));
  }, [scene]);
  return (
    <figure className="share-pictures">
      <div style={{ gridTemplateColumns: `repeat(${labels.length}, minmax(0, 1fr))` }}>
        {labels.map((label, i) => (
          <div key={i}>
            {named ? <strong>{label}</strong> : null}
            {urls[i] ? <img alt={[label, scene.caption].filter(Boolean).join(", ")} src={urls[i]!} /> : null}
          </div>
        ))}
      </div>
      {scene.caption ? <figcaption>{scene.caption}</figcaption> : null}
    </figure>
  );
}
