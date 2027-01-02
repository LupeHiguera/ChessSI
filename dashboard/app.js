/* ChessSI self-play desk. All numbers come from data/index.json. */

const STATUS = {
  pass: "H1 accepted",
  fail: "H0 accepted",
  inconclusive: "Inconclusive",
  stopped: "Stopped",
  running: "Running",
  not_tested: "Not tested",
  superseded: "Superseded",
  concluded: "Concluded",
  other: "Other",
};

const GLYPH = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
const PIECE = { k: "king", q: "queen", r: "rook", b: "bishop", n: "knight", p: "pawn" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const state = {
  index: null,
  view: "sprt",
  sprtId: null,
  filter: "all",
  query: "",
  sortKey: "date",
  sortDir: -1,
  gameId: null,
  game: null,
};
const cursor = { ply: 0 };
const charts = [];
let evalChart = null;
let loadToken = 0;
let scrolledFor = null;

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "title") node.title = value;
    else node.setAttribute(key, value);
  }
  for (const child of children || []) {
    if (child == null) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function fmtInt(value) {
  if (value == null) return "—";
  return Number(value).toLocaleString("en-US");
}

function trimNum(value) {
  const n = Math.round(Number(value) * 100) / 100;
  return String(n);
}

function fmtElo(value, error) {
  if (value == null) return "—";
  const body = (value > 0 ? "+" : "") + trimNum(value);
  if (error == null) return body;
  return `${body} ± ${trimNum(error)}`;
}

function eloLabel(run) {
  if (run.elo != null) return fmtElo(run.elo, run.elo_error);
  if (run.elo_text) return String(run.elo_text).replaceAll("+/-", "±");
  return "—";
}

function niceLimit(value, dir) {
  const abs = Math.abs(value) || 1;
  const step = 10 ** Math.floor(Math.log10(abs));
  const unit = step >= abs / 2 ? step / 2 : step;
  return dir < 0 ? Math.floor(value / unit) * unit : Math.ceil(value / unit) * unit;
}

function commitLink(hash) {
  if (!hash) return null;
  const short = String(hash).slice(0, 8);
  return el("a", {
    class: "commit",
    href: "https://github.com/LupeHiguera/ChessSI/commit/" + encodeURIComponent(hash),
    title: hash,
  }, [short]);
}

function withAlpha(color, alpha) {
  if (typeof color === "string" && /^#[0-9a-fA-F]{6}$/.test(color)) {
    const r = parseInt(color.slice(1, 3), 16);
    const g = parseInt(color.slice(3, 5), 16);
    const b = parseInt(color.slice(5, 7), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }
  return color;
}

function ratingLabel(row) {
  let name = row.name || "";
  if (row.commit) {
    const hash = String(row.commit).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    name = name.replace(new RegExp("^Main\\s+" + hash + ":\\s*"), "");
  }
  return name;
}

function fmtLlr(value) {
  if (value == null) return "—";
  return (value > 0 ? "+" : "") + Number(value).toFixed(2);
}

function fmtCp(cp) {
  const pawns = cp / 100;
  const sign = pawns > 0 ? "+" : pawns < 0 ? "-" : "";
  const abs = Math.abs(pawns);
  return sign + (abs >= 10 ? abs.toFixed(1) : abs.toFixed(2));
}

function dayNum(iso) {
  return Date.parse(iso + "T00:00:00Z") / 86400000;
}

function formatDay(value) {
  const date = new Date(value * 86400000);
  return `${MONTHS[date.getUTCMonth()]} ${date.getUTCDate()}`;
}

function llrScale(run) {
  if (run.llr_lower != null && run.llr_upper != null) {
    return { lo: run.llr_lower, hi: run.llr_upper, assumed: false };
  }
  return { lo: -2.94, hi: 2.94, assumed: true };
}

function llrTrack(run) {
  const scale = llrScale(run);
  const track = el("span", { class: "track" });
  track.append(el("span", { class: "zero" }));
  const bound = Math.max(Math.abs(scale.lo), Math.abs(scale.hi)) || 2.94;
  const mark = (value) => {
    const node = el("span", { class: "bound" });
    const pos = 50 + (value / bound) * 50;
    node.style.left = Math.max(0, Math.min(100, pos)) + "%";
    return node;
  };
  track.append(mark(scale.lo), mark(scale.hi));
  if (run.llr == null) {
    track.title = "LLR was not in the source";
    return el("span", { class: "llr" }, [el("b", {}, ["—"]), track]);
  }
  const t = Math.max(-1, Math.min(1, run.llr / bound));
  const fill = el("i", { class: t < 0 ? "neg" : "pos" });
  const end = 50 + t * 50;
  fill.style.left = Math.min(50, end) + "%";
  fill.style.width = Math.abs(end - 50) + "%";
  track.append(fill);
  const note = scale.assumed
    ? "Bar uses ±2.94, the usual α = β = 0.05 lines. This row did not record its own bounds."
    : `LLR bounds ${fmtLlr(scale.lo)} to ${fmtLlr(scale.hi)}`;
  track.title = note;
  return el("span", { class: "llr", title: note }, [el("b", {}, [fmtLlr(run.llr)]), track]);
}

function dropCharts() {
  while (charts.length) charts.pop().destroy();
  evalChart = null;
}

function mountChart(canvas, config) {
  const chart = new Chart(canvas, config);
  charts.push(chart);
  return chart;
}

const hlines = {
  id: "hlines",
  afterDraw(chart) {
    const lines = chart.options.plugins?.hlines?.lines || [];
    const { ctx, chartArea, scales } = chart;
    if (!chartArea) return;
    for (const line of lines) {
      const y = scales.y.getPixelForValue(line.y);
      if (y < chartArea.top || y > chartArea.bottom) continue;
      ctx.save();
      ctx.strokeStyle = line.color;
      ctx.setLineDash(line.dash || [4, 4]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(chartArea.left, y);
      ctx.lineTo(chartArea.right, y);
      ctx.stroke();
      if (line.label) {
        ctx.fillStyle = line.color;
        ctx.font = "11px JetBrains Mono, monospace";
        ctx.textAlign = "right";
        ctx.fillText(line.label, chartArea.right - 4, y - 4);
      }
      ctx.restore();
    }
  },
};

const errorBars = {
  id: "errorBars",
  afterDatasetsDraw(chart) {
    const { ctx, chartArea } = chart;
    if (!chartArea) return;
    chart.data.datasets.forEach((dataset, i) => {
      const meta = chart.getDatasetMeta(i);
      if (meta.hidden) return;
      meta.data.forEach((point, j) => {
        const raw = dataset.data[j];
        if (raw == null || raw.yMin == null || raw.yMax == null) return;
        const y1 = chart.scales.y.getPixelForValue(raw.yMin);
        const y2 = chart.scales.y.getPixelForValue(raw.yMax);
        const x = point.x;
        const top = Math.min(y1, y2);
        ctx.save();
        ctx.fillStyle = withAlpha(dataset.borderColor, 0.15);
        ctx.fillRect(x - 3, top, 6, Math.abs(y2 - y1));
        ctx.strokeStyle = dataset.borderColor;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y1);
        ctx.lineTo(x, y2);
        ctx.moveTo(x - 4, y1);
        ctx.lineTo(x + 4, y1);
        ctx.moveTo(x - 4, y2);
        ctx.lineTo(x + 4, y2);
        ctx.stroke();
        ctx.restore();
      });
    });
  },
};

const plyline = {
  id: "plyline",
  afterDraw(chart) {
    if (!cursor.ply || !chart.scales?.x) return;
    const x = chart.scales.x.getPixelForValue(cursor.ply);
    const { chartArea, ctx } = chart;
    if (!chartArea || x < chartArea.left || x > chartArea.right) return;
    ctx.save();
    ctx.strokeStyle = "rgba(236,231,214,.85)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, chartArea.top);
    ctx.lineTo(x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

function chartDefaults() {
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#1c1f18",
        borderColor: "#34392c",
        borderWidth: 1,
        titleColor: "#ece7d6",
        bodyColor: "#ece7d6",
        padding: 10,
      },
    },
    scales: {
      x: {
        type: "linear",
        grid: { color: "transparent" },
        ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 8 },
      },
      y: { grid: { color: "#2c3126" }, ticks: {} },
    },
  };
}

function baseOptions() {
  const options = chartDefaults();
  options.plugins.hlines = { lines: [] };
  return options;
}

function runs() {
  return state.index.sprt || [];
}

function passesFilter(run) {
  if (state.filter === "samples") return !!run.fixture;
  if (run.fixture) return false;
  if (state.filter === "pass") return run.status === "pass";
  if (state.filter === "fail") return run.status === "fail";
  if (state.filter === "undecided") return run.status !== "pass" && run.status !== "fail";
  return true;
}

function passesQuery(run) {
  const q = state.query.trim().toLowerCase();
  if (!q) return true;
  const hay = [run.title, run.model, run.idea, run.date, run.result, run.candidate, run.baseline, run.kind]
    .filter(Boolean)
    .join("\n")
    .toLowerCase();
  return hay.includes(q);
}

function sortValue(run) {
  if (state.sortKey === "date") return run.date || "";
  if (state.sortKey === "title") return (run.title || "").toLowerCase();
  if (state.sortKey === "games") return run.games;
  if (state.sortKey === "elo") return run.elo;
  if (state.sortKey === "llr") return run.llr;
  return run.status || "";
}

function sorted(list) {
  const dir = state.sortDir;
  return list.slice().sort((a, b) => {
    const ka = sortValue(a);
    const kb = sortValue(b);
    const emptyA = ka == null || ka === "";
    const emptyB = kb == null || kb === "";
    if (emptyA && emptyB) return 0;
    if (emptyA) return 1;
    if (emptyB) return -1;
    if (ka < kb) return -1 * dir;
    if (ka > kb) return 1 * dir;
    return 0;
  });
}

function visibleRuns() {
  return sorted(runs().filter((run) => passesFilter(run) && passesQuery(run)));
}

function countWhere(pred) {
  return runs().filter(pred).length;
}

function stat(label, value) {
  return el("div", { class: "stat" }, [
    el("p", { class: "k" }, [label]),
    el("p", { class: "v" }, [value]),
  ]);
}

function pills(run) {
  const wrap = el("span", {});
  if (run.fixture) wrap.append(el("span", { class: "pill fixture" }, ["Fixture"]));
  wrap.append(el("span", { class: "pill " + (run.status || "other") }, [STATUS[run.status] || run.status || "Other"]));
  return wrap;
}

function gamesCell(run) {
  const wrap = el("div", { class: "num" });
  if (run.games == null) {
    wrap.append("—");
    return wrap;
  }
  if (run.target_games) {
    wrap.append(`${fmtInt(run.games)} / ${fmtInt(run.target_games)}`);
    const pct = Math.max(0, Math.min(100, (100 * run.games) / run.target_games));
    const meter = el("div", { class: "meter", title: "Games played against the recorded cap" });
    const bar = el("i");
    bar.style.width = pct + "%";
    meter.append(bar);
    wrap.append(meter);
  } else {
    wrap.append(fmtInt(run.games));
  }
  return wrap;
}

function wdl(run) {
  if (run.wins == null || run.draws == null || run.losses == null) return "—";
  return `${fmtInt(run.wins)} / ${fmtInt(run.draws)} / ${fmtInt(run.losses)}`;
}

function renderSprt(root) {
  const recorded = runs().filter((run) => !run.fixture);
  const intro = el("p", { class: "lede" }, [
    `${recorded.length} rows from the benchmark log. W/D/L and a curve are added only when a saved fastchess log matches the row. Empty cells were not in the source. `,
  ]);
  intro.append(el("a", { href: "#/sprt/fixture-sample-sprt" }, ["Open the sample trajectory"]));
  intro.append(". It is a fixture, not a ChessSI test.");
  root.append(intro);

  const filters = el("div", { class: "filters" });
  const choices = [
    ["all", `All ${countWhere((r) => !r.fixture)}`],
    ["pass", `H1 ${countWhere((r) => !r.fixture && r.status === "pass")}`],
    ["fail", `H0 ${countWhere((r) => !r.fixture && r.status === "fail")}`],
    ["undecided", `Undecided ${countWhere((r) => !r.fixture && r.status !== "pass" && r.status !== "fail")}`],
    ["samples", `Sample ${countWhere((r) => r.fixture)}`],
  ];
  for (const [id, label] of choices) {
    const button = el("button", {
      type: "button",
      class: state.filter === id ? "on" : "",
      "aria-pressed": state.filter === id ? "true" : "false",
    }, [label]);
    button.addEventListener("click", () => {
      state.filter = id;
      render();
    });
    filters.append(button);
  }
  const search = el("input", {
    id: "q",
    type: "search",
    placeholder: "Filter by patch, model, date",
    value: state.query,
  });
  search.addEventListener("input", () => {
    state.query = search.value;
    render();
  });
  root.append(el("div", { class: "toolbar" }, [filters, search]));

  const selected = state.sprtId && runs().find((run) => run.id === state.sprtId);
  const layout = el("div", { class: "sprt-layout" + (selected ? " has-detail" : "") });
  if (state.sprtId && !selected) {
    root.append(el("p", { class: "note" }, ["That run is not in the current data."]));
  } else if (selected) {
    layout.append(renderDetail(selected));
  }

  const list = visibleRuns();
  const showWdl = list.some((run) => run.wins != null);
  const tableBlock = el("div", { class: "sprt-table" });
  tableBlock.append(el("p", { class: "note" }, [`${list.length} shown`]));

  const headCells = [
    th("Status", null, "col-status"),
    th("Date", "date", "col-date"),
    th("Patch", "title"),
    th("Games", "games", "col-games"),
  ];
  if (showWdl) headCells.push(th("W / D / L", null, "col-wdl"));
  headCells.push(th("Elo", "elo", "col-elo"), th("LLR", "llr", "col-llr"));
  const head = el("tr", {}, headCells);
  const body = el("tbody");
  for (const run of list) {
    const title = el("div", { class: "title" }, [
      el("strong", {}, [run.title || "Untitled"]),
      el("span", { title: [run.model, run.kind].filter(Boolean).join(" · ") }, [[run.model, run.kind].filter(Boolean).join(" · ")]),
    ]);
    const elo = el("div", { class: "num" }, [eloLabel(run)]);
    if (run.elo_is_prescreen) elo.append(el("span", { class: "tag" }, ["pre-screen"]));
    const cells = [
      el("td", { class: "col-status" }, [pills(run)]),
      el("td", { class: "date col-date" }, [run.fixture ? "sample" : run.date || "—"]),
      el("td", {}, [title]),
      el("td", { class: "col-games" }, [gamesCell(run)]),
    ];
    if (showWdl) {
      cells.push(el("td", { class: "num col-wdl", title: run.wins == null ? "W/D/L was not in the source" : "Wins / draws / losses for the candidate" }, [wdl(run)]));
    }
    cells.push(el("td", { class: "col-elo" }, [elo]), el("td", { class: "col-llr" }, [llrTrack(run)]));
    const rowClass = [run.id === state.sprtId ? "selected" : "", run.status || ""].filter(Boolean).join(" ");
    const row = el("tr", { "data-id": run.id, tabindex: "0", class: rowClass }, cells);
    row.addEventListener("click", () => {
      location.hash = "#/sprt/" + run.id;
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        location.hash = "#/sprt/" + run.id;
      }
    });
    body.append(row);
  }
  tableBlock.append(el("div", { class: "table-wrap" }, [el("table", { class: "rows" }, [el("thead", {}, [head]), body])]));
  layout.append(tableBlock);
  root.append(layout);
}

