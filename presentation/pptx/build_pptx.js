// Build the 10-minute PowerPoint deck (with speaker notes) from deck_data.json.
//
//   python3 presentation/pptx/export_data.py
//   NODE_PATH=<dir with pptxgenjs> node presentation/pptx/build_pptx.js <apply_theme.js> <out.pptx>
//
// Every number on a slide comes from deck_data.json, which export_data.py
// builds from the same results as the PDF report.
"use strict";
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const [applyThemePath, outPath] = process.argv.slice(2);
if (!applyThemePath || !outPath) {
  console.error("usage: node build_pptx.js <apply_theme.js> <out.pptx>");
  process.exit(2);
}
const { applyTheme } = require(path.resolve(applyThemePath));
const D = JSON.parse(fs.readFileSync(path.join(__dirname, "deck_data.json"), "utf8"));
const M = D.macros;

// ---------------------------------------------------------------- theme
const THEME = {
  name: "Wavefront",
  headFontFace: "Arial",
  bodyFontFace: "Arial",
  colors: {
    dk1: "1A1F2E", lt1: "FFFFFF", dk2: "14213D", lt2: "EEF2F6",
    accent1: "2A9D8F", accent2: "E76F51", accent3: "E9A23B",
    accent4: "5B7FA6", accent5: "8E6CC9", accent6: "8D99AE",
    hlink: "2A9D8F", folHlink: "5B7FA6",
  },
};
const HEX = THEME.colors;
// One colour per kernel, used on every chart and card.
const K = {
  sequential: HEX.accent6, cell: HEX.accent4, tiled: HEX.accent3, tasks: HEX.accent5,
  pipeline: HEX.accent2, linear: HEX.accent1, batch: HEX.dk2,
};
const MUTED = "5A6478";
const GRID = "DDE3EA";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5 in
pres.author = "劉豐萱, 吳尚璇, 江怜儀";
pres.title = "Smith-Waterman Wavefront Parallelization";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const W = 13.333;
const CJK = "Microsoft JhengHei";

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "DARK_TITLE",
  background: { color: HEX.dk2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 1.7, w: 8.2, h: 1.9,
      fontSize: 40, bold: true, color: C.background1, valign: "bottom", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.75, w: 8.2, h: 1.0,
      fontSize: 20, color: C.background2, valign: "top", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: HEX.lt1 },
  margin: [0.4, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.3, w: 12.1, h: 0.85,
      fontSize: 32, bold: true, color: C.text2, valign: "middle", margin: 0 }, text: "" } },
    { text: { text: "Smith–Waterman wavefront parallelization · NYCU Parallel Programming 2026",
      options: { x: 0.6, y: 7.0, w: 9, h: 0.3, fontSize: 10, color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: MUTED, align: "right" },
});
pres.defineSlideMaster({
  title: "DARK_CLOSE",
  background: { color: HEX.dk2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.3, w: 12.1, h: 0.85,
      fontSize: 32, bold: true, color: C.background1, valign: "middle", margin: 0 }, text: "" } },
  ],
  slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: "B8C2D0", align: "right" },
});

// ---------------------------------------------------------------- helpers
let section = "";
function newSlide(master, sectionTitle, title, notes, hidden = false) {
  if (sectionTitle !== section) {
    pres.addSection({ title: sectionTitle });
    section = sectionTitle;
  }
  const slide = pres.addSlide({ masterName: master, sectionTitle });
  slide.addText(title, { placeholder: "title" });
  slide.addNotes(notes);
  if (hidden) slide.hidden = true;
  return slide;
}

function card(slide, name, x, y, w, h, opts = {}) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x, y, w, h, rectRadius: 0.08, objectName: name,
    fill: { color: opts.fill || C.background2 }, line: { color: opts.line || C.background2, width: 1 },
  });
}

// Title + bullet body inside a card.
function textCard(slide, name, x, y, w, h, heading, lines, opts = {}) {
  card(slide, name, x, y, w, h, opts);
  const items = [{ text: heading, options: { bold: true, fontSize: opts.headSize || 18,
    color: opts.headColor || C.text2, breakLine: true, paraSpaceAfter: 6 } }];
  lines.forEach((line, index) => {
    items.push({ text: line, options: { bullet: opts.bullets === false ? false : true,
      fontSize: opts.bodySize || 14, color: C.text1, paraSpaceAfter: 4,
      breakLine: index < lines.length - 1 } });
  });
  slide.addText(items, { x: x + 0.2, y: y + 0.15, w: w - 0.4, h: h - 0.3, valign: "top",
    margin: 0, isTextBox: true, objectName: name + " text", fontFace: "Arial" });
}

// Big number with a label underneath.
function stat(slide, name, x, y, w, value, label, color, size = 40) {
  slide.addText(value, { x, y, w, h: 0.75, fontSize: size, bold: true, color, margin: 0,
    isTextBox: true, objectName: name + " value", valign: "bottom" });
  slide.addText(label, { x, y: y + 0.8, w, h: 0.75, fontSize: 14, color: C.text1, margin: 0,
    isTextBox: true, objectName: name + " label", valign: "top" });
}

const threadLabels = D.threads.map(String);
function lineSeries(name, byThread) {
  return { name, labels: threadLabels, values: D.threads.map((t) => byThread[t] ?? null) };
}

function lineChart(slide, name, data, colors, x, y, w, h, valTitle, catTitle, extra = {}) {
  slide.addChart(pres.charts.LINE, data, Object.assign({
    x, y, w, h, objectName: name,
    chartColors: colors, lineSize: 2.5, lineDataSymbol: "circle", lineDataSymbolSize: 7,
    showLegend: true, legendPos: "b", legendFontSize: 12, legendFontFace: "+mn-lt", legendColor: MUTED,
    catAxisTitle: catTitle, showCatAxisTitle: true, catAxisTitleFontSize: 12, catAxisTitleColor: MUTED,
    valAxisTitle: valTitle, showValAxisTitle: true, valAxisTitleFontSize: 12, valAxisTitleColor: MUTED,
    catAxisLabelFontSize: 12, valAxisLabelFontSize: 12, catAxisLabelColor: MUTED, valAxisLabelColor: MUTED,
    catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt",
    catAxisTitleFontFace: "+mn-lt", valAxisTitleFontFace: "+mn-lt",
    valGridLine: { color: GRID, size: 0.75 }, catGridLine: { style: "none" },
    catAxisLineColor: GRID, valAxisLineColor: GRID,
  }, extra));
}

