"use strict";
const TEXTS = {
  en: {
    name: "Use only letters from A to Z, digits, - and _, 12 at most.", nickname: "Nickname", scores: "High scores", thname: "Player", thpoints: "Points", thtime: "When",
    code: "Enter the code shown on the curtain", enter: "Play", wrong: "That code is not right. Codes change every few minutes.",
    wait: "Too many wrong codes. Wait a minute, then try again.", busycode: "Somebody is playing. The code appears after the game.",
    start: "Steer the snake with your phone. Look at the curtain while you play.", go: "Play",
    busy: "Somebody is playing. You can queue up.", queue: "Queue up", next: "You are next.", place: n => `${n} players before you.`,
    keystart: "Steer the snake with the arrow keys.", keyready: "Press an arrow key to start", keyplay: "Steer with the arrow keys", keypaused: "Paused. Press an arrow key to go on.",
    ready: "Swipe or tap to start", play: "Swipe or tap", paused: "Paused. Swipe or tap to go on.",
    leave: "Stop", leavequeue: "Leave the queue", again: "Play again", newcode: "Enter a new code", best: n => `Best ${n}`,
    crash: n => `Your score: ${n}`, won: n => `You filled the whole window! Your score: ${n}`,
    idle: n => `The game ended because you did not steer. Your score: ${n}`, time: n => `Time is up, others are waiting. Your score: ${n}`,
    disconnected: n => `Your phone was away too long. Your score: ${n}`, closed: n => `The curtain is closing. Your score: ${n}`,
    left: n => `You stopped. Your score: ${n}`, record: "New record!",
    hours: t => `The curtain is asleep. It wakes up at ${t}.`, offline: "The curtain is off at the moment.", setup: "The curtain is being set up. Back in a moment.",
    notice: "To prevent abuse, your IP address is stored for 30 days.", swap: "Swap left and right", connecting: "Connecting…", lost: "Connection lost. Trying again…", other: "The game is open in another tab.",
  },
  de: {
    name: "Nur Buchstaben von A bis Z, Ziffern, - und _, höchstens 12.", nickname: "Spitzname", scores: "Bestenliste", thname: "Name", thpoints: "Punkte", thtime: "Wann",
    code: "Gib den Code ein, der auf dem Vorhang steht", enter: "Spielen", wrong: "Dieser Code stimmt nicht. Er wechselt alle paar Minuten.",
    wait: "Zu viele falsche Codes. Warte eine Minute und versuche es noch einmal.", busycode: "Gerade spielt jemand. Der Code erscheint nach dem Spiel.",
    start: "Steuere die Schlange mit dem Handy. Schau beim Spielen auf den Vorhang.", go: "Spielen",
    busy: "Gerade spielt jemand. Du kannst dich anstellen.", queue: "Anstellen", next: "Du bist als Nächstes dran.", place: n => `Noch ${n} vor dir.`,
    keystart: "Steuere die Schlange mit den Pfeiltasten.", keyready: "Drücke eine Pfeiltaste zum Start", keyplay: "Steuere mit den Pfeiltasten", keypaused: "Pause. Drücke eine Pfeiltaste, um weiterzuspielen.",
    ready: "Wische oder tippe zum Start", play: "Wische oder tippe", paused: "Pause. Wische oder tippe, um weiterzuspielen.",
    leave: "Aufhören", leavequeue: "Warteschlange verlassen", again: "Nochmals spielen", newcode: "Neuen Code eingeben", best: n => `Rekord ${n}`,
    crash: n => `Deine Punkte: ${n}`, won: n => `Du hast das ganze Fenster gefüllt! Punkte: ${n}`,
    idle: n => `Das Spiel ist zu Ende, weil du nicht gesteuert hast. Punkte: ${n}`, time: n => `Die Zeit ist um, andere warten. Punkte: ${n}`,
    disconnected: n => `Dein Handy war zu lange weg. Punkte: ${n}`, closed: n => `Der Vorhang schliesst. Punkte: ${n}`,
    left: n => `Du hast aufgehört. Punkte: ${n}`, record: "Neuer Rekord!",
    hours: t => `Der Vorhang schläft. Er wacht um ${t} auf.`, offline: "Der Vorhang ist gerade aus.", setup: "Der Vorhang wird eingerichtet. Gleich geht es weiter.",
    notice: "Zum Schutz vor Missbrauch wird deine IP-Adresse 30 Tage gespeichert.", swap: "Links und rechts tauschen", connecting: "Verbinden…", lost: "Verbindung verloren. Neuer Versuch…", other: "Das Spiel ist in einem anderen Tab offen.",
  },
  fr: {
    name: "Seulement des lettres de A à Z, des chiffres, - et _, 12 au maximum.", nickname: "Surnom", scores: "Meilleurs scores", thname: "Nom", thpoints: "Points", thtime: "Quand",
    code: "Entre le code affiché sur le rideau", enter: "Jouer", wrong: "Ce code n’est pas le bon. Il change toutes les quelques minutes.",
    wait: "Trop de codes erronés. Attends une minute, puis réessaie.", busycode: "Quelqu’un joue. Le code s’affichera après la partie.",
    start: "Dirige le serpent avec ton téléphone. Regarde le rideau pendant que tu joues.", go: "Jouer",
    busy: "Quelqu’un joue. Tu peux attendre ton tour.", queue: "Attendre mon tour", next: "C’est bientôt à toi.", place: n => `${n} personnes avant toi.`,
    keystart: "Dirige le serpent avec les flèches du clavier.", keyready: "Appuie sur une flèche pour commencer", keyplay: "Dirige avec les flèches", keypaused: "Pause. Appuie sur une flèche pour continuer.",
    ready: "Glisse ou touche pour commencer", play: "Glisse ou touche", paused: "Pause. Glisse ou touche pour continuer.",
    leave: "Arrêter", leavequeue: "Quitter la file", again: "Rejouer", newcode: "Entrer un nouveau code", best: n => `Record ${n}`,
    crash: n => `Ton score : ${n}`, won: n => `Tu as rempli toute la fenêtre ! Score : ${n}`,
    idle: n => `Partie terminée, car tu ne dirigeais plus. Score : ${n}`, time: n => `Le temps est écoulé, d’autres attendent. Score : ${n}`,
    disconnected: n => `Ton téléphone est resté absent trop longtemps. Score : ${n}`, closed: n => `Le rideau ferme. Score : ${n}`,
    left: n => `Tu as arrêté. Score : ${n}`, record: "Nouveau record !",
    hours: t => `Le rideau dort. Il se réveille à ${t}.`, offline: "Le rideau est éteint en ce moment.", setup: "Le rideau est en cours de réglage. Un instant.",
    notice: "Pour éviter les abus, ton adresse IP est conservée pendant 30 jours.", swap: "Inverser gauche et droite", connecting: "Connexion…", lost: "Connexion perdue. Nouvel essai…", other: "Le jeu est ouvert dans un autre onglet.",
  },
};
const lang = (navigator.languages || [navigator.language]).map(l => l.slice(0, 2)).find(l => TEXTS[l]) || "en";
const T = TEXTS[lang], $ = id => document.getElementById(id), pad = $("pad");
document.documentElement.lang = lang;