function th(label, key, className) {
  const cell = el("th", className ? { class: className } : {});
  if (!key) {
    cell.append(label);
    return cell;
  }
  const mark = state.sortKey === key ? (state.sortDir < 0 ? " ↓" : " ↑") : "";
  const button = el("button", { type: "button" }, [label + mark]);
  button.addEventListener("click", () => {
    if (state.sortKey === key) state.sortDir *= -1;
    else {
      state.sortKey = key;
      state.sortDir = key === "title" ? 1 : -1;
    }
    render();
  });
  cell.append(button);
  return cell;
}

function renderDetail(run) {
  const box = el("section", { class: "detail" });
  if (run.fixture) {
    box.append(el("p", { class: "banner" }, [
      "Fixture. These numbers were written so the charts have a curve to draw. They are not a ChessSI test.",
    ]));
  }
  box.append(el("div", { class: "detail-head" }, [
    el("h2", {}, [run.title || "Run"]),
    pills(run),
  ]));
  const meta = [run.fixture ? "sample" : run.date, run.model, run.kind, run.result].filter(Boolean).join(" · ");
  box.append(el("p", { class: "meta" }, [meta]));

  const facts = el("div", { class: "stats-row" });
  const gamesValue = run.target_games ? `${fmtInt(run.games)} / ${fmtInt(run.target_games)}` : fmtInt(run.games);
  facts.append(stat("Games", gamesValue));
  facts.append(stat("W / D / L", wdl(run)));
  facts.append(stat(run.elo_is_prescreen ? "Elo, pre-screen" : "Elo", eloLabel(run)));
  if (run.nelo != null) facts.append(stat("nElo", fmtElo(run.nelo, run.nelo_error)));
  const scale = llrScale(run);
  facts.append(stat("LLR", run.llr == null ? "—" : fmtLlr(run.llr)));
  facts.append(stat(
    "LLR bounds",
    `${fmtLlr(scale.lo)} / ${fmtLlr(scale.hi)}${scale.assumed ? " (usual α=β=0.05)" : ""}`,
  ));
  const bounds = run.elo0 == null ? "not recorded" : `[${trimNum(run.elo0)}, ${trimNum(run.elo1)}]`;
  facts.append(stat("Elo bounds", bounds));
  if (run.pentanomial) facts.append(stat("Pentanomial", run.pentanomial.join(" · ")));
  box.append(facts);

  const points = run.trajectory || [];
  if (points.length) {
    const chartsRow = el("div", { class: "charts" });
    chartsRow.append(lineCard("LLR over games", (canvas) => trajectoryChart(canvas, run, "llr")));
    chartsRow.append(lineCard("Elo over games", (canvas) => trajectoryChart(canvas, run, "elo")));
    box.append(chartsRow);
    const caption = points.length === 1
      ? "Only the final fastchess snapshot was saved, so this is a point rather than a curve."
      : `${points.length} fastchess snapshots. Straight segments join recorded blocks and do not add results between them.`;
    const extra = run.llr != null && scale.assumed
      ? " The ±2.94 lines are the usual α = β = 0.05 decision bounds; this row did not record its own."
      : "";
    box.append(el("p", { class: "note" }, [caption + extra]));
  } else {
    box.append(el("p", { class: "note" }, [
      "No fastchess snapshot was found for this row, so there is no LLR or Elo curve. The figures above are what the benchmark log recorded.",
    ]));
  }

  if (run.idea) box.append(el("p", { class: "idea" }, [run.idea]));
  if (run.prescreen) box.append(el("p", { class: "note" }, ["Pre-screen: " + run.prescreen]));
  if (run.settings) box.append(el("p", { class: "note" }, [run.settings]));
  if (run.candidate) {
    box.append(el("p", { class: "note" }, [`${run.candidate} vs ${run.baseline}`]));
  }
  if (run.sources?.length) {
    box.append(el("ul", { class: "sources" }, run.sources.map((source) => el("li", {}, [source]))));
  }
  return box;
}

