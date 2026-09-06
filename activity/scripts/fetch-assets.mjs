// Downloads the CC0 3D assets the Casino Experience uses (HDRI environment, PBR
// texture sets, glTF props) into activity/public/assets/ so Vite bundles them
// and the bot serves them same-origin. The assets are gitignored (kept out of
// the repo); this runs automatically before `npm run build` (see "prebuild") and
// can be run by hand with `npm run fetch-assets`. Re-running skips files already
// present, so it's cheap.
//
// All sources are CC0 (public domain): Poly Haven (HDRIs) + ambientCG (PBR).
import { mkdir, writeFile, access, stat } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { unzipSync } from "fflate";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

// (The environment is now a procedural casino env built in scene.ts — a real
// HDRI studio mismatched the dark/neon room — so only PBR texture sets here.)
/** @type {{name:string, url:string, dest:string, license:string}[]} */
const ASSETS = [
  // Rigged humanoid figure models (MIT — ritz078/reference) used as realistic
  // strip-club dancers. Plain GLB, single material (recoloured to skin at runtime).
  { name: "female.glb", url: "https://raw.githubusercontent.com/ritz078/reference/master/public/models/female.glb", dest: "public/assets/models/female.glb", license: "MIT — ritz078/reference" },
  { name: "male.glb", url: "https://raw.githubusercontent.com/ritz078/reference/master/public/models/male.glb", dest: "public/assets/models/male.glb", license: "MIT — ritz078/reference" },
];

// ambientCG PBR sets (CC0) — downloaded as a zip, the Color/Normal/Roughness maps
// extracted into public/assets/pbr/<dest>/{color,normal,roughness}.jpg.
/** @type {{id:string, dest:string}[]} */
const PBR = [
  { id: "Marble006", dest: "marble" },      // polished marble — lobby/atrium floor
  { id: "WoodFloor043", dest: "wood" },      // wood planks — the bar
  { id: "Metal032", dest: "metal" },         // brushed steel — rails / lift / stair steps
];
const PBR_MAPS = { Color: "color.jpg", NormalGL: "normal.jpg", Roughness: "roughness.jpg" };

async function exists(p) { try { await access(p); return true; } catch { return false; } }

let failed = 0;
for (const a of ASSETS) {
  const out = join(root, a.dest);
  if (await exists(out)) {
    const s = await stat(out);
    console.log(`✓ ${a.dest} (${(s.size / 1024 / 1024).toFixed(2)} MB, cached)`);
    continue;
  }
  await mkdir(dirname(out), { recursive: true });
  process.stdout.write(`↓ ${a.name} … `);
  try {
    const res = await fetch(a.url);
    if (!res.ok) { console.log(`FAILED ${res.status}`); failed++; continue; }
    const buf = Buffer.from(await res.arrayBuffer());
    await writeFile(out, buf);
    console.log(`${(buf.length / 1024 / 1024).toFixed(2)} MB → ${a.dest}  [${a.license}]`);
  } catch (e) {
    console.log(`ERROR ${e?.message ?? e}`);
    failed++;
  }
}
for (const p of PBR) {
  const dir = join(root, "public/assets/pbr", p.dest);
  if (await exists(join(dir, "color.jpg"))) { console.log(`✓ pbr/${p.dest} (cached)`); continue; }
  await mkdir(dir, { recursive: true });
  process.stdout.write(`↓ PBR ${p.id} … `);
  try {
    const res = await fetch(`https://ambientcg.com/get?file=${p.id}_1K-JPG.zip`);
    if (!res.ok) { console.log(`FAILED ${res.status}`); failed++; continue; }
    const zip = unzipSync(new Uint8Array(await res.arrayBuffer()));
    let wrote = 0;
    for (const [fname, data] of Object.entries(zip)) {
      for (const [key, outName] of Object.entries(PBR_MAPS)) {
        if (fname.includes(`_${key}.`)) { await writeFile(join(dir, outName), Buffer.from(data)); wrote++; }
      }
    }
    console.log(`${wrote} maps → pbr/${p.dest}  [CC0 — ambientCG]`);
    if (wrote < 2) failed++;
  } catch (e) { console.log(`ERROR ${e?.message ?? e}`); failed++; }
}

// Never hard-fail the build on a download hiccup — the runtime degrades
// gracefully (falls back to the synthetic environment / procedural materials if
// an asset is missing). Just warn loudly so it's noticed.
if (failed) console.warn(`\n⚠ ${failed} asset(s) failed to download — the app will fall back to procedural defaults for those.`);
else console.log(`\nAll assets ready in public/assets/.`);