// The name in LED dots, in the same letters as on the curtain.
const DOTS = { S: "34216", N: "65555", 3: "71717", K: "55655" };
function sign() {
  const c = $("sign"), word = "SN3K", size = 20, g = c.getContext("2d");
  c.width = (word.length * 4 + 1) * size; c.height = 7 * size;
  c.setAttribute("aria-label", "sn3k");
  for (let y = 0; y < 7; y++) for (let x = 0; x < word.length * 4 + 1; x++) {
    const i = Math.floor((x - 1) / 4), dx = (x - 1) % 4;
    const on = x > 0 && dx < 3 && y > 0 && y < 6 && DOTS[word[i]][y - 1] >> (2 - dx) & 1;
    g.fillStyle = on ? "#5cf0ae" : "#313c83";
    if (x === word.length * 4 && y === 5) g.fillStyle = "#ff8791";  // the target
    g.beginPath(); g.arc((x + .5) * size, (y + .5) * size, size * .36, 0, 7); g.fill();
  }
}
sign();

// ---------------------------------------------------------------- connection
// A laptop gets the live view and keyboard hints; a phone gets the arrows, because its player looks at the curtain.
const laptop = matchMedia("(hover: hover) and (pointer: fine)");
let board = null, frame = null;
laptop.addEventListener("change", () => { watch(); show(view); });
const watch = () => { if (laptop.matches) send({ t: "watch" }); };

let scores = [];
let ws, view = null, retry = 500, timer, replaced = false;
const store = {
  get() { try { return sessionStorage.getItem("token") || ""; } catch { return ""; } },
  set(v) { try { sessionStorage.setItem("token", v); } catch { /* private mode: no reconnecting */ } },
};
const send = m => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };

