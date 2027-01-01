"use strict";
const $ = id => document.getElementById(id);
const FIELDS = ["address", "brightness", "hidden_columns", "hidden_rows", "default_side", "walls", "start_speed", "top_speed", "need_code",
  "idle_seconds", "reconnect_seconds", "max_game_seconds", "open_from", "open_until", "ntfy_topic", "curtain_ip", "log_addresses", "show_address"];
const ENDS = { crash: "crashed", won: "won", idle: "no input", time: "time was up", disconnected: "phone gone", closed: "curtain closed", left: "stopped" };
let shownScores = "[]", picture = "", loaded = false, showing = null;

async function post(path, data) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
  return r.json();
}
const value = id => { const e = $(id); return e.type === "checkbox" ? e.checked : e.type === "number" || e.type === "range" ? Number(e.value) : e.value.trim(); };
function fill(settings) {
  for (const id of FIELDS) { const e = $(id); if (e.type === "checkbox") e.checked = settings[id]; else e.value = settings[id]; }
}
function ranges(text) {
  const out = new Set();
  for (const p of text.split(",")) {
    const m = p.trim().match(/^(\d{1,2})(?:\s*-\s*(\d{1,2}))?$/);
    if (m) for (let i = +m[1]; i <= Math.min(19, +(m[2] || m[1])); i++) out.add(i);
  }
  return out;
}
function unranges(set) {
  const parts = [];
  for (const n of [...set].sort((a, b) => a - b)) {
    const last = parts[parts.length - 1];
    if (last && last[1] === n - 1) last[1] = n; else parts.push([n, n]);
  }
  return parts.map(([a, b]) => a === b ? a : `${a}-${b}`).join(", ");
}

// 22 by 22 squares: the curtain with numbers around it
const S = 40, g = $("grid").getContext("2d");
const column = x => $("looking").value === "behind" ? 19 - x : x;
function draw() {
  const cols = ranges($("hidden_columns").value), rows = ranges($("hidden_rows").value);
  g.clearRect(0, 0, 880, 880); g.textAlign = "center"; g.textBaseline = "middle"; g.font = "600 21px system-ui";
  for (let i = 0; i < 20; i++) {
    for (const [hidden, label, spots] of [[cols.has(column(i)), column(i), [[i + 1, 0], [i + 1, 21]]], [rows.has(i), i, [[0, i + 1], [21, i + 1]]]])
      for (const [x, y] of spots) { g.fillStyle = hidden ? "#ff8791" : "#f3f4ff"; g.fillText(label, (x + .5) * S, (y + .5) * S); }
  }
  for (let y = 0; y < 20; y++) for (let x = 0; x < 20; x++) {
    const c = column(x), hidden = cols.has(c) || rows.has(y), i = (y * 20 + c) * 6, rgb = picture.slice(i, i + 6);
    const lit = rgb && rgb !== "000000";
    if (hidden) { g.fillStyle = "#5b2c5e"; g.fillRect((x + 1) * S, (y + 1) * S, S, S); }
    g.fillStyle = lit ? "#" + rgb : hidden ? "#7a3f77" : "#313c83";
    g.beginPath(); g.arc((x + 1.5) * S, (y + 1.5) * S, S * .32, 0, 7); g.fill();
  }
}
$("grid").onclick = e => {
  const r = $("grid").getBoundingClientRect(), x = Math.floor((e.clientX - r.left) / r.width * 22) - 1, y = Math.floor((e.clientY - r.top) / r.height * 22) - 1;
  const edgeX = x < 0 || x > 19, edgeY = y < 0 || y > 19;
  if (edgeX === edgeY) return;
  const id = edgeY ? "hidden_columns" : "hidden_rows", n = edgeY ? column(x) : y, set = ranges($(id).value);
  if (set.has(n)) set.delete(n); else set.add(n);
  $(id).value = unranges(set); changed();
};
function changed() { $("saved").textContent = "Not saved yet"; $("saved").className = ""; draw(); pattern(); }
$("form").addEventListener("input", e => { if (e.target.id === "looking") draw(); else changed(); });