function table(slide, name, rows, x, y, w, colW, opts = {}) {
  const header = rows[0].map((text) => ({ text, options: { bold: true, color: "FFFFFF",
    fill: { color: HEX.dk2 }, fontSize: opts.fontSize || 14, align: "center", valign: "middle" } }));
  const body = rows.slice(1).map((row, r) => row.map((text, c) => ({ text: String(text), options: {
    fontSize: opts.fontSize || 14, color: HEX.dk1, align: c === 0 ? "left" : "right", valign: "middle",
    fill: { color: r % 2 === 0 ? "FFFFFF" : HEX.lt2 },
    bold: (opts.boldRows || []).includes(r + 1) } })));
  slide.addTable([header, ...body], { x, y, w, colW, rowH: opts.rowH || 0.42, objectName: name,
    border: { type: "solid", color: GRID, pt: 0.75 }, fontFace: "Arial", margin: 0.06 });
}

const fmtRate = (v) => (v < 0.001 ? "<0.001" : v < 0.1 ? v.toFixed(3) : v.toFixed(2));
const perfRow = (algorithm, threads) => D.perf.find((r) => r.algorithm === algorithm && r.threads === threads);
const N = D.largest;
const SQ = `${N}²`;

// Anti-diagonal grid motif: cells with i + j = k highlighted.
function diagonalGrid(slide, name, x0, y0, n, size, k, colors) {
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      let fill = colors.base;
      if (i + j === k) fill = colors.now;
      else if (i + j < k) fill = colors.done;
      slide.addShape(pres.shapes.RECTANGLE, { x: x0 + j * size, y: y0 + i * size, w: size * 0.9,
        h: size * 0.9, fill: { color: fill }, line: { color: fill, width: 0 },
        objectName: `${name} cell ${i},${j}` });
    }
  }
}

// ================================================================ slides
// 1 -------------------------------------------------------------- title
{
  const s = newSlide("DARK_TITLE", "Introduction", "Smith–Waterman Wavefront Parallelization",
`【約 15 秒｜逐字稿僅供排練，課程規定上台照稿念會讓全組口頭成績減半】

大家好，我們這組做的是 Smith–Waterman 序列比對的平行化。今天想回答一個問題：wavefront 平行化真正被什麼限制住，以及我們怎麼一步一步把它修好。`);
  s.addText("Barriers, memory order, SIMD and point-to-point synchronization on a 10-core CPU",
    { placeholder: "body" });
  s.addText([
    { text: "劉豐萱 · 吳尚璇 · 江怜儀", options: { fontFace: CJK, fontSize: 18, bold: true, color: C.background1, breakLine: true } },
    { text: "National Yang Ming Chiao Tung University · Parallel Programming, Fall 2026",
      options: { fontSize: 14, color: C.background2 } },
  ], { x: 0.8, y: 5.4, w: 8.2, h: 0.9, margin: 0, isTextBox: true, objectName: "authors", valign: "top" });
  diagonalGrid(s, "motif", 9.7, 1.6, 7, 0.45, 6,
    { base: "22345A", done: "2F5D78", now: HEX.accent1 });
  s.addText("cells with i + j = k run in parallel", { x: 9.5, y: 4.85, w: 3.5, h: 0.4, fontSize: 12,
    color: C.background2, margin: 0, isTextBox: true, objectName: "motif caption", align: "center" });
}

// 2 -------------------------------------------------- motivation/problem
{
  const s = newSlide("CONTENT", "Introduction", "Motivation and problem statement",
`【約 50 秒】

序列比對是生物資訊的基本步驟，用來找 DNA 或蛋白質中相似的片段。Smith–Waterman 能找到最佳的局部比對，但計算量是兩條長度相乘，兩條 8k 的序列就有六千七百萬個 cell。只有一組長序列時，平行度只能從同一個矩陣裡找。

問題定義：輸入兩條 DNA 序列，輸出最佳局部比對分數，在 10 核心 CPU 上自己實作平行化。困難在於每個 cell 依賴左、上、左上，只有同一條反對角線，也就是右邊綠色那條，才能同時算。我們要回答三個問題：加速比、tile 大小、矩陣形狀。`);
  s.addText([
    { text: "Why it matters", options: { bold: true, fontSize: 18, color: C.text2, breakLine: true, paraSpaceAfter: 4 } },
    { text: "Local alignment finds similar regions in DNA and proteins", options: { bullet: true, breakLine: true, paraSpaceAfter: 2 } },
    { text: "Cost grows with m × n: two 8k sequences = 67 M cell updates", options: { bullet: true, breakLine: true, paraSpaceAfter: 2 } },
    { text: "One long pair: no batch parallelism, so split one DP matrix", options: { bullet: true } },
  ], { x: 0.6, y: 1.3, w: 7.6, h: 1.5, fontSize: 15, color: C.text1, margin: 0, isTextBox: true,
    objectName: "why bullets", valign: "top" });
  card(s, "problem card", 0.6, 2.9, 7.6, 2.5);
  s.addText([
    { text: "Problem statement", options: { bold: true, fontSize: 18, color: C.text2, breakLine: true, paraSpaceAfter: 4 } },
    { text: "Input: ", options: { bold: true } }, { text: "two DNA sequences X, Y over {A, C, G, T}", options: { breakLine: true } },
    { text: "Output: ", options: { bold: true } }, { text: "the optimal local-alignment score (score only)", options: { breakLine: true, paraSpaceAfter: 4 } },
    { text: "H[i][j] = max(0, H[i−1][j−1] + s(x[i], y[j]),", options: { fontFace: "Courier New", fontSize: 13, breakLine: true } },
    { text: "               H[i−1][j] − d, H[i][j−1] − d)", options: { fontFace: "Courier New", fontSize: 13, breakLine: true, paraSpaceAfter: 4 } },
    { text: "Goal: ", options: { bold: true } }, { text: "fast on a 10-core CPU, own parallel code, no parallel alignment library" },
  ], { x: 0.85, y: 3.0, w: 7.1, h: 2.3, fontSize: 14, color: C.text1, margin: 0, isTextBox: true,
    objectName: "problem text", valign: "top" });
  const rq = [["RQ1", "Speedup vs. length and threads"], ["RQ2", "Tile size trade-off"],
    ["RQ3", "Square vs. narrow matrices"]];
  rq.forEach(([tag, text], index) => {
    const x = 0.6 + index * 2.58;
    card(s, `${tag} chip`, x, 5.55, 2.44, 1.05, { fill: C.background2 });
    s.addText([{ text: tag, options: { bold: true, color: C.accent1, fontSize: 16, breakLine: true } },
      { text, options: { fontSize: 13, color: C.text1 } }], { x: x + 0.15, y: 5.63, w: 2.14, h: 0.9,
      margin: 0, isTextBox: true, objectName: `${tag} text`, valign: "top" });
  });
  diagonalGrid(s, "dependency grid", 8.9, 1.4, 8, 0.48, 7,
    { base: "E4E9F0", done: "B9C7D6", now: HEX.accent1 });
  s.addText([{ text: "done  ", options: { color: "8296AD", bold: true } },
    { text: "running in parallel  ", options: { color: C.accent1, bold: true } },
    { text: "waiting", options: { color: "A9B4C2", bold: true } }],
    { x: 8.9, y: 5.3, w: 3.9, h: 0.4, fontSize: 13, margin: 0, isTextBox: true, objectName: "grid legend" });
  s.addText("Each cell needs left, up and upper-left: only cells with i + j = k are independent",
    { x: 8.9, y: 5.75, w: 3.85, h: 0.85, fontSize: 13, color: MUTED, margin: 0, isTextBox: true,
      objectName: "grid caption", valign: "top" });
}

