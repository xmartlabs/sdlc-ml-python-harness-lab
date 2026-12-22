import type { ShareReport } from "./shareReport.mjs";

/**
 * The files of a shared comparison, made in the browser: an image, a one-page
 * PDF and a side-by-side video. No lab brand in any of them (ADR-0124).
 */

export type Scene = { caption: string; images: (Blob | null)[] };

const INK = "#16191d";
const SOFT = "#5d6570";
const FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif';
const FPS = 30;

type Pen = CanvasRenderingContext2D;

function sheet(width: number, height: number): [HTMLCanvasElement, Pen] {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const pen = canvas.getContext("2d")!;
  pen.fillStyle = "#fff";
  pen.fillRect(0, 0, width, height);
  pen.fillStyle = INK;
  pen.textBaseline = "alphabetic";
  pen.imageSmoothingQuality = "high";
  return [canvas, pen];
}

/** Write on one line, smaller when it would not fit. Returns the size used. */
function write(pen: Pen, text: string, x: number, y: number, width: number, size: number, weight = 400): number {
  let px = size;
  do pen.font = `${weight} ${px}px ${FONT}`;
  while (pen.measureText(text).width > width && (px -= 1) > 9);
  pen.fillText(text, x, y, width);
  return px;
}

/** Fill the box with the picture, cropping what does not fit. */
function cover(pen: Pen, image: ImageBitmap, x: number, y: number, width: number, height: number) {
  const scale = Math.max(width / image.width, height / image.height);
  const [w, h] = [width / scale, height / scale];
  pen.drawImage(image, (image.width - w) / 2, (image.height - h) / 2, w, h, x, y, width, height);
}

const toBlob = (canvas: HTMLCanvasElement, type: string) =>
  new Promise<Blob>((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("The image could not be made."))), type, 0.92)
  );

const pictured = (scene: Scene | undefined): scene is Scene => Boolean(scene?.images.some(Boolean));

export async function makeImage(report: ShareReport, labels: string[], scene?: Scene): Promise<Blob> {
  const width = 1600;
  const edge = 48;
  const gap = 20;
  const across = width - edge * 2;
  const column = (across - gap * (labels.length - 1)) / labels.length;
  const tall = pictured(scene) ? Math.round((column * 9) / 16) : 0;
  const cells = report.rows.length;
  const cell = (across - gap * Math.max(0, cells - 1)) / Math.max(1, cells);
  // With no pictures, the numbers are the image: one column per run.
  const rowsTop = 130 + 44 + tall;
  const height = tall ? rowsTop + 150 : 190 + report.rows.length * 92 + 90;
  const [canvas, pen] = sheet(width, height);
  write(pen, report.title, edge, 84, across, 46, 700);

  if (tall && scene) {
    for (const [i, label] of labels.entries()) {
      const x = edge + i * (column + gap);
      write(pen, label, x, 148, column, 26, 700);
      const blob = scene.images[i];
      if (!blob) continue;
      const image = await createImageBitmap(blob);
      cover(pen, image, x, 164, column, tall);
      image.close();
    }
    report.rows.forEach((row, i) => {
      const x = edge + i * (cell + gap);
      pen.fillStyle = SOFT;
      write(pen, row.label, x, rowsTop + 34, cell, 21);
      pen.fillStyle = INK;
      write(pen, row.values.join(labels.length === 2 ? "  →  " : "  ·  "), x, rowsTop + 76, cell, 32, row.best === null ? 400 : 600);
    });
  } else {
    const first = across * 0.34;
    const each = (across - first) / labels.length;
    labels.forEach((label, i) => write(pen, label, edge + first + i * each, 160, each - gap, 28, 700));
    report.rows.forEach((row, r) => {
      const y = 190 + r * 92;
      pen.fillStyle = "#dfe2e6";
      pen.fillRect(edge, y, across, 1);
      pen.fillStyle = SOFT;
      write(pen, row.label, edge, y + 58, first - gap, 26);
      pen.fillStyle = INK;
      row.values.forEach((value, i) =>
        write(pen, value, edge + first + i * each, y + 60, each - gap, 36, row.best === i ? 700 : 400)
      );
    });
  }
  pen.fillStyle = SOFT;
  write(pen, [report.noteShort, report.credit].filter(Boolean).join(" "), edge, height - 30, across, 18);
  return toBlob(canvas, "image/png");
}

/** The PDF's built-in fonts know Western European text and little else. */
const pdfText = (text: string) =>
  text.replace(/≈/g, "~").replace(/→/g, "->").replace(/[^\u0000-ÿ–—‘’“”•…€]/g, "");