function lineCard(title, build) {
  const canvas = el("canvas", { "aria-label": title });
  const card = el("div", { class: "chart-card" }, [el("h3", {}, [title]), el("div", { class: "chart-box" }, [canvas])]);
  queueMicrotask(() => build(canvas));
  return card;
}

function trajectoryChart(canvas, run, which) {
  const points = run.trajectory;
  const options = baseOptions();
  options.plugins.legend.display = false;
  let data;
  let lines;
  const scale = llrScale(run);
  let color = "#cfc6ad";
  if (which === "llr") {
    data = points.map((point) => ({ x: point.games, y: point.llr }));
    const ys = points.map((point) => point.llr).concat([scale.lo, scale.hi, 0]);
    options.scales.y.min = niceLimit(Math.min(...ys), -1);
    options.scales.y.max = niceLimit(Math.max(...ys), 1);
    lines = [
      { y: scale.hi, color: "#8fbf78", label: `H1 ${fmtLlr(scale.hi)}` },
      { y: scale.lo, color: "#e07a6a", label: `H0 ${fmtLlr(scale.lo)}` },
      { y: 0, color: "#9a9584", dash: [2, 3], label: "" },
    ];
    const last = points[points.length - 1];
    if (last && last.llr != null) {
      if (Math.abs(last.llr - scale.hi) <= 0.3) color = "#8fbf78";
      else if (Math.abs(last.llr - scale.lo) <= 0.3) color = "#e07a6a";
    }
    canvas.setAttribute("aria-label", `LLR ${fmtLlr(last.llr)} after ${fmtInt(last.games)} games, bounds ${fmtLlr(scale.lo)} to ${fmtLlr(scale.hi)}`);
  } else {
    data = points.map((point) => ({
      x: point.games,
      y: point.elo,
      yMin: point.elo_error == null ? null : point.elo - point.elo_error,
      yMax: point.elo_error == null ? null : point.elo + point.elo_error,
    }));
    const ys = data.flatMap((point) => [point.yMin ?? point.y, point.yMax ?? point.y, 0]);
    options.scales.y.min = niceLimit(Math.min(...ys), -1);
    options.scales.y.max = niceLimit(Math.max(...ys), 1);
    lines = [{ y: 0, color: "#9a9584", dash: [2, 3], label: "0" }];
    const last = points[points.length - 1];
    canvas.setAttribute("aria-label", `Elo ${fmtElo(last.elo, last.elo_error)} after ${fmtInt(last.games)} games`);
  }
  options.plugins.hlines.lines = lines;
  const xs = data.map((point) => point.x);
  const padded = Math.max(...xs) * 1.08;
  const magnitude = 10 ** Math.floor(Math.log10(padded));
  const step = magnitude / 2;
  options.scales.x.min = 0;
  options.scales.x.max = Math.ceil(padded / step) * step;
  options.scales.x.title = { display: true, text: "games" };
  options.plugins.tooltip.callbacks = {
    title: (items) => fmtInt(items[0].raw.x) + " games",
    label: (item) => (which === "llr"
      ? "LLR " + fmtLlr(item.raw.y)
      : "Elo " + fmtElo(item.raw.y, item.raw.yMax != null ? item.raw.yMax - item.raw.y : null)),
  };
  mountChart(canvas, {
    type: "line",
    data: {
      datasets: [{
        data,
        borderColor: color,
        backgroundColor: color,
        tension: 0,
        pointRadius: points.length > 30 ? 0 : 3,
        pointHoverRadius: 5,
        borderWidth: 2,
      }],
    },
    options,
    plugins: [hlines, errorBars],
  });
}

