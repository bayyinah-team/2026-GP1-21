// Run from the frontend folder:  node apply-hr-charts-ui.mjs   (add --dry to only check)
// Adds the styles of the HR burnout charts. Safe to run twice.
// Keeps the file's own line endings (CRLF or LF).
import fs from 'node:fs';

const dry = process.argv.includes('--dry');
const MARK = '/* ---------- 33. HR burnout charts ---------- */';
const CSS = `
/* ---------- 33. HR burnout charts ---------- */
.bc-page { max-width: 1180px; }
.bc-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.bc-toolbar-note { margin-left: 8px; color: var(--ws-muted); font-size: 12.5px; }
.bc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }
.bc-card { --bc-bar: #5643A8; --bc-grid-line: #E7E4EE; --bc-pad-r: 44px; --bc-label: clamp(84px, 26%, 140px); }
.bc-body { padding: 0 18px 18px; }

.bc-legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0 0 14px; padding: 0; list-style: none; color: var(--ws-muted); font-size: 12.5px; font-weight: 600; }
.bc-legend li { display: inline-flex; align-items: center; gap: 6px; }
.bc-swatch { width: 12px; height: 12px; border-radius: 3px; }

.bc-whole { display: flex; gap: 2px; height: 28px; margin-bottom: 14px; overflow: hidden; border-radius: 6px; }
.bc-block { display: flex; flex-basis: 0; align-items: center; min-width: 0; padding-left: 8px; border-radius: 4px; font-size: 12.5px; font-weight: 700; font-variant-numeric: tabular-nums; }

.bc-rows { position: relative; display: flex; flex-direction: column; gap: 14px; }
.bc-rows-avg { margin-top: 26px; }
.bc-row { display: grid; grid-template-columns: var(--bc-label) minmax(0, 1fr); align-items: center; gap: 12px; min-height: 24px; }
.bc-label { overflow: hidden; color: var(--ws-text); font-size: 13px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.bc-track { position: relative; display: flex; align-items: center; height: 24px; margin-right: var(--bc-pad-r); border-right: 1px solid var(--bc-grid-line); background: repeating-linear-gradient(to right, var(--bc-grid-line) 0 1px, transparent 1px 20%); }
.bc-bar { display: block; height: 20px; min-width: 2px; border-radius: 0 4px 4px 0; background: var(--bc-bar); outline-offset: 2px; transition: filter 0.12s; }
.bc-bar:hover, .bc-bar:focus-visible { filter: brightness(1.15); }
.bc-bar:focus-visible, .bc-stack:focus-visible { outline: 3px solid var(--ws-orange); }
.bc-value { position: absolute; top: 50%; transform: translateY(-50%); color: var(--ws-text); font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; }
.bc-none { color: var(--ws-muted); font-size: 12.5px; }
.bc-track .bc-none { padding-left: 4px; }

.bc-ref { position: absolute; top: -6px; bottom: 22px; left: calc(var(--bc-label) + 12px + (100% - var(--bc-label) - 12px - var(--bc-pad-r)) * var(--avg) / 10); width: 0; border-left: 1px solid var(--ws-orange); pointer-events: none; }
.bc-ref-label { position: absolute; top: -26px; left: calc(var(--bc-label) + 12px + (100% - var(--bc-label) - 12px - var(--bc-pad-r)) * var(--avg) / 10); transform: translateX(-50%); color: var(--ws-text); font-size: 12px; font-weight: 600; white-space: nowrap; }
.bc-rows-avg .bc-ref-label { color: #A24E08; }

.bc-stack { display: flex; gap: 2px; height: 22px; overflow: hidden; border-radius: 4px; outline-offset: 2px; }
.bc-seg { display: flex; flex-basis: 0; align-items: center; min-width: 4px; padding-left: 8px; border-radius: 3px; font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; }
.bc-rows-mix .bc-row { grid-template-columns: var(--bc-label) minmax(0, 1fr); }

.bc-axis { min-height: 0; margin-top: -4px; }
.bc-ticks { position: relative; height: 16px; margin-right: var(--bc-pad-r); color: var(--ws-muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
.bc-rows-mix .bc-ticks { margin-right: 0; }
.bc-ticks span { position: absolute; top: 0; transform: translateX(-50%); }
.bc-ticks span:first-child { transform: none; }
.bc-rows-mix .bc-ticks span:last-child { transform: translateX(-100%); }

.bc-tip { position: fixed; z-index: 60; display: flex; flex-direction: column; gap: 3px; min-width: 150px; max-width: 240px; padding: 10px 12px; border: 1px solid var(--ws-border-strong); border-radius: 8px; background: var(--ws-surface); box-shadow: 0 6px 20px rgb(40 33 82 / 16%); color: var(--ws-text); font-size: 12.5px; pointer-events: none; }
.bc-tip strong { margin-bottom: 2px; font-size: 13px; }
.bc-tip-line { display: flex; align-items: center; gap: 6px; color: var(--ws-muted); }
.bc-tip-line b { color: var(--ws-text); font-weight: 700; font-variant-numeric: tabular-nums; }
.bc-key { width: 10px; height: 3px; border-radius: 2px; }

.bc-table-wrap { overflow-x: auto; padding: 0 18px 12px; }
.bc-table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
.bc-table th, .bc-table td { padding: 10px 12px; border-top: 1px solid var(--ws-border); text-align: right; font-variant-numeric: tabular-nums; }
.bc-table thead th { border-top: 0; color: var(--ws-muted); font-size: 12.5px; font-weight: 600; }
.bc-table th:first-child, .bc-table td:first-child { text-align: left; }
.bc-table tbody th { background: transparent; color: var(--ws-text); font-weight: 650; }
.bc-table tbody tr:last-child th, .bc-table tbody tr:last-child td { background: var(--ws-accent-soft); font-weight: 700; }

@media (max-width: 1000px) { .bc-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 480px) { .bc-card { --bc-label: 84px; --bc-pad-r: 36px; } .bc-toolbar-note { flex-basis: 100%; margin-left: 0; } }
@media (prefers-reduced-motion: reduce) { .bc-bar { transition: none; } }
`;

if (!fs.readFileSync('src/Burnout.jsx', 'utf8').includes('AverageChart')) {
  throw new Error('Replace src/Burnout.jsx with the new one from the zip first.');
}
const file = 'src/styles.css';
const raw = fs.readFileSync(file, 'utf8');
if (raw.includes(MARK)) console.log(`  skip  ${file}: styles (already there)`);
else {
  const crlf = raw.includes('\r\n');
  const add = crlf ? CSS.replace(/\n/g, '\r\n') : CSS;
  if (!dry) fs.writeFileSync(file, raw.replace(/\s*$/, '') + (crlf ? '\r\n' : '\n') + add);
  console.log(`  ok    ${file}: styles`);
}
console.log(dry ? '\nDry run: nothing was written.' : '\nDone.');
