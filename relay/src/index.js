// The relay: serves the game page and passes messages between the phones and the ESP32. It knows no rules.
//
// Messages to and from the ESP32 are JSON arrays:
//   to the ESP32     ["nonce", n]  ["ok", time]  ["open", phone, address]  ["msg", phone, {…}]  ["close", phone]
//                    ["time", time]  ["notified", problem or null]
//   from the ESP32   ["auth", hmac]  ["send", phone, {…}]  ["drop", phone]  ["time"]  ["notify", url, text]
import { DurableObject } from "cloudflare:workers";

const PAGES = new Set(["/", "/game.js", "/style.css"]);
const MAX_PHONES = 30, MAX_PER_ADDRESS = 10, MAX_PENDING = 3, MAX_MESSAGE = 512, MESSAGES_PER_SECOND = 25;
const HEADERS = {
  "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self' ws: wss:; "
    + "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache",
};
const text = (status, message) => new Response(message, { status, headers: HEADERS });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET") return text(405, "GET only.");
    if (PAGES.has(url.pathname)) {
      const page = await env.ASSETS.fetch(request), headers = new Headers(page.headers);
      for (const [name, value] of Object.entries(HEADERS)) headers.set(name, value);
      return new Response(page.body, { status: page.status, headers });
    }
    if (url.pathname !== "/ws" && url.pathname !== "/device") return text(404, "Not found.");
    if (request.headers.get("Upgrade") !== "websocket") return text(426, "WebSocket only.");
    const origin = request.headers.get("Origin");
    if (origin && new URL(origin).host !== url.host) return text(403, "Wrong site.");
    return env.ARCADE.get(env.ARCADE.idFromName("main")).fetch(request);
  },
};

const hex = buffer => [...new Uint8Array(buffer)].map(b => b.toString(16).padStart(2, "0")).join("");
const bytes = s => new TextEncoder().encode(s);

// "2027-01-01T14:12:03+01:00" in the curtain's time zone, so that the ESP32 needs no clock and no time zone rules
function localTime(zone) {
  const now = new Date();
  const clock = now.toLocaleString("sv-SE", { timeZone: zone }).replace(" ", "T");
  const name = new Intl.DateTimeFormat("en", { timeZone: zone, timeZoneName: "longOffset" }).formatToParts(now).find(p => p.type === "timeZoneName").value;
  return clock + (name.slice(3) || "+00:00");
}

// "2001:db8:1:2:…" becomes the network "2001:db8:1:2": one household, one address
function network(ip) {
  if (!ip.includes(":")) return ip;
  const [head, tail] = ip.split("::"), a = head.split(":").filter(Boolean), b = (tail || "").split(":").filter(Boolean);
  return (ip.includes("::") ? [...a, ...Array(Math.max(0, 8 - a.length - b.length)).fill("0"), ...b] : a).slice(0, 4).join(":");
}