function renderElo(root) {
  const ratings = (state.index.ratings || []).filter((row) => !row.fixture && row.date && row.rating != null);
  root.append(el("p", { class: "lede" }, [
    "Measured gauntlet ratings from the README. Hover a point for the build. The chips under the chart are self-play SPRT results, not ratings, and they are not added onto the curve.",
  ]));
  if ((state.index.ratings || []).some((row) => row.fixture)) {
    root.append(el("p", { class: "note" }, [
      "A sample rating.txt is loaded with the fixtures and is kept off this chart.",
    ]));
  }

  const heroes = el("div", { class: "heroes" });
  for (const protocol of ["10+0.1", "CCRL-style"]) {
    const rows = ratings.filter((row) => row.protocol === protocol);
    if (!rows.length) continue;
    const latest = rows.reduce((best, row) => (row.date >= best.date ? row : best));
    const when = el("p", { class: "d" });
    const whenBits = [latest.date, latest.games_text].filter(Boolean).join(" · ");
    if (whenBits) when.append(whenBits);
    if (latest.commit) {
      if (whenBits) when.append(" · ");
      when.append(commitLink(latest.commit));
    }
    heroes.append(el("article", { class: "hero" }, [
      el("p", { class: "k" + (protocol === "CCRL-style" ? " ccrl" : "") }, [protocol]),
      el("p", { class: "n" }, [String(Math.round(latest.rating)), el("span", {}, [" ± " + Math.round(latest.error)])]),
      el("p", { class: "d blurb" }, [ratingLabel(latest)]),
      when,
    ]));
  }
  root.append(heroes);

  const canvas = el("canvas");
  const card = el("div", { class: "chart-card" }, [
    el("h3", {}, ["Rating over time"]),
    el("div", { class: "chart-box tall" }, [canvas]),
  ]);
  root.append(card);
  root.append(el("p", { class: "note" }, [
    "Through 2026-10-31 the README’s gauntlets were at 10+0.1 against Stash. The later points are the longer CCRL-style conditions, drawn as their own series so the two are not read as one scale.",
  ]));
  const offScale = ratings.filter((row) => row.rating < 3000);
  for (const row of offScale) {
    const label = /PeSTO/i.test(row.name || "") ? "Classical / PeSTO" : ratingLabel(row);
    root.append(el("p", { class: "note" }, [
      `${label}, ${row.date}: ${Math.round(row.rating)} ± ${Math.round(row.error)}, off scale`,
    ]));
  }

  const nets = state.index.networks || [];
  if (nets.length) {
    const section = el("section", { class: "panel", style: "margin-top:14px" });
    section.append(el("h3", {}, ["Passed network SPRTs"]));
    section.append(el("p", { class: "note" }, [
      "Each figure is that test’s Elo against the baseline named in the log.",
    ]));
    const chips = el("div", { class: "chips" });
    for (const net of nets) {
      const chip = el("a", { class: "chip", href: "#/sprt/" + net.id, title: net.title || "" }, [
        net.name,
        el("b", {}, [fmtElo(net.elo, null)]),
      ]);
      chips.append(chip);
    }
    section.append(chips);
    root.append(section);
  }

  const table = el("table");
  table.append(el("thead", {}, [el("tr", {}, ["Date", "Build", "Protocol", "Rating", "Games"].map((label) => el("th", {}, [label])))]));
  const body = el("tbody");
  for (const row of ratings) {
    const build = el("td");
    build.append(ratingLabel(row));
    if (row.commit) {
      build.append(" ");
      build.append(commitLink(row.commit));
    }
    body.append(el("tr", {}, [
      el("td", { class: "date" }, [row.date]),
      build,
      el("td", {}, [row.protocol || "—"]),
      el("td", { class: "num" }, [fmtElo(row.rating, row.error).replace("+", "")]),
      el("td", { class: "num" }, [row.games_text || fmtInt(row.games)]),
    ]));
  }
  table.append(body);
  root.append(el("div", { class: "table-wrap", style: "margin-top:14px" }, [table]));

  const undated = (state.index.ratings || []).filter((row) => !row.fixture && !row.date);
  if (undated.length) {
    const section = el("section", { style: "margin-top:16px" });
    section.append(el("h3", {}, ["Gauntlet files without a date"]));
    section.append(el("p", { class: "note" }, ["These stay off the curve because the file did not record when the match was played."]));
    for (const row of undated) {
      const line = `${row.name}: ${Math.round(row.rating)} ± ${Math.round(row.error)}`;
      const extra = [row.protocol, row.games != null ? fmtInt(row.games) + " games" : null].filter(Boolean).join(" · ");
      const meta = el("p", { class: "meta" }, [extra ? `${line} · ${extra}` : line]);
      if (row.commit) {
        meta.append(" · ");
        meta.append(commitLink(row.commit));
      }
      section.append(meta);
      section.append(el("p", { class: "sources" }, [row.source]));
    }
    root.append(section);
  }

  queueMicrotask(() => ratingChart(canvas, ratings));
}

