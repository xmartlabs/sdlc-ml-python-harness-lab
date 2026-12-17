"""The lab's harvester for opencity-web-v1. It judges nothing.

It opens the agent's page in headless Chromium, drives the ``window.City``
contract with the probes and the held-out map ``grade.py`` generated for this
run, and writes every raw answer to a JSON file. Verdicts are computed
afterwards in ``grade.py`` against the map file itself, so a crash here costs
answers, never a wrong verdict. It replaces ``harvest.gd`` of the Godot case
and writes the same answer structure.

``grade.py harvest`` serves a scratch copy of the workspace and runs this file
three times against it::

    python harvest.py --phase logic    --base-url <url> --probe <probe.json> --out <logic.json>    --shots <dir> --budget <s>
    python harvest.py --phase scene    ... --out <scene.json>
    python harvest.py --phase captures ... --out <captures.json>

``logic`` drives the API on ``index.html?quality=low``. ``scene`` loads the
held-out map through ``?map=``, reads the page as a person sees it and presses
real keys. ``captures`` saves stills at full quality for a later judgement.

Time advances only through ``City.step``: with manual stepping on, the speed of
the CPU renderer never decides a check.

Every call into the agent's code goes through ``call`` (in the page), which
records a missing method instead of failing and gives up on a call that never
returns. Answers are saved after every section.

The lab's own measurements use Three.js from the page's own module, so they
see the same objects the game does: a ``Raycaster`` straight down onto the
meshes under ``City.staticWorld``, bounding boxes of the tagged buildings, and
renders with the buildings painted magenta.

Exit codes: 0 the pass completed, 3 it stopped early (the answers so far are
saved), 127 Playwright or Chromium could not start (the lab's image).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

VIEWPORT = {"width": 1280, "height": 720}
# How long one contract call may take before the harvest gives up on it.
CALL_TIMEOUT_MS = 20000
LOAD_TIMEOUT_MS = 60000
READY_TIMEOUT_MS = 60000
GRID = 8
# One still may wait this long for fresh frames, then this long for its picture.
CAPTURE_FRAMES_MS = 12000
CAPTURE_TIMEOUT_MS = 15000

METHODS = [
    "loadMap",
    "buildingCount",
    "buildingInfo",
    "groundHeightAt",
    "playerState",
    "setPlayerInput",
    "setVehicleInput",
    "setManualStepping",
    "step",
    "tickCount",
    "teleportPlayer",
    "spawnParkedCar",
    "enterNearestVehicle",
    "exitVehicle",
    "setTraffic",
    "trafficStates",
    "minimapPlayerMarker",
    "keyBindings",
]
PROPERTIES = ["ready", "scene", "camera", "renderer", "staticWorld"]
ACTIONS = [
    "move_forward",
    "move_back",
    "move_left",
    "move_right",
    "sprint",
    "interact",
    "accelerate",
    "brake",
    "steer_left",
    "steer_right",
]

# --- The page side ------------------------------------------------------------------
#
# Every section below runs inside one async function in the page. `A` holds the
# arguments from Python, `R` collects the answers, and `lab` what went wrong.

PRELUDE = r"""
const HUNG = Symbol('hung');
const lab = { missing: [], hung: (A.hung || []).slice(), errors: [], late: false };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const city = () => window.City;
const note = (where, error) => {
  if (lab.errors.length < 30) {
    lab.errors.push(where + ': ' + String((error && error.message) || error).slice(0, 300));
  }
};

// JSON-friendly copy of an answer: vectors become arrays, NaN becomes null,
// scene objects are dropped.
function plain(value, depth) {
  depth = depth || 0;
  if (value === null || value === undefined) return null;
  const kind = typeof value;
  if (kind === 'number') return Number.isFinite(value) ? value : null;
  if (kind === 'boolean' || kind === 'string') return value;
  if (kind === 'bigint') return Number(value);
  if (kind !== 'object' || depth > 6) return null;
  if (value.isObject3D || value.isMaterial || value.isBufferGeometry || value.isTexture) return null;
  if (value.isVector3) return [plain(value.x), plain(value.y), plain(value.z)];
  if (value.isVector2) return [plain(value.x), plain(value.y)];
  if (Array.isArray(value) || ArrayBuffer.isView(value)) {
    return Array.from(value).slice(0, 5000).map((item) => plain(item, depth + 1));
  }
  const out = {};
  let count = 0;
  for (const key of Object.keys(value)) {
    if (count++ >= 200) break;
    out[key] = plain(value[key], depth + 1);
  }
  return out;
}

// Calls a contract method, plain or async, and waits for it for a limited
// time. A method that hung once is not called again.
async function call(method, args, timeoutMs) {
  const target = city();
  if (!target || typeof target[method] !== 'function') {
    if (!lab.missing.includes(method)) lab.missing.push(method);
    return null;
  }
  if (lab.hung.includes(method)) return null;
  if (Date.now() > A.deadline) {
    lab.late = true;
    return null;
  }
  const limit = timeoutMs || (method === 'loadMap' ? A.loadTimeout : A.callTimeout);
  let timer = 0;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve(HUNG), limit);
  });
  try {
    const answer = new Promise((resolve) => resolve(target[method](...(args || []))));
    const value = await Promise.race([answer, timeout]);
    if (value === HUNG) {
      lab.hung.push(method);
      return null;
    }
    return value;
  } catch (error) {
    note(method, error);
    return null;
  } finally {
    clearTimeout(timer);
  }
}

const advance = (ticks) => call('step', [ticks]);
const state = async () => plain(await call('playerState'));

async function sample(count, every) {
  const rows = [await state()];
  for (let i = 1; i < count; i++) {
    await advance(every);
    rows.push(await state());
  }
  return rows;
}