// 3 ---------------------------------------------------- changes since proposal
{
  const s = newSlide("CONTENT", "Introduction", "Changes since the proposal",
`【約 35 秒】

核心範圍沒有變：同樣的遞迴式、同樣三個版本、同樣的指標。我們多做了幾件事。第一，發現原本的 sequential baseline 被編譯器拖慢，修正後才知道之前報告的 speedup 高估了大約 1.6 倍。第二，加入 hardware counter 量測。第三，根據量測結果做了兩個新版本：線性空間的 SIMD wavefront，和 point-to-point 同步的 tiled 版本。最後，tile 延伸到 512、加入 19 thread，並在閒置的機器上重跑全部實驗。`);
  const items = [
    ["Unchanged", "Recurrence, the three proposal kernels and all metrics", C.accent6],
    ["Stronger baseline", "Fixed aliasing and a mispredicted branch: old speedups were ~1.6× too high", C.accent2],
    ["Hardware counters", "perf: cycles and L1/L2/L3 load misses per cell", C.accent4],
    ["Linear-space wavefront", "3 contiguous diagonals, vectorized by the compiler", C.accent1],
    ["Point-to-point sync", "Tiles with OpenMP task depend and a row pipeline", C.accent2],
    ["Wider study", "Tiles up to 512, 19 threads, idle machine, 470 settings", C.accent3],
  ];
  items.forEach(([head, body, color], index) => {
    const x = 0.6 + (index % 3) * 4.1;
    const y = 1.45 + Math.floor(index / 3) * 2.65;
    card(s, `change ${index + 1}`, x, y, 3.85, 2.4);
    s.addShape(pres.shapes.OVAL, { x: x + 0.25, y: y + 0.25, w: 0.55, h: 0.55, fill: { color },
      line: { color, width: 0 }, objectName: `change ${index + 1} dot` });
    s.addText(String(index + 1), { x: x + 0.25, y: y + 0.25, w: 0.55, h: 0.55, fontSize: 16,
      bold: true, color: C.background1, align: "center", valign: "middle", margin: 0,
      isTextBox: true, objectName: `change ${index + 1} number` });
    s.addText([{ text: head, options: { bold: true, fontSize: 18, color: C.text2, breakLine: true,
      paraSpaceAfter: 6 } }, { text: body, options: { fontSize: 14, color: C.text1 } }],
      { x: x + 0.25, y: y + 0.95, w: 3.35, h: 1.3, margin: 0, isTextBox: true, valign: "top",
        objectName: `change ${index + 1} text` });
  });
}

// 4 ---------------------------------------------------- solution overview
{
  const s = newSlide("CONTENT", "Design", "Solution overview: five kernels, one score gate",
`【約 35 秒】

這是整體架構。同一組固定 seed 產生的 DNA 輸入，送進五種 kernel：sequential、cell-level wavefront、三種同步方式的 tiled wavefront，以及線性空間 wavefront。所有 kernel 共用同一個 cell 更新函式，每個平行結果都必須跟 sequential 的分數完全相同，否則整批數據不採用。最後再計算 speedup、GCUPS 和 load-balance 上界。`);
  const top = { x: 1.2, y: 1.45, w: 10.9, h: 0.65 };
  card(s, "input box", top.x, top.y, top.w, top.h, { fill: C.text2, line: C.text2 });
  s.addText("Fixed seed · lengths · scoring  →  identical DNA input for every kernel", { x: top.x,
    y: top.y, w: top.w, h: top.h, align: "center", valign: "middle", fontSize: 16, color: C.background1,
    margin: 0, isTextBox: true, objectName: "input text" });
  const kernels = [
    ["Sequential", "row-major sweep\nfull matrix or 2 rows", K.sequential],
    ["Cell wavefront", "omp for per diagonal\nfull row-major matrix", K.cell],
    ["Tiled wavefront", "B×B tiles · barrier,\ntask depend or pipeline", K.tiled],
    ["Linear-space cell", "3 contiguous diagonals\n+ compiler SIMD", K.linear],
  ];
  kernels.forEach(([head, body, color], index) => {
    const x = 1.2 + index * 2.8;
    s.addShape(pres.shapes.LINE, { x: x + 1.2, y: 2.1, w: 0, h: 0.5, line: { color: MUTED, width: 1.25,
      endArrowType: "triangle" }, objectName: `arrow in ${index}` });
    card(s, `kernel ${head}`, x, 2.65, 2.5, 1.85, { fill: color, line: color });
    s.addText([{ text: head, options: { bold: true, fontSize: 16, breakLine: true, paraSpaceAfter: 6 } },
      { text: body, options: { fontSize: 13 } }], { x: x + 0.15, y: 2.75, w: 2.2, h: 1.65,
      color: C.background1, margin: 0, isTextBox: true, valign: "top", objectName: `kernel ${head} text` });
    s.addShape(pres.shapes.LINE, { x: x + 1.2, y: 4.5, w: 0, h: 0.5, line: { color: MUTED, width: 1.25,
      endArrowType: "triangle" }, objectName: `arrow out ${index}` });
  });
  card(s, "gate box", 1.2, 5.05, 10.9, 0.65, { fill: C.background2, line: C.text2 });
  s.addText("Score gate: every parallel score must equal the sequential score, or the data are rejected",
    { x: 1.2, y: 5.05, w: 10.9, h: 0.65, align: "center", valign: "middle", fontSize: 15, color: C.text2,
      bold: true, margin: 0, isTextBox: true, objectName: "gate text" });
  s.addText([{ text: "→  median · MAD · speedup · efficiency · GCUPS · load-balance bound U" },
    { text: "p", options: { subscript: true } }, { text: " · perf counters" }],
    { x: 1.2, y: 5.9, w: 10.9, h: 0.5, align: "center", fontSize: 14, color: MUTED, margin: 0,
      isTextBox: true, objectName: "metrics text" });
}

