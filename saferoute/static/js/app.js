'use strict';
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const S = {user: null, src: null, dst: null, routes: [], sel: 0, map: null, pick: false, watch: null, pickCb: null, myPos: null};
const HG = {accident: {i: '💥', c: '#ef4444', n: 'Accident-prone location'}, light: {i: '💡', c: '#f59e0b', n: 'Poorly lit street'},
            surface: {i: '🚧', c: '#fb923c', n: 'Damaged footpath / pothole'}, report: {i: '⚠️', c: '#a855f7', n: 'Reported hazard'}};
const CAT = {accident: 'Accident-prone location', poor_lighting: 'Poor lighting', streetlight_failure: 'Streetlight failure', damaged_footpath: 'Broken footpath', pothole: 'Pothole', unsafe_area: 'Unsafe walking area', other: 'Other pedestrian hazard'};
const grp = c => c === 'accident' ? 'accident' : /light/.test(c) ? 'light' : /footpath|pothole/.test(c) ? 'surface' : 'report';
const STATUS = {demo: 'Demonstration data (not verified)', verified: 'Verified by admin', pending: 'Pending verification'};

function toast(msg, type = '') { const t = $('#toast'); t.textContent = msg; t.className = 'show ' + type; clearTimeout(toast.t); toast.t = setTimeout(() => t.className = '', 4500); }
async function api(path, opt = {}) {
  const o = {credentials: 'same-origin', ...opt};
  if (opt.body && !(opt.body instanceof FormData)) { o.headers = {'Content-Type': 'application/json'}; o.body = JSON.stringify(opt.body); }
  let r; try { r = await fetch(path, o); } catch { throw new Error('Network error. Check your connection and that the server is running.'); }
  let j = {}; try { j = await r.json(); } catch {}
  if (r.status === 401 && S.user) { S.user = null; show('auth'); }
  if (!r.ok) throw new Error(j.error || `Request failed (${r.status})`);
  return j;
}
const post = (p, body) => api(p, {method: 'POST', body});
const hav = (a, b) => { const R = 6371000, r = Math.PI / 180, dl = (b[0] - a[0]) * r, dn = (b[1] - a[1]) * r;
  const h = Math.sin(dl / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dn / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); };

/* ---------- views & auth ---------- */
function show(v) {
  ['welcome', 'auth', 'app'].forEach(n => $('#view-' + n).hidden = n !== v);
  if (v === 'app') { initMap(); setTimeout(() => S.map.invalidateSize(), 100); }
}
function authTab(t) {
  if (t === 'welcome') return show('welcome');
  show('auth');
  const titles = {login: 'Log in', register: 'Create account', forgot: 'Reset password', reset: 'Choose a new password'};
  $('#auth-title').textContent = titles[t]; $('#auth-msg').textContent = ''; $('#auth-msg').className = 'msg';
  $$('form[data-form]').forEach(f => f.hidden = f.dataset.form !== t);
}
document.addEventListener('click', e => { const g = e.target.closest('[data-go]'); if (g) { e.preventDefault(); authTab(g.dataset.go); } });
$$('form[data-form]').forEach(f => f.addEventListener('submit', async e => {
  e.preventDefault(); const kind = f.dataset.form, msg = $('#auth-msg'), btn = $('button', f);
  const body = Object.fromEntries(new FormData(f)); if (kind === 'reset') body.token = new URLSearchParams(location.search).get('reset');
  btn.disabled = true; msg.textContent = ''; msg.className = 'msg';
  try {
    const j = await post('/api/' + kind, body);
    if (j.user) { S.user = j.user; enterApp(); f.reset(); }
    else { msg.textContent = j.message; msg.className = 'msg ok'; if (kind === 'reset') { history.replaceState({}, '', '/'); setTimeout(() => authTab('login'), 1500); } }
  } catch (er) { msg.textContent = er.message; } finally { btn.disabled = false; }
}));

function enterApp() {
  $('#hello').textContent = 'Hello, ' + S.user.name.split(' ')[0];
  $('#admin-link').hidden = S.user.role !== 'admin';
  $('#search-screen').hidden = false;
  show('app'); loadHazards();
}