export class Relay extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.rates = new Map();
    // Answers the ESP32's "ping" without waking this object up
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(request) {
    if (!this.env.DEVICE_TOKEN || this.env.DEVICE_TOKEN.length < 20) return text(500, "DEVICE_TOKEN is missing or too short.");
    const [client, server] = Object.values(new WebSocketPair());
    if (new URL(request.url).pathname === "/device") {
      const pending = this.ctx.getWebSockets("device").filter(ws => ws.deserializeAttachment().nonce);
      for (const old of pending.slice(0, Math.max(0, pending.length - MAX_PENDING + 1))) this.close(old, 1008);
      const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
      this.ctx.acceptWebSocket(server, ["device"]);
      server.serializeAttachment({ nonce });
      server.send(JSON.stringify(["nonce", nonce]));
    } else {
      // The ESP32 gets a hash instead of the address; it only has to tell addresses apart.
      const ip = network(request.headers.get("CF-Connecting-IP") || "");
      const address = hex(await crypto.subtle.digest("SHA-256", bytes(this.env.DEVICE_TOKEN + ip))).slice(0, 12);
      const phones = this.ctx.getWebSockets("phone").filter(ws => ws.readyState === 1);
      if (phones.length >= MAX_PHONES || phones.filter(ws => ws.deserializeAttachment().address === address).length >= MAX_PER_ADDRESS)
        return text(503, "Too many visitors.");
      const id = crypto.getRandomValues(new Uint32Array(1))[0] >>> 3;  // small enough for the ESP32
      this.ctx.acceptWebSocket(server, ["phone", "phone-" + id]);
      server.serializeAttachment({ id, address });
      if (!this.toDevice(["open", id, address])) this.offline(server);
    }
    return new Response(null, { status: 101, webSocket: client });
  }

  device() {
    return this.ctx.getWebSockets("device").find(ws => ws.readyState === 1 && ws.deserializeAttachment().ready);
  }

  toDevice(message) {
    const device = this.device();
    if (!device) return false;
    try { device.send(JSON.stringify(message)); return true; } catch { return false; }
  }

  offline(ws) {
    try { ws.send(JSON.stringify({ t: "view", screen: "closed", why: "offline" })); } catch { /* gone */ }
  }

  close(ws, code) {
    try { ws.close(code); } catch { /* already closed */ }
  }

  async webSocketMessage(ws, data) {
    const who = ws.deserializeAttachment();
    if (who.id === undefined) return this.fromDevice(ws, who, data);
    const second = Math.floor(Date.now() / 1000), rate = this.rates.get(who.id);
    const count = rate && rate[0] === second ? rate[1] + 1 : 1;
    this.rates.set(who.id, [second, count]);
    let message;
    try { message = JSON.parse(data); } catch { /* handled below */ }
    if (typeof data !== "string" || data.length > MAX_MESSAGE || count > MESSAGES_PER_SECOND || !message || typeof message.t !== "string")
      return this.gone(ws, 1008);
    if (!this.toDevice(["msg", who.id, message])) this.offline(ws);
  }

  async fromDevice(ws, who, data) {
    let m;
    try { m = JSON.parse(data); } catch { return this.close(ws, 1008); }
    if (!who.ready) {
      const key = await crypto.subtle.importKey("raw", bytes(this.env.DEVICE_TOKEN), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
      const proof = new Uint8Array((String(m[1]).match(/../g) || []).map(h => parseInt(h, 16)));
      if (m[0] !== "auth" || !await crypto.subtle.verify("HMAC", key, proof, bytes(who.nonce))) return this.close(ws, 1008);
      for (const old of this.ctx.getWebSockets("device")) if (old !== ws && old.deserializeAttachment().ready) {
        old.serializeAttachment({});
        this.close(old, 1000);
      }
      ws.serializeAttachment({ ready: true });
      ws.send(JSON.stringify(["ok", localTime(this.env.TIMEZONE)]));
      // The phones connect again by themselves, and then the ESP32 knows all of them.
      for (const phone of this.ctx.getWebSockets("phone")) this.close(phone, 1012);
    } else if (m[0] === "send" || m[0] === "drop") {
      const [phone] = this.ctx.getWebSockets("phone-" + m[1]);
      if (phone && m[0] === "drop") this.close(phone, 4000);
      else if (phone) try { phone.send(JSON.stringify(m[2])); } catch { /* gone */ }
    } else if (m[0] === "time") {
      ws.send(JSON.stringify(["time", localTime(this.env.TIMEZONE)]));
    } else if (m[0] === "notify") {
      const problem = await this.notify(String(m[1]), String(m[2]));
      try { ws.send(JSON.stringify(["notified", problem])); } catch { /* gone */ }
    }
  }

  async notify(url, message) {
    try {
      const answer = await fetch(url, { method: "POST", body: message, headers: { Title: "sn3k", Tags: "snake" }, signal: AbortSignal.timeout(8000) });
      await answer.body?.cancel();
      return answer.ok ? null : `The server answered ${answer.status}.`;
    } catch (error) { return `Not sent: ${error.message}`; }
  }

  gone(ws, code) {
    const who = ws.deserializeAttachment();
    if (who.id !== undefined) {
      this.rates.delete(who.id);
      this.toDevice(["close", who.id]);
    } else if (who.ready) {
      ws.serializeAttachment({});
      for (const phone of this.ctx.getWebSockets("phone")) this.offline(phone);
    }
    this.close(ws, code);
  }

  webSocketClose(ws) { this.gone(ws, 1000); }
  webSocketError(ws) { this.gone(ws, 1011); }
}