function ratingChart(canvas, ratings) {
  const seen = {};
  const points = ratings.map((row) => {
    const n = seen[row.date] || 0;
    seen[row.date] = n + 1;
    return { ...row, x: dayNum(row.date) + n * 0.45, y: row.rating, yMin: row.rating - row.error, yMax: row.rating + row.error };
  });
  const options = baseOptions();
  options.plugins.legend.display = true;
  options.plugins.legend.labels = { boxWidth: 10, boxHeight: 10 };
  options.interaction = { mode: "nearest", intersect: false };
  const plotted = points.filter((point) => point.rating >= 3000);
  const scalePoints = plotted.length ? plotted : points;
  const base = 3000;
  const xs = scalePoints.map((point) => point.x);
  options.scales.y.min = base + niceLimit(Math.min(...scalePoints.map((point) => point.yMin - base)), -1);
  options.scales.y.max = base + niceLimit(Math.max(...scalePoints.map((point) => point.yMax - base)), 1);
  options.scales.x.min = Math.min(...xs) - 0.8;
  options.scales.x.max = Math.max(...xs) + 0.8;
  options.scales.x.ticks.callback = (value) => formatDay(value);
  const latest = scalePoints.reduce((best, point) => (point.date >= best.date ? point : best));
  canvas.setAttribute("aria-label", `${Math.round(latest.rating)} ± ${Math.round(latest.error)} on ${latest.date}`);
  options.plugins.tooltip.callbacks = {
    title: (items) => items[0].raw.date,
    label: (item) => {
      const row = item.raw;
      const lines = [ratingLabel(row), `${Math.round(row.rating)} ± ${Math.round(row.error)}`];
      if (row.net) lines.push(row.net);
      if (row.commit) lines.push(String(row.commit).slice(0, 8));
      if (row.games_text) lines.push(row.games_text);
      if (row.protocol) lines.push(row.protocol);
      if (row.protocol_note) lines.push(row.protocol_note);
      return lines;
    },
  };
  const series = [
    ["10+0.1", "#d7d2c6"],
    ["CCRL-style", "#8fb8c9"],
  ];
  const datasets = series.map(([protocol, color]) => ({
    label: protocol,
    data: plotted.filter((point) => point.protocol === protocol).sort((a, b) => a.x - b.x),
    borderColor: color,
    backgroundColor: color,
    tension: 0,
    pointRadius: 5,
    pointHoverRadius: 7,
    borderWidth: 2,
  })).filter((dataset) => dataset.data.length);
  mountChart(canvas, {
    type: "line",
    data: { datasets },
    options,
    plugins: [errorBars],
  });
}