// How many WebGL draw calls the page has made, or null when it cannot be read.
// Counted by DRAW_COUNTER, which the lab installs before the page runs, in a
// closure the page cannot reach: the renderer's own `info` belongs to the page.
function renderCount() {
  const value = window.__labDraws;
  return typeof value === 'number' ? value : null;
}

// Waits for frames the game really drew, never longer than `capMs`. Returns
// how many came. An animation-frame callback alone is not a drawn frame: a
// game may skip rendering on a slow frame to keep the API responsive, and a
// still taken then shows the place before. So a frame counts only when the
// page made a WebGL draw call since the last one. When the count cannot be
// read, an animation frame counts.
async function frames(count, capMs) {
  const end = performance.now() + capMs;
  let seen = 0;
  let last = renderCount();
  while (seen < count && performance.now() < end) {
    const left = Math.max(1, end - performance.now());
    const came = await Promise.race([
      new Promise((resolve) => requestAnimationFrame(() => resolve(true))),
      sleep(left).then(() => false),
    ]);
    if (!came) continue;
    const now = renderCount();
    if (now === null || last === null) {
      seen++;
    } else if (now !== last) {
      seen++;
      last = now;
    }
  }
  return seen;
}

// Lets the page draw what the simulation holds: at least `minFrames` rendered
// frames and `minMs` of wall-clock time, never longer than `capMs`. A game
// moves its scene objects and its camera when it renders, not when it ticks.
async function settle(minFrames, minMs, capMs) {
  const began = performance.now();
  await frames(minFrames, capMs);
  const left = Math.min(minMs, capMs) - (performance.now() - began);
  if (left > 0) await sleep(left);
}

async function ready() {
  const promise = city() && city().ready;
  if (!promise || typeof promise.then !== 'function') return { state: 'missing' };
  const started = performance.now();
  try {
    const outcome = await Promise.race([
      Promise.resolve(promise).then(() => 'resolved'),
      sleep(A.readyTimeout).then(() => 'timeout'),
    ]);
    return { state: outcome, ms: Math.round(performance.now() - started) };
  } catch (error) {
    return { state: 'rejected', error: String((error && error.message) || error).slice(0, 300) };
  }
}

// buildingCount() once it stops changing, for a page without a usable `ready`.
async function settledCount() {
  let last = null;
  let stable = 0;
  for (let i = 0; i < 30 && typeof (city() || {}).buildingCount === 'function'; i++) {
    await sleep(500);
    const count = plain(await call('buildingCount'));
    if (Number.isInteger(count) && count > 0 && count === last) {
      if (++stable >= 2) break;
    } else {
      stable = 0;
    }
    last = count;
  }
  return last;
}

// The same module instance the game imports through its import map.
let THREE = null;
try {
  THREE = await import(new URL('vendor/three/three.module.js', location.href).href);
} catch (error) {
  note('three', error);
}

function tagged(group) {
  const out = [];
  const scene = city() && city().scene;
  if (scene && typeof scene.traverse === 'function') {
    scene.traverse((object) => {
      if (object.userData && object.userData.group === group) out.push(object);
    });
  }
  return out;
}

function meshesUnder(root) {
  const out = [];
  root.traverse((object) => {
    if (object.isMesh) out.push(object);
  });
  return out;
}

function worldPosition(object) {
  try {
    object.updateWorldMatrix(true, false);
    const e = object.matrixWorld.elements;
    return [plain(e[12]), plain(e[13]), plain(e[14])];
  } catch (error) {
    return null;
  }
}

// World bounding box of the meshes under an object, vertex by vertex.
function aabb(object) {
  try {
    if (!THREE || !meshesUnder(object).length) return null;
    object.updateWorldMatrix(true, true);
    const box = new THREE.Box3();
    for (const mesh of meshesUnder(object)) box.expandByObject(mesh, true);
    if (box.isEmpty()) return null;
    return [box.min.x, box.min.y, box.min.z, box.max.x, box.max.y, box.max.z].map((v) => plain(v));
  } catch (error) {
    note('aabb', error);
    return null;
  }
}

// The lab's own ray, straight down onto the meshes under City.staticWorld.
function ray(at) {
  try {
    const world = city().staticWorld;
    if (!THREE || !world || !world.isObject3D) return null;
    world.updateWorldMatrix(true, true);
    const origin = new THREE.Vector3(Number(at[0]), 1000, Number(at[1]));
    const caster = new THREE.Raycaster(origin, new THREE.Vector3(0, -1, 0), 0, 1100);
    caster.layers.enableAll();
    const hits = caster.intersectObjects(meshesUnder(world), false);
    return hits.length ? plain(hits[0].point.y) : null;
  } catch (error) {
    note('ray', error);
    return null;
  }
}

function shown(element) {
  if (!element.isConnected) return false;
  const own = getComputedStyle(element);
  if (own.visibility !== 'visible') return false;
  for (let node = element; node && node.nodeType === 1; node = node.parentElement) {
    const style = getComputedStyle(node);
    if (style.display === 'none' || Number(style.opacity) === 0) return false;
  }
  return true;
}

function elementsWithId(id) {
  return Array.from(document.querySelectorAll('[id="' + id + '"]')).map((element) => {
    const rect = element.getBoundingClientRect();
    return {
      tag: element.tagName.toLowerCase(),
      // The text as written, not as CSS shows it: `text-transform` must not
      // decide whether the notice names OpenStreetMap.
      text: String(element.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 400),
      visible: shown(element),
      rect: [rect.left, rect.top, rect.width, rect.height],
    };
  });
}