/* ---------- map ---------- */
function initMap() {
  if (S.map) return;
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {maxZoom: 19, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics'});
  const dark = L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {maxZoom: 19, attribution: '© OpenStreetMap contributors © CARTO'});
  const osm = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '© OpenStreetMap contributors'});
  S.map = L.map('map', {layers: [sat]}).setView([12.9716, 77.5946], 13);
  S.routeLayer = L.layerGroup().addTo(S.map); S.hazLayer = L.layerGroup().addTo(S.map); S.poiLayer = L.layerGroup().addTo(S.map);
  L.control.layers({'Satellite': sat, 'Dark map': dark, 'OpenStreetMap': osm}, {'Hazard markers': S.hazLayer}, {position: 'topright'}).addTo(S.map);
  S.map.on('click', e => { if (S.pick) { S.pick = false; $('#pickhint').hidden = true; S.pickCb && S.pickCb(e.latlng.lat, e.latlng.lng); } });
}
const icon = (html, cls = '', sz = 30) => L.divIcon({html, className: '', iconSize: [sz, sz], iconAnchor: [sz / 2, sz / 2]});
async function loadHazards() {
  try {
    const {hazards} = await api('/api/hazards'); S.hazLayer.clearLayers();
    hazards.forEach(h => { const g = HG[grp(h.category)];
      L.marker([h.lat, h.lng], {icon: icon(`<div class="hzmark" style="background:${g.c};${h.status === 'pending' ? 'opacity:.6;border-style:dashed' : ''}">${g.i}</div>`)})
        .bindPopup(`<b>${esc(g.n)}</b><br>${esc(CAT[h.category])}<br>${esc(h.description)}<br><b>Location:</b> ${esc(h.location_name || h.lat.toFixed(5) + ', ' + h.lng.toFixed(5))}<br><b>Reported:</b> ${esc(h.reported_on)}<br><b>Status:</b> ${esc(STATUS[h.status])}${h.photo ? `<br><img src="${esc(h.photo)}" style="max-width:180px;margin-top:6px;border-radius:6px">` : ''}`)
        .addTo(S.hazLayer); });
  } catch (e) { toast('Could not load hazard markers: ' + e.message, 'error'); }
}

/* ---------- location inputs ---------- */
function setLoc(key, loc) {
  S[key] = loc; const ids = key === 'src' ? ['#src-in', '#s-src'] : ['#dst-in', '#s-dst'];
  ids.forEach(i => $(i).value = loc.name);
  if (S.map) { S[key + 'M']?.remove(); S[key + 'M'] = L.marker([loc.lat, loc.lng], {icon: icon(`<div style="font-size:30px;filter:drop-shadow(0 2px 3px #000)">${key === 'src' ? '🔵' : '📍'}</div>`)}).addTo(S.map).bindTooltip(key === 'src' ? 'Source' : 'Destination'); }
}
function bindLoc(input, key) {
  const list = input.parentElement.querySelector('.ac'); let timer, idx = -1;
  const close = () => { list.innerHTML = ''; idx = -1; };
  input.addEventListener('input', () => {
    S[key] = null; clearTimeout(timer); const q = input.value.trim(); $$(`[data-bind=${key}]`).forEach(i => i !== input && (i.value = input.value));
    if (q.length < 3) return close();
    timer = setTimeout(async () => {
      try { const {results} = await api('/api/geocode?q=' + encodeURIComponent(q)); close();
        if (!results.length) { list.innerHTML = '<li>No matches in Bengaluru</li>'; return; }
        results.forEach(r => { const li = document.createElement('li'); li.textContent = r.name; li.onmousedown = ev => { ev.preventDefault(); setLoc(key, r); close(); }; list.appendChild(li); });
      } catch (e) { list.innerHTML = `<li>${esc(e.message)}</li>`; }
    }, 600);
  });
  input.addEventListener('keydown', e => { const li = $$('li', list); if (!li.length) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); idx = (idx + (e.key === 'ArrowDown' ? 1 : -1) + li.length) % li.length; li.forEach((l, i) => l.setAttribute('aria-selected', i === idx)); }
    else if (e.key === 'Enter' && idx >= 0) { e.preventDefault(); li[idx].dispatchEvent(new MouseEvent('mousedown')); } });
  input.addEventListener('blur', () => setTimeout(close, 150));
}
[['#src-in', 'src'], ['#s-src', 'src'], ['#dst-in', 'dst'], ['#s-dst', 'dst']].forEach(([s, k]) => { $(s).dataset.bind = k; bindLoc($(s), k); });

