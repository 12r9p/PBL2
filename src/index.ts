interface Env {
  DB: D1Database;
  DEVICE_TOKEN?: string;
}

const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Pico e-Paper Cloud</title>
<main style="font:16px system-ui;max-width:42rem;margin:3rem auto;padding:1rem"><h1>Pico e-Paper Cloud</h1><p id="health">Worker is running</p>
<label>Device token <input id="token" type="password" autocomplete="off"></label> <button id="save">Save in this browser</button>
<form id="form"><label>端末に表示するメッセージ <input id="message" maxlength="80" required></label> <button>送信</button></form><button id="refresh">最新テレメトリ</button><pre id="result"></pre>
<script>const token=document.querySelector('#token');token.value=localStorage.picoToken||'';document.querySelector('#save').onclick=()=>{localStorage.picoToken=token.value;document.querySelector('#result').textContent='Token saved in this browser'};async function call(path,options={}){options.headers={...(options.headers||{}),authorization:'Bearer '+token.value};let r=await fetch(path,options);document.querySelector('#result').textContent=await r.text()}document.querySelector('#form').onsubmit=async e=>{e.preventDefault();await call('/api/control/message',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({message:document.querySelector('#message').value})})};document.querySelector('#refresh').onclick=()=>call('/api/control/telemetry');</script></main>`;

function json(data: unknown, status = 200) {
  return Response.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

function authorized(request: Request, env: Env) {
  const value = request.headers.get("Authorization") || "";
  return !!env.DEVICE_TOKEN && value === `Bearer ${env.DEVICE_TOKEN}`;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/") return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8" } });
    if (url.pathname === "/api/health") return json({ ok: true, service: "pico-epaper-cloud" });
    if (url.pathname.startsWith("/api/device/") || url.pathname.startsWith("/api/control/")) {
      if (!authorized(request, env)) return json({ error: "unauthorized" }, 401);
    }
    if (url.pathname === "/api/device/telemetry" && request.method === "POST") {
      const payload = await request.json().catch(() => null);
      if (!payload || typeof payload !== "object") return json({ error: "invalid JSON" }, 400);
      await env.DB.prepare("INSERT INTO telemetry (payload) VALUES (?)").bind(JSON.stringify(payload)).run();
      return json({ ok: true });
    }
    if (url.pathname === "/api/device/message" && request.method === "GET") {
      const row = await env.DB.prepare("SELECT message, updated_at FROM display_message WHERE id = 1").first<{ message: string; updated_at: string }>();
      return json(row || { message: "", updated_at: null });
    }
    if (url.pathname === "/api/control/message" && request.method === "POST") {
      const body = await request.json().catch(() => null) as { message?: unknown } | null;
      if (typeof body?.message !== "string" || !body.message.trim() || body.message.length > 80) return json({ error: "message must be 1–80 characters" }, 400);
      await env.DB.prepare("INSERT INTO display_message (id, message, updated_at) VALUES (1, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')) ON CONFLICT(id) DO UPDATE SET message=excluded.message, updated_at=excluded.updated_at").bind(body.message.trim()).run();
      return json({ ok: true });
    }
    if (url.pathname === "/api/control/telemetry" && request.method === "GET") {
      const rows = await env.DB.prepare("SELECT id, created_at, payload FROM telemetry ORDER BY id DESC LIMIT 20").all();
      return json(rows.results);
    }
    return json({ error: "not found" }, 404);
  },
} satisfies ExportedHandler<Env>;
