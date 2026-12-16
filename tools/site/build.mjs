// TibiaMaps Archive site build.
// Reads the archive (upload/entry.json files) + the preview manifest and
// emits a static docs/ folder ready for GitHub Pages (no Jekyll, no server
// build): purged/minified CSS via Tailwind CLI, minified JS via esbuild.
import { readdir, readFile, writeFile, copyFile, mkdir, rm } from "node:fs/promises";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import path from "node:path";
import { fileURLToPath } from "node:url";

const run = promisify(execFile);
const root = path.dirname(fileURLToPath(import.meta.url));
const uploadDir = path.join(root, "..", "upload");
const previewsDir = path.join(root, "..", "site-previews");
// Per-floor minimap previews (v2), when the re-render has landed.
// Env overrides exist so the v2 path can be tested against a temp
// manifest/output without touching the real preview folders.
const previewsV2Dir = process.env.TIBIAMAPS_PREVIEWS_V2_DIR
  || path.join(root, "..", "site-previews-v2");
const outDir = process.env.TIBIAMAPS_OUT_DIR || path.join(root, "docs");

const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
const trunc = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

// --- read entries from the archive tree (source of truth for layout) ---
const entries = [];
const versionsDir = path.join(uploadDir, "versions");
for (const v of await readdir(versionsDir)) {
  const vDir = path.join(versionsDir, v);
  for (const slug of await readdir(vDir)) {
    const eDir = path.join(vDir, slug);
    let ej;
    try {
      ej = JSON.parse(await readFile(path.join(eDir, "entry.json"), "utf8"));
    } catch {
      continue; // not an entry folder
    }
    const files = (ej.files || []).map((f) => ({ name: f.name, bytes: f.bytes }));
    entries.push({
      id: String(ej.id),
      title: clean(ej.title),
      version: clean(ej.version) || "Unknown",
      author: clean(ej.author),
      author_url: ej.author_url || "",
      created_at: ej.created_at || "",
      tags: (ej.tags || []).map(clean).filter(Boolean),
      description: trunc(clean(ej.description), 600),
      thread_url: ej.thread_url || ej.url || "",
      folder: `versions/${v}/${slug}/`,
      files,
      bytes: ej.bytes || files.reduce((a, f) => a + (f.bytes || 0), 0),
      preview: null,
    });
  }
}

// --- attach previews ---
// v2 (preferred): site-previews-v2/manifest.json, entries
// {id, default_floor, floors:[{z, file:"<id>/z7.png", width, height, tiles}]}.
// Each entry gets previews:[{z, src:"previews/<id>/z7.png"}] and
// preview = the default floor's src. Entries missing from v2 (or v2
// absent entirely) fall back to the legacy single preview.
let v2ById = null;
try {
  const v2 = JSON.parse(await readFile(path.join(previewsV2Dir, "manifest.json"), "utf8"));
  v2ById = new Map((v2.entries || []).map((p) => [String(p.id), p]));
  console.log(`previews v2: ${v2ById.size} entries in ${previewsV2Dir}`);
} catch {
  console.log("previews v2: no manifest, using legacy previews");
}
const manifest = JSON.parse(await readFile(path.join(previewsDir, "manifest.json"), "utf8"));
const byId = new Map(manifest.entries.map((p) => [String(p.id), p]));
let previewCount = 0;
for (const e of entries) {
  const v2 = v2ById && v2ById.get(e.id);
  if (v2 && Array.isArray(v2.floors) && v2.floors.length) {
    const floors = v2.floors.slice().sort((a, b) => a.z - b.z);
    e.previews = floors.map((f) => ({ z: f.z, src: `previews/${f.file}` }));
    const def = floors.find((f) => f.z === v2.default_floor) || floors[0];
    e.preview = `previews/${def.file}`;
    e.default_floor = def.z;
    previewCount++;
    continue;
  }
  const p = byId.get(e.id);
  if (p) {
    e.preview = p.preview;
    e.map_w = p.map_width;
    e.map_h = p.map_height;
    previewCount++;
  }
}

// --- stats from the catalog ---
const catalog = JSON.parse(await readFile(path.join(uploadDir, "catalog.json"), "utf8"));
const stats = {
  entries: entries.length,
  files: catalog.totals.files,
  bytes: catalog.totals.bytes,
  bytes_human: catalog.totals.bytes_human,
  previews: previewCount,
};

// --- emit docs/ ---
await mkdir(outDir, { recursive: true });
await mkdir(path.join(outDir, "assets"), { recursive: true });
// Start previews clean so switching legacy <-> v2 leaves no stale files.
await rm(path.join(outDir, "previews"), { recursive: true, force: true });
await mkdir(path.join(outDir, "previews"), { recursive: true });

entries.sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""));
await writeFile(path.join(outDir, "index.json"), JSON.stringify({ stats, entries }));
await writeFile(path.join(outDir, ".nojekyll"), "");
await copyFile(path.join(root, "src", "index.html"), path.join(outDir, "index.html"));

// Copy only the previews referenced by the index (keeps the folder tight).
for (const e of entries) {
  if (e.previews) {
    for (const f of e.previews) {
      const rel = f.src.replace(/^previews\//, "");
      const dest = path.join(outDir, "previews", rel);
      await mkdir(path.dirname(dest), { recursive: true });
      await copyFile(path.join(previewsV2Dir, rel), dest);
    }
  } else if (e.preview) {
    await copyFile(path.join(previewsDir, e.preview), path.join(outDir, "previews", e.preview));
  }
}

// --- CSS: Tailwind v4 CLI, purged + minified ---
await run(path.join(root, "node_modules", ".bin", "tailwindcss"), [
  "-i", path.join(root, "src", "input.css"),
  "-o", path.join(outDir, "assets", "app.css"),
  "--minify",
], { cwd: root });

// --- JS: esbuild, bundled + minified ---
await run(path.join(root, "node_modules", ".bin", "esbuild"), [
  path.join(root, "src", "app.js"),
  "--bundle", "--minify",
  `--outfile=${path.join(outDir, "assets", "app.js")}`,
], { cwd: root });

const { stat } = await import("node:fs/promises");
const sz = async (p) => (await stat(p)).size;
console.log(`entries: ${entries.length}, previews: ${previewCount}`);
console.log(`index.json: ${(await sz(path.join(outDir, "index.json")) / 1024).toFixed(0)} KB`);
console.log(`app.css: ${(await sz(path.join(outDir, "assets", "app.css")) / 1024).toFixed(1)} KB`);
console.log(`app.js: ${(await sz(path.join(outDir, "assets", "app.js")) / 1024).toFixed(1)} KB`);
console.log(`docs/ ready at ${outDir}`);