function getPosition() {
  return new Promise((res, rej) => {
    if (!navigator.geolocation) return rej(new Error('This browser does not support location. Enter your source manually.'));
    navigator.geolocation.getCurrentPosition(p => res(p), e => rej(new Error(
      e.code === 1 ? 'Location permission was denied. Enter your source manually, or allow location in your browser settings.' :
      e.code === 2 ? 'Your location is unavailable right now. Enter your source manually.' : 'Locating you took too long. Try again or enter your source manually.')),
      {enableHighAccuracy: true, timeout: 12000, maximumAge: 10000});
  });
}
function showMe(lat, lng) { S.myPos = [lat, lng]; S.meM?.remove(); S.meM = L.marker([lat, lng], {icon: icon('<div class="me"></div>', '', 18), zIndexOffset: 1000}).addTo(S.map).bindTooltip('You are here'); }
async function useMyLocation(msgEl) {
  if (msgEl) { msgEl.textContent = 'Finding your location…'; msgEl.className = 'msg ok'; }
  try {
    const p = await getPosition(), lat = p.coords.latitude, lng = p.coords.longitude;
    if (lat < 12.7 || lat > 13.25 || lng < 77.35 || lng > 77.85) throw new Error('You appear to be outside Bengaluru. SafeRoute covers Bengaluru only; enter a source manually.');
    showMe(lat, lng); let name = `Current location (${lat.toFixed(4)}, ${lng.toFixed(4)})`;
    try { name = (await api(`/api/reverse?lat=${lat}&lng=${lng}`)).name; } catch {}
    setLoc('src', {name, lat, lng}); S.map.setView([lat, lng], 15);
    if (msgEl) { msgEl.textContent = 'Source set to your current location.'; }
    return true;
  } catch (e) { if (msgEl) { msgEl.textContent = e.message; msgEl.className = 'msg'; } else toast(e.message, 'error'); return false; }
}
$('#s-gps').onclick = () => useMyLocation($('#gps-msg'));
$('#src-gps').onclick = () => useMyLocation();
$('#map-locate').onclick = async () => { try { const p = await getPosition(); showMe(p.coords.latitude, p.coords.longitude); S.map.setView(S.myPos, 16); } catch (e) { toast(e.message, 'error'); } };

/* ---------- route search & display ---------- */
async function resolve(key) {
  if (S[key]) return S[key];
  const txt = $(key === 'src' ? '#src-in' : '#dst-in').value.trim() || $(key === 'src' ? '#s-src' : '#s-dst').value.trim();
  if (!txt) throw new Error(key === 'src' ? 'Enter a source or use your current location.' : 'Enter a destination in Bengaluru.');
  const {results} = await api('/api/geocode?q=' + encodeURIComponent(txt));
  if (!results.length) throw new Error(`Could not find "${txt}" in Bengaluru. Try a more specific place name.`);
  setLoc(key, results[0]); return results[0];
}
async function findRoutes(hourSel) {
  const btns = ['#find-top', '#s-find']; btns.forEach(b => { $(b).disabled = true; });
  const label = $('#find-top').textContent; $('#find-top').textContent = 'Analysing…';
  try {
    const src = await resolve('src'), dst = await resolve('dst');
    const sv = $('#s-time').value; const hour = hourSel ?? (sv === 'now' ? new Date().getHours() : +sv);
    $('#search-screen').hidden = true; initMap(); S.map.invalidateSize();
    const j = await post('/api/routes', {source: src, destination: dst, hour});
    S.routes = j.routes; S.meta = j.meta; S.note = j.recommendation_note; S.sel = 0; drawRoutes(); renderCards(); renderDetails();
    if (!S.routes.some(r => r.recommended)) toast('Not enough safety data to recommend a route here.', 'error');
  } catch (e) { toast(e.message, 'error'); } finally { btns.forEach(b => { $(b).disabled = false; }); $('#find-top').textContent = label; }
}
$('#ss-form').addEventListener('submit', e => { e.preventDefault(); findRoutes(); });
$('#find-top').onclick = () => findRoutes();
$('#s-skip').onclick = e => { e.preventDefault(); $('#search-screen').hidden = true; S.map.invalidateSize(); };

