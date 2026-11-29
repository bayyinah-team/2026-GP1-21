// Run from the frontend folder:  node apply-hr-charts2-ui.mjs   (add --dry to only check)
// Adds the styles of the new HR burnout charts (donut, columns, stacked columns).
// Safe to run twice. Keeps the file's own line endings (CRLF or LF).
import fs from 'node:fs';

const dry = process.argv.includes('--dry');
const MARK = '/* ---------- 34. HR burnout charts v2 ---------- */';
const CSS2 = `
/* ---------- 35. HR burnout level rows ---------- */
.bc-row { cursor: pointer; outline: none; transform-box: fill-box; transform-origin: left center; animation: bc-grow 0.7s cubic-bezier(.2,.8,.2,1) both; animation-delay: calc(var(--i, 0) * 70ms); transition: filter 0.15s; }
.bc-row:hover, .bc-row:focus-visible { filter: brightness(1.1) drop-shadow(0 3px 6px rgb(40 33 82 / 25%)); }
@keyframes bc-grow { from { opacity: 0; transform: scaleX(0.2); } to { opacity: 1; transform: scaleX(1); } }
@media (prefers-reduced-motion: reduce) { .bc-row { animation: none; transition: none; } }
`;
const CSS = `
/* ---------- 34. HR burnout charts v2 ---------- */
.bc-top { display: grid; grid-template-columns: minmax(300px, 0.8fr) minmax(0, 1.6fr); gap: 16px; align-items: stretch; }
.bc-card .bc-body { padding: 0 18px 18px; }
.bc-svgwrap { width: 100%; min-width: 0; }
.bc-svgwrap svg { display: block; overflow: visible; }
.bc-gridline { stroke: #E7E4EE; stroke-width: 1; }
.bc-axis-text { fill: var(--ws-muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
.bc-cat-text { fill: var(--ws-text); font-size: 12.5px; font-weight: 600; }
.bc-col-value { fill: var(--ws-text); font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; }
.bc-seg-value { font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; }
.bc-avgline { stroke: #F07B1F; stroke-width: 2; stroke-dasharray: 6 5; }
.bc-avglabel { fill: #A24E08; font-size: 12px; font-weight: 700; paint-order: stroke; stroke: #fff; stroke-width: 4px; stroke-linejoin: round; }

.bc-col, .bc-stackcol { cursor: pointer; outline: none; transition: filter 0.15s; }
.bc-col:hover, .bc-col:focus-visible, .bc-stackcol:hover, .bc-stackcol:focus-visible { filter: brightness(1.12) drop-shadow(0 4px 8px rgb(67 51 138 / 25%)); }
.bc-col:focus-visible .bc-col-shape, .bc-stackcol:focus-visible path { stroke: #F07B1F; stroke-width: 2px; }
.bc-col-shape { transform-box: fill-box; transform-origin: center bottom; animation: bc-rise 0.7s cubic-bezier(.2,.8,.2,1) both; animation-delay: calc(var(--i, 0) * 70ms); }
.bc-stackcol { transform-box: fill-box; transform-origin: center bottom; animation: bc-rise 0.7s cubic-bezier(.2,.8,.2,1) both; animation-delay: calc(var(--i, 0) * 70ms); }
@keyframes bc-rise { from { opacity: 0; transform: scaleY(0.2); } to { opacity: 1; transform: scaleY(1); } }

.bc-donut { display: flex; flex-direction: column; align-items: center; gap: 14px; }
.bc-donut svg { max-width: 100%; height: auto; overflow: visible; }
.bc-arc { cursor: pointer; outline: none; transition: stroke-width 0.15s, filter 0.15s; animation: bc-fade 0.6s ease both; }
.bc-arc:hover, .bc-arc:focus-visible { stroke-width: 36; filter: drop-shadow(0 3px 6px rgb(40 33 82 / 25%)); }
@keyframes bc-fade { from { opacity: 0; } to { opacity: 1; } }
.bc-donut-value { fill: var(--ws-text); font-size: 38px; font-weight: 750; letter-spacing: -0.02em; }
.bc-donut-label { fill: var(--ws-muted); font-size: 12.5px; font-weight: 600; }
.bc-donut-list { display: grid; width: 100%; max-width: 280px; margin: 0; padding: 0; gap: 8px; list-style: none; }
.bc-donut-list li { display: grid; grid-template-columns: 12px 1fr auto 44px; align-items: center; gap: 8px; color: var(--ws-muted); font-size: 13px; }
.bc-donut-name { color: var(--ws-text); font-weight: 600; }
.bc-donut-list b { color: var(--ws-text); font-variant-numeric: tabular-nums; }
.bc-donut-pct { text-align: right; font-variant-numeric: tabular-nums; }

@media (max-width: 1000px) { .bc-top { grid-template-columns: minmax(0, 1fr); } }
@media (prefers-reduced-motion: reduce) { .bc-col-shape, .bc-stackcol, .bc-arc { animation: none; } .bc-col, .bc-stackcol, .bc-arc { transition: none; } }
`;

if (!fs.readFileSync('src/Burnout.jsx', 'utf8').includes('ColumnChart')) {
  throw new Error('Replace src/Burnout.jsx with the new one from the zip first.');
}
const file = 'src/styles.css';
for (const [mark, css, name] of [[MARK, CSS, 'styles 34'], ['/* ---------- 35. HR burnout level rows ---------- */', CSS2, 'styles 35']]) {
  const raw = fs.readFileSync(file, 'utf8');
  if (raw.includes(mark)) { console.log(`  skip  ${file}: ${name} (already there)`); continue; }
  const crlf = raw.includes('\r\n');
  const add = crlf ? css.replace(/\n/g, '\r\n') : css;
  if (!dry) fs.writeFileSync(file, raw.replace(/\s*$/, '') + (crlf ? '\r\n' : '\n') + add);
  console.log(`  ok    ${file}: ${name}`);
}
console.log(dry ? '\nDry run: nothing was written.' : '\nDone.');