// 5 ---------------------------------------------------- how parallelization is done
{
  const s = newSlide("CONTENT", "Design", "How the parallelization is done, and why",
`【約 50 秒】

這頁是每個設計決策和理由。Cell-level 只開一次 parallel region，避免一萬六千多條對角線各重開一次 thread team；用 static 排程，因為每個 cell 工作量一樣；最大值用 reduction，避免共享更新。

Pipeline 把 tile row 輪流分給 thread，每個 thread 由左往右做，左邊的 tile 還在 cache；每列一個計數器，用 release 和 acquire 只等正上方的 tile，計數器補齊到 64 bytes 避免 false sharing。線性空間版本只存三條連續的對角線，96 KB 放得進 L2，也讓編譯器能向量化。下面的 U_p 是 load-balance 上界。`);
  const rows = [
    ["Kernel", "Design decision", "Why"],
    ["Cell", "One parallel region for all diagonals", "No team start-up on each of 16,383 diagonals"],
    ["Cell", "omp for schedule(static) per diagonal", "Equal work per cell: static is balanced (U = 100%)"],
    ["Cell", "reduction(max) for the best score", "No shared update or lock per cell"],
    ["Pipeline", "Tile rows dealt round-robin", "Even rows per thread; each walks its row left → right"],
    ["Pipeline", "Per-row counter, release / acquire", "Wait only for the tile above; its writes are visible"],
    ["Pipeline", "Counters padded to 64 bytes", "No false sharing between neighbouring rows"],
    ["Linear", "3 diagonals, stored contiguously", "96 KB fits in L2; contiguous loop → compiler SIMD"],
  ];
  const header = rows[0].map((text) => ({ text, options: { bold: true, color: "FFFFFF", fill: { color: HEX.dk2 },
    fontSize: 14, valign: "middle" } }));
  const colour = { Cell: K.cell, Pipeline: K.pipeline, Linear: K.linear };
  const body = rows.slice(1).map((row, r) => row.map((text, c) => ({ text, options: {
    fontSize: 14, valign: "middle", bold: c === 0, color: c === 0 ? colour[row[0]] : HEX.dk1,
    fill: { color: r % 2 === 0 ? "FFFFFF" : HEX.lt2 } } })));
  s.addTable([header, ...body], { x: 0.6, y: 1.35, w: 12.14, colW: [1.4, 4.6, 6.14], rowH: 0.47,
    objectName: "design table", border: { type: "solid", color: GRID, pt: 0.75 }, fontFace: "Arial", margin: 0.08 });
  card(s, "bound card", 0.6, 5.35, 12.14, 1.2, { fill: C.text2, line: C.text2 });
  s.addText([
    { text: "Load-balance bound  ", options: { bold: true } },
    { text: "U" }, { text: "p", options: { subscript: true } },
    { text: " = mn / (p · Σ over stages of the busiest thread's cells),   speedup ≤ p · U" },
    { text: "p", options: { subscript: true } },
    { text: "   — computed from OpenMP's static schedule" },
  ], { x: 0.85, y: 5.35, w: 11.7, h: 1.2, fontSize: 16, color: C.background1, valign: "middle",
    margin: 0, isTextBox: true, objectName: "bound text" });
}

// 6 ---------------------------------------------------- setup
{
  const s = newSlide("CONTENT", "Evaluation", "Experimental setup",
`【約 30 秒】

實驗平台是 i9-10900X，10 核心 20 執行緒。依 proposal 使用 cores 和 close 的 thread 綁定。我們測了 256 到 65536 的序列長度、1 到 20 個 thread、16 到 512 的 tile size，總共 470 組設定，每組暖機一次、跑五次取中位數。另外用 perf 量每個 cell 的 cache miss，並把機器上的背景服務停掉，確保量測時機器是閒置的。`);
  textCard(s, "platform card", 0.6, 1.4, 5.9, 2.95, "Platform", [
    "Intel Core i9-10900X: 10 cores / 20 threads",
    "1 MiB L2 per core · 19.3 MiB L3 · 62 GiB RAM",
    "g++ 9.4  -O3 -march=native -fopenmp",
    "OMP_PLACES=cores, OMP_PROC_BIND=close",
    "Idle machine (background service stopped)",
  ], { bodySize: 16, headSize: 20 });
  textCard(s, "study card", 6.84, 1.4, 5.9, 2.95, "Study", [
    "Lengths 256 – 65,536 · threads 1 – 20",
    "Tiles 16 – 512 · three equal-cell shapes",
    `${M.ConfigCount} settings × 5 timed runs (+1 warm-up)`,
    "Median and MAD; perf cycles + cache misses",
    "Score gate on every run",
  ], { bodySize: 16, headSize: 20 });
  stat(s, "metric speedup", 0.6, 4.85, 4.0, "Sp = Tseq / Tp", "speedup over the sequential sweep", C.accent2, 30);
  stat(s, "metric efficiency", 4.7, 4.85, 4.0, "Ep = Sp / p", "parallel efficiency", C.accent4, 30);
  stat(s, "metric gcups", 8.8, 4.85, 4.0, "GCUPS", "billion cell updates per second", C.accent1, 30);
}

// 7 ---------------------------------------------------- RQ1
{
  const s = newSlide("CONTENT", "Evaluation", `RQ1: the cell wavefront never beats sequential at ${SQ}`,
`【約 45 秒】

先看原本兩個版本在 8192 平方的結果。灰色水平線是 sequential。藍色的 cell-level 最好只有 ${M.BestCellSpeedup} 倍，也就是比 sequential 還慢；橘色的 tiled 最多 ${M.BarrierBestSpeedup} 倍。

有趣的是，cell-level 的 load-balance 上界是 100%，表示工作分配非常平均，所以瓶頸不是排程。那到底是什麼？下一頁用 hardware counter 回答。`);
  lineChart(s, "RQ1 chart", [
    lineSeries("Cell wavefront", D.scaling.cell),
    lineSeries("Tiled (barrier), B=32", D.scaling.tiled),
    { name: "Sequential = 1", labels: threadLabels, values: D.threads.map(() => 1) },
  ], [K.cell, K.tiled, K.sequential], 0.6, 1.35, 7.6, 5.4, "Speedup over sequential", "OpenMP threads",
  { valAxisMinVal: 0 });
  stat(s, "best cell", 8.7, 1.5, 4.0, `${M.BestCellSpeedup}×`, "best cell-level speedup — slower than sequential", C.accent4);
  stat(s, "best tiled", 8.7, 3.25, 4.0, `${M.BarrierBestSpeedup}×`, `best tiled speedup (${M.BarrierBestThreads} threads)`, C.accent3);
  stat(s, "bound", 8.7, 5.0, 4.0, "U = 100%", "load-balance bound at 10 threads: scheduling is not the problem", C.text2, 34);
}