function drawRoutes() {
  S.routeLayer.clearLayers(); let all = [];
  S.routes.forEach((r, i) => { r._pl = L.polyline(r.coords, {color: r.color, weight: i === S.sel ? 9 : 6, opacity: i === S.sel ? 1 : .6, lineJoin: 'round'}).addTo(S.routeLayer)
    .bindTooltip(`${r.label}: ${r.score ?? '—'}${r.score != null ? '/100' : ''}`, {sticky: true}).on('click', () => selectRoute(i)); all = all.concat(r.coords); });
  S.routes[S.sel]?._pl.bringToFront(); if (all.length) S.map.fitBounds(L.latLngBounds(all), {padding: [40, 40]});
}
function selectRoute(i) { S.sel = i; S.routes.forEach((r, k) => r._pl.setStyle({weight: k === i ? 9 : 6, opacity: k === i ? 1 : .6})); S.routes[i]._pl.bringToFront(); renderCards(); renderDetails(); }
function renderCards() {
  $('#routes').innerHTML = S.routes.map((r, i) => `<div class="rc ${r.level} ${i === S.sel ? 'sel' : ''}" data-i="${i}" tabindex="0" role="button" aria-label="${esc(r.label)}">
    <div class="hd"><span>${i === S.sel ? '◉' : '○'} ${esc(r.label)}${r.recommended ? ' <span class="rec">– Recommended</span>' : ''}</span><span class="badge ${r.level}">${esc(r.badge)}</span></div>
    <div class="nums"><span class="s" style="color:${r.color}">${r.score ?? '—'}${r.score != null ? '<small> / 100</small>' : ''}</span><span>🚶 ${r.distance_km} km</span><span>🕒 ${r.duration_min} min</span></div>
    <div class="tiny">🛣️ ${esc(r.road_summary || '')}</div><ul>${r.reasons.slice(0, 3).map(x => `<li>${x.type === 'good' ? '✅' : x.type === 'warn' ? '🟡' : '🔴'} ${esc(x.text)}</li>`).join('')}</ul></div>`).join('');
  $$('.rc').forEach(c => { c.onclick = () => selectRoute(+c.dataset.i); c.onkeydown = e => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), selectRoute(+c.dataset.i)); });
  $('#select-route').disabled = false;
}
function renderDetails() {
  const r = S.routes[S.sel]; if (!r) return; const cls = v => ({Good: 'good', Low: 'good', Moderate: 'warn', Poor: 'bad', High: 'bad'}[v] || 'unk');
  $('#dgrid').innerHTML = `<div style="display:flex;gap:10px;align-items:center"><span style="font-size:34px">${r.level === 'green' ? '🛡️' : r.level === 'unknown' ? '❔' : '⚠️'}</span><div><small class="muted">Safety Score (lower = safer)</small><div class="score" style="color:${r.color}">${r.score ?? '—'}<small>${r.score != null ? ' / 100' : ''}</small></div><small style="color:${r.color}">(${esc(r.label)})</small></div></div>
    <div class="c">☀️ Lighting Quality<b class="${cls(r.lighting)}">${esc(r.lighting)}</b></div><div class="c">🛣️ Road Condition<b class="${cls(r.road)}">${esc(r.road)}</b></div>
    <div class="c">⚠️ Accident Risk<b class="${cls(r.accident_risk)}">${esc(r.accident_risk)}</b></div><div class="c">👥 Public Reports<b>${r.public_reports} report${r.public_reports === 1 ? '' : 's'} (${r.hazards_total} hazards)</b></div>
    <div class="c">📍 Distance<b>${r.distance_km} km</b></div><div class="c">🕒 Est. Time<b>${r.duration_min} min</b></div><div class="roadsum">🛣️ <b>Road description:</b> ${esc(r.road_summary || '')}</div>`;
  $('#why').innerHTML = r.reasons.map(x => `${x.type === 'good' ? '✅' : x.type === 'warn' ? '🟡' : '🔴'} ${esc(x.text)}`).join('<br>') + (S.note && r.recommended ? `<br>ℹ️ ${esc(S.note)}` : '');
  const m = S.meta; $('#datanote').textContent = m ? `Data: ${m.osm_available ? 'real OpenStreetMap road attributes' : `OpenStreetMap unavailable${m.osm_error ? ' (' + m.osm_error + ')' : ''}`}, ${m.data_sources.demo_records} demonstration records, ${m.data_sources.verified_user_reports} admin-verified reports, ${m.data_sources.pending_reports_not_scored} pending (not scored). Lighting/road/accident labels are inferred from these records, not measured. Model: Random Forest trained on synthetic data${r.confidence != null ? `, confidence ${Math.round(r.confidence * 100)}%` : ''}. ${m.disclaimer}` : '';
}