function defaultGame() {
  const games = state.index.games || [];
  return (games.find((game) => game.has_eval) || games[0] || {}).id || null;
}

function renderGames(root) {
  const games = state.index.games || [];
  root.append(el("p", { class: "lede" }, [
    "Replay a PGN from a self-play or SPRT file. Eval comments become the bar and the graph. A game without them leaves both blank.",
  ]));
  for (const notice of state.index.notices || []) {
    root.append(el("p", { class: "note" }, [
      `${notice.source}: showing ${notice.kept} of ${notice.kept + notice.omitted} games.`,
    ]));
  }
  if (!games.length) {
    root.append(el("p", { class: "note" }, ["No PGNs were found. Pass one with python3 dashboard/ingest.py --pgn path.pgn."]));
    return;
  }

  const list = el("div", { class: "gamelist" });
  for (const summary of games) {
    const card = el("button", { type: "button", class: "gcard" + (summary.id === state.gameId ? " on" : "") });
    card.append(el("strong", {}, [summary.event || summary.id]));
    const bits = [summary.result, summary.has_eval ? "evals in comments" : "no evals", summary.fixture ? "fixture" : null]
      .filter(Boolean)
      .join(" · ");
    card.append(el("span", {}, [bits]));
    if (summary.opening) card.append(el("span", {}, [summary.opening]));
    card.addEventListener("click", () => {
      location.hash = "#/games/" + summary.id;
    });
    list.append(card);
  }

  const main = el("div");
  if (!state.game) {
    main.append(el("p", { class: "note" }, ["That game is not in the current data."]));
  } else {
    main.append(renderBoard());
  }
  root.append(el("div", { class: "replay" }, [list, main]));
}

function renderBoard() {
  const game = state.game;
  const wrap = el("div");
  if (game.fixture) {
    wrap.append(el("p", { class: "banner" }, [
      game.annotator || "Sample game, not a ChessSI match.",
    ]));
  }
  const head = el("div", { class: "replay-head" });
  head.append(el("div", {}, [
    el("p", { class: "event" }, [game.event || "Game"]),
    el("p", { class: "names" }, [`${game.white} vs ${game.black} · ${game.result || "*"}`]),
  ]));
  head.append(el("p", { class: "live-eval", "aria-live": "polite" }));
  wrap.append(head);

  const controls = el("div", { class: "controls" });
  controls.append(el("button", { type: "button", "data-go": "0" }, ["Start"]));
  controls.append(el("button", { type: "button", "data-step": "-1" }, ["←"]));
  controls.append(el("button", { type: "button", "data-step": "1" }, ["→"]));
  controls.append(el("button", { type: "button", "data-go": "end" }, ["End"]));
  controls.append(el("span", { class: "ply-label" }));
  controls.append(el("span", { class: "hint" }, ["Arrow keys, Home, End"]));
  wrap.append(controls);

  const board = el("div", { class: "board" });
  for (let rank = 8; rank >= 1; rank--) {
    board.append(el("span", { class: "coord" }, [String(rank)]));
    for (let file = 0; file < 8; file++) board.append(el("div", { class: "sq" }));
  }
  board.append(el("span", { class: "coord" }, [""]));
  for (const file of "abcdefgh") board.append(el("span", { class: "coord file" }, [file]));

  const bar = el("div", { class: "ebar", "aria-label": "Evaluation" }, [
    el("i", { class: "fill" }),
    el("span", { class: "mid" }),
  ]);
  const moves = el("ol", { class: "movelist" });
  moves.append(el("li", { "data-ply": "0" }, ["Start"]));
  for (const move of game.moves) {
    const label = move.ply % 2 === 1 ? `${(move.ply + 1) / 2}. ${move.san}` : `${Math.ceil(move.ply / 2)}... ${move.san}`;
    const item = el("li", { "data-ply": String(move.ply) }, [el("span", {}, [label]), el("span", { class: "mv-eval" })]);
    item.addEventListener("click", () => showPly(move.ply));
    moves.append(item);
  }
  moves.firstChild.addEventListener("click", () => showPly(0));
  wrap.append(el("div", { class: "stage" }, [board, el("div", { class: "bar-col" }, [bar]), moves]));

  const graph = el("div", { class: "graph-card chart-card" });
  graph.append(el("h3", {}, ["Evaluation across the game"]));
  if (!game.has_eval) {
    graph.append(el("div", { class: "empty-graph" }, ["No engine evals in this PGN."]));
  } else {
    const canvas = el("canvas");
    graph.append(el("div", { class: "chart-box short" }, [canvas]));
    if (game.moves.some((move) => move.mate != null)) {
      graph.append(el("p", { class: "note" }, ["Mates are drawn at the edge of the ±5 pawn scale. The tooltip has the mate distance."]));
    }
    queueMicrotask(() => {
      evalChart = evalGraph(canvas, game);
    });
  }
  wrap.append(graph);
  queueMicrotask(() => showPly(cursor.ply));
  return wrap;
}