// test pictures
async function pattern() {
  if (!showing) return;
  const r = await post("setup/pattern", { kind: showing, hidden_columns: value("hidden_columns"), hidden_rows: value("hidden_rows"), default_side: value("default_side") });
  if (r.error) { $("saved").textContent = r.error; $("saved").className = "bad"; }
}
for (const id of ["zones", "text"]) $(id).onclick = () => {
  showing = showing === id ? null : id;
  for (const other of ["zones", "text"]) $(other).setAttribute("aria-pressed", showing === other);
  if (showing) pattern(); else post("setup/pattern", { kind: "off" });
};
setInterval(pattern, 2000);

$("form").onsubmit = async e => {
  e.preventDefault();
  const r = await post("setup/save", Object.fromEntries(FIELDS.map(id => [id, value(id)]))).catch(() => ({ error: "No connection. Not saved." }));
  $("saved").textContent = r.error || "Saved"; $("saved").className = r.error ? "bad" : "";
  if (r.settings) { fill(r.settings); draw(); }
};
$("topic").onclick = async () => { $("ntfy_topic").value = (await post("setup/topic")).topic; changed(); };
$("testpush").onclick = async () => { const r = await post("setup/notify"); $("pushresult").textContent = r.error || "Sent. It should arrive on your phone now."; };

const when = t => new Date(t).toLocaleString([], { dateStyle: "short", timeStyle: "short" });
function table(id, rows) {
  $(id).replaceChildren(...rows.map(cells => {
    const row = document.createElement("tr");
    for (const t of cells) { const d = document.createElement("td"); d.textContent = t; row.append(d); }
    return row;
  }));
}
async function refresh() {
  try {
    const s = await (await fetch("setup/state")).json(), c = s.curtain;
    if (!loaded) { fill(s.settings); $("looking").value = s.settings.default_side; loaded = true; }
    const where = c.simulated ? "Simulated curtain." : !c.ip ? "Searching for the curtain. Is LAN Control on in the Govee app?" : !c.reachable ? `The curtain at ${c.ip} does not answer.`
      : c.switched_off ? "The curtain was turned off. Turn it on in the Govee app to go on." : `Connected to the curtain at ${c.ip}.`;
    const doing = { closed: "Off.", setup: "Showing a test picture.", advertise: "Advertising.", ready: "Waiting for a player to start.", play: "Game in progress.", paused: "Game paused.", over: "Game over." }[s.phase];
    $("status").textContent = `${where} ${doing} Code: ${s.code}. Visitors: ${s.visitors}, in the queue: ${s.queue}. Best score: ${s.best}.`;
    picture = s.picture; draw();
    table("games", s.games.map(n => [when(n.start), n.name || "", `${n.seconds} s`, n.score, ENDS[n.end] || n.end]));
    table("visits", s.visits.map(n => [when(n.time), n.address, n.event === "game" ? `game${n.name ? " by " + n.name : ""}, score ${n.score}` : n.event]));
    $("scoresection").hidden = !s.scores.length;
    if (JSON.stringify(s.scores) !== shownScores) {  // redraw only on changes, so that a button is not replaced under the finger
      shownScores = JSON.stringify(s.scores);
      table("scorelist", s.scores.map(n => [n.name, n.score, when(n.time), ""]));
      [...$("scorelist").rows].forEach((row, i) => {
        const button = document.createElement("button"), name = s.scores[i].name;
        button.type = "button"; button.textContent = "Remove"; button.setAttribute("aria-label", "Remove " + name);
        button.onclick = () => { if (confirm(`Remove ${name} with ${s.scores[i].score} points from the high scores?`)) post("setup/remove", s.scores[i]); };
        row.lastChild.append(button);
      });
    }
    $("visittable").hidden = !s.visits.length;
  } catch { $("status").textContent = "No connection to the game program."; }
  setTimeout(refresh, 300);
}
refresh();