// 8 ---------------------------------------------------- perf
{
  const seq = perfRow("sequential", 1);
  const cell = perfRow("cell_wavefront", 1);
  const s = newSlide("CONTENT", "Evaluation", "Diagnosis: every cell misses the cache",
`【約 50 秒】

我們用 hardware counter 找答案，表格是每個 cell 平均的數字。Cell-level 每個 cell 有 ${fmtRate(cell.l1)} 次 L1 miss、${fmtRate(cell.l2)} 次 L2 miss，要花 ${cell.cycles.toFixed(1)} 個 cycle；sequential 幾乎沒有 miss，只要 ${seq.cycles.toFixed(1)} 個 cycle。兩者指令數只差約四分之一，所以差距幾乎都在等記憶體。

原因是矩陣用 row-major 存，對角線上相鄰的兩個 cell 在記憶體裡隔了一整個 row，每個 cell 都落在不同的 cache line。表格最下面兩列是後面兩個修正版本，miss 都幾乎消失了。`);
  const rows = [["Kernel (1 thread)", "Cycles", "Instr.", "L1 miss", "L2 miss", "L3 miss"]];
  [["Sequential", "sequential"], ["Cell wavefront", "cell_wavefront"], ["Tiled (barrier)", "tiled_wavefront"],
    ["Tiled pipeline", "tiled_pipeline"], ["Linear-space cell", "cell_linear"]].forEach(([label, algorithm]) => {
    const r = perfRow(algorithm, 1);
    rows.push([label, r.cycles.toFixed(1), r.instructions.toFixed(1), fmtRate(r.l1), fmtRate(r.l2), fmtRate(r.l3)]);
  });
  table(s, "perf table", rows, 0.6, 1.5, 8.0, [2.3, 1.1, 1.1, 1.15, 1.15, 1.2], { boldRows: [2] });
  s.addText(`Per cell, ${SQ}, averaged over 5 kernel runs (perf stat, retired-load misses)`, { x: 0.6,
    y: 4.2, w: 8.0, h: 0.35, fontSize: 12, color: MUTED, margin: 0, isTextBox: true, objectName: "perf caption" });
  stat(s, "cycles", 9.1, 1.5, 3.7, `${cell.cycles.toFixed(1)} vs ${seq.cycles.toFixed(1)}`, "cycles per cell: cell wavefront vs sequential", C.accent2, 34);
  stat(s, "misses", 9.1, 3.25, 3.7, `${fmtRate(cell.l2)}`, "L2 misses per cell in the cell wavefront", C.accent4);
  card(s, "why card", 0.6, 4.85, 8.0, 1.75);
  s.addText([
    { text: "Why: ", options: { bold: true, color: C.text2 } },
    { text: "in a row-major matrix, (i, j) and (i+1, j−1) are one full row apart. Walking a diagonal touches a new cache line per cell, and the line is evicted before the next diagonals reuse it." },
  ], { x: 0.85, y: 4.95, w: 7.5, h: 1.55, fontSize: 15, color: C.text1, margin: 0, isTextBox: true,
    valign: "middle", objectName: "why text" });
  stat(s, "instructions", 9.1, 5.0, 3.7, "+25%", "instructions vs sequential: the gap is memory stalls", C.text2);
}

// 9 ---------------------------------------------------- linear space
{
  const s = newSlide("CONTENT", "Evaluation", "Fix 1: three contiguous diagonals unlock SIMD",
`【約 45 秒】

第一個修正：只存三條連續的對角線。工作集 96 KB 放得進 L2，miss 幾乎消失，編譯器也能向量化，一個 thread 就比 sequential 快 ${M.LinSqOneSpeedup} 倍。

但向量化後一條對角線只要 1 微秒左右，跟一次 barrier 差不多，所以 8192 平方加 thread 幫助不大；序列越長越有用，65536 平方用 ${M.LinBigBestThreads} 個 thread 達到 ${M.LinBigBestSpeedup} 倍。關掉向量化的對照版本只和 sequential 差不多快，所以單 thread 的加速主要來自 SIMD。`);
  const sizes = Object.keys(D.linear_gcups).map(Number).sort((a, b) => a - b);
  const palette = ["9FD8CF", "5FB8AA", HEX.accent1, "1B5E56"];
  lineChart(s, "linear chart", sizes.map((size) => lineSeries(`${size.toLocaleString("en-US")}²`, D.linear_gcups[size])),
    palette, 0.6, 1.35, 7.6, 5.4, "GCUPS", "OpenMP threads", { valAxisMinVal: 0 });
  stat(s, "one thread", 8.7, 1.5, 4.0, `${M.LinSqOneSpeedup}×`, `on 1 thread at ${SQ} (sequential ${D.sequential_gcups} GCUPS)`, C.accent1);
  stat(s, "big", 8.7, 3.25, 4.0, `${M.LinBigBestSpeedup}×`, `65,536² with ${M.LinBigBestThreads} threads (${M.LinBigBestGCUPS} GCUPS)`, C.accent1);
  stat(s, "novec", 8.7, 5.0, 4.0, "SIMD", "no-SIMD build only matches sequential on 1 thread", C.text2);
}