function decodeFen(fen) {
  const cells = [];
  for (const row of fen.split(" ")[0].split("/")) {
    for (const ch of row) {
      if (/\d/.test(ch)) {
        for (let i = 0; i < Number(ch); i++) cells.push(null);
      } else cells.push(ch);
    }
  }
  return cells;
}

function showPly(n) {
  const game = state.game;
  if (!game) return;
  cursor.ply = Math.max(0, Math.min(game.moves.length, n));
  const board = document.querySelector(".board");
  const bar = document.querySelector(".ebar");
  const readout = document.querySelector(".live-eval");
  const label = document.querySelector(".ply-label");
  if (!board || !bar || !readout) return;

  const fen = cursor.ply === 0 ? game.start_fen : game.moves[cursor.ply - 1].fen;
  const cells = decodeFen(fen);
  const last = cursor.ply > 0 ? game.moves[cursor.ply - 1] : null;
  const squares = board.querySelectorAll(".sq");
  squares.forEach((square, index) => {
    const file = index % 8;
    const rank = 8 - Math.floor(index / 8);
    const name = "abcdefgh"[file] + rank;
    const piece = cells[index];
    const dark = (file + rank) % 2 === 1;
    square.className = "sq " + (dark ? "dark" : "light");
    if (last && (name === last.from || name === last.to)) square.classList.add("on");
    square.textContent = "";
    square.style.backgroundImage = "";
    if (piece) {
      const side = piece === piece.toUpperCase() ? "w" : "b";
      const kind = piece.toLowerCase();
      square.classList.add(side);
      square.style.backgroundImage = `url("vendor/pieces/${side}${kind.toUpperCase()}.svg")`;
      square.setAttribute("aria-label", `${name} ${side === "w" ? "white" : "black"} ${PIECE[kind]}`);
    } else {
      square.setAttribute("aria-label", name);
    }
  });

  if (label) label.textContent = plyText(game);

  const info = evalAt(game);
  bar.classList.toggle("unavailable", info.kind === "unavailable");
  readout.classList.toggle("missing", info.kind === "unavailable" || info.kind === "missing" || info.kind === "start");
  const fill = bar.querySelector(".fill");
  let fraction = 0.5;
  if (info.kind === "cp") {
    const cp = Math.max(-500, Math.min(500, info.cp));
    fraction = 1 / (1 + 10 ** (-cp / 250));
  } else if (info.kind === "mate") fraction = info.mate > 0 ? 1 : 0;
  fill.style.height = info.kind === "unavailable" || info.kind === "missing" || info.kind === "start" ? "0" : (fraction * 100) + "%";
  if (info.kind === "unavailable") {
    readout.textContent = "Eval unavailable";
    bar.setAttribute("aria-label", "Eval unavailable");
  } else if (info.kind === "start") {
    readout.textContent = "—";
    readout.append(el("small", {}, ["no eval yet"]));
    bar.setAttribute("aria-label", "No eval yet");
  } else if (info.kind === "missing") {
    readout.textContent = "—";
    readout.append(el("small", {}, ["no eval on this move"]));
    bar.setAttribute("aria-label", "No eval on this move");
  } else if (info.kind === "mate") {
    const text = (info.mate > 0 ? "M" : "-M") + Math.abs(info.mate);
    readout.textContent = text;
    if (info.depth) readout.append(el("small", {}, ["depth " + info.depth]));
    bar.setAttribute("aria-label", text);
  } else {
    readout.textContent = fmtCp(info.cp);
    if (info.depth) readout.append(el("small", {}, ["depth " + info.depth]));
    bar.setAttribute("aria-label", fmtCp(info.cp) + " pawns for White");
  }

  document.querySelectorAll(".movelist li").forEach((item) => {
    const on = Number(item.dataset.ply) === cursor.ply;
    item.classList.toggle("on", on);
    if (on) item.scrollIntoView({ block: "nearest" });
  });
  game.moves.forEach((move, index) => {
    const slot = document.querySelectorAll(".mv-eval")[index];
    if (!slot) return;
    if (!game.has_eval) slot.textContent = "";
    else if (move.mate != null) slot.textContent = (move.mate > 0 ? "M" : "-M") + Math.abs(move.mate);
    else if (move.eval_cp == null) slot.textContent = "";
    else slot.textContent = fmtCp(move.eval_cp);
  });

  if (evalChart) {
    const chart = evalChart;
    requestAnimationFrame(() => {
      if (evalChart === chart) chart.update("none");
    });
  }
}

function plyText(game) {
  if (cursor.ply === 0) return "Start position";
  const move = game.moves[cursor.ply - 1];
  const n = Math.ceil(move.ply / 2);
  return move.ply % 2 === 1 ? `${n}. ${move.san}` : `${n}... ${move.san}`;
}

function evalAt(game) {
  if (!game.has_eval) return { kind: "unavailable" };
  if (cursor.ply === 0) return { kind: "start" };
  const move = game.moves[cursor.ply - 1];
  if (move.mate != null) return { kind: "mate", mate: move.mate, depth: move.depth };
  if (move.eval_cp == null) return { kind: "missing" };
  return { kind: "cp", cp: move.eval_cp, depth: move.depth };
}

