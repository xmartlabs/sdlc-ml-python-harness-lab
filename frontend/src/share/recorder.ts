import { api } from "../api";

/**
 * Films a run's browser game in this browser (ADR-0124). The web sandbox serves
 * a second page beside the game, with the lab's recorder and the case's route in
 * front of it; it runs in a frame with no origin, like Play, and answers with
 * pictures. Everything that arrives was made by a page a model wrote, so it is
 * only ever taken as a picture, a number or a line of plain text.
 */

export type Caption = { en: string; es: string };
export type Recording = { stills: { caption: Caption; blob: Blob }[]; frames: Blob[] };

const FILM_PAGE = "harness-lab-share.html";
const MAX_FRAMES = 1800;
const MAX_STILLS = 6;
const MAX_PICTURE_BYTES = 8_000_000;
const START_SECONDS = 120;
// A first frame waits for the whole game to load.
const SILENCE_SECONDS = 120;

const pause = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

async function filmPage(sandboxUrl: string): Promise<string | null> {
  const url = new URL(FILM_PAGE, sandboxUrl).href;
  try {
    return (await fetch(url, { method: "HEAD", credentials: "omit" })).ok ? url : null;
  } catch {
    return null; // not listening yet
  }
}

/** The run's film page, starting its sandbox unless one is already being played. */
async function openFilmPage(runId: string, signal: AbortSignal): Promise<{ url: string; started: boolean }> {
  const open = await api.getSandbox(runId, "web").catch(() => null);
  if (open?.status === "running" && open.url) {
    const url = await filmPage(open.url);
    if (url) return { url, started: false };
  }
  await api.startSandbox(runId, "web");
  let listening = 0;
  for (let waited = 0; waited < START_SECONDS && !signal.aborted; waited += 1) {
    await pause(1000);
    const box = await api.getSandbox(runId, "web").catch(() => null);
    if (box?.status === "failed") throw new Error(box.error ?? "The game did not start.");
    if (box?.status !== "running" || !box.url) continue;
    const url = await filmPage(box.url);
    if (url) return { url, started: true };
    listening += 1;
    if (listening > 15) break; // it is up, and has no film page
  }
  void api.stopSandbox(runId, "web").catch(() => undefined);
  throw new Error("The lab could not open this game's film page.");
}

const isPicture = (value: unknown): value is Blob =>
  value instanceof Blob && value.type === "image/jpeg" && value.size <= MAX_PICTURE_BYTES;

const line = (value: unknown) => String(value ?? "").slice(0, 200);

function film(
  url: string,
  host: HTMLElement,
  onProgress: (share: number) => void,
  signal: AbortSignal
): Promise<Recording> {
  return new Promise((resolve, reject) => {
    const frame = document.createElement("iframe");
    // The same isolation as Play (ADR-0117): never `allow-same-origin`.
    frame.setAttribute("sandbox", "allow-scripts allow-pointer-lock");
    frame.referrerPolicy = "no-referrer";
    frame.width = "1280";
    frame.height = "720";
    frame.src = url;
    const recording: Recording = { stills: [], frames: [] };
    let silent = 0;

    const finish = (error?: Error) => {
      window.removeEventListener("message", receive);
      signal.removeEventListener("abort", abort);
      window.clearInterval(watch);
      frame.remove();
      if (error) reject(error);
      else resolve(recording);
    };
    const abort = () => finish(new DOMException("Cancelled", "AbortError"));
    const receive = (event: MessageEvent) => {
      if (event.source !== frame.contentWindow || event.data?.source !== "harness-lab-share") return;
      silent = 0;
      const { type, blob, caption, total } = event.data;
      if (type === "still" && isPicture(blob) && recording.stills.length < MAX_STILLS) {
        recording.stills.push({ caption: { en: line(caption?.en), es: line(caption?.es) }, blob });
      } else if (type === "frame" && isPicture(blob) && recording.frames.length < MAX_FRAMES) {
        recording.frames.push(blob);
        if (Number(total) > 0) onProgress(Math.min(1, recording.frames.length / Number(total)));
      } else if (type === "done") {
        finish(recording.frames.length + recording.stills.length ? undefined : new Error("The game sent no pictures."));
      } else if (type === "error") {
        finish(new Error(line(event.data.message)));
      }
    };
    // A browser stops drawing a tab nobody looks at: that silence is not a failure.
    const watch = window.setInterval(() => {
      silent = document.hidden ? 0 : silent + 1;
      if (silent > SILENCE_SECONDS) finish(new Error("The game stopped answering."));
    }, 1000);

    window.addEventListener("message", receive);
    signal.addEventListener("abort", abort);
    host.replaceChildren(frame);
    // Drawn at full size and shown as large as fits.
    frame.style.transform = `scale(${host.clientWidth / 1280})`;
  });
}

export async function recordRun(
  runId: string,
  host: HTMLElement,
  onProgress: (share: number) => void,
  signal: AbortSignal
): Promise<Recording> {
  const { url, started } = await openFilmPage(runId, signal);
  try {
    signal.throwIfAborted();
    return await film(url, host, onProgress, signal);
  } finally {
    if (started) void api.stopSandbox(runId, "web").catch(() => undefined);
  }
}