/* ---------- navigation ---------- */
$('#select-route').onclick = () => {
  const r = S.routes[S.sel]; if (!r) return; if (!navigator.geolocation) return toast('Live navigation needs location support.', 'error');
  S.routes.forEach((x, i) => i !== S.sel && S.routeLayer.removeLayer(x._pl)); S.map.fitBounds(r._pl.getBounds(), {padding: [40, 40]});
  $('#navbar').hidden = false; $('#nav-text').textContent = `Navigating ${r.label}… waiting for GPS`;
  S.watch = navigator.geolocation.watchPosition(p => {
    const pos = [p.coords.latitude, p.coords.longitude]; showMe(...pos); S.map.panTo(pos);
    let bi = 0, bd = 1e12; r.coords.forEach((c, i) => { const d = hav(pos, c); if (d < bd) { bd = d; bi = i; } });
    let rem = 0; for (let i = bi; i < r.coords.length - 1; i++) rem += hav(r.coords[i], r.coords[i + 1]);
    $('#nav-text').textContent = rem < 30 ? `You have arrived (${r.label}).` : `${r.label}: ${(rem / 1000).toFixed(2)} km left` + (bd > 80 ? ' · you are off the route' : '');
  }, e => { $('#nav-text').textContent = 'GPS error: ' + e.message; }, {enableHighAccuracy: true, maximumAge: 3000});
};
$('#nav-stop').onclick = () => { navigator.geolocation.clearWatch(S.watch); $('#navbar').hidden = true; drawRoutes(); };

/* ---------- modals ---------- */
function modal(html, wide) { $('#m-body').innerHTML = html; $('.mbox').classList.toggle('wideb', !!wide); $('#modal').hidden = false; }
const closeModal = () => { $('#modal').hidden = true; $('#m-body').innerHTML = ''; S.charts?.forEach(c => c.destroy()); S.charts = []; };
$('#m-close').onclick = closeModal; $('#modal').addEventListener('mousedown', e => e.target.id === 'modal' && closeModal());
document.addEventListener('keydown', e => e.key === 'Escape' && !$('#modal').hidden && closeModal());
$('#user-btn').onclick = () => $('#user-menu').hidden = !$('#user-menu').hidden;
document.addEventListener('click', e => { if (!e.target.closest('.user')) $('#user-menu').hidden = true; });
document.addEventListener('click', e => { const a = e.target.closest('[data-act]'); if (!a) return; $('#user-menu').hidden = true; ({emergency, report: reportModal, share: shareLocation, review: reviewModal, profile: profileModal, admin: adminModal, logout}[a.dataset.act] || (() => {}))(); });
async function logout() { try { await post('/api/logout'); } catch {} S.user = null; S.routes = []; location.href = '/'; }

async function shareLocation() {
  try {
    const p = await getPosition(), url = `https://www.openstreetmap.org/?mlat=${p.coords.latitude}&mlon=${p.coords.longitude}#map=17/${p.coords.latitude}/${p.coords.longitude}`;
    const text = `My current location (SafeRoute Bengaluru): ${url}`;
    if (navigator.share) { await navigator.share({title: 'My location', text}); toast('Location shared.', 'ok'); }
    else { await navigator.clipboard.writeText(text); toast('Location link copied. Paste it into any chat to share it.', 'ok'); }
  } catch (e) { if (e.name !== 'AbortError') toast(e.message || 'Could not share your location.', 'error'); }
}