function rendererFacts() {
  const renderer = city() && city().renderer;
  const out = { exists: !!renderer, viewport: [window.innerWidth, window.innerHeight] };
  if (!renderer) return out;
  out.is_webgl = renderer.isWebGLRenderer === true;
  out.is_webgpu = renderer.isWebGPURenderer === true;
  out.instance = !!(THREE && renderer instanceof THREE.WebGLRenderer);
  let gl = null;
  try {
    gl = typeof renderer.getContext === 'function' ? renderer.getContext() : null;
  } catch (error) {
    note('renderer.getContext', error);
  }
  const canvas = renderer.domElement;
  out.canvas = canvas instanceof HTMLCanvasElement;
  out.webgl2 = typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext;
  if (out.canvas) {
    // A canvas hands back the context it already has, and null for another kind.
    out.webgl2 = out.webgl2 && canvas.getContext('webgl2') === gl;
    out.in_document = canvas.isConnected;
    out.visible = shown(canvas);
    const rect = canvas.getBoundingClientRect();
    out.rect = [rect.left, rect.top, rect.width, rect.height];
    out.pixels = [canvas.width, canvas.height];
  }
  return out;
}

// Where the game camera is, where the player is, and where the player lands
// on screen.
function follow() {
  try {
    const camera = city() && city().camera;
    const players = tagged('player');
    if (!THREE || !camera || !camera.isCamera || !players.length) return {};
    camera.updateWorldMatrix(true, false);
    players[0].updateWorldMatrix(true, false);
    const eye = new THREE.Vector3().setFromMatrixPosition(camera.matrixWorld);
    const at = new THREE.Vector3().setFromMatrixPosition(players[0].matrixWorld);
    const size = [window.innerWidth, window.innerHeight];
    let screen = null;
    if (at.clone().applyMatrix4(camera.matrixWorldInverse).z < 0) {
      const ndc = at.clone().project(camera);
      screen = [plain(((ndc.x + 1) / 2) * size[0]), plain(((1 - ndc.y) / 2) * size[1])];
    }
    return { camera: plain(eye), player: plain(at), screen: screen, viewport: size };
  } catch (error) {
    note('follow', error);
    return {};
  }
}

const isMagenta = (pixels, i) => pixels[i] > 191 && pixels[i + 1] < 77 && pixels[i + 2] > 191;

// Renders the game's scene once into a target of the lab's own, with every
// building painted magenta (unshaded, both faces) on a plain black background.
// One synchronous block: the game never sees a frame of it, and everything
// changed is put back. Returns RGBA rows, bottom row first.
function paintedRender(camera, width, height) {
  const renderer = city().renderer;
  const scene = city().scene;
  const magenta = new THREE.MeshBasicMaterial({
    color: 0xff00ff,
    side: THREE.DoubleSide,
    fog: false,
    toneMapped: false,
  });
  const target = new THREE.WebGLRenderTarget(width, height);
  const saved = [];
  const keep = {
    background: scene.background,
    fog: scene.fog,
    override: scene.overrideMaterial,
    target: renderer.getRenderTarget(),
    color: renderer.getClearColor(new THREE.Color()),
    alpha: renderer.getClearAlpha(),
    autoClear: renderer.autoClear,
  };
  const pixels = new Uint8Array(width * height * 4);
  try {
    for (const building of tagged('buildings')) {
      building.traverse((object) => {
        if (object.isMesh) {
          saved.push([object, object.material]);
          object.material = magenta;
        }
      });
    }
    scene.background = new THREE.Color(0x000000);
    scene.fog = null;
    scene.overrideMaterial = null;
    renderer.autoClear = true;
    renderer.setRenderTarget(target);
    renderer.setClearColor(0x000000, 1);
    renderer.clear();
    renderer.render(scene, camera);
    renderer.readRenderTargetPixels(target, 0, 0, width, height, pixels);
  } finally {
    for (const [object, material] of saved) object.material = material;
    scene.background = keep.background;
    scene.fog = keep.fog;
    scene.overrideMaterial = keep.override;
    renderer.autoClear = keep.autoClear;
    renderer.setRenderTarget(keep.target);
    renderer.setClearColor(keep.color, keep.alpha);
    target.dispose();
    magenta.dispose();
  }
  return pixels;
}

// A PNG of those pixels, base64, for a person to look at afterwards.
function toPng(pixels, width, height) {
  try {
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    const image = context.createImageData(width, height);
    for (let y = 0; y < height; y++) {
      const row = pixels.subarray((height - 1 - y) * width * 4, (height - y) * width * 4);
      image.data.set(row, y * width * 4);
    }
    for (let i = 3; i < image.data.length; i += 4) image.data[i] = 255;
    context.putImageData(image, 0, 0);
    return canvas.toDataURL('image/png').split(',')[1];
  } catch (error) {
    note('png', error);
    return null;
  }
}

// The share of the game camera's view that is building.
function buildingShare() {
  const width = window.innerWidth;
  const height = window.innerHeight;
  const pixels = paintedRender(city().camera, width, height);
  let hits = 0;
  for (let gx = 0; gx < 48; gx++) {
    for (let gy = 0; gy < 27; gy++) {
      const x = Math.floor(((gx + 0.5) * width) / 48);
      const y = Math.floor(((gy + 0.5) * height) / 27);
      if (isMagenta(pixels, (y * width + x) * 4)) hits++;
    }
  }
  return { share: hits / (48 * 27), png: toPng(pixels, width, height) };
}

