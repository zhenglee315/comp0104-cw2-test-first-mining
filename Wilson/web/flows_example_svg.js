(() => {
  "use strict";

  const width = 360;
  const rowHeight = 24;
  const codeX = 24;
  const characterWidth = 7.25;
  const styles = `
    .hfe-svg { display: block; width: 100%; height: auto; }
    .hfe-svg .hfe-svg-input { fill: #f8faff; stroke: #d6e3f1; }
    .hfe-svg .hfe-svg-output { fill: #f5f9f7; stroke: #d2e5dc; }
    .hfe-svg .hfe-svg-board { fill: #fff; stroke: #e0e8f0; }
    .hfe-svg .hfe-svg-label { fill: #354d65; font-size: 12px; font-weight: 700; }
    .hfe-svg .hfe-svg-count { fill: #285678; text-anchor: middle; font-size: 13px; }
    .hfe-svg .hfe-svg-result .hfe-svg-count { fill: #24614c; }
    .hfe-svg .hfe-svg-code { fill: #172c42; font: 12px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    .hfe-svg .hfe-svg-chip { fill: #fff; stroke: #bdcfe0; }
    .hfe-svg[data-phase="1"] .hfe-svg-chip { fill: #eaf4ff; stroke: #5894ce; }
    .hfe-svg[data-phase="2"] .hfe-svg-chip { fill: #f1f9f5; stroke: #78ab95; }
    .hfe-svg .hfe-svg-chip-label { text-anchor: middle; dominant-baseline: central; }
    .hfe-svg .hfe-svg-lane1 { --hfe-ink: #246ab0; --hfe-soft: #dfefff; }
    .hfe-svg .hfe-svg-lane2 { --hfe-ink: #7546a2; --hfe-soft: #f1e6fc; }
    .hfe-svg .hfe-svg-shared { --hfe-ink: #2b795c; --hfe-soft: #dff3e8; }
    .hfe-svg .hfe-svg-lane { fill: var(--hfe-ink); opacity: .8; }
    .hfe-svg .hfe-svg-mark { fill: var(--hfe-soft); stroke: var(--hfe-ink); }
    .hfe-svg .hfe-svg-trace, .hfe-svg .hfe-svg-signal {
      fill: none; stroke: var(--hfe-ink); stroke-width: 1.35; stroke-linejoin: round; stroke-linecap: round;
    }
    .hfe-svg .hfe-svg-trace { opacity: .24; }
    .hfe-svg .hfe-svg-signal { opacity: 0; stroke-dasharray: 1; stroke-dashoffset: 1; }
    .hfe-svg .hfe-svg-junction { fill: var(--hfe-ink); stroke: #fff; stroke-width: 1.4; opacity: .35; }
    .hfe-svg .hfe-svg-packet { fill: var(--hfe-ink); stroke: #fff; stroke-width: 1.3; }
    .hfe-svg .hfe-svg-scanner, .hfe-svg .hfe-svg-source-mark, .hfe-svg .hfe-svg-result,
    .hfe-svg .hfe-svg-packets { opacity: 0; }
    .hfe-svg .hfe-svg-waiting { fill: #e1ece6; }
    .hfe-svg[data-phase="0"] .hfe-svg-scanner { animation: hfe-scan .95s ease-in-out both; }
    .hfe-svg[data-phase="1"] .hfe-svg-source-mark {
      animation: hfe-emerge .26s ease-out calc(.12s + var(--hfe-row) * .11s) both;
    }
    .hfe-svg[data-phase="1"] .hfe-svg-incoming .hfe-svg-signal {
      animation: hfe-route-draw .53s ease-out calc(.29s + var(--hfe-row) * .11s) both;
    }
    .hfe-svg[data-phase="2"] .hfe-svg-source-mark, .hfe-svg[data-phase="2"] .hfe-svg-packets,
    .hfe-svg[data-phase="2"] .hfe-svg-incoming .hfe-svg-signal { opacity: 1; stroke-dashoffset: 0; }
    .hfe-svg[data-phase="2"] .hfe-svg-outgoing .hfe-svg-signal {
      animation: hfe-route-draw .4s ease-out calc(.61s + var(--hfe-row) * .08s) both;
    }
    .hfe-svg[data-phase="2"] .hfe-svg-junction {
      transform-box: fill-box; transform-origin: center;
      animation: hfe-join .4s ease-out .42s both;
    }
    .hfe-svg[data-phase="2"] .hfe-svg-result {
      animation: hfe-emerge .22s ease-out calc(.96s + var(--hfe-row) * .08s) both;
    }
    .hfe-svg[data-phase="2"] .hfe-svg-waiting {
      animation: hfe-emerge .18s ease-out calc(.96s + var(--hfe-row) * .08s) reverse both;
    }
    .hfe-svg[data-paused="true"] * { animation-play-state: paused !important; }
    .hfe-svg[data-reduced-motion="true"] * { animation: none !important; }
    .hfe-svg[data-reduced-motion="true"] .hfe-svg-source-mark,
    .hfe-svg[data-reduced-motion="true"] .hfe-svg-result { opacity: 1; }
    .hfe-svg[data-reduced-motion="true"] .hfe-svg-signal { opacity: .65; stroke-dashoffset: 0; }
    .hfe-svg[data-reduced-motion="true"] .hfe-svg-waiting,
    .hfe-svg[data-reduced-motion="true"] .hfe-svg-packets { opacity: 0; }
    @keyframes hfe-emerge { from { opacity: 0; } to { opacity: 1; } }
    @keyframes hfe-scan {
      0% { opacity: 0; transform: translateY(0); }
      16%, 85% { opacity: 1; }
      100% { opacity: 0; transform: translateY(var(--hfe-sweep)); }
    }
    @keyframes hfe-route-draw {
      0% { opacity: 1; stroke-dashoffset: 1; }
      100% { opacity: .88; stroke-dashoffset: 0; }
    }
    @keyframes hfe-join {
      0% { opacity: .35; transform: scale(1); }
      45% { opacity: 1; transform: scale(1.7); }
      100% { opacity: 1; transform: scale(1); }
    }
    @media (prefers-reduced-motion: reduce) {
      .hfe-svg * { animation: none !important; }
      .hfe-svg .hfe-svg-source-mark, .hfe-svg .hfe-svg-result { opacity: 1; }
      .hfe-svg .hfe-svg-signal { opacity: .65; stroke-dashoffset: 0; }
      .hfe-svg .hfe-svg-waiting, .hfe-svg .hfe-svg-packets { opacity: 0; }
    }
  `;

  const escape = value => String(value).replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
  const textWidth = text => Array.from(text).length * characterWidth;
  const tone = (line, fallback) => ({ 1: "lane1", 2: "lane2" })[line.lane] ?? fallback;
  const box = (x, y, w, h, r, classes) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" class="${classes}"/>`;

  function positionLines(lines, top) {
    return lines.map((line, index) => {
      const start = line.mark ? line.text.indexOf(line.mark) : -1;
      const x = start < 0 ? codeX : codeX + textWidth(line.text.slice(0, start));
      const w = textWidth(start < 0 ? line.text : line.mark);
      return { line, index, x, w, y: top + 52 + rowHeight * index, marked: start >= 0 };
    });
  }

  function lineMarkup(row, kind) {
    const { line, index, x, y, w, marked } = row;
    const color = tone(line, kind === "source" ? "lane1" : "shared");
    const mark = marked ? box(x - 3, y - 13, w + 6, 18, 4, `hfe-svg-mark hfe-svg-${kind}-mark`) : "";
    const lane = line.lane ? box(codeX - 8, y - 10, 3, 12, 1.5, "hfe-svg-lane") : "";
    const text = `<text class="hfe-svg-code" x="${codeX}" y="${y}" xml:space="preserve" textLength="${textWidth(line.text)}" lengthAdjust="spacingAndGlyphs">${escape(line.text)}</text>`;
    const waiting = kind === "result" ? box(codeX, y - 9, Math.max(22, textWidth(line.text)), 7, 3.5, "hfe-svg-waiting") : "";
    return `<g class="hfe-svg-${color}" style="--hfe-row:${index}">${waiting}<g class="hfe-svg-${kind}">${mark}${lane}${text}</g></g>`;
  }

  function routes(sources, results, chipTop, chipHeight, record) {
    const markedResults = results.filter(row => row.marked);
    const shared = record && markedResults.find(result =>
      sources.filter(source => source.line.mark === result.line.mark).length > 1);
    const targets = shared ? [shared] : markedResults.length ? markedResults : [results[0]];
    const offset = (targets.length - 1) / 2;
    const gates = targets.map((row, index) => ({
      row, x: width / 2 + (index - offset) * 20, color: tone(row.line, "shared")
    }));
    const incoming = sources.filter(row => row.marked).map((row, index) => {
      const gate = gates.find(gate => row.line.to && gate.row.line.mark === row.line.to) ??
        gates.find(gate => gate.row.line.mark === row.line.mark && gate.row.line.lane === row.line.lane) ??
        gates.find(gate => gate.row.line.mark === row.line.mark) ??
        gates.find(gate => row.line.lane && row.line.lane === gate.row.line.lane) ?? gates[0];
      const rail = width - 23 - index * 5;
      const join = chipTop - 6 - index * 4;
      return {
        color: tone(row.line, "lane1"), index,
        d: `M${row.x + row.w / 2} ${row.y + 6} V${row.y + 10} H${rail} V${join} H${gate.x} V${chipTop}`
      };
    });
    // Each unique output row emits one packet, including when both inputs reach its gate.
    const outgoing = gates.map(({ row, x, color }, index) => ({
      color, index,
      d: `M${x} ${chipTop + chipHeight} V${chipTop + chipHeight + 6 + index * 3} H${width - 25 - index * 5} V${row.y + 10} H${row.x + row.w / 2} V${row.y + 6}`
    }));
    const junctions = gates.map(({ x, color }) =>
      `<circle cx="${x}" cy="${chipTop}" r="3.7" class="hfe-svg-junction hfe-svg-${color}"/>`).join("");
    return { incoming, outgoing, junctions };
  }

  function routeMarkup(routes, kind, id) {
    return `<g class="hfe-svg-${kind}">${routes.map(({ color, d, index }) =>
      `<g class="hfe-svg-${color}" style="--hfe-row:${index}">
        <path class="hfe-svg-trace" d="${d}"/>
        <path class="hfe-svg-signal" d="${d}" pathLength="1"/>
        ${kind === "outgoing" ? `<path class="hfe-svg-trace" d="${d}" stroke-opacity=".45" marker-end="url(#${id}-arrow-${color})"/>` : ""}
      </g>`).join("")}</g>`;
  }

  function packets(routes, startDelay, spacing) {
    return routes.map(({ color, d, index }) => {
      const delay = startDelay + index * spacing;
      return `<circle class="hfe-svg-packet hfe-svg-${color}" r="4" opacity="0">
        <animateMotion path="${d}" dur="0.43s" begin="indefinite" data-delay="${delay}"/>
        <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;0.08;0.88;1" dur="0.43s" begin="indefinite" data-delay="${delay}"/>
      </circle>`;
    }).join("");
  }

  function countBadge(value, y, output = false) {
    const group = output ? ' class="hfe-svg-result" style="--hfe-row:0"' : "";
    const panel = output ? "hfe-svg-output" : "hfe-svg-input";
    return `<g${group} aria-hidden="true">
      ${box(width - 49, y - 14, 33, 19, 8, panel)}
      <text class="hfe-svg-label hfe-svg-count" x="${width - 32.5}" y="${y}">×${value}</text>
    </g>`;
  }

  function render(example, labels, { id, phase = 0, reducedMotion = false }) {
    const key = String(id).replace(/[^\w-]/g, "-");
    const inputHeight = 44 + rowHeight * example.lines.length;
    const chipTop = inputHeight + 25;
    const chipHeight = 28;
    const outputTop = chipTop + chipHeight + 20;
    const outputHeight = 44 + rowHeight * example.results.length;
    const sources = positionLines(example.lines, 0);
    const results = positionLines(example.results, outputTop);
    const paths = routes(sources, results, chipTop, chipHeight, example.record);
    const headings = `<text class="hfe-svg-label" x="15" y="22">${escape(labels.input)}</text>
      <text class="hfe-svg-label" x="15" y="${outputTop + 22}">${escape(labels.output)}</text>`;
    const counts = example.mergeCount ? countBadge(example.mergeCount.input, 22) +
      countBadge(example.mergeCount.output, outputTop + 22, true) : "";
    const markers = ["lane1", "lane2", "shared"].map(color =>
      `<marker id="${key}-arrow-${color}" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto" markerUnits="userSpaceOnUse">
        <path class="hfe-svg-lane hfe-svg-${color}" d="M0 0 L6 3 L0 6 Z"/>
      </marker>`).join("");
    return `<svg class="hfe-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${outputTop + outputHeight}" data-phase="${phase}" data-reduced-motion="${reducedMotion}" role="img" aria-labelledby="${key}-title" aria-describedby="${key}-description">
      <title id="${key}-title">${escape(labels.title)}</title>
      <desc id="${key}-description">${escape(labels.input)}. ${escape(example.lines.map(line => line.text).join("; "))}. ${escape(labels.output)}. ${escape(example.results.map(line => line.text).join("; "))}.</desc>
      <style>${styles}</style>
      <defs>${markers}</defs>
      ${box(1, 1, width - 2, inputHeight - 1, 10, "hfe-svg-input")}
      ${box(1, outputTop, width - 2, outputHeight - 1, 10, "hfe-svg-output")}
      ${box(12, 31, width - 24, inputHeight - 38, 6, "hfe-svg-board")}
      ${box(12, outputTop + 31, width - 24, outputHeight - 38, 6, "hfe-svg-board")}
      ${headings}
      ${counts}
      <g class="hfe-svg-scanner" style="--hfe-sweep:${rowHeight * (sources.length - 1)}px">
        <rect x="14" y="35" width="${width - 28}" height="21" rx="4" fill="#e3f0ff"/>
        <path d="M15 56 H${width - 15}" stroke="#4184c6" stroke-width="1.4"/>
      </g>
      ${routeMarkup(paths.incoming, "incoming", key)}
      ${routeMarkup(paths.outgoing, "outgoing", key)}
      ${box(110, chipTop, 140, chipHeight, 8, "hfe-svg-chip")}
      <text class="hfe-svg-label hfe-svg-chip-label" x="${width / 2}" y="${chipTop + chipHeight / 2}">${escape(labels.process)}</text>
      ${paths.junctions}
      ${sources.map(row => lineMarkup(row, "source")).join("")}
      ${results.map(row => lineMarkup(row, "result")).join("")}
      <g class="hfe-svg-packets" aria-hidden="true">
        ${packets(paths.incoming, 0, .05)}
        ${packets(paths.outgoing, .61, .08)}
      </g>
    </svg>`;
  }

  function animate(svg, phase, { reducedMotion = false } = {}) {
    svg.dataset.phase = phase;
    svg.dataset.reducedMotion = reducedMotion;
    if (phase !== 2 || reducedMotion) return;
    for (const animation of svg.querySelectorAll("[data-delay]")) {
      animation.beginElementAt?.(Number(animation.dataset.delay));
    }
  }

  window.RQ1_FLOW_EXAMPLE_SVG = { render, animate };
})();