// 10 --------------------------------------------------- point-to-point
{
  const pipe = perfRow("tiled_pipeline", 1);
  const tiled = perfRow("tiled_wavefront", 1);
  const s = newSlide("CONTENT", "Evaluation", "Fix 2: point-to-point sync instead of a barrier",
`【約 40 秒】

第二個修正針對 tiled 的 barrier。紅線的 row pipeline 把 speedup 從 ${M.BarrierBestSpeedup} 倍提升到 ${M.PipeBestSpeedup} 倍。一個 thread 時它就快兩倍，因為一列一列由左往右做，左邊的 tile 還在 cache，每個 cell 的 cycles 從 ${tiled.cycles.toFixed(1)} 降到 ${pipe.cycles.toFixed(1)}；多 thread 時又不必等整條對角線，10 個 thread 相對自己快 ${M.PipeSelfGain} 倍，barrier 版只有 ${M.BarrierSelfGain} 倍。紫線的 task depend 在 tile 為 32 時有六萬多個 task，管理成本反而比 barrier 高。`);
  lineChart(s, "sync chart", [
    lineSeries("Tiled, barrier", D.scaling.tiled),
    lineSeries("Tiled, task depend", D.scaling.tasks),
    lineSeries("Tiled, row pipeline", D.scaling.pipeline),
  ], [K.tiled, K.tasks, K.pipeline], 0.6, 1.35, 7.6, 5.4, `Speedup over sequential (${SQ}, B=32)`, "OpenMP threads",
  { valAxisMinVal: 0 });
  stat(s, "pipeline best", 8.7, 1.5, 4.0, `${M.BarrierBestSpeedup}× → ${M.PipeBestSpeedup}×`, "barrier → row pipeline", C.accent2, 34);
  stat(s, "locality", 8.7, 3.25, 4.0, `${tiled.cycles.toFixed(1)} → ${pipe.cycles.toFixed(1)}`, "cycles per cell on 1 thread: the left tile stays in cache", C.accent2, 34);
  stat(s, "tasks", 8.7, 5.0, 4.0, "65,536 tasks", "task depend at B=32: runtime cost exceeds the barrier", C.accent5, 30);
}

// 10b -------------------------------------------------- evaluation summary
{
  const s = newSlide("CONTENT", "Evaluation", `Evaluation summary: ${SQ}, 10 threads`,
`【約 40 秒】

這張表把四個指標放在一起看，都是 8192 平方、10 個 thread。Speedup 和 efficiency 都是相對 sequential；load-balance 上界是排程允許的最高效率。

最有意思的是第一列：cell-level 的上界是 100%，實際 efficiency 卻只有 4%，差距全部來自記憶體和同步。Row pipeline 的 efficiency 最高，${D.scorecard[3].efficiency10}%。線性空間版本在 10 個 thread 不是最快，它在 4 個 thread 就達到 ${D.scorecard[4].best} 倍，因為向量化之後同步成本變成主角。Task depend 和 pipeline 沒有每階段的 barrier，所以這個上界不適用。`);
  const rows = [["Kernel", "Speedup S", "Efficiency E", "Balance bound U", "GCUPS", "Best S (threads)"]];
  D.scorecard.forEach((r) => rows.push([r.name, `${r.speedup10.toFixed(2)}×`, `${r.efficiency10}%`,
    r.bound10 == null ? "n/a" : `${r.bound10}%`, r.gcups10.toFixed(2), `${r.best.toFixed(2)}× (${r.best_threads})`]));
  table(s, "scorecard table", rows, 0.6, 1.4, 12.14, [3.6, 1.6, 1.75, 2.0, 1.29, 1.9], { rowH: 0.5, boldRows: [4] });
  s.addText("S = Tseq / Tp and E = S / p, both against the sequential sweep · U = static-schedule load-balance bound (n/a: no per-stage barrier)",
    { x: 0.6, y: 4.5, w: 12.14, h: 0.4, fontSize: 12, color: MUTED, margin: 0, isTextBox: true, objectName: "scorecard caption" });
  stat(s, "cell gap", 0.6, 5.05, 3.9, `U ${D.scorecard[0].bound10}% vs E ${D.scorecard[0].efficiency10}%`, "cell wavefront: balanced, but memory-bound", C.accent4, 28);
  stat(s, "pipe eff", 4.72, 5.05, 3.9, `E ${D.scorecard[3].efficiency10}%`, "row pipeline: highest efficiency at 10 threads", C.accent2, 28);
  stat(s, "lin best", 8.84, 5.05, 3.9, `${D.scorecard[4].best}× at ${D.scorecard[4].best_threads}`, "linear-space cell peaks early: sync dominates", C.accent1, 28);
}

// 11 --------------------------------------------------- RQ2 tile size
{
  const s = newSlide("CONTENT", "Evaluation", "RQ2: tile size trades barriers against load balance",
`【約 40 秒】

RQ2 是 tile 大小，這張是 barrier 版本在 4096 平方的結果，每條線是一種 thread 數。Tile 越大，barrier 越少，單核效率也越高；但 tile 太大時，每個階段能分配的 tile 變少。

10 個 thread 時 128 最好，${M.BestTileSpeedup} 倍；到 512 時一個階段最多只有 8 個 tile，比 thread 還少，load-balance 上界掉到 43%，speedup 也跟著掉。我們的 U_p 模型可以事先預測這個轉折點。`);
  const sizes = D.tile_sizes.map(String);
  const tileSeries = (threads) => ({ name: `${threads} thread${threads > 1 ? "s" : ""}`, labels: sizes,
    values: D.tile_sizes.map((b) => D.tile[threads][b]) });
  lineChart(s, "tile chart", [1, 4, 10, 19].map(tileSeries), ["B9C2CF", "F2C97A", HEX.accent3, "A86A12"],
    0.6, 1.35, 7.6, 5.4, "Speedup over sequential (4096²)", "Tile size B", { valAxisMinVal: 0 });
  stat(s, "best tile", 8.7, 1.5, 4.0, `B=${M.BestTile}: ${M.BestTileSpeedup}×`, "best tile at 10 threads", C.accent3, 34);
  stat(s, "small tile", 8.7, 3.25, 4.0, `B=16: ${M.TileSmallSpeedup}×`, "511 barrier stages, short rows", C.text2, 34);
  stat(s, "big tile", 8.7, 5.0, 4.0, `B=512: ${M.TileBigSpeedup}×`, `8 tiles per stage < 10 threads: bound U = ${Math.round(D.tile_bound10[512] * 100)}%`, C.text2, 34);
}