async function emergency() {
  const u = S.user, c = u.emergency_phone;
  modal(`<h2>🚨 Emergency assistance</h2>
    <p class="muted">SafeRoute cannot dispatch help or send alerts by itself. Use the actions below; the call or message is only sent when you confirm it on your phone.</p>
    <a class="btn coral wide big big112" href="tel:112">📞 Call 112 (India emergency number)</a>
    <h4>Your location</h4><p id="em-loc" class="muted">Finding your location…</p>
    <h4>Emergency contact</h4>${c ? `<p>${esc(u.emergency_name || 'Contact')} · ${esc(c)}</p><div class="row" style="justify-content:flex-start;margin:0"><a class="btn ghost" href="tel:${esc(c)}">📞 Call</a><a class="btn ghost" id="em-sms" href="sms:${esc(c)}">💬 Message with location</a></div>` : '<p class="muted">No contact saved yet. Add one in Profile.</p>'}
    <h4>Nearby hospitals & police stations</h4><div id="em-poi" class="muted">Waiting for location…</div>`);
  try {
    const p = await getPosition(), lat = p.coords.latitude, lng = p.coords.longitude; showMe(lat, lng);
    const link = `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=17/${lat}/${lng}`;
    $('#em-loc').innerHTML = `${lat.toFixed(5)}, ${lng.toFixed(5)} · <a href="${link}" target="_blank" rel="noopener">open map</a> · <button class="btn small ghost" id="em-share">Share</button>`;
    $('#em-share').onclick = shareLocation;
    const sms = $('#em-sms'); if (sms) sms.href = `sms:${c}?body=${encodeURIComponent('I need help. My location: ' + link)}`;
    const q = `[out:json][timeout:20];(nwr["amenity"~"^(hospital|police)$"](around:3000,${lat},${lng}););out center 40;`;
    const r = await fetch('https://overpass-api.de/api/interpreter', {method: 'POST', body: 'data=' + encodeURIComponent(q)}); if (!r.ok) throw new Error();
    const els = (await r.json()).elements.map(e => ({n: e.tags.name || (e.tags.amenity === 'police' ? 'Police station' : 'Hospital'), t: e.tags.amenity, lat: e.lat ?? e.center?.lat, lng: e.lon ?? e.center?.lon})).filter(e => e.lat)
      .map(e => ({...e, d: hav([lat, lng], [e.lat, e.lng])})).sort((a, b) => a.d - b.d);
    S.poiLayer.clearLayers(); const pick = t => els.filter(e => e.t === t).slice(0, 5);
    const list = (t, h) => `<b>${h}</b>` + (pick(t).map(e => `<div class="item"><span>${esc(e.n)}</span><span>${(e.d / 1000).toFixed(1)} km · <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/directions?engine=fossgis_osrm_foot&route=${lat},${lng};${e.lat},${e.lng}">Directions</a></span></div>`).join('') || '<p class="muted">None found within 3 km (OpenStreetMap data).</p>');
    $('#em-poi').innerHTML = list('hospital', '🏥 Hospitals') + '<br>' + list('police', '🚓 Police stations');
    [...pick('hospital'), ...pick('police')].forEach(e => L.marker([e.lat, e.lng], {icon: icon(`<div class="hzmark" style="background:#2563eb">${e.t === 'police' ? '🚓' : '🏥'}</div>`)}).bindPopup(esc(e.n)).addTo(S.poiLayer));
  } catch (e) { $('#em-loc').textContent = e.message || 'Location unavailable.'; $('#em-poi').textContent = 'Could not load nearby services. Call 112 if you need help.'; }
}