function connect() {
  clearTimeout(timer);
  if (document.hidden || replaced || ws && ws.readyState < 2) return;
  const s = ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  s.onopen = () => { retry = 500; s.send(JSON.stringify({ t: "hello", token: store.get() })); };
  s.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.t === "token") { store.set(m.token); watch(); }
    if (m.t === "board") { board = m; frame = null; drawBoard(); }
    if (m.t === "frame") { frame = m.picture; drawBoard(); }  // the animation at the end
    if (m.t === "code") { $("problem").textContent = T[m.problem]; $("code").value = ""; $("code").focus(); }
    if (m.t === "name") { $("problem").textContent = T.name; $("name").focus(); }
    if (m.t === "scores") { scores = m.scores; drawScores(); }
    if (m.t === "view") show(m);
  };
  s.onclose = e => {
    if (s !== ws) return;
    replaced = e.code === 4000;
    show(null);
    if (!replaced) { timer = setTimeout(connect, retry); retry = Math.min(retry * 1.7, 8000); }
  };
}
// A phone in a pocket should not keep the curtain busy: disconnect at once and come back when it is looked at.
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { if (ws) ws.close(); } else { retry = 500; connect(); }
});
addEventListener("pagehide", () => ws && ws.close());
addEventListener("pageshow", connect);

// ---------------------------------------------------------------- screens
function show(v) {
  const before = view; view = v;
  const on = (id, visible) => { $(id).hidden = !visible; };
  on("notice", v && v.notice && v.screen !== "play"); $("notice").textContent = T.notice;
  const screen = v ? v.screen : "none", playing = screen === "play";
  const live = laptop.matches && board && (playing || screen === "over"), hint = laptop.matches ? "key" : "";
  document.body.classList.toggle("playing", playing || live);
  on("score", playing || live); on("pad", playing || live); on("swap", playing);
  on("board", live); pad.querySelector("svg").toggleAttribute("hidden", !!live);
  if (playing || screen === "over") { $("points").textContent = v.score; $("best").textContent = T.best(v.best); }
  if (live) drawBoard();
  const needsCode = screen === "code", newCode = screen === "over" && !v.allowed;
  on("entry", needsCode || screen === "start" || screen === "over");
  on("codebox", needsCode); $("code").required = needsCode;
  on("namebox", !newCode); $("name").required = !newCode; $("namelabel").textContent = T.nickname;
  if (!before || before.screen !== screen) $("problem").textContent = "";
  drawScores();
  on("leave", playing || screen === "queue");
  let text = "";
  if (!v) text = replaced ? T.other : before ? T.lost : T.connecting;
  else if (playing) {
    text = T[hint + v.phase] || "";
    $("swap").textContent = T.swap; $("swap").setAttribute("aria-pressed", v.swapped);
    $("leave").textContent = T.leave;
    if (before && before.screen !== "play") { buzz(60); $("pad").focus({ preventScroll: true }); }
    else if (before && v.score > before.score) buzz(30);
  } else if (screen === "closed") text = v.why === "hours" ? T.hours(v.opens) : T[v.why];
  else if (screen === "queue") { text = v.place === 1 ? T.next : T.place(v.place); $("leave").textContent = T.leavequeue; }
  else if (screen === "over") {
    text = (v.record ? T.record + " " : "") + T[v.reason](v.score); $("go").textContent = v.allowed ? T.again : T.newcode;
    if (laptop.matches && before && before.screen === "play") $("go").focus();  // Enter plays again
  } else if (screen === "start") { text = v.busy ? T.busy : T[hint + "start"]; $("go").textContent = v.busy ? T.queue : T.go; }
  else if (screen === "code") {
    text = v.busy ? T.busycode : T[hint + "start"]; $("codelabel").textContent = T.code; $("go").textContent = T.enter;
    if (!before || before.screen !== "code") { $("code").value = ""; if (laptop.matches) $("code").focus(); }
  }
  $("message").textContent = text;
}