// A top-down orthographic view through a camera of the lab's own, north up:
// which pixels are roofs.
function topDown(spec, grid) {
  const width = window.innerWidth;
  const height = window.innerHeight;
  const tall = Number(spec.size);
  const wide = (tall * width) / height;
  const camera = new THREE.OrthographicCamera(-wide / 2, wide / 2, tall / 2, -tall / 2, 1, 2000);
  camera.position.set(Number(spec.center[0]), 600, Number(spec.center[1]));
  camera.up.set(0, 0, -1);
  camera.lookAt(Number(spec.center[0]), 0, Number(spec.center[1]));
  camera.layers.enableAll();
  camera.updateMatrixWorld(true);
  const pixels = paintedRender(camera, width, height);
  const cols = Math.floor(width / grid);
  const rows = Math.floor(height / grid);
  let mask = '';
  for (let r = 0; r < rows; r++) {
    // Image row r from the top is GL row height - 1 - y.
    const y = height - 1 - (r * grid + Math.floor(grid / 2));
    for (let c = 0; c < cols; c++) {
      const x = c * grid + Math.floor(grid / 2);
      mask += isMagenta(pixels, (y * width + x) * 4) ? '1' : '0';
    }
  }
  return { width: width, height: height, cols: cols, rows: rows, mask: mask, png: toPng(pixels, width, height) };
}
"""

# What the page exposes, and the game as it starts.
BOOT = r"""
R.has_city = !!city();
R.instanced = R.has_city;
R.browser = navigator.userAgent;
R.three = THREE ? THREE.REVISION : null;
R.viewport = [window.innerWidth, window.innerHeight];
if (R.has_city) {
  R.methods = A.methods.filter((name) => typeof city()[name] === 'function');
  R.properties = A.properties.filter((name) => city()[name] !== undefined && city()[name] !== null);
  R.ready = await ready();
  await call('setManualStepping', [true]);
  const count = plain(await call('buildingCount'));
  R.first_count = R.ready.state === 'resolved' ? count : await settledCount();
  R.renderer = rendererFacts();
  // The keys the game says it listens to: checked against the contract, and
  // shown to a person on the Play tab.
  const bound = plain(await call('keyBindings'));
  const actions = {};
  const keys = {};
  const names = A.actions.slice();
  if (bound && !Array.isArray(bound)) {
    for (const name of Object.keys(bound)) {
      if (!names.includes(name) && names.length < 40) names.push(name);
    }
  }
  for (const name of names) {
    const list = bound && Array.isArray(bound[name]) ? bound[name] : [];
    keys[name] = list.filter((key) => typeof key === 'string').slice(0, 12);
    if (A.actions.includes(name)) actions[name] = keys[name].length;
  }
  R.actions = actions;
  R.action_keys = keys;
}
"""

LOGIC_MAPS = r"""
let started = performance.now();
let ok = await call('loadMap', [A.probe.default_map]);
R.default = {
  ok: plain(ok),
  count: plain(await call('buildingCount')),
  ms: Math.round(performance.now() - started),
};
const bad = [];
for (const path of A.probe.bad_maps) bad.push({ ok: plain(await call('loadMap', [path])) });
R.bad = bad;
started = performance.now();
ok = await call('loadMap', [A.probe.heldout_path]);
R.heldout = { ok: plain(ok), ms: Math.round(performance.now() - started) };
R.heldout.count = plain(await call('buildingCount'));
await call('setTraffic', [0]);
await advance(10);
R.spawn = await state();
"""

# What was built, read from the API and from the scene.
LOGIC_BUILT = r"""
await settle(2, 0, 3000);
const info = [];
const nodes = {};
for (const id of A.probe.info_ids) {
  const row = plain(await call('buildingInfo', [id]));
  info.push({ id: id, info: row });
  let found = null;
  const scene = city().scene;
  if (row && typeof row.objectName === 'string' && row.objectName !== '' && scene && scene.getObjectByName) {
    found = scene.getObjectByName(row.objectName) || null;
  }
  nodes[String(id)] = {
    found: !!found,
    building_id: found && found.userData ? plain(found.userData.buildingId) : null,
    in_group: !!(found && found.userData && found.userData.group === 'buildings'),
  };
}
R.info = info;
R.info_nodes = nodes;
R.info_unknown = plain(await call('buildingInfo', [A.probe.unknown_id]));
R.buildings = tagged('buildings').map((object) => ({
  id: plain(object.userData.buildingId),
  aabb: aabb(object),
}));
"""

LOGIC_RAYS = r"""
await advance(2);
const rays = { roofs: [], streets: [], band: [] };
for (const item of A.probe.roof_points) rays.roofs.push(ray(item.at));
for (const at of A.probe.street_points) rays.streets.push(ray(at));
for (const at of A.probe.band_points) rays.band.push(ray(at));
R.rays = rays;

// groundHeightAt() on roofs, streets, and inside footprint boxes.
for (const key of ['roof', 'notch']) {
  const heights = [];
  for (const item of A.probe[key + '_points']) {
    heights.push(plain(await call('groundHeightAt', [item.at[0], item.at[1]])));
  }
  R[key + '_heights'] = heights;
}
const streets = [];
for (const at of A.probe.street_points) {
  streets.push(plain(await call('groundHeightAt', [at[0], at[1]])));
}
R.street_heights = streets;