function reportModal() {
  modal(`<h2>⚠️ Report an incident</h2><form id="rp-form">
    <label>Category<select name="category" required><option value="">Choose…</option>${Object.entries(CAT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
    <label>Location<input id="rp-loc" name="location_name" placeholder="Not set" readonly></label>
    <input type="hidden" name="lat"><input type="hidden" name="lng">
    <div class="row" style="justify-content:flex-start;margin:0 0 8px"><button type="button" class="btn ghost small" id="rp-gps">⌖ Use my location</button><button type="button" class="btn ghost small" id="rp-pick">📍 Pick on map</button></div>
    <label>Description<textarea name="description" rows="3" required minlength="5" maxlength="1000"></textarea></label>
    <label>Photo (optional, max 5 MB)<input type="file" name="photo" accept="image/jpeg,image/png,image/webp"></label>
    <button class="btn coral wide">Submit report</button><p id="rp-msg" class="msg"></p></form>
    <p class="tiny">Reports stay “pending” and are not used in risk scores until an admin verifies them.</p>`);
  const f = $('#rp-form'), setPt = async (lat, lng) => { f.lat.value = lat; f.lng.value = lng; f.location_name.value = `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
    try { f.location_name.value = (await api(`/api/reverse?lat=${lat}&lng=${lng}`)).name; } catch {} };
  $('#rp-gps').onclick = async () => { try { const p = await getPosition(); setPt(p.coords.latitude, p.coords.longitude); } catch (e) { $('#rp-msg').textContent = e.message; } };
  $('#rp-pick').onclick = () => { closeModal(); S.pick = true; $('#pickhint').hidden = false; S.pickCb = (la, ln) => { reportModal(); const f2 = $('#rp-form'); f2.lat.value = la; f2.lng.value = ln; f2.location_name.value = `${la.toFixed(5)}, ${ln.toFixed(5)}`; api(`/api/reverse?lat=${la}&lng=${ln}`).then(j => f2.location_name.value = j.name).catch(() => {}); }; };
  f.onsubmit = async e => { e.preventDefault(); if (!f.lat.value) return $('#rp-msg').textContent = 'Set a location first (use my location or pick on map).';
    try { await api('/api/reports', {method: 'POST', body: new FormData(f)}); closeModal(); toast('Report submitted. It will appear as verified after admin review.', 'ok'); loadHazards(); }
    catch (er) { $('#rp-msg').textContent = er.message; } };
}

function reviewModal() {
  const r = S.routes[S.sel]; let rating = 0;
  modal(`<h2>⭐ Review route</h2><p class="muted">${r ? `Rate ${esc(r.label)}` : 'Rate your overall experience'}</p><div class="stars" id="stars">${[1, 2, 3, 4, 5].map(n => `<button data-n="${n}" aria-label="${n} stars">★</button>`).join('')}</div>
    <label>Comment (optional)<textarea id="fb-c" rows="3" maxlength="1000"></textarea></label><button class="btn coral wide" id="fb-send">Send feedback</button><p id="fb-msg" class="msg"></p>`);
  $$('#stars button').forEach(b => b.onclick = () => { rating = +b.dataset.n; $$('#stars button').forEach(x => x.classList.toggle('on', +x.dataset.n <= rating)); });
  $('#fb-send').onclick = async () => { try { await post('/api/feedback', {rating, comment: $('#fb-c').value, route_label: r?.label}); closeModal(); toast('Thanks for your feedback.', 'ok'); } catch (e) { $('#fb-msg').textContent = e.message; } };
}

function profileModal() {
  const u = S.user;
  modal(`<h2>👤 Profile</h2><form id="pf"><label>Name<input name="name" value="${esc(u.name)}" required></label><label>Email<input value="${esc(u.email)}" disabled></label><label>Role<input value="${esc(u.role)}" disabled></label>
    <h4>Emergency contact</h4><label>Contact name<input name="emergency_name" value="${esc(u.emergency_name || '')}"></label><label>Contact phone<input name="emergency_phone" type="tel" value="${esc(u.emergency_phone || '')}" placeholder="+91…"></label>
    <button class="btn coral wide">Save profile</button><p id="pf-msg" class="msg"></p></form>`);
  $('#pf').onsubmit = async e => { e.preventDefault(); try { S.user = (await api('/api/profile', {method: 'PUT', body: Object.fromEntries(new FormData(e.target))})).user; $('#hello').textContent = 'Hello, ' + S.user.name.split(' ')[0]; closeModal(); toast('Profile saved.', 'ok'); } catch (er) { $('#pf-msg').textContent = er.message; } };
}

async function adminModal() {
  modal('<h2>🛠 Admin dashboard</h2><p class="muted">Loading…</p>', true);
  try {
    const [st, us, rp] = await Promise.all([api('/api/admin/stats'), api('/api/admin/users'), api('/api/admin/reports')]);
    const bs = st.by_status, tab = n => $$('.tabp').forEach(p => p.hidden = p.id !== 'tab-' + n);
    $('#m-body').innerHTML = `<h2>🛠 Admin dashboard</h2><div class="row tabs" style="justify-content:flex-start">${['overview', 'reports', 'users'].map(t => `<button class="btn ghost small" data-t="${t}">${t[0].toUpperCase() + t.slice(1)}</button>`).join('')}</div>
    <div class="tabp" id="tab-overview"><div class="cards4"><div class="card"><b>${st.users}</b>Registered users</div><div class="card"><b>${st.reports_total}</b>Hazard reports</div><div class="card"><b class="good">${bs.verified || 0}</b>Verified</div><div class="card"><b class="warn">${bs.pending || 0}</b>Pending</div><div class="card"><b>${st.feedback.avg ?? '—'}</b>Avg. feedback (${st.feedback.count})</div></div>
      <div class="charts"><div class="card"><canvas id="ch1"></canvas></div><div class="card"><canvas id="ch2"></canvas></div></div>
      <h4>Frequently reported areas (user reports, ~110 m grid)</h4>${st.hot_areas.map(a => `<div class="item"><span>${esc(a.name || 'Unnamed')} (${a.lat}, ${a.lng})</span><b>${a.c}</b></div>`).join('') || '<p class="muted">No user reports yet.</p>'}
      <h4>Accident-related data</h4><p class="tiny">Rows marked “demo” are illustrative demonstration records, not real accident statistics.</p>${st.accidents.map(a => `<div class="item"><span>${esc(a.location_name || a.description)}</span><span class="pill ${a.status}">${a.source === 'demo' ? 'demo' : a.status}</span></div>`).join('')}</div>
    <div class="tabp" id="tab-reports" hidden><table><tr><th>#</th><th>Category</th><th>Description</th><th>Reporter</th><th>Status</th><th>Actions</th></tr>${rp.reports.map(r => `<tr data-id="${r.id}"><td>${r.id}</td><td>${esc(CAT[r.category])}<br><small class="muted">${esc(r.reported_on)}</small></td><td>${esc(r.description)}<br><small class="muted">${esc(r.location_name || '')}</small>${r.photo ? `<br><a href="${esc(r.photo)}" target="_blank">photo</a>` : ''}</td><td>${esc(r.reporter || '—')}</td><td><span class="pill ${r.status}">${r.status}</span></td>
      <td><button class="btn small ghost" data-s="verified">Verify</button> <button class="btn small ghost" data-s="rejected">Reject</button> <button class="btn small ghost" data-s="del">Delete</button></td></tr>`).join('') || '<tr><td colspan="6" class="muted">No user reports yet.</td></tr>'}</table></div>
    <div class="tabp" id="tab-users" hidden><table><tr><th>Name</th><th>Email</th><th>Role</th><th>Joined</th></tr>${us.users.map(u => `<tr><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td>${esc(u.role)}</td><td>${esc(u.created_at)}</td></tr>`).join('')}</table></div>`;
    $$('[data-t]').forEach(b => b.onclick = () => tab(b.dataset.t));
    $$('[data-s]').forEach(b => b.onclick = async () => { const id = b.closest('tr').dataset.id; try {
      if (b.dataset.s === 'del') { if (!confirm('Delete this report permanently?')) return; await api('/api/admin/reports/' + id, {method: 'DELETE'}); } else await post('/api/admin/reports/' + id, {status: b.dataset.s});
      toast('Report updated.', 'ok'); loadHazards(); adminModal(); } catch (e) { toast(e.message, 'error'); } });
    S.charts = [new Chart($('#ch1'), {type: 'bar', data: {labels: st.by_category.map(c => CAT[c.category]), datasets: [{label: 'Reports by category', data: st.by_category.map(c => c.c), backgroundColor: '#ff5a6e'}]}, options: {plugins: {legend: {labels: {color: '#e8f0ff'}}}, scales: {x: {ticks: {color: '#8ea0c8'}}, y: {ticks: {color: '#8ea0c8', precision: 0}}}}}),
      new Chart($('#ch2'), {type: 'doughnut', data: {labels: ['Verified', 'Pending', 'Rejected'], datasets: [{data: [bs.verified || 0, bs.pending || 0, bs.rejected || 0], backgroundColor: ['#22c55e', '#facc15', '#ef4444']}]}, options: {plugins: {legend: {labels: {color: '#e8f0ff'}}}}})];
  } catch (e) { $('#m-body').innerHTML = `<h2>Admin dashboard</h2><p class="msg">${esc(e.message)}</p>`; }
}

/* ---------- boot ---------- */
(async () => {
  const reset = new URLSearchParams(location.search).get('reset');
  try { S.user = (await api('/api/me')).user; } catch {}
  if (reset) return authTab('reset');
  if (S.user) enterApp(); else show('welcome');
})();
