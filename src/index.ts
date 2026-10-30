interface Env {
  DB: D1Database;
}

const html = `<!doctype html>
<html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#f4f2eb"><title>Pico e-Paper</title>
<style>
:root{font:16px/1.5 system-ui,-apple-system,sans-serif;color:#17231e;background:#f4f2eb}*{box-sizing:border-box}body{margin:0;padding:24px;min-height:100vh;display:grid;place-items:center}main{width:min(100%,680px);background:#fff;border:1px solid #dce3dc;border-radius:18px;padding:24px;box-shadow:0 12px 40px #183a2514}h1{font-size:1.5rem;margin:0}.sub{color:#58675e;margin:4px 0 20px}.status{border-radius:10px;background:#edf5ee;padding:12px;margin:16px 0}input,button{font:inherit;border-radius:9px;padding:10px 12px}input{border:1px solid #bac8bc;min-width:0;flex:1}button{border:0;background:#1a4937;color:#fff;cursor:pointer}button.secondary{background:#e8eee8;color:#1a4937}form{display:flex;gap:8px;margin:16px 0}label{display:block;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f8f5;padding:12px;border-radius:10px;max-height:260px;overflow:auto}.hidden{display:none}button:focus-visible,input:focus-visible{outline:3px solid #d18d31;outline-offset:2px}@media(max-width:520px){body{padding:12px}main{padding:18px}form{flex-direction:column}button{min-height:44px}}
</style>
<main><h1>Pico e-Paper Cloud</h1><p class="sub">スマホで画面のQRを読み取ると端末を登録します。</p>
<p id="status" class="status" role="status" aria-live="polite">Workerに接続しています…</p>
<section id="controls" class="hidden"><label for="message">電子ペーパーに表示するメッセージ</label><form id="form"><input id="message" maxlength="80" required placeholder="メッセージ（80文字まで）"><button>送信</button></form>
<button id="refresh" class="secondary" type="button">最新の端末状態</button><pre id="result" aria-live="polite"></pre></section></main>
<script>
const statusEl=document.querySelector('#status'),controls=document.querySelector('#controls'),result=document.querySelector('#result');let token=localStorage.getItem('picoControlToken')||'';
async function api(path,options={}){const headers={...(options.headers||{})};if(token)headers.authorization='Bearer '+token;const response=await fetch(path,{...options,headers});const body=await response.json().catch(()=>({error:'応答を読み取れません'}));if(!response.ok)throw new Error(body.error||('HTTP '+response.status));return body}
async function refreshTelemetry(){try{const data=await api('/api/control/telemetry');result.textContent=JSON.stringify(data,null,2);statusEl.textContent='端末に接続しました'}catch(error){result.textContent=error.message;statusEl.textContent='端末がまだ応答していません。'}}
async function claimFromQr(){const code=new URLSearchParams(location.hash.slice(1)).get('pair');if(!code)return false;statusEl.textContent='端末を登録しています…';try{const data=await api('/api/pair/claim',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({code})});token=data.control_token;localStorage.setItem('picoControlToken',token);history.replaceState(null,'',location.pathname+location.search);controls.classList.remove('hidden');statusEl.textContent='登録しました。Picoがオンラインになると操作できます。';await refreshTelemetry()}catch(error){statusEl.textContent='登録できませんでした: '+error.message}return true}
document.querySelector('#refresh').onclick=refreshTelemetry;
document.querySelector('#form').onsubmit=async event=>{event.preventDefault();try{await api('/api/control/message',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({message:document.querySelector('#message').value})});statusEl.textContent='送信しました。Picoが次に取得すると表示されます。'}catch(error){statusEl.textContent=error.message}};
(async()=>{const paired=await claimFromQr();if(!paired&&token)await refreshTelemetry();else if(!paired){try{await api('/api/health');statusEl.textContent='端末のQRをスマホで読み取ってください。'}catch(error){statusEl.textContent=error.message}}})();
</script></html>`;

function json(data: unknown, status = 200) {
  return Response.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

function randomHex(bytes = 32) {
  const value = new Uint8Array(bytes);
  crypto.getRandomValues(value);
  return Array.from(value, (part) => part.toString(16).padStart(2, "0")).join("");
}

async function hash(value: string) {
  const result = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(result), (part) => part.toString(16).padStart(2, "0")).join("");
}