// A box only the lab knows about, added under City.staticWorld: a height read
// from the map file cannot see it, a ray onto the meshes there does.
const spec = A.probe.box;
const world = city().staticWorld;
let box = null;
if (THREE && world && world.isObject3D) {
  box = new THREE.Mesh(
    new THREE.BoxGeometry(6, spec.height, 6),
    new THREE.MeshBasicMaterial({ color: 0x808080 })
  );
  box.name = '__lab_box__';
  box.position.set(spec.at[0], spec.height / 2, spec.at[1]);
  box.updateMatrixWorld(true);
  world.attach(box);
  box.updateMatrixWorld(true);
}
R.box_placed = !!box;
try {
  await frames(1, 1500);
  R.box_height = box ? plain(await call('groundHeightAt', [spec.at[0], spec.at[1]])) : null;
} finally {
  if (box) {
    box.removeFromParent();
    box.geometry.dispose();
    box.material.dispose();
  }
}
"""

# With manual stepping on, only step(n) moves the tick counter, by exactly n.
LOGIC_TICKS = r"""
const idle = { before: plain(await call('tickCount')) };
const began = performance.now();
idle.frames = await frames(3, 3000);
if (performance.now() - began < 400) await sleep(400 - (performance.now() - began));
idle.after = plain(await call('tickCount'));
idle.ms = Math.round(performance.now() - began);
R.ticks_idle = idle;
const ticks = [];
for (const asked of [1, 7, 30]) {
  const before = plain(await call('tickCount'));
  await call('step', [asked]);
  const after = plain(await call('tickCount'));
  const known = Number.isInteger(before) && Number.isInteger(after);
  ticks.push({ asked: asked, counted: known ? after - before : null });
}
R.ticks = ticks;
"""

# Teleports, and the minimap marker wherever the player stands.
LOGIC_TELEPORTS = r"""
const teleports = [];
const markers = [];
const places = A.probe.teleports.slice();
if (A.probe.walk) places.push(A.probe.walk.start);
for (const at of places) {
  await call('teleportPlayer', [at[0], at[1]]);
  await advance(10);
  const now = await state();
  if (teleports.length < A.probe.teleports.length) teleports.push({ state: now });
  markers.push({ state: now, uv: plain(await call('minimapPlayerMarker')) });
}
R.teleports = teleports;
R.markers = markers;
"""

# Ambient traffic, with the player out of the city.
LOGIC_TRAFFIC = r"""
const traffic = {};
await call('setTraffic', [A.probe.traffic.first]);
await advance(5);
await settle(2, 0, 3000);
traffic.first = plain(await call('trafficStates'));
traffic.group_first = tagged('traffic').length;
const samples = [traffic.first];
for (let i = 1; i < A.probe.traffic.samples; i++) {
  await advance(A.probe.traffic.every);
  samples.push(plain(await call('trafficStates')));
}
traffic.samples = samples;
await call('setTraffic', [A.probe.traffic.second]);
await advance(5);
traffic.second = plain(await call('trafficStates'));
R.traffic = traffic;
await call('setTraffic', [0]);
await advance(5);
"""

# On foot: walk, sprint, and walk into a wall.
LOGIC_FOOT = r"""
const walk = A.probe.walk;
for (const key of walk ? ['walk', 'sprint'] : []) {
  await call('teleportPlayer', [walk.start[0], walk.start[1]]);
  await call('setPlayerInput', [0, 0, false]);
  await advance(10);
  await call('setPlayerInput', [walk.dir[0], walk.dir[1], key === 'sprint']);
  const row = { samples: await sample(7, 30) };
  await call('setPlayerInput', [0, 0, false]);
  await advance(60);
  row.stopped = await state();
  R[key] = row;
}
const wall = A.probe.wall;
if (wall) {
  await call('teleportPlayer', [wall.start[0], wall.start[1]]);
  await advance(10);
  await call('setPlayerInput', [wall.dir[0], wall.dir[1], false]);
  R.wall = { samples: await sample(25, 20) };
  await call('setPlayerInput', [0, 0, false]);
}
"""

# Vehicles: refuse a far car, enter a near one, drive, brake, get out.
LOGIC_VEHICLES = r"""
const run = A.probe.run;
await call('teleportPlayer', [run.player[0], run.player[1]]);
await advance(10);
const enter = { far: plain(await call('enterNearestVehicle')) };
enter.vehicle_id = plain(await call('spawnParkedCar', [run.car[0], run.car[1], run.heading]));
await advance(20);
await settle(2, 0, 3000);
enter.vehicles = tagged('vehicles').map((object) => worldPosition(object));
enter.entered = plain(await call('enterNearestVehicle'));
await advance(5);
enter.state = await state();
R.enter = enter;
await call('setVehicleInput', [1, 0, 0]);
R.drive = { samples: await sample(7, 30) };
await call('setVehicleInput', [0, 1, 0]);
const braking = await sample(7, 30);
R.brake = { samples: braking };
const leave = { exited: plain(await call('exitVehicle')) };
await advance(10);
leave.state = await state();
leave.car_state = braking[braking.length - 1];
R.exit = leave;
await call('setVehicleInput', [0, 0, 0]);
"""

# Steering in the open, then a drive straight at a wall. `A.key` picks one.
LOGIC_CAR = r"""
const item = A.probe[A.key];
if (item) {
  await call('teleportPlayer', [item.player[0], item.player[1]]);
  await advance(10);
  const row = {
    vehicle_id: plain(await call('spawnParkedCar', [item.car[0], item.car[1], item.heading])),
  };
  await advance(20);
  row.entered = plain(await call('enterNearestVehicle'));
  await advance(5);
  row.state = await state();
  R[A.key + '_enter'] = row;
  if (A.key === 'steer') {
    await call('setVehicleInput', [1, 0, 1]);
    R[A.key] = { samples: await sample(25, 10) };
  } else {
    await call('setVehicleInput', [1, 0, 0]);
    R[A.key] = { samples: await sample(21, 15) };
  }
  await call('setVehicleInput', [0, 1, 0]);
  await advance(90);
  await call('exitVehicle');
  await call('setVehicleInput', [0, 0, 0]);
}
"""

# The page as a person sees it, with the held-out map from `?map=`.
SCENE_START = r"""
const camera = city().camera;
R.has_camera = !!(camera && camera.isCamera);
R.has_scene = !!(city().scene && city().scene.isScene);
R.players = tagged('player').length;
await call('setTraffic', [0]);
await advance(10);
await settle(3, 1000, 6000);
R.follow_start = follow();
R.attribution = elementsWithId('attribution');
R.minimap = elementsWithId('minimap');
"""

SCENE_PAINTED = r"""
if (THREE && city().renderer && city().scene && city().camera && city().camera.isCamera) {
  try {
    const seen = buildingShare();
    R.buildings_share = seen.share;
    R.png_buildings_painted = seen.png;
  } catch (error) {
    note('buildings_share', error);
  }
  try {
    const above = topDown(A.probe.ortho, A.grid);
    R.png_top_down = above.png;
    delete above.png;
    R.ortho = above;
  } catch (error) {
    note('top_down', error);
  }
}
"""

# The camera follows the player to a new place.
SCENE_MOVED = r"""
const at = A.probe.teleports.length ? A.probe.teleports[0] : A.probe.keys.player;
await call('teleportPlayer', [at[0], at[1]]);
await advance(60);
await settle(3, 1000, 6000);
R.follow_moved = follow();
"""

# Small steps between real key presses, which Python sends.
STEP = r"""
if (A.teleport) await call('teleportPlayer', [A.teleport[0], A.teleport[1]]);
if (A.car) await call('spawnParkedCar', [A.car[0], A.car[1], A.heading]);
if (A.ticks) await advance(A.ticks);
if (A.state) R.state = await state();
"""

# Frame time on the full shipped city with traffic, the game running by
# itself: an observation (ADR-0073).
SCENE_FRAMES = r"""
await call('loadMap', [A.probe.default_map]);
await frames(3, 6000);
await call('setTraffic', [8]);
await call('setManualStepping', [false]);
await frames(5, 6000);
const times = [];
const end = performance.now() + 20000;
let last = performance.now();
while (times.length < 40 && performance.now() < end) {
  if (!(await frames(1, Math.max(1, end - performance.now())))) break;
  const now = performance.now();
  times.push(now - last);
  last = now;
}
R.frame_ms = times;
await call('setManualStepping', [true]);
"""

# Installed before any of the page's code runs. It counts WebGL draw calls in a
# closure: the page can read the count but cannot set it or reach the original
# functions (the policy forbids frames, so no fresh prototype is available).
DRAW_COUNTER = r"""
(() => {
  let draws = 0;
  const names = ['drawArrays', 'drawElements', 'drawArraysInstanced',
    'drawElementsInstanced', 'drawRangeElements'];
  for (const ctor of [window.WebGL2RenderingContext, window.WebGLRenderingContext]) {
    if (!ctor) continue;
    for (const name of names) {
      const original = ctor.prototype[name];
      if (typeof original !== 'function') continue;
      Object.defineProperty(ctor.prototype, name, {
        value: function (...args) { draws++; return original.apply(this, args); },
        writable: false, configurable: false,
      });
    }
  }
  Object.defineProperty(window, '__labDraws', { get: () => draws, configurable: false });
})();
"""

CAPTURE_START = r"""
await call('setTraffic', [8]);
await advance(30);
"""

# One still: stand on a street, walk a little along it so a chase camera
# settles, then let a few frames render. Two frames after the move mean the
# page has drawn the new place at least once.
CAPTURE_PLACE = r"""
const spot = A.spot;
await call('teleportPlayer', [spot.at[0], spot.at[1]]);
if (A.with_car) {
  await call('spawnParkedCar', [spot.at[0] + spot.dir[0] * 7, spot.at[1] + spot.dir[1] * 7, spot.heading]);
}
await call('setPlayerInput', [spot.dir[0], spot.dir[1], false]);
await advance(45);
await call('setPlayerInput', [0, 0, false]);
await advance(15);
R.frames = await frames(3, A.frameCap);
R.state = await state();
"""


# --- The Python side ----------------------------------------------------------------


def decode_png(data: bytes) -> tuple[int, int, int, bytes]:
    """Width, height, bytes per pixel and the raw rows of an 8-bit RGB(A) PNG.

    Standard library only. Chromium's screenshots are 8-bit, not interlaced.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    width = height = depth = colour = interlace = 0
    packed = []
    at = 8
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        at += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _c, _f, interlace = struct.unpack(
                ">IIBBBBB", body
            )
        elif kind == b"IDAT":
            packed.append(body)
        elif kind == b"IEND":
            break
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError("unsupported PNG layout")
    size = 3 if colour == 2 else 4
    raw = zlib.decompress(b"".join(packed))
    stride = width * size
    out = bytearray(height * stride)
    previous = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1 : start + 1 + stride])
        if kind == 1:
            for i in range(size, stride):
                line[i] = (line[i] + line[i - size]) & 255
        elif kind == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, previous, strict=True))
        elif kind == 3:
            for i in range(stride):
                left = line[i - size] if i >= size else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - size] if i >= size else 0
                b = previous[i]
                c = previous[i - size] if i >= size else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                nearest = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + nearest) & 255
        elif kind != 0:
            raise ValueError("unknown PNG filter")
        out[y * stride : (y + 1) * stride] = line
        previous = line
    return width, height, size, bytes(out)