// 12 --------------------------------------------------- challenge
{
  const idle = D.smt.idle;
  const busy = D.smt.busy;
  const s = newSlide("CONTENT", "Evaluation", "Challenges encountered",
`【約 45 秒】

最大的挑戰是 20 個 thread 時效能崩潰，cell-level 從 18 毫秒變成 30 秒。不是 hyper-threading，因為 16、19 個 thread 都正常；原因是 AnyDesk 佔了一顆 CPU，20 個 thread 時一定有一個要分時，每個 barrier 都在等它。停掉服務重跑就恢復了。

另外三個困難：怎麼證明同步正確，我們把 depend 或等待迴圈拿掉，測試就會失敗；baseline 太弱，讓早期 speedup 高估 1.6 倍；以及 task 太小時，管理成本比 barrier 還高。`);
  const f = (v) => (v == null ? "--" : v >= 1000 ? Math.round(v).toLocaleString("en-US") : v.toFixed(1));
  const rows = [["Threads", "Cell, idle", "Cell, busy", "Tiled, idle", "Tiled, busy"]];
  [16, 19, 20].forEach((t, i) => rows.push([String(t), f(idle.cell[i]), f(busy.cell[i]), f(idle.tiled[i]), f(busy.tiled[i])]));
  s.addText("1 · The 20-thread collapse", { x: 0.6, y: 1.3, w: 6.5, h: 0.4, fontSize: 18, bold: true,
    color: C.text2, margin: 0, isTextBox: true, objectName: "collapse heading" });
  table(s, "smt table", rows, 0.6, 1.8, 6.5, [1.1, 1.35, 1.35, 1.35, 1.35], { rowH: 0.4, boldRows: [3] });
  s.addText("Median ms · cell 4096², tiled 8192² (B=32) · busy = background service running",
    { x: 0.6, y: 3.45, w: 6.5, h: 0.35, fontSize: 12, color: MUTED, margin: 0, isTextBox: true, objectName: "smt caption" });
  s.addText([
    { text: "Guess, SMT: wrong. 16 and 19 threads also use SMT and are fine", options: { bullet: true, breakLine: true, paraSpaceAfter: 6 } },
    { text: "Cause: a service holds one CPU; with 20 workers on 20 CPUs one worker time-shares and every barrier waits", options: { bullet: true, breakLine: true, paraSpaceAfter: 6 } },
    { text: "Fix: measure on an idle machine, or leave one CPU free", options: { bullet: true } },
  ], { x: 0.6, y: 3.95, w: 6.5, h: 2.6, fontSize: 15, color: C.text1, margin: 0, isTextBox: true,
    objectName: "collapse bullets", valign: "top" });
  card(s, "other card", 7.45, 1.3, 5.29, 5.3);
  const others = [
    ["2 · Is the synchronization correct?", "GCC even warned the depend tokens were unused. Negative control: remove depend or the wait loop, and the tests fail."],
    ["3 · A baseline that was too weak", "Aliasing and a mispredicted branch made sequential 1.6× slower, inflating every early speedup."],
    ["4 · Task granularity", "At B = 32, 65,536 tasks cost more than the barrier they replace; B ≥ 64 pays off."],
  ];
  const items = [];
  others.forEach(([head, body], index) => {
    items.push({ text: head, options: { bold: true, fontSize: 17, color: C.text2, breakLine: true, paraSpaceAfter: 4 } });
    items.push({ text: body, options: { fontSize: 15, color: C.text1, breakLine: index < others.length - 1, paraSpaceAfter: 14 } });
  });
  s.addText(items, { x: 7.7, y: 1.5, w: 4.8, h: 4.95, margin: 0, isTextBox: true, valign: "top", objectName: "other text" });
}

// 13 --------------------------------------------------- related work
{
  const s = newSlide("CONTENT", "Wrap-up", "Related work and how we differ",
`【約 30 秒】

相關研究方面：Farrar 的 striped SIMD 沿著 query 方向向量化，需要額外的修正步驟；我們沿對角線向量化，不需要修正。Xia 等人的綜述指出 tiled 對角線是常見設計，我們做的是受控量測，並加上排程上界。CUDASW++ 4.0 是 GPU 上的蛋白質資料庫搜尋，工作型態不同，所以不直接比較數字。`);
  const works = [
    ["Smith & Waterman 1981", "Local-alignment recurrence", "Used unchanged by every kernel"],
    ["Farrar 2007", "Striped SIMD along the query, lazy-F fix-up", "We vectorize along the anti-diagonal: no fix-up"],
    ["Xia et al. 2022", "Survey: tiled anti-diagonal is a standard design", "We measure it under control and add a load-balance bound"],
    ["CUDASW++4.0 2024", "GPU protein database search, many pairs", "Different workload: GCUPS not a direct baseline"],
  ];
  works.forEach(([head, what, diff], index) => {
    const x = 0.6 + (index % 2) * 6.17;
    const y = 1.45 + Math.floor(index / 2) * 2.65;
    textCard(s, `work ${index + 1}`, x, y, 5.97, 2.4, head, [what, diff], { bodySize: 18, headSize: 22 });
  });
}

// 14 --------------------------------------------------- conclusion
{
  const s = newSlide("DARK_CLOSE", "Wrap-up", "Conclusion and contributions",
`【約 50 秒】

總結四點。第一，工作分配完美不代表會加速：cell-level 的瓶頸是記憶體存取順序，perf 證實了這點。第二，改變資料布局後才能用 SIMD，單一序列可以達到 ${M.LinBigBestSpeedup} 倍。第三，用 point-to-point 同步取代 barrier，tiled 版本達到 ${M.PipeBestSpeedup} 倍，擴展性接近沒有相依時的上限。第四，barrier 很多的程式要留一顆 CPU。

分工方面，下方三張卡片分別是三位組員負責的部分。謝謝大家，歡迎提問。

（請依實際分工修改下方卡片與這段講稿；新增的 perf、線性空間、pipeline、tasks、batch 實驗也要寫進去。）`);
  const points = [
    [`${M.BestCellSpeedup}×`, "Balance ≠ speedup", "Cell wavefront is memory-bound (perf)", K.cell],
    [`${M.LinBigBestSpeedup}×`, "Layout unlocks SIMD", "3 contiguous diagonals, 65,536²", K.linear],
    [`${M.PipeBestSpeedup}×`, "Point-to-point sync", "Row pipeline near the no-dependency ceiling", K.pipeline],
    ["1 CPU", "Leave one free", "Barrier-heavy code collapses on a busy machine", K.tiled],
  ];
  points.forEach(([value, head, body, color], index) => {
    const x = 0.6 + index * 3.07;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.35, w: 2.87, h: 2.75, rectRadius: 0.08,
      fill: { color: "1F3157" }, line: { color: "1F3157", width: 1 }, objectName: `takeaway ${index + 1}` });
    s.addText(value, { x: x + 0.2, y: 1.45, w: 2.47, h: 0.8, fontSize: 36, bold: true, color, margin: 0,
      isTextBox: true, objectName: `takeaway ${index + 1} value`, valign: "bottom" });
    s.addText([{ text: head, options: { bold: true, fontSize: 17, breakLine: true, paraSpaceAfter: 4 } },
      { text: body, options: { fontSize: 14 } }], { x: x + 0.2, y: 2.35, w: 2.47, h: 1.65,
      color: C.background1, margin: 0, isTextBox: true, valign: "top", objectName: `takeaway ${index + 1} text` });
  });
  s.addText("Contributions of each member", { x: 0.6, y: 4.35, w: 12.14, h: 0.45, fontSize: 18, bold: true,
    color: C.background1, margin: 0, isTextBox: true, objectName: "contributions heading" });
  const members = [
    ["劉豐萱", ["Sequential baseline", "Correctness tests and score gate"]],
    ["吳尚璇", ["Cell-level wavefront", "Thread scaling and SMT study"]],
    ["江怜儀", ["Tiled wavefront", "Tile / shape study, load-balance bound"]],
  ];
  members.forEach(([name, roles], index) => {
    const x = 0.6 + index * 4.1;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 4.9, w: 3.94, h: 1.75, rectRadius: 0.08,
      fill: { color: "1F3157" }, line: { color: "1F3157", width: 1 }, objectName: `member ${index + 1}` });
    const runs = [{ text: name, options: { bold: true, fontSize: 18, fontFace: CJK, color: C.accent1, breakLine: true, paraSpaceAfter: 4 } }];
    roles.forEach((role, r) => runs.push({ text: role, options: { bullet: true, fontSize: 14,
      color: C.background1, breakLine: r < roles.length - 1 } }));
    s.addText(runs, { x: x + 0.2, y: 5.0, w: 3.54, h: 1.55, margin: 0, isTextBox: true, valign: "top",
      objectName: `member ${index + 1} text` });
  });
}

