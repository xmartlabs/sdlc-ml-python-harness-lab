/*
 * The recorder of the Share page (ADR-0124). It runs inside a game a model
 * wrote, before the game's own scripts, and sends pictures of its canvas to the
 * page that embeds it. The case's route.js follows in the same file and says
 * what to film:
 *
 *   harnessLabShare(async (film) => {
 *     film.frames = 240;                    // for the progress bar
 *     await film.still({ en: "…", es: "…" }); // a picture with a caption
 *     await film.frame();                   // one frame of the video
 *   });
 *
 * A frame is taken when the route asks for it, so the video is smooth however
 * long each one takes to draw. The canvas is all that is filmed: what the game
 * draws in HTML on top of it is not in the picture.
 */
(() => {
  "use strict";
  const STILL = [1280, 720];
  const FRAME = [960, 540];

  // A WebGL canvas is empty once it has been shown, unless it is told to keep
  // what it drew.
  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, options) {
    const webgl = /webgl/.test(String(type));
    return getContext.call(this, type, webgl ? { ...options, preserveDrawingBuffer: true } : options);
  };

  const send = (message) => parent.postMessage({ source: "harness-lab-share", ...message }, "*");

  const drawn = (count = 2) =>
    new Promise((resolve) => {
      const next = () => (count-- > 0 ? requestAnimationFrame(next) : resolve());
      next();
    });

  const gameCanvas = () => {
    const area = (canvas) => canvas.clientWidth * canvas.clientHeight;
    const all = [...document.querySelectorAll("canvas")].sort((a, b) => area(b) - area(a));
    if (!all.length || !area(all[0])) throw new Error("The game shows no canvas.");
    return all[0];
  };

  const picture = async ([width, height]) => {
    await drawn();
    const game = gameCanvas();
    const copy = document.createElement("canvas");
    copy.width = width;
    copy.height = height;
    const pen = getContext.call(copy, "2d");
    pen.imageSmoothingQuality = "high";
    // Fill the picture without stretching it, whatever shape the game has.
    const scale = Math.max(width / game.width, height / game.height);
    const [w, h] = [game.width * scale, game.height * scale];
    pen.drawImage(game, (width - w) / 2, (height - h) / 2, w, h);
    return new Promise((resolve, reject) =>
      copy.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Empty picture."))), "image/jpeg", 0.92)
    );
  };

  const film = {
    frames: 0,
    drawn,
    async still(caption) {
      send({ type: "still", caption, blob: await picture(STILL) });
    },
    async frame() {
      send({ type: "frame", total: film.frames, blob: await picture(FRAME) });
    }
  };

  window.harnessLabShare = (route) => {
    window.addEventListener("load", () => {
      Promise.resolve()
        .then(() => route(film))
        .then(
          () => send({ type: "done" }),
          (error) => send({ type: "error", message: String(error?.message ?? error) })
        );
    });
  };
})();