export async function makePdf(report: ShareReport, labels: string[], scenes: Scene[]): Promise<Blob> {
  const { jsPDF } = await import("jspdf");
  const doc = new jsPDF({ unit: "mm", format: "a4", putOnlyUsedFonts: true });
  const left = 14;
  const across = 182;
  const bottom = 285;
  let y = 20;

  const room = (height: number) => {
    if (y + height <= bottom) return;
    doc.addPage();
    y = 18;
  };
  const paragraph = (text: string, size: number, color = INK, style = "normal", after = 4, indent = 0) => {
    doc.setFont("helvetica", style).setFontSize(size).setTextColor(color);
    const leading = size * 0.47;
    for (const line of doc.splitTextToSize(pdfText(text), across - indent) as string[]) {
      room(leading);
      doc.text(line, left + indent, y);
      y += leading;
    }
    y += after;
  };
  const column = (across - 4 * (labels.length - 1)) / labels.length;
  const pictures = async (scene: Scene, named: boolean) => {
    const tall = (column * 9) / 16;
    room(tall + 12);
    if (named) {
      doc.setFont("helvetica", "bold").setFontSize(11).setTextColor(INK);
      labels.forEach((label, i) => doc.text(pdfText(label), left + i * (column + 4), y, { maxWidth: column }));
      y += 2.5;
    }
    for (const [i, blob] of scene.images.entries()) {
      if (!blob) continue;
      // Through a canvas: one crop and one format, whatever the picture was.
      const [canvas, pen] = sheet(1280, 720);
      const image = await createImageBitmap(blob);
      cover(pen, image, 0, 0, 1280, 720);
      image.close();
      const jpeg = new Uint8Array(await (await toBlob(canvas, "image/jpeg")).arrayBuffer());
      doc.addImage(jpeg, "JPEG", left + i * (column + 4), y, column, tall);
    }
    y += tall + 4.5;
    if (scene.caption) paragraph(scene.caption, 9, SOFT, "normal", 3);
  };

  paragraph(report.title, 20, INK, "bold", 2);
  paragraph(report.lede, 10.5, "#434a53", "normal", 5);
  const [first, ...others] = scenes.filter(pictured);
  if (first) await pictures(first, true);

  const name = 62;
  const each = (across - name) / labels.length;
  room(10 + report.rows.length * 9);
  doc.setFont("helvetica", "bold").setFontSize(9.5).setTextColor(SOFT);
  labels.forEach((label, i) => doc.text(pdfText(label), left + name + i * each, y, { maxWidth: each - 2 }));
  y += 2.5;
  for (const row of report.rows) {
    doc.setDrawColor("#dfe2e6").line(left, y, left + across, y);
    y += 6;
    doc.setFont("helvetica", "normal").setFontSize(10).setTextColor(INK).text(pdfText(row.label), left, y);
    row.values.forEach((value, i) => {
      doc.setFont("helvetica", row.best === i ? "bold" : "normal").setFontSize(12.5);
      doc.text(pdfText(value), left + name + i * each, y);
    });
    y += 3;
  }
  y += 5;
  for (const finding of report.findings) {
    room(5);
    doc.setFontSize(10.5).setTextColor(INK).text("•", left + 1, y);
    paragraph(finding, 10.5, INK, "normal", 1, 5);
  }
  y += 3;
  for (const scene of others) await pictures(scene, false);
  paragraph(report.note, 10, INK, "normal", 2);
  paragraph(report.how, 8.5, SOFT, "normal", 0);
  return doc.output("blob");
}

/** One video with every game side by side, the same frame of the route in each. */
export async function makeVideo(films: Blob[][], labels: string[], credit: string): Promise<Blob> {
  const { BufferTarget, CanvasSource, Mp4OutputFormat, Output, Quality, getFirstEncodableVideoCodec } = await import(
    "mediabunny"
  );
  const [tile, tall, bar] = [960, 540, 78];
  const columns = Math.min(2, films.length);
  const width = tile * columns;
  const height = (tall + bar) * Math.ceil(films.length / columns);
  // H.264 first: it is the one every network and phone takes.
  const quality = new Quality({ bitrate: 9_000_000 });
  const codec = await getFirstEncodableVideoCodec(["avc", "hevc", "vp9", "av1"], { width, height, quality });
  if (!codec) throw new Error("This browser cannot make a video. Try a current Chrome, Edge or Safari.");
  const [canvas, pen] = sheet(width, height);
  const target = new BufferTarget();
  const output = new Output({ format: new Mp4OutputFormat({ fastStart: "in-memory" }), target });
  const source = new CanvasSource(canvas, { codec, quality });
  output.addVideoTrack(source, { frameRate: FPS });
  await output.start();
  labels.forEach((label, i) => {
    const [x, y] = [(i % columns) * tile, Math.floor(i / columns) * (tall + bar)];
    write(pen, label, x + 28, y + 52, tile * 0.5, 34, 700);
  });
  if (credit) {
    pen.fillStyle = SOFT;
    pen.textAlign = "right";
    write(pen, credit, width - 24, 50, tile * 0.45, 17);
  }
  const length = Math.min(...films.map((film) => film.length));
  for (let n = 0; n < length; n += 1) {
    const images = await Promise.all(films.map((film) => createImageBitmap(film[n])));
    images.forEach((image, i) => {
      cover(pen, image, (i % columns) * tile, Math.floor(i / columns) * (tall + bar) + bar, tile, tall);
      image.close();
    });
    await source.add(n / FPS, 1 / FPS);
  }
  await output.finalize();
  return new Blob([target.buffer!], { type: "video/mp4" });
}

export function download(blob: Blob, name: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