// The field as the player sees it. Hidden places are window bars; the snake shines through a little.
function drawBoard() {
  if (!board || !view) return;
  const S = 40, [left, right, top, bottom] = board.edges, c = $("board"), g = c.getContext("2d");
  const width = (right - left + 1) * S, height = (bottom - top + 1) * S;
  if (c.width !== width || c.height !== height) { c.width = width; c.height = height; }
  const hiddenColumns = new Set(board.hidden[0]), hiddenRows = new Set(board.hidden[1]), lit = new Map();
  if (frame) {
    for (let i = 0; i < 400; i++) if (frame.slice(i * 6, i * 6 + 6) !== "000000") lit.set(i % 20 + "," + Math.floor(i / 20), "#" + frame.slice(i * 6, i * 6 + 6));
  } else {
    if (board.target) lit.set(board.target.join(), "#ff5a68");
    board.snake.forEach(([x, y], i) => lit.set(x + "," + y, board.dead ? "#ff5a68" : i ? `hsl(154 ${80 - 25 * i / board.snake.length}% ${62 - 30 * i / board.snake.length}%)` : "#d2ff73"));
  }
  for (let y = top; y <= bottom; y++) for (let x = left; x <= right; x++) {
    const px = (view.side === "behind" ? right - x : x - left) * S, py = (y - top) * S;
    const hidden = hiddenColumns.has(x) || hiddenRows.has(y), color = lit.get(x + "," + y);
    g.globalAlpha = 1; g.fillStyle = hidden ? "#46529f" : "#10163a"; g.fillRect(px, py, S, S);
    if (hidden && !color) continue;
    g.globalAlpha = hidden ? .45 : 1; g.fillStyle = color || "#252f6b";
    g.beginPath(); g.arc(px + S / 2, py + S / 2, S * (color ? .4 : .22), 0, 7); g.fill();
  }
}
const buzz = ms => { if (navigator.vibrate) navigator.vibrate(ms); };

// The server checks the nickname again; this only helps while typing.
const cleanName = text => text.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 12);
try { $("name").value = cleanName(localStorage.getItem("name") || ""); } catch { /* private mode */ }
$("name").oninput = () => {
  const clean = cleanName($("name").value);
  $("problem").textContent = clean === $("name").value ? "" : T.name;
  if (clean !== $("name").value) $("name").value = clean;
};
$("entry").onsubmit = e => {
  e.preventDefault();
  if (!view) return;
  $("problem").textContent = "";
  const name = $("name").value;
  try { localStorage.setItem("name", name); } catch { /* private mode */ }
  if (view.screen === "code") send({ t: "code", code: $("code").value, name });
  else if (view.screen === "over" && !view.allowed) send({ t: "leave" });
  else send({ t: "join", name });
};

// Names come from strangers: always textContent, never HTML.
function drawScores() {
  $("scores").hidden = !scores.length || !!view && view.screen === "play";
  $("scorestitle").textContent = T.scores;
  for (const id of ["thname", "thpoints", "thtime"]) $(id).textContent = T[id];
  const mine = view && view.screen === "over" && view.entry;
  $("scorerows").replaceChildren(...scores.map((s, i) => {
    const row = document.createElement("tr");
    row.classList.toggle("mine", !!mine && s.time === mine && s.name === view.name && s.score === view.score);
    for (const text of [i + 1, s.name, s.score, new Date(s.time).toLocaleString(navigator.language, { dateStyle: "short", timeStyle: "short" })]) {
      const cell = document.createElement("td");
      cell.textContent = text; row.append(cell);
    }
    return row;
  }));
}
$("code").oninput = () => { $("code").value = $("code").value.replace(/\D/g, ""); };
$("leave").onclick = () => send({ t: "leave" });
$("swap").onclick = () => send({ t: "side", side: view.side === "behind" ? "front" : "behind" });

// ---------------------------------------------------------------- steering
function steer(d) {
  if (!view || view.screen !== "play") return;
  send({ t: "turn", d }); buzz(8);
  for (const id of ["up", "down", "left", "right"]) $(id).classList.toggle("lit", id === d);
}
const SWIPE = 18;
let from = null, swiped = false;
const direction = (dx, dy) => Math.abs(dx) > Math.abs(dy) ? dx > 0 ? "right" : "left" : dy > 0 ? "down" : "up";
pad.addEventListener("pointerdown", e => {
  if (from) return;
  pad.setPointerCapture(e.pointerId); from = { id: e.pointerId, x: e.clientX, y: e.clientY }; swiped = false;
});
pad.addEventListener("pointermove", e => {
  if (!from || e.pointerId !== from.id) return;
  const dx = e.clientX - from.x, dy = e.clientY - from.y;
  if (Math.hypot(dx, dy) < SWIPE) return;
  const d = direction(dx, dy);           // the thumb may stay down: each new direction counts
  if (!swiped || d !== swiped) steer(d);
  swiped = d; from.x = e.clientX; from.y = e.clientY;
});
pad.addEventListener("pointerup", e => {
  if (!from || e.pointerId !== from.id) return;
  if (!swiped) {
    const r = pad.getBoundingClientRect();
    steer(direction(e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2));
  }
  from = null;
});
pad.addEventListener("pointercancel", () => { from = null; });
addEventListener("keydown", e => {
  const d = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right" }[e.key];
  if (d && view && view.screen === "play") { e.preventDefault(); if (!e.repeat) steer(d); }
});
show(null); connect();