// 15 (hidden) ---------------------------------------- ceiling
{
  const s = newSlide("CONTENT", "Backup", "Backup: how close to the no-dependency ceiling?",
`【備用投影片：上台時隱藏，被問到「離理想加速還差多少」時再叫出來】

640 對 1024 平方的獨立序列之間沒有相依，工作量均等，代表這台 CPU 用 thread 能拿到的上限：純量版 10 個 thread 快 ${M.BatchScalarTenGain} 倍，20 個 thread 靠 SMT 到 ${M.BatchScalarBestGain} 倍；SIMD 版達到 ${M.BatchSimdBestGCUPS} GCUPS，但 SMT 幾乎沒幫助，可能是向量單元已被一個 hardware thread 用滿。

對照：pipeline 10 個 thread 相對自己快 ${M.PipeSelfGain} 倍，已經接近上限，代表同步成本幾乎被消除，剩下和 sequential 的差距來自單 thread 效率。線性空間版本在 65536 平方只有約 4 倍，同步仍然是它的瓶頸。`, true);
  const ideal = { name: "Ideal (p)", labels: threadLabels, values: D.threads.map((t) => t) };
  lineChart(s, "ceiling chart", [
    lineSeries("Independent pairs, scalar", D.self_gain.batch_scalar),
    lineSeries("Independent pairs, SIMD", D.self_gain.batch_simd),
    lineSeries(`Tiled pipeline, ${SQ}`, D.self_gain.pipeline),
    lineSeries("Linear-space cell, 65,536²", D.self_gain.linear65536),
    ideal,
  ], [K.batch, "4D6A91", K.pipeline, K.linear, "B9C2CF"], 0.6, 1.35, 7.6, 5.4,
  "T1 / Tp (vs. own 1-thread time)", "OpenMP threads", { valAxisMinVal: 0 });
  stat(s, "batch", 8.7, 1.5, 4.0, `${M.BatchScalarTenGain}×`, "independent pairs, 10 threads", C.text2);
  stat(s, "pipe", 8.7, 3.25, 4.0, `${M.PipeSelfGain}×`, "row pipeline, 10 threads: close to the ceiling", C.accent2);
  stat(s, "lin", 8.7, 5.0, 4.0, `${M.LinBigThreadGain}×`, "linear-space cell: still sync-bound", C.accent1);
}

// 16 (hidden) ---------------------------------------- RQ3 shape
{
  const s = newSlide("CONTENT", "Backup", "Backup — RQ3: same work, different shapes",
`【備用投影片：上台時隱藏，被問到 RQ3 或矩陣形狀時再叫出來】

三種形狀的 cell 數相同。兩個 cell-level 版本在 1024 乘 16384 最慢：對角線最多只有 1024 個 cell，而且階段數是正方形的兩倍多；線性空間版本向量化後每條對角線工作更少，受影響最大。

Tiled 反而在狹長矩陣最快，和 load-balance 上界的預測相反：上界從 0.93 降到 0.80。我們推測是 static 排程讓同一個 thread 一直拿到同一批 tile row，左邊的 tile 還在自己的 cache 裡；這個推測和數據一致，但還沒有用 per-thread counter 驗證。`, true);
  const shapes = Object.keys(D.shape);
  s.addChart(pres.charts.BAR, [
    { name: "Cell wavefront", labels: shapes, values: shapes.map((k) => D.shape[k].cell) },
    { name: "Tiled (barrier), B=32", labels: shapes, values: shapes.map((k) => D.shape[k].tiled) },
    { name: "Linear-space cell", labels: shapes, values: shapes.map((k) => D.shape[k].linear) },
  ], {
    x: 0.6, y: 1.35, w: 7.6, h: 5.4, barDir: "col", barGrouping: "clustered", objectName: "shape chart",
    chartColors: [K.cell, K.tiled, K.linear], showValue: true, dataLabelPosition: "outEnd",
    dataLabelFontSize: 11, dataLabelColor: MUTED, dataLabelFormatCode: "0.00",
    showLegend: true, legendPos: "b", legendFontSize: 12, legendColor: MUTED, legendFontFace: "+mn-lt",
    valAxisTitle: "Speedup over sequential (10 threads)", showValAxisTitle: true, valAxisTitleFontSize: 12,
    valAxisTitleColor: MUTED, catAxisLabelFontSize: 12, valAxisLabelFontSize: 12, catAxisLabelColor: MUTED,
    valAxisLabelColor: MUTED, valGridLine: { color: GRID, size: 0.75 }, catGridLine: { style: "none" },
    catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", valAxisTitleFontFace: "+mn-lt",
    dataLabelFontFace: "+mn-lt", valAxisMinVal: 0,
  });
  stat(s, "cell", 8.7, 1.5, 4.0, "Narrow = slowest", "for both cell kernels: 2× more barriers, ≤1024 cells per diagonal", C.accent4, 30);
  stat(s, "tiled", 8.7, 3.25, 4.0, "Narrow = fastest", "for tiled, although the bound U falls 0.93 → 0.80", C.accent3, 30);
  stat(s, "hyp", 8.7, 5.0, 4.0, "Hypothesis", "each thread keeps the same tile rows: left tile stays in cache", C.text2, 30);
}

// ---------------------------------------------------------------- write
(async () => {
  await pres.writeFile({ fileName: outPath });
  await applyTheme(outPath, THEME);
  console.log(`Wrote ${outPath}`);
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