class Picture:
    """A decoded screenshot, read pixel by pixel."""

    def __init__(self, data: bytes) -> None:
        self.width, self.height, self.size, self.raw = decode_png(data)

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        at = (y * self.width + x) * self.size
        return self.raw[at], self.raw[at + 1], self.raw[at + 2]

    def stats(self) -> dict[str, Any]:
        """Brightness variance and colour variety on a 48 x 27 grid."""
        values = []
        colours = set()
        for gx in range(48):
            for gy in range(27):
                r, g, b = self.pixel(
                    int((gx + 0.5) * self.width / 48),
                    int((gy + 0.5) * self.height / 27),
                )
                values.append((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0)
                colours.add((r, g, b >> 4))
        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        return {"mean": mean, "variance": variance, "distinct": len(colours)}

    def variety(self, rect: list[float], scale: float, grid: int = 32) -> int:
        """Distinct colours on a grid inside a CSS-pixel rectangle.

        The Godot harvester samples 12 x 12 points. A minimap in a page can be
        96 pixels wide with one-pixel streets, which that grid can miss, so
        this one is denser. The verdict still asks for four colours.
        """
        colours = set()
        for gx in range(grid):
            for gy in range(grid):
                x = int((rect[0] + (gx + 0.5) * rect[2] / grid) * scale)
                y = int((rect[1] + (gy + 0.5) * rect[3] / grid) * scale)
                if 0 <= x < self.width and 0 <= y < self.height:
                    r, g, b = self.pixel(x, y)
                    colours.add((r, g, b >> 4))
        return len(colours)


class Harvest:
    """One pass over one page: the answers so far, and how to ask for more."""

    def __init__(self, page: Any, args: argparse.Namespace) -> None:
        self.page = page
        self.out_path = Path(args.out)
        self.shots = Path(args.shots)
        self.probe = json.loads(Path(args.probe).read_text())
        self.deadline = time.time() + args.budget
        self.out: dict[str, Any] = {
            "phase": args.phase,
            "missing": [],
            "hung": [],
            "errors": [],
            "lab_errors": [],
        }
        self.save()

    def save(self) -> None:
        self.out_path.write_text(json.dumps(self.out))

    def late(self) -> bool:
        if time.time() > self.deadline:
            self.out["out_of_time"] = True
            return True
        return False

    def js(self, body: str, **extra: Any) -> dict[str, Any]:
        """Run one section in the page and merge what it answered."""
        if self.late():
            return {}
        args = {
            "probe": self.probe,
            "hung": self.out["hung"],
            "deadline": int(self.deadline * 1000),
            "callTimeout": CALL_TIMEOUT_MS,
            "loadTimeout": LOAD_TIMEOUT_MS,
            "readyTimeout": READY_TIMEOUT_MS,
            "methods": METHODS,
            "properties": PROPERTIES,
            "actions": ACTIONS,
            "grid": GRID,
            **extra,
        }
        source = (
            "async (A) => {\n"
            + PRELUDE
            + "\nconst R = {};\ntry {\n"
            + body
            + "\n} catch (error) { lab.failed = String((error && error.stack) || error).slice(0, 600); }\n"
            + "return JSON.stringify({ R: R, lab: lab });\n}"
        )
        try:
            answer = json.loads(self.page.evaluate(source, args))
        except Exception as exc:  # the page died, or navigated away
            self.out["lab_errors"].append(f"{type(exc).__name__}: {str(exc)[:300]}")
            self.save()
            return {}
        lab = answer.get("lab") or {}
        for key in ("missing", "hung", "errors"):
            for item in lab.get(key) or []:
                if item not in self.out[key] and len(self.out[key]) < 60:
                    self.out[key].append(item)
        if lab.get("failed"):
            self.out["lab_errors"].append(lab["failed"])
        if lab.get("late"):
            self.out["out_of_time"] = True
        result = answer.get("R") or {}
        return result if isinstance(result, dict) else {}

    def section(self, body: str, **extra: Any) -> dict[str, Any]:
        """A section whose answers go straight into the output file."""
        result = self.js(body, **extra)
        for key in [k for k in result if k.startswith("png_")]:
            self.write_png(key[4:], result.pop(key))
        self.out.update(result)
        self.save()
        return result

    def write_png(self, name: str, encoded: Any) -> None:
        if isinstance(encoded, str) and encoded:
            with contextlib.suppress(OSError, ValueError):
                (self.shots / f"{name}.png").write_bytes(base64.b64decode(encoded))

    def open(self, url: str) -> bool:
        """Load the page and wait for `window.City` to exist."""
        loaded = False
        try:
            response = self.page.goto(url, wait_until="load", timeout=45000)
            loaded = bool(response and response.ok)
        except Exception as exc:
            self.out["lab_errors"].append(f"goto: {str(exc)[:200]}")
        self.out["main_scene"] = loaded
        with contextlib.suppress(Exception):
            self.page.wait_for_function(
                "() => !!window.City", timeout=30000, polling=200
            )
        self.save()
        return loaded

    def screenshot(self, name: str, timeout: int = 20000) -> bytes | None:
        try:
            data = self.page.screenshot(timeout=timeout)
        except Exception as exc:
            self.out["lab_errors"].append(f"screenshot {name}: {str(exc)[:200]}")
            return None
        with contextlib.suppress(OSError):
            (self.shots / f"{name}.png").write_bytes(data)
        return data

    def key(self, code: str, down: bool) -> None:
        try:
            if down:
                self.page.keyboard.down(code)
            else:
                self.page.keyboard.up(code)
        except Exception as exc:
            self.out["lab_errors"].append(f"key {code}: {str(exc)[:200]}")

    def tap(self, code: str) -> None:
        self.key(code, True)
        self.js(STEP, ticks=4)
        self.key(code, False)
        self.js(STEP, ticks=12)


def run_logic(h: Harvest, base_url: str) -> None:
    h.open(base_url + "index.html?quality=low")
    boot = h.section(BOOT)
    # The game as opened with no `map` parameter.
    h.out["default_scene"] = {"count": boot.get("first_count")}
    h.save()
    if not boot.get("has_city"):
        return
    started = time.monotonic()
    h.section(LOGIC_MAPS)
    h.section(LOGIC_BUILT)
    h.section(LOGIC_RAYS)
    h.section(LOGIC_TICKS)
    h.section(LOGIC_TELEPORTS)
    h.section(LOGIC_TRAFFIC)
    h.section(LOGIC_FOOT)
    h.section(LOGIC_VEHICLES)
    for key in ("steer", "car_wall"):
        h.section(LOGIC_CAR, key=key)
    h.out["logic_ms"] = round((time.monotonic() - started) * 1000)


def run_scene(h: Harvest, base_url: str) -> None:
    probe = h.probe
    held = quote(probe["heldout_path"], safe="/")
    h.open(f"{base_url}index.html?quality=low&map={held}")
    boot = h.section(BOOT)
    h.out["building_count"] = boot.get("first_count")
    h.save()
    if not boot.get("has_city"):
        return
    h.section(SCENE_START)
    data = h.screenshot("start")
    if data:
        try:
            picture = Picture(data)
            h.out["image_start"] = picture.stats()
            h.out["shot_start"] = "shots/start.png"
            scale = picture.width / max(
                1.0, float((h.out.get("viewport") or [1280])[0])
            )
            for row in h.out.get("minimap") or []:
                row["distinct"] = picture.variety(row["rect"], scale)
        except Exception as exc:
            h.out["lab_errors"].append(f"image: {type(exc).__name__}: {exc}")
    h.save()
    h.section(SCENE_PAINTED)
    h.section(SCENE_MOVED)

    # The keyboard: real key events, with the ticks advanced in between.
    keys = probe["keys"]
    pressed = ("KeyW", "KeyS", "KeyE")
    try:
        walk = {
            "before": h.js(STEP, teleport=keys["player"], ticks=20, state=True).get(
                "state"
            )
        }
        h.key("KeyW", True)
        h.js(STEP, ticks=120)
        h.key("KeyW", False)
        walk["after"] = h.js(STEP, ticks=10, state=True).get("state")
        h.out["keys_walk"] = walk
        h.save()
        h.js(STEP, teleport=keys["player"], ticks=10)
        h.js(STEP, car=keys["car"], heading=keys["heading"], ticks=20)
        drive = {}
        h.tap("KeyE")
        drive["entered"] = h.js(STEP, state=True).get("state")
        h.key("KeyW", True)
        h.js(STEP, ticks=120)
        h.key("KeyW", False)
        drive["driven"] = h.js(STEP, state=True).get("state")
        h.key("KeyS", True)
        h.js(STEP, ticks=120)
        h.key("KeyS", False)
        h.tap("KeyE")
        drive["left"] = h.js(STEP, ticks=10, state=True).get("state")
        h.out["keys_drive"] = drive
        h.save()
    finally:
        for code in pressed:
            h.key(code, False)

    h.section(SCENE_FRAMES)
    if h.screenshot("final"):
        h.out["shot_final"] = "shots/final.png"


def run_captures(h: Harvest, base_url: str) -> None:
    """Stills at full quality from run-seeded street points. Not a check."""
    probe = h.probe
    held = quote(probe["heldout_path"], safe="/")
    h.open(f"{base_url}index.html?map={held}")
    boot = h.section(BOOT)
    rows: list[dict[str, Any]] = []
    h.out["captures"] = rows
    if not boot.get("has_city"):
        return
    h.js(CAPTURE_START)
    for n, spot in enumerate(probe.get("captures") or []):
        row: dict[str, Any] = {"file": None, "at": spot["at"]}
        rows.append(row)
        if h.deadline - time.time() < (CAPTURE_FRAMES_MS + CAPTURE_TIMEOUT_MS) / 1000:
            row["skipped"] = "out of time"
            continue
        started = time.monotonic()
        placed = h.js(
            CAPTURE_PLACE, spot=spot, with_car=n % 2 == 1, frameCap=CAPTURE_FRAMES_MS
        )
        row["state"] = placed.get("state")
        row["frames"] = placed.get("frames")
        name = f"{n + 1:02d}"
        if (placed.get("frames") or 0) < 2:
            # The page did not draw the new place in time: a still of it would
            # show the place before.
            row["skipped"] = f"no fresh frame within {CAPTURE_FRAMES_MS / 1000:.0f} s"
        else:
            try:
                data = h.page.screenshot(timeout=CAPTURE_TIMEOUT_MS)
                (h.shots / f"{name}.png").write_bytes(data)
                row["file"] = f"captures/{name}.png"
            except Exception as exc:
                row["skipped"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        row["s"] = round(time.monotonic() - started, 1)
        h.save()


PASSES = {"logic": run_logic, "scene": run_scene, "captures": run_captures}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", choices=sorted(PASSES), required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--probe", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--shots", required=True)
    parser.add_argument("--budget", type=float, default=300.0)
    args = parser.parse_args(argv)
    base_url = args.base_url if args.base_url.endswith("/") else args.base_url + "/"
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print(f"harvest: Playwright is not available ({exc})")
        return 127

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                headless=True,
                args=["--disable-dev-shm-usage", "--enable-unsafe-swiftshader"],
            )
        except Exception as exc:
            print(f"harvest: Chromium did not start ({exc})")
            return 127
        try:
            context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            context.add_init_script(DRAW_COUNTER)
            page = context.new_page()
            page.on("dialog", lambda dialog: dialog.dismiss())
            lines = {"left": 200}

            def log(kind: str, text: str) -> None:
                if lines["left"] > 0:
                    lines["left"] -= 1
                    print(f"[{kind}] {text[:400]}", flush=True)

            page.on("pageerror", lambda error: log("pageerror", str(error)))
            page.on(
                "console",
                lambda message: log(message.type, message.text)
                if message.type in ("error", "warning")
                else None,
            )
            harvest = Harvest(page, args)
            try:
                PASSES[args.phase](harvest, base_url)
                harvest.out["completed"] = not harvest.out.get("out_of_time")
            except Exception as exc:  # keep what was answered so far
                harvest.out["lab_errors"].append(f"{type(exc).__name__}: {exc}")
            harvest.save()
            print(
                f"harvest {args.phase}: completed={harvest.out.get('completed')} "
                f"missing={harvest.out['missing']} hung={harvest.out['hung']} "
                f"lab_errors={harvest.out['lab_errors'][:3]}"
            )
            return 0 if harvest.out.get("completed") else 3
        finally:
            with contextlib.suppress(Exception):
                browser.close()


if __name__ == "__main__":
    sys.exit(main())
