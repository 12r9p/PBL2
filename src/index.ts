interface Env {
  DB: D1Database;
}

const html = `<!doctype html>
<html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#ffffff"><title>教員the room</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@500;700&display=swap" rel="stylesheet">
<style>
:root{font:16px/1.55 "Noto Sans JP",-apple-system,BlinkMacSystemFont,"Hiragino Sans","Yu Gothic",Meiryo,sans-serif;color:#1d2924;background:#f2f0e9;font-synthesis:none}*{box-sizing:border-box}body{margin:0;padding:28px 18px 48px}.app{width:min(100%,1040px);margin:0 auto}.topbar{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:22px}.eyebrow{margin:0 0 3px;color:#9b3027;font-size:.78rem;font-weight:800;letter-spacing:.12em}h1{font-size:clamp(1.45rem,3vw,2rem);line-height:1.25;margin:0;letter-spacing:.02em}.intro{color:#59665f;margin:7px 0 0}.status{flex:none;border:1px solid #d4ddd4;border-radius:999px;background:#fff;padding:8px 13px;font-size:.88rem}.status:before{content:"";display:inline-block;width:8px;height:8px;margin-right:8px;border-radius:50%;background:#c37a2a}.status.online:before{background:#2f7653}.status.offline:before{background:#a33a31}.workspace{display:grid;grid-template-columns:minmax(290px,.82fr) minmax(360px,1.18fr);gap:18px;align-items:start}.panel{background:#fff;border:1px solid #dcded6;border-radius:16px;padding:22px;box-shadow:0 8px 26px #263b2e0c}.panel h2{font-size:1.05rem;margin:0 0 4px}.panel-intro{font-size:.88rem;color:#66736b;margin:0 0 18px}.device-row{display:grid;grid-template-columns:1fr auto;gap:10px;align-items:center}.device-row label{font-size:.85rem;font-weight:700}.device-row select{width:100%;margin-top:5px}.device-status{font-size:.84rem;color:#43584a;background:#f2f6f1;border-radius:9px;padding:10px 12px;margin:14px 0 20px}.field{margin:15px 0}.field label{display:block;font-weight:700;font-size:.92rem;margin-bottom:6px}.field small{display:block;color:#737d76;font-size:.78rem;margin-top:5px}.color-row{display:flex;gap:14px;flex-wrap:wrap;margin:12px 0 4px}.color-opt{display:inline-flex;align-items:center;gap:6px;font-size:.86rem;font-weight:700;color:#8e241c;cursor:pointer;user-select:none}.color-opt input{width:auto;margin:0;accent-color:#c63129}input,textarea,button,select{font:inherit;border-radius:9px}input,textarea,select{width:100%;border:1px solid #c8cec6;background:#fff;color:#1d2924;padding:11px 12px;min-width:0}textarea{resize:vertical;min-height:88px}input:focus-visible,textarea:focus-visible,select:focus-visible,button:focus-visible{outline:3px solid #dfaa58;outline-offset:2px}.counter{text-align:right;color:#747e77;font-size:.75rem;margin-top:3px}.send-row{display:flex;align-items:center;gap:12px;margin-top:17px}.primary{border:0;background:#1e4a37;color:#fff;padding:12px 20px;font-weight:750;cursor:pointer;min-height:46px}.primary:hover{background:#173a2c}.primary:disabled{opacity:.55;cursor:wait}.secondary{border:1px solid #d5dbd4;background:#f5f7f3;color:#294433;padding:9px 13px;cursor:pointer}.send-help{font-size:.78rem;color:#747e77}.message-status{min-height:46px;margin:16px 0 0;padding:11px 13px;border-radius:9px;background:#f6f4ed;color:#4b554d;font-size:.86rem}.preview-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:14px}.preview-head p{margin:0;color:#6e7971;font-size:.8rem}.screen-frame{border-radius:12px;padding:14px;background:#29332e;box-shadow:inset 0 0 0 1px #18211d}.screen{display:block;width:100%;height:auto;aspect-ratio:296/152;background:#fff;image-rendering:pixelated;border-radius:2px}.screen-meta{display:flex;justify-content:space-between;gap:12px;margin-top:11px;color:#68736c;font-size:.78rem}.preview-caption{border-top:1px solid #e7e8e2;margin-top:16px;padding-top:13px;color:#69746d;font-size:.83rem}.details{margin-top:18px}.details summary{cursor:pointer;font-size:.83rem;color:#58655d}.details pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7f3;padding:12px;border-radius:9px;max-height:220px;overflow:auto;font-size:.74rem}.hidden{display:none}button{transition:background-color .15s ease,transform .15s ease}button:active{transform:translateY(1px)}@media(max-width:760px){body{padding:20px 12px 36px}.topbar{display:block}.status{display:inline-block;margin-top:14px}.workspace{grid-template-columns:1fr}.panel{padding:18px}.preview-panel{grid-row:1}.screen-frame{padding:9px}.device-row{grid-template-columns:1fr}.send-row{align-items:flex-start;flex-direction:column}.primary{width:100%}}@media(prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;transition:none!important}}
/* Keep every surface white so the authoring screen and e-paper preview agree. */
:root,html,body{background:#fff}.panel{box-shadow:0 4px 18px #263b2e08;border-color:#e5e7e2}.device-status,.message-status,.secondary,.details pre{background:#fff;border:1px solid #e5e7e2}.screen-frame{background:#fff;border:1px solid #d9ddd8;box-shadow:none}.screen{image-rendering:pixelated}
</style>
<main class="app">
  <header class="topbar"><div><p class="eyebrow">TEACHER LOCATION / MESSAGE</p><h1>教員the room</h1><p class="intro">現在地とメッセージを登録すると、電子ペーパーへ表示します。</p></div><p id="status" class="status" role="status" aria-live="polite">Workerに接続しています…</p></header>
  <section id="controls" class="workspace hidden" aria-label="教員メッセージの登録">
    <div class="panel editor-panel"><h2>表示内容を登録</h2><p class="panel-intro">入力内容は画面プレビューと同じレイアウトでPicoに届きます。</p>
      <div class="device-row"><div><label for="device-select">操作する端末</label><select id="device-select"></select></div><button id="refresh" class="secondary" type="button">状態を更新</button></div>
      <p id="device-status" class="device-status">Picoからの最終通信を確認しています…</p>
      <form id="form">
        <div class="field"><label for="location">現在いる場所</label><input id="location" maxlength="20" required autocomplete="off" placeholder="例：体育館前、2階職員室"><small>場所は上段、メッセージは下段に表示します。</small></div>
        <div class="field"><label for="teacher-message">教員からのメッセージ</label><textarea id="teacher-message" maxlength="72" required placeholder="例：授業中です。15時ごろ職員室へ戻ります。"></textarea><div id="counter" class="counter">0 / 72</div></div>
        <div class="color-row"><label class="color-opt"><input id="loc-red" type="checkbox">現在地を赤文字にする</label><label class="color-opt"><input id="msg-red" type="checkbox">メッセージを赤文字にする</label></div>
        <div class="send-row"><button id="send" class="primary" type="submit">電子ペーパーに登録</button><span class="send-help">更新後、通常5秒以内に端末へ反映します。</span></div>
      </form>
      <p id="message-status" class="message-status" aria-live="polite">入力した内容のプレビューを確認して登録してください。</p>
    </div>
    <div class="panel preview-panel"><div class="preview-head"><div><h2>電子ペーパーのプレビュー</h2><p>入力に合わせてリアルタイム更新</p></div><p>296 × 152 px</p></div>
      <div class="screen-frame"><canvas id="screen" class="screen" width="296" height="152" role="img" aria-label="電子ペーパー表示のプレビュー"></canvas></div>
      <div class="screen-meta"><span id="fit-status">フォントを読み込んでいます</span><span>横向き / Pico e-Paper 2.66</span></div><p class="preview-caption">日本語フォントをブラウザで読み込み、表示と同じ画素データをPicoへ送ります。</p>
    </div>
  </section>
  <details class="details"><summary>端末の通信記録</summary><pre id="result" aria-live="polite"></pre></details>
</main>
<script>
const statusEl=document.querySelector('#status'),controls=document.querySelector('#controls'),result=document.querySelector('#result'),deviceStatus=document.querySelector('#device-status'),messageStatus=document.querySelector('#message-status'),deviceSelect=document.querySelector('#device-select'),locationInput=document.querySelector('#location'),messageInput=document.querySelector('#teacher-message'),locRedInput=document.querySelector('#loc-red'),msgRedInput=document.querySelector('#msg-red'),counter=document.querySelector('#counter'),canvas=document.querySelector('#screen'),ctx=canvas.getContext('2d',{willReadFrequently:true}),sendButton=document.querySelector('#send');
const W=296,H=152,PLANE_BYTES=W*H/8,JP='"Noto Sans JP","Apple SD Gothic Neo","Hiragino Sans","Yu Gothic",Meiryo,sans-serif',fitStatus=document.querySelector('#fit-status');
let tokens={};try{tokens=JSON.parse(localStorage.getItem('picoControlTokens')||'{}')||{}}catch{}if(!Object.keys(tokens).length&&localStorage.getItem('picoControlToken'))tokens.legacy=localStorage.getItem('picoControlToken');
let selectedDevice=localStorage.getItem('picoSelectedDevice')||Object.keys(tokens)[0]||'',refreshing=false,editorDirty=false;
function tokenForSelected(){return tokens[selectedDevice]||''}function persistTokens(){localStorage.setItem('picoControlTokens',JSON.stringify(tokens));localStorage.setItem('picoSelectedDevice',selectedDevice)}
function deviceLabel(id){return id==='legacy'?'登録済み端末':'Pico ••••'+id.slice(-6)}
function renderDevices(){deviceSelect.replaceChildren();for(const id of Object.keys(tokens)){const option=document.createElement('option');option.value=id;option.textContent=deviceLabel(id);deviceSelect.append(option)}deviceSelect.value=selectedDevice;controls.classList.toggle('hidden',!tokenForSelected())}
function ago(unix){if(!unix)return'まだ通信なし';const seconds=Math.max(0,Math.floor(Date.now()/1000-unix));if(seconds<60)return seconds+'秒前';if(seconds<3600)return Math.floor(seconds/60)+'分前';return Math.floor(seconds/3600)+'時間前'}
async function api(path,options={},authToken=tokenForSelected()){const headers={...(options.headers||{})};if(authToken)headers.authorization='Bearer '+authToken;const response=await fetch(path,{...options,headers});const body=await response.json().catch(()=>({error:'応答を読み取れません'}));if(!response.ok)throw new Error(body.error||('HTTP '+response.status));return body}
function wrapText(text,width,font){ctx.font=font;const lines=[];for(const segment of String(text||'').split(/\\r?\\n/)){let line='';for(const char of Array.from(segment)){if(line&&ctx.measureText(line+char).width>width){lines.push(line);line=char}else line+=char}lines.push(line)}return lines}
function drawFitted(text,x,y,width,height,maxSize,minSize,color,weight=700){let size=maxSize,lines=[];for(;size>=minSize;size--){lines=wrapText(text,width,weight+' '+size+'px '+JP);if(lines.length*(size+2)<=height)break}size=Math.max(size,minSize);ctx.font=weight+' '+size+'px '+JP;ctx.fillStyle=color;const lineHeight=size+2,maxLines=Math.max(1,Math.floor(height/lineHeight));let clipped=lines.length>maxLines;if(clipped){lines=lines.slice(0,maxLines);let tail=Array.from(lines[maxLines-1]||'');while(tail.length&&ctx.measureText(tail.join('')+'…').width>width)tail.pop();lines[maxLines-1]=tail.join('')+'…'}for(let i=0;i<lines.length;i++)ctx.fillText(lines[i],x,y+i*lineHeight);return{clipped:clipped,size:size,lines:lines.length}}
function binaryData(){const image=ctx.getImageData(0,0,W,H),data=image.data,black=new Uint8Array(PLANE_BYTES),red=new Uint8Array(PLANE_BYTES);black.fill(255);red.fill(255);for(let y=0;y<H;y++)for(let x=0;x<W;x++){const p=(y*W+x)*4,index=(y*W+x)>>3,mask=~(1<<(x&7)),r=data[p],g=data[p+1],b=data[p+2],isRed=r>125&&r>g*1.24&&r>b*1.16,isBlack=!isRed&&(r+g+b)/3<190;if(isRed){red[index]&=mask;data[p]=214;data[p+1]=49;data[p+2]=41}else if(isBlack){black[index]&=mask;data[p]=24;data[p+1]=31;data[p+2]=27}else{data[p]=255;data[p+1]=255;data[p+2]=255}data[p+3]=255}ctx.putImageData(image,0,0);return{black:black,red:red}}
function base64(bytes){let binary='';for(let i=0;i<bytes.length;i++)binary+=String.fromCharCode(bytes[i]);return btoa(binary)}
function hasUnsupportedChars(text){return /[\\p{Extended_Pictographic}\\u0000-\\u0008\\u000B\\u000C\\u000E-\\u001F\\u007F]/u.test(String(text||''))}
function drawPreview(){ctx.fillStyle='#fff';ctx.fillRect(0,0,W,H);ctx.font='bold 12px '+JP;ctx.fillStyle='#171d19';ctx.fillText('教員the room',9,16);ctx.fillStyle='#d9ddd8';ctx.fillRect(9,21,278,1);
  const locColor=locRedInput.checked?'#d63129':'#171d19',msgColor=msgRedInput.checked?'#d63129':'#171d19';
  const place=locationInput.value.trim()||'場所を入力';ctx.font='bold 9px '+JP;ctx.fillStyle=locColor;ctx.fillText('現在地',10,33);const placeLayout=drawFitted(place,10,66,276,34,32,18,locColor);ctx.fillStyle='#d9ddd8';ctx.fillRect(9,76,278,1);
  const message=messageInput.value.trim()||'メッセージを入力';const messageLayout=drawFitted(message,10,96,276,54,16,10,msgColor,500);
  const badChars=hasUnsupportedChars(locationInput.value+' '+messageInput.value);
  canvas.dataset.clipped=String(placeLayout.clipped||messageLayout.clipped);fitStatus.textContent=badChars?'絵文字など電子ペーパーで崩れやすい文字が含まれています':(canvas.dataset.clipped==='true'?'文字数を減らしてください':'文字は全て表示');canvas.setAttribute('aria-label','電子ペーパーのプレビュー。現在地 '+place+'。メッセージ '+message+(canvas.dataset.clipped==='true'?'。文字をすべて表示できません':'。全ての文字を表示しています'));return binaryData()}
function syncEditor(message){locationInput.value=message?.location||'';messageInput.value=message?.message||'';counter.textContent=Array.from(messageInput.value).length+' / 72';editorDirty=false;drawPreview()}
async function refreshTelemetry(){if(refreshing||!tokenForSelected())return;refreshing=true;try{const data=await api('/api/control/telemetry');if(selectedDevice==='legacy'&&data.device?.device_id){tokens[data.device.device_id]=tokens.legacy;delete tokens.legacy;selectedDevice=data.device.device_id;persistTokens();renderDevices()}const device=data.device||{};deviceStatus.textContent='Pico最終ポーリング: '+ago(device.last_seen_at)+(device.last_seen_at?'（'+new Date(device.last_seen_at*1000).toLocaleTimeString()+'）':'');const message=data.message;messageStatus.textContent=message?('送信内容: '+(message.location||'場所未設定')+' / '+(message.message||'')+'　・画面反映: '+(message.delivered_at?ago(Math.floor(Date.parse(message.delivered_at)/1000)):'Pico取得待ち')):'まだ表示内容は登録されていません。';if(!editorDirty)syncEditor(message);result.textContent=JSON.stringify(data.telemetry||[],null,2);statusEl.textContent=device.last_seen_at&&Date.now()/1000-device.last_seen_at<45?'Picoはオンラインです':'Picoからの通信待ちです';statusEl.classList.toggle('online',statusEl.textContent==='Picoはオンラインです');statusEl.classList.toggle('offline',statusEl.textContent!=='Picoはオンラインです')}catch(error){result.textContent=error.message;deviceStatus.textContent='Pico最終ポーリングを取得できません';statusEl.textContent='端末状態の取得に失敗しました';statusEl.classList.add('offline')}finally{refreshing=false}}
async function claimFromQr(){const code=new URLSearchParams(location.hash.slice(1)).get('pair');if(!code)return false;statusEl.textContent='端末を登録しています…';try{const data=await api('/api/pair/claim',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({code})},'');tokens[data.device_id]=data.control_token;selectedDevice=data.device_id;persistTokens();history.replaceState(null,'',location.pathname+location.search);renderDevices();statusEl.textContent='登録しました。端末一覧から操作するPicoを選べます。';await refreshTelemetry()}catch(error){statusEl.textContent='登録できませんでした: '+error.message}return true}
locationInput.addEventListener('input',()=>{editorDirty=true;drawPreview()});messageInput.addEventListener('input',()=>{editorDirty=true;counter.textContent=Array.from(messageInput.value).length+' / 72';drawPreview()});locRedInput.addEventListener('change',drawPreview);msgRedInput.addEventListener('change',drawPreview);deviceSelect.onchange=()=>{selectedDevice=deviceSelect.value;persistTokens();editorDirty=false;refreshTelemetry()};document.querySelector('#refresh').onclick=refreshTelemetry;
document.querySelector('#form').onsubmit=async event=>{event.preventDefault();if(!event.currentTarget.reportValidity())return;sendButton.disabled=true;messageStatus.textContent='表示データを作成して登録しています…';try{await document.fonts.load('bold 16px '+JP,locationInput.value+' '+messageInput.value);await document.fonts.ready;const planes=drawPreview();await api('/api/control/message',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({message:messageInput.value,location:locationInput.value,bitmap_black:base64(planes.black),bitmap_red:base64(planes.red)})});editorDirty=false;messageStatus.textContent='登録しました。Picoの次回ポーリング後に画面反映を確認します。';await refreshTelemetry()}catch(error){messageStatus.textContent='登録に失敗しました: '+error.message}finally{sendButton.disabled=false}};
drawPreview();document.fonts.load('bold 16px '+JP,'日本語 教員案内 場所 メッセージ').then(drawPreview);(async()=>{renderDevices();const paired=await claimFromQr();if(!paired&&tokenForSelected())await refreshTelemetry();else if(!paired){try{await api('/api/health',{},'');statusEl.textContent='端末のQRをスマホで読み取ってください。'}catch(error){statusEl.textContent=error.message}}setInterval(refreshTelemetry,5000)})();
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
  const device = await env.DB.prepare("SELECT device_id, paired_at FROM devices WHERE token_hash = ?")
    .bind(await hash(value)).first<{ device_id: string; paired_at: number | null }>();
  if (!device) return null;
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare("UPDATE devices SET last_seen_at = ? WHERE device_id = ?")
    .bind(now, device.device_id).run();
  return device;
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
      return json({ control_token: controlToken, device_id: session.device_id });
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
        const row = await env.DB.prepare("SELECT message, location, bitmap_black, bitmap_red, updated_at FROM device_messages WHERE device_id = ?")
          .bind(device.device_id).first<{ message: string; location: string; bitmap_black: string | null; bitmap_red: string | null; updated_at: string }>();
        if (row && url.searchParams.get("since") === row.updated_at) return json({ unchanged: true, updated_at: row.updated_at });
        return json(row || { message: "", updated_at: null });
      }
      if (url.pathname === "/api/device/message/ack" && request.method === "POST") {
        const body = await bodyJson(request);
        if (typeof body?.updated_at !== "string") return json({ error: "invalid updated_at" }, 400);
        const result = await env.DB.prepare("UPDATE device_messages SET delivered_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE device_id = ? AND updated_at = ?")
          .bind(device.device_id, body.updated_at).run();
        return json({ ok: true, delivered: (result.meta.changes ?? 0) > 0 });
      }
      return json({ error: "not found" }, 404);
    }

    if (url.pathname.startsWith("/api/control/")) {
      const control = await controlDeviceFor(request, env);
      if (!control) return json({ error: "unauthorized" }, 401);
      if (url.pathname === "/api/control/message" && request.method === "POST") {
        const body = await bodyJson(request);
        const message = typeof body?.message === "string" ? body.message.trim() : "";
        const location = typeof body?.location === "string" ? body.location.trim() : "場所未設定";
        const bitmapBlack = body?.bitmap_black;
        const bitmapRed = body?.bitmap_red;
        if (!message || message.length > 72) return json({ error: "teacher message must be 1–72 characters" }, 400);
        if (!location || location.length > 20) return json({ error: "location must be 1–20 characters" }, 400);
        const hasBitmap = typeof bitmapBlack === "string" || typeof bitmapRed === "string";
        if (hasBitmap && (typeof bitmapBlack !== "string" || typeof bitmapRed !== "string" || bitmapBlack.length !== 7500 || bitmapRed.length !== 7500
          || !/^[A-Za-z0-9+/]+={0,2}$/.test(bitmapBlack) || !/^[A-Za-z0-9+/]+={0,2}$/.test(bitmapRed))) {
          return json({ error: "invalid 296×152 monochrome image planes" }, 400);
        }
        const updatedAt = new Date().toISOString();
        await env.DB.prepare("INSERT INTO device_messages (device_id, message, location, bitmap_black, bitmap_red, updated_at, delivered_at) VALUES (?, ?, ?, ?, ?, ?, NULL) ON CONFLICT(device_id) DO UPDATE SET message=excluded.message, location=excluded.location, bitmap_black=excluded.bitmap_black, bitmap_red=excluded.bitmap_red, updated_at=excluded.updated_at, delivered_at=NULL")
          .bind(control.device_id, message, location, bitmapBlack, bitmapRed, updatedAt).run();
        return json({ ok: true, updated_at: updatedAt });
      }
      if (url.pathname === "/api/control/telemetry" && request.method === "GET") {
        const [device, rows, message] = await Promise.all([
          env.DB.prepare("SELECT device_id, paired_at, last_seen_at FROM devices WHERE device_id = ?")
            .bind(control.device_id).first(),
          env.DB.prepare("SELECT id, created_at, payload FROM telemetry WHERE device_id = ? ORDER BY id DESC LIMIT 20")
            .bind(control.device_id).all(),
          env.DB.prepare("SELECT message, location, updated_at, delivered_at FROM device_messages WHERE device_id = ?")
            .bind(control.device_id).first(),
        ]);
        return json({ device, telemetry: rows.results, message });
      }
      return json({ error: "not found" }, 404);
    }
    return json({ error: "not found" }, 404);
  },
} satisfies ExportedHandler<Env>;