function evalGraph(canvas, game) {
  const data = game.moves.map((move) => {
    let y = null;
    if (move.mate != null) y = Math.sign(move.mate) * 500;
    else if (move.eval_cp != null) y = Math.max(-500, Math.min(500, move.eval_cp));
    return { x: move.ply, y, mate: move.mate, eval_cp: move.eval_cp, san: move.san };
  });
  const options = baseOptions();
  options.scales.y.min = -500;
  options.scales.y.max = 500;
  const xs = data.map((point) => point.x);
  options.scales.x.min = 0;
  options.scales.x.max = Math.max(...xs);
  const last = data[data.length - 1];
  const end = last.mate != null
    ? `${last.mate > 0 ? "White" : "Black"} mates in ${Math.abs(last.mate)}`
    : (last.eval_cp == null ? "no eval" : fmtCp(last.eval_cp));
  canvas.setAttribute("aria-label", `Evaluation ${end} at ply ${last.x}, scale -5 to +5 pawns`);
  options.scales.y.ticks = options.scales.y.ticks || {};
  options.scales.y.ticks.callback = (value) => (value / 100).toFixed(1);
  options.scales.x.title = { display: true, text: "ply" };
  options.scales.y.title = { display: true, text: "pawns, White" };
  options.plugins.tooltip.callbacks = {
    title: (items) => {
      const raw = items[0].raw;
      return `ply ${raw.x} · ${raw.san}`;
    },
    label: (item) => {
      const raw = item.raw;
      if (raw.mate != null) {
        const who = raw.mate > 0 ? "White" : "Black";
        return `${who} mates in ${Math.abs(raw.mate)}`;
      }
      if (raw.eval_cp == null) return "no eval";
      return fmtCp(raw.eval_cp);
    },
  };
  options.onClick = (event, _elements, chart) => {
    const hits = chart.getElementsAtEventForMode(event, "index", { intersect: false }, false);
    if (hits.length) showPly(data[hits[0].index].x);
  };
  return mountChart(canvas, {
    type: "line",
    data: {
      datasets: [{
        data,
        borderColor: "#cfc6ad",
        backgroundColor: "#cfc6ad",
        tension: 0,
        spanGaps: false,
        borderWidth: 2,
        pointRadius: (ctx) => (ctx.raw && ctx.raw.x === cursor.ply ? 6 : 3),
        pointHoverRadius: 6,
      }],
    },
    options,
    plugins: [plyline],
  });
}

function renderHeader() {
  const summary = state.index.summary || {};
  const stats = document.querySelector("#stats");
  stats.textContent = `${summary.sprt_recorded || 0} logged tests · ${summary.passed || 0} passed · ${summary.failed || 0} failed · ${summary.undecided || 0} undecided`;
  document.querySelectorAll(".views a").forEach((link) => {
    const on = link.dataset.view === state.view;
    link.classList.toggle("on", on);
    if (on) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  const foot = document.querySelector("#foot");
  foot.textContent = `Data built ${state.index.generated || ""}. ${state.index.note || ""}`;
}

function render() {
  const active = document.activeElement;
  const caret = active && active.id === "q" ? [active.selectionStart, active.selectionEnd] : null;
  dropCharts();
  renderHeader();
  const root = document.querySelector("#app");
  root.replaceChildren();
  if (state.view === "elo") renderElo(root);
  else if (state.view === "games") renderGames(root);
  else renderSprt(root);
  if (caret) {
    const box = document.querySelector("#q");
    if (box) {
      box.focus();
      box.setSelectionRange(caret[0], caret[1]);
    }
  }
  if (state.view === "sprt" && state.sprtId && state.sprtId !== scrolledFor) {
    document.querySelector(".detail")?.scrollIntoView({ block: "nearest" });
    scrolledFor = state.sprtId;
  }
  if (!state.sprtId) scrolledFor = null;
}

async function loadGame(id) {
  const token = ++loadToken;
  state.gameId = id;
  cursor.ply = 0;
  try {
    const response = await fetch("data/games/" + encodeURIComponent(id) + ".json");
    state.game = response.ok ? await response.json() : null;
  } catch (error) {
    state.game = null;
  }
  if (token !== loadToken) return;
  render();
}

function syncHash() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const next = parts[0] || "sprt";
  state.view = ["sprt", "elo", "games"].includes(next) ? next : "sprt";
  if (state.view === "sprt") state.sprtId = parts[1] || null;
  if (state.view === "games") {
    const id = parts[1] || state.gameId || defaultGame();
    if (!id) {
      state.game = null;
      render();
      return;
    }
    if (id !== state.gameId || !state.game) {
      loadGame(id);
      return;
    }
  }
  render();
}

document.addEventListener("keydown", (event) => {
  if (event.target.closest("input, textarea")) return;
  if (state.view !== "games" || !state.game) return;
  if (event.key === "ArrowRight") {
    event.preventDefault();
    showPly(cursor.ply + 1);
  } else if (event.key === "ArrowLeft") {
    event.preventDefault();
    showPly(cursor.ply - 1);
  } else if (event.key === "Home") {
    event.preventDefault();
    showPly(0);
  } else if (event.key === "End") {
    event.preventDefault();
    showPly(state.game.moves.length);
  }
});

document.addEventListener("click", (event) => {
  if (state.view !== "games" || !state.game) return;
  const step = event.target.closest("[data-step]");
  if (step) showPly(cursor.ply + Number(step.dataset.step));
  const go = event.target.closest("[data-go]");
  if (go) showPly(go.dataset.go === "end" ? state.game.moves.length : Number(go.dataset.go));
});

async function main() {
  Chart.defaults.color = "#a39e8a";
  Chart.defaults.borderColor = "#34392c";
  Chart.defaults.font.family = '"JetBrains Mono", ui-monospace, monospace';
  Chart.defaults.font.size = 11;
  try {
    const response = await fetch("data/index.json");
    if (!response.ok) throw new Error(String(response.status));
    state.index = await response.json();
  } catch (error) {
    document.querySelector("#app").append(
      el("p", { class: "lede" }, ["Could not load data/index.json. From the repo root, run ./dashboard/run.sh"]),
    );
    return;
  }
  window.addEventListener("hashchange", syncHash);
  syncHash();
}

main();