async function bodyJson(request: Request): Promise<Record<string, unknown> | null> {
  const value = await request.json().catch(() => null);
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function bearer(request: Request) {
  const value = request.headers.get("Authorization") || "";
  return value.startsWith("Bearer ") ? value.slice(7) : "";
}

async function deviceFor(request: Request, env: Env) {
  const value = bearer(request);
  if (!value) return null;
  return env.DB.prepare("SELECT device_id, paired_at FROM devices WHERE token_hash = ?")
    .bind(await hash(value)).first<{ device_id: string; paired_at: number | null }>();
}

async function controlDeviceFor(request: Request, env: Env) {
  const value = bearer(request);
  if (!value) return null;
  return env.DB.prepare("SELECT device_id FROM control_tokens WHERE token_hash = ?")
    .bind(await hash(value)).first<{ device_id: string }>();
}

async function createPairing(env: Env, deviceId: string, now: number) {
  const code = randomHex(16);
  await env.DB.prepare("DELETE FROM pairing_sessions WHERE device_id = ?").bind(deviceId).run();
  await env.DB.prepare("INSERT INTO pairing_sessions (code_hash, device_id, expires_at) VALUES (?, ?, ?)")
    .bind(await hash(code), deviceId, now + 600).run();
  return code;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/" && request.method === "GET") {
      return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
    }
    if (url.pathname === "/api/health" && request.method === "GET") return json({ ok: true, service: "pico-epaper-cloud" });

    if (url.pathname === "/api/device/pair/start" && request.method === "POST") {
      const body = await bodyJson(request);
      const deviceId = body?.device_id;
      if (typeof deviceId !== "string" || !/^[a-fA-F0-9]{8,32}$/.test(deviceId)) return json({ error: "invalid device_id" }, 400);
      const now = Math.floor(Date.now() / 1000);
      const deviceToken = randomHex(32);
      await env.DB.prepare("INSERT INTO devices (device_id, token_hash, created_at, paired_at) VALUES (?, ?, ?, NULL) ON CONFLICT(device_id) DO UPDATE SET token_hash=excluded.token_hash, created_at=excluded.created_at, paired_at=NULL")
        .bind(deviceId, await hash(deviceToken), now).run();
      await env.DB.prepare("DELETE FROM control_tokens WHERE device_id = ?").bind(deviceId).run();
      const code = await createPairing(env, deviceId, now);
      return json({ device_token: deviceToken, pair_code: code, claim_url: `${url.origin}/#pair=${code}`, expires_in: 600 });
    }

    if (url.pathname === "/api/pair/claim" && request.method === "POST") {
      const body = await bodyJson(request);
      const code = body?.code;
      if (typeof code !== "string" || !/^[a-f0-9]{32}$/.test(code)) return json({ error: "invalid or expired pairing code" }, 400);
      const now = Math.floor(Date.now() / 1000);
      const codeHash = await hash(code);
      const session = await env.DB.prepare("UPDATE pairing_sessions SET claimed_at = ? WHERE code_hash = ? AND claimed_at IS NULL AND expires_at > ? RETURNING device_id")
        .bind(now, codeHash, now).first<{ device_id: string }>();
      if (!session) return json({ error: "invalid or expired pairing code" }, 410);
      const controlToken = randomHex(32);
      await env.DB.prepare("INSERT INTO control_tokens (token_hash, device_id, created_at) VALUES (?, ?, ?)")
        .bind(await hash(controlToken), session.device_id, now).run();
      await env.DB.prepare("UPDATE devices SET paired_at = ? WHERE device_id = ?")
        .bind(now, session.device_id).run();
      return json({ control_token: controlToken });
    }

    if (url.pathname === "/api/device/pair/start" || url.pathname === "/api/pair/claim") return json({ error: "method not allowed" }, 405);

    if (url.pathname.startsWith("/api/device/")) {
      const device = await deviceFor(request, env);
      if (!device) return json({ error: "unauthorized" }, 401);
      if (url.pathname === "/api/device/pair/status" && request.method === "GET") return json({ paired: device.paired_at !== null });
      if (url.pathname === "/api/device/pair/refresh" && request.method === "POST") {
        const now = Math.floor(Date.now() / 1000);
        const code = await createPairing(env, device.device_id, now);
        await env.DB.prepare("UPDATE devices SET paired_at = NULL WHERE device_id = ?").bind(device.device_id).run();
        return json({ pair_code: code, claim_url: `${url.origin}/#pair=${code}`, expires_in: 600 });
      }
      if (url.pathname === "/api/device/telemetry" && request.method === "POST") {
        const payload = await bodyJson(request);
        if (!payload) return json({ error: "invalid JSON" }, 400);
        await env.DB.prepare("INSERT INTO telemetry (device_id, payload) VALUES (?, ?)")
          .bind(device.device_id, JSON.stringify(payload)).run();
        return json({ ok: true });
      }
      if (url.pathname === "/api/device/message" && request.method === "GET") {
        const row = await env.DB.prepare("SELECT message, updated_at FROM display_message WHERE id = 1")
          .first<{ message: string; updated_at: string }>();
        return json(row || { message: "", updated_at: null });
      }
      return json({ error: "not found" }, 404);
    }

    if (url.pathname.startsWith("/api/control/")) {
      const control = await controlDeviceFor(request, env);
      if (!control) return json({ error: "unauthorized" }, 401);
      if (url.pathname === "/api/control/message" && request.method === "POST") {
        const body = await bodyJson(request);
        if (typeof body?.message !== "string" || !body.message.trim() || body.message.length > 80) return json({ error: "message must be 1–80 characters" }, 400);
        await env.DB.prepare("INSERT INTO display_message (id, message, updated_at) VALUES (1, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')) ON CONFLICT(id) DO UPDATE SET message=excluded.message, updated_at=excluded.updated_at")
          .bind(body.message.trim()).run();
        return json({ ok: true });
      }
      if (url.pathname === "/api/control/telemetry" && request.method === "GET") {
        const rows = await env.DB.prepare("SELECT id, created_at, payload FROM telemetry WHERE device_id = ? OR device_id IS NULL ORDER BY id DESC LIMIT 20")
          .bind(control.device_id).all();
        return json(rows.results);
      }
      return json({ error: "not found" }, 404);
    }
    return json({ error: "not found" }, 404);
  },
} satisfies ExportedHandler<Env>;
