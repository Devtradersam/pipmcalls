const $ = s => document.querySelector(s); const $$ = s => document.querySelectorAll(s); let config = null; let currentUser = null; let marketSocket = null; let liveOutcomeSaved = false; let livePoll = null; let chartState = null; let reconnectTimer = null;
async function api(url, options = {}) { const r = await fetch(url, { headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }, ...options }); const body = await r.json().catch(() => ({})); if (!r.ok) throw Error(body.detail || 'Something went wrong'); return body }
function toast(text) { const t = $('#toast'); t.textContent = text; t.classList.add('show'); setTimeout(() => t.classList.remove('show'), 3000) }
function showError(e) { $('#login-error').textContent = e.message }
function fill(sel, items) { $(sel).innerHTML = items.map(x => `<option>${x}</option>`).join('') }
function startDashboard() { $('#auth').classList.add('hidden'); $('#dashboard').classList.remove('hidden'); $('#user-name').textContent = currentUser.username || 'Trader'; if (!currentUser.is_admin) $('#admin-nav').classList.add('hidden'); loadConfig() }
async function loadConfig() { try { config = await api('/api/config'); fill('#pair', config.pairs); fill('#timeframe', config.timeframes); fill('#strategy', config.strategies); renderReport(config.report) } catch (e) { if (e.message.includes('Authentication')) showAuth() } }
function showAuth() { $('#dashboard').classList.add('hidden'); $('#auth').classList.remove('hidden') }
function renderReport(r) { $('#report-cards').innerHTML = [['Win rate', `${r.win_rate}%`], ['Closed trades', r.total], ['Wins', r.wins], ['Pending', r.pending]].map(x => `<div class="stat"><small>${x[0]}</small><strong>${x[1]}</strong></div>`).join('') }
function num(value) { return typeof value === 'number' ? value.toFixed(5) : (value ?? '—') }
function drawChart(a) { const options = (config?.timeframes || [a.timeframe]).map(tf => `<option ${tf === a.chartTimeframe ? 'selected' : ''}>${tf}</option>`).join(''); return `<div class="chart-toolbar"><span><i class="live-dot"></i> Live candles</span><label>Chart timeframe <select id="chart-timeframe">${options}</select></label></div><div class="chart tv-chart" aria-label="Live candlestick chart"></div><small class="chart-credit">Powered by <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a></small>` }
function chartCandles(candles) { return (candles || []).map(c => ({ time: Math.floor(new Date(c.time).getTime() / 1000), open: +c.open, high: +c.high, low: +c.low, close: +c.close })).filter(c => Number.isFinite(c.time)).sort((a, b) => a.time - b.time) }
function mountChart(a) { const host = $('#live-chart .tv-chart'); if (!host) return; if (!window.LightweightCharts) { host.innerHTML = '<p class="chart-error">Chart library is loading. Live price updates will continue.</p>'; setTimeout(() => mountChart(a), 500); return } if (chartState?.chart) chartState.chart.remove(); const L = window.LightweightCharts; const chart = L.createChart(host, { width: host.clientWidth || 700, height: 360, layout: { background: { type: 'solid', color: '#0b1119' }, textColor: '#91a0aa' }, grid: { vertLines: { color: '#162331' }, horzLines: { color: '#162331' } }, rightPriceScale: { borderColor: '#273242' }, timeScale: { borderColor: '#273242', timeVisible: true, secondsVisible: true } }); const series = L.CandlestickSeries ? chart.addSeries(L.CandlestickSeries, { upColor: '#26a69a', downColor: '#ef5350', borderVisible: false, wickUpColor: '#26a69a', wickDownColor: '#ef5350' }) : chart.addCandlestickSeries({ upColor: '#26a69a', downColor: '#ef5350', borderVisible: false, wickUpColor: '#26a69a', wickDownColor: '#ef5350' }); series.setData(chartCandles(a.candles)); if (a.trade_type) [{ price: a.entry, color: '#ffc857', title: 'Entry' }, { price: a.take_profit, color: '#6ee7b7', title: 'TP' }, { price: a.stop_loss, color: '#ff7582', title: 'SL' }].filter(x => Number.isFinite(x.price)).forEach(x => series.createPriceLine({ price: x.price, color: x.color, lineWidth: 1, lineStyle: L.LineStyle.Dashed, axisLabelVisible: true, title: x.title })); chart.timeScale().fitContent(); const resize = new ResizeObserver(() => chart.applyOptions({ width: host.clientWidth })); resize.observe(host); chartState = { chart, series, a, resize }; $('#chart-timeframe').onchange = () => loadChartTimeframe(a, $('#chart-timeframe').value) }
function refreshChart(a, fit = false) { if (!chartState?.series || chartState.a !== a) { mountChart(a); return } chartState.series.setData(chartCandles(a.candles)); if (fit) chartState.chart.timeScale().fitContent() }
function updateLiveCandle(a, price, epoch) { const seconds = config?.timeframes?.includes(a.chartTimeframe) ? ({ '1 minute': 60, '5 minutes': 300, '15 minutes': 900, '1 hour': 3600, '4 hours': 14400 }[a.chartTimeframe] || 60) : 60; const start = Math.floor((epoch || Date.now() / 1000) / seconds) * seconds; const time = new Date(start * 1000).toISOString(); let candle = a.candles?.[a.candles.length - 1]; if (!candle || Math.floor(new Date(candle.time).getTime() / 1000) !== start) { candle = { time, open: price, high: price, low: price, close: price }; a.candles = [...(a.candles || []).slice(-149), candle] } else { candle.close = price; candle.high = Math.max(+candle.high, price); candle.low = Math.min(+candle.low, price) } if (chartState?.a === a) chartState.series.update(chartCandles([candle])[0]) }
async function loadChartTimeframe(a, timeframe) { const live = $('#live-updated'); a.chartTimeframe = timeframe; if (live) live.textContent = `Loading ${timeframe} candles…`; try { const data = await api(`/api/market/candles?pair=${encodeURIComponent(a.pair)}&timeframe=${encodeURIComponent(timeframe)}`); a.candles = data.candles; a.current_price = data.price; refreshChart(a, true); const price = $('#live-price'); if (price) price.textContent = num(data.price); if (live) live.textContent = `Live · ${timeframe} candles`; } catch (e) { if (live) live.textContent = `Could not load ${timeframe} candles`; toast(e.message) } }
function renderDetails(a) { const details = (a.details || []).filter(x => x.value !== null && x.value !== undefined); const cards = details.length ? `<section class="analysis-section"><h4>Analysis details</h4><div class="detail-grid">${details.map(x => `<div class="detail ${x.tone || ''}"><small>${x.label}</small><strong>${num(x.value)}</strong></div>`).join('')}</div></section>` : ''; const targets = a.targets?.length ? `<section class="analysis-section"><h4>Scale-out targets</h4><div class="detail-grid">${a.targets.map((x, i) => `<div class="detail"><small>TP${i + 1}</small><strong>${num(x)}</strong></div>`).join('')}</div></section>` : ''; const checklist = a.checklist?.length ? `<section class="analysis-section"><h4>Setup checklist</h4><div class="checklist">${a.checklist.map(x => `<p class="${x.passed ? 'passed' : 'waiting'}">${x.passed ? '✓' : '○'} ${x.label}</p>`).join('')}</div></section>` : ''; const zones = a.zones?.length ? `<section class="analysis-section"><h4>Key support & resistance zones</h4><div class="zones">${a.zones.slice(0, 6).map(x => `<span>${x.type}: ${num(x.price)}</span>`).join('')}</div></section>` : ''; return cards + targets + checklist + zones }
function recentCandles(a) { return a.recent_candles?.length ? `<details class="candles"><summary>View recent candles</summary><table><thead><tr><th>Time</th><th>Open</th><th>High</th><th>Low</th><th>Close</th></tr></thead><tbody>${a.recent_candles.map(x => `<tr><td>${new Date(x.time).toLocaleTimeString()}</td><td>${num(x.open)}</td><td>${num(x.high)}</td><td>${num(x.low)}</td><td>${num(x.close)}</td></tr>`).join('')}</tbody></table></details>` : '' }
function liveContext(a) { return `<div class="market-context"><span><i class="live-dot"></i> Live market price <strong id="live-price">${num(a.current_price)}</strong></span><span id="live-updated">Connecting to Deriv…</span></div>` }
function renderAnalysis(a) { if (marketSocket) marketSocket.close(); if (reconnectTimer) clearTimeout(reconnectTimer); if (chartState?.resize) chartState.resize.disconnect(); chartState = null; liveOutcomeSaved = false; a.chartTimeframe = config?.timeframes?.includes(a.timeframe) ? a.timeframe : '1 minute'; const el = $('#analysis-result'); $('#analysis-empty').classList.add('hidden'); el.classList.remove('hidden'); const context = liveContext(a); if (!a.trade_type) { el.innerHTML = `<div class="signal-card"><div class="empty-icon">◌</div><h3>No setup confirmed yet.</h3>${context}${renderDetails(a)}<div class="reasons"><h4>What the market says</h4>${(a.reasons || []).map(x => `<p>${x}</p>`).join('')}</div><div id="live-chart">${drawChart(a)}</div>${recentCandles(a)}</div>`; mountChart(a); connectLiveMarket(a); return } const side = a.trade_type === 'BUY' ? 'buy' : 'sell'; el.innerHTML = `<div class="signal-card"><div class="signal-banner"><div><p class="eyebrow accent">${a.strategy} / ${a.timeframe}</p><div class="signal-direction ${side}">${a.trade_type === 'BUY' ? '↑' : '↓'} ${a.trade_type} signal</div><p class="muted">${a.pair} · Fresh market structure detected</p></div><div class="score"><strong>${a.score}%</strong><small>CONFLUENCE</small></div></div><div class="levels"><div class="metric entry"><small>ENTRY</small><strong>${num(a.entry)}</strong></div><div class="metric tp"><small>TAKE PROFIT</small><strong>${num(a.take_profit)}</strong></div><div class="metric sl"><small>STOP LOSS</small><strong>${num(a.stop_loss)}</strong></div></div>${context}${renderDetails(a)}<div class="result-grid"><div id="live-chart">${drawChart(a)}</div><div class="reasons"><h4>Signal evidence</h4>${(a.reasons || []).map(x => `<p>${x}</p>`).join('')}</div></div><section class="analysis-section live-tracker"><div><h4>Live outcome tracker</h4><p class="muted">Auto-updates from Deriv ticks; TP/SL is recorded automatically.</p></div><div id="live-result" class="live-result"><strong>CONNECTING</strong></div></section>${recentCandles(a)}${a.trade_id ? `<p class="muted" style="margin-bottom:0">Saved as trade #${a.trade_id}. Review the outcome in Trade history.</p>` : ''}</div>`; mountChart(a); connectLiveMarket(a) }
// Deriv can change its internal symbol codes. Resolve the user-facing market name
// from its current active-symbols list before subscribing, instead of trusting a stale map.
function resolveDerivSymbol(active, pair) {
    const clean = value => String(value || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const wantedName = clean(pair);
    const wantedCode = config?.symbols?.[pair];
    return active.find(item => (item.symbol || item.underlying_symbol) === wantedCode)
        || active.find(item => clean(item.display_name || item.underlying_symbol_name) === wantedName)
        || active.find(item => clean(item.display_name || item.underlying_symbol_name).includes(wantedName));
}

// Fallback for markets which the public WebSocket does not expose to this app ID.
// The authenticated backend candle endpoint is used by analysis already, so it
// remains a dependable live source for the chart when tick subscription fails.
function startMarketPolling(a) {
    if (livePoll) clearInterval(livePoll);
    const poll = async () => {
        try {
            const data = await api(`/api/market/candles?pair=${encodeURIComponent(a.pair)}&timeframe=${encodeURIComponent(a.chartTimeframe || '1 minute')}`);
            a.candles = data.candles;
            a.current_price = Number(data.price);
            refreshChart(a);
            const price = $('#live-price'), status = $('#live-updated');
            if (price) price.textContent = num(a.current_price);
            if (status) status.textContent = `Live · updating every 2 seconds · ${new Date().toLocaleTimeString()}`;
        } catch (error) {
            const status = $('#live-updated');
            if (status) status.textContent = `Live fallback error: ${error.message}`;
        }
    };
    poll();
    livePoll = setInterval(poll, 2000);
}

// This declaration intentionally replaces the relay-only implementation above.
// Market data is public, so browser -> Deriv is more reliable than browser -> local server -> Deriv.
function connectLiveMarket(a, useRelay = false) {
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
    const url = useRelay
        ? `${protocol}://${location.host}/ws/market/${encodeURIComponent(a.pair)}`
        : 'wss://ws.derivws.com/websockets/v3?app_id=1089';
    const socket = marketSocket = new WebSocket(url);

    const handleTick = async tick => {
        const price = Number(tick.price ?? tick.quote);
        if (!Number.isFinite(price)) return;
        a.current_price = price;
        updateLiveCandle(a, price, tick.epoch);
        const priceEl = $('#live-price'), timeEl = $('#live-updated');
        if (priceEl) priceEl.textContent = num(price);
        if (timeEl) timeEl.textContent = `Live · ${new Date((tick.epoch || Date.now() / 1000) * 1000).toLocaleTimeString()}`;
        if (!a.trade_type) return;
        let state = 'TRADE ACTIVE', outcome = null;
        if ((a.trade_type === 'BUY' && price >= a.take_profit) || (a.trade_type === 'SELL' && price <= a.take_profit)) { state = 'TP HIT'; outcome = 'TP Hit' }
        else if ((a.trade_type === 'BUY' && price <= a.stop_loss) || (a.trade_type === 'SELL' && price >= a.stop_loss)) { state = 'SL HIT'; outcome = 'SL Hit' }
        const toward = a.trade_type === 'BUY' ? (price - a.entry) / (a.take_profit - a.entry) : (a.entry - price) / (a.entry - a.take_profit);
        const status = $('#live-result');
        if (status) status.innerHTML = `<strong>${state}</strong><span>Live: ${num(price)} · ${price >= a.entry ? '+' : ''}${num(price - a.entry)}</span>${!outcome ? `<progress value="${Math.max(0, Math.min(toward, 1))}" max="1"></progress>` : ''}`;
        if (outcome && a.trade_id && !liveOutcomeSaved) { liveOutcomeSaved = true; await markOutcome(a.trade_id, outcome) }
    };

    socket.onopen = () => {
        const status = $('#live-updated');
        if (useRelay) { if (status) status.textContent = 'Live · connected through server relay'; return }
        socket.send(JSON.stringify({ active_symbols: 'brief', req_id: 1 }));
        if (status) status.textContent = 'Live · finding active Deriv market…';
    };
    socket.onmessage = event => {
        const data = JSON.parse(event.data);
        if (!useRelay && data.active_symbols) {
            const market = resolveDerivSymbol(data.active_symbols, a.pair);
            const status = $('#live-updated');
            if (!market) { if (status) status.textContent = `${a.pair} public ticks unavailable — using live candle updates`; startMarketPolling(a); socket.close(); return }
            const symbol = market.symbol || market.underlying_symbol;
            config.symbols[a.pair] = symbol;
            socket.send(JSON.stringify({ ticks: symbol, subscribe: 1 }));
            if (status) status.textContent = `Live · subscribed to ${market.display_name || market.underlying_symbol_name || a.pair}`;
            return;
        }
        if (data.error) { const status = $('#live-updated'); if (status) status.textContent = `Live tick feed unavailable — using live candle updates`; startMarketPolling(a); socket.close(); return }
        if (data.tick || data.price !== undefined) handleTick(data.tick || data);
    };
    socket.onerror = () => socket.close();
    socket.onclose = () => {
        if (marketSocket !== socket) return;
        const status = $('#live-updated');
        if (!useRelay) { if (livePoll) return; if (status) status.textContent = 'Direct feed unavailable — trying server relay…'; reconnectTimer = setTimeout(() => marketSocket === socket && connectLiveMarket(a, true), 500); return }
        if (livePoll) return;
        if (status) status.textContent = 'Live feed disconnected — reconnecting…';
        reconnectTimer = setTimeout(() => marketSocket === socket && connectLiveMarket(a), 3000);
    };
}

async function analyze() { const b = $('#analyze'); b.disabled = true; b.innerHTML = 'Scanning market <span>◌</span>'; try { const a = await api('/api/analyze', { method: 'POST', body: JSON.stringify({ pair: $('#pair').value, timeframe: $('#timeframe').value, strategy: $('#strategy').value }) }); renderAnalysis(a); toast('Analysis complete') } catch (e) { toast(e.message) } finally { b.disabled = false; b.innerHTML = 'Run analysis <span>↗</span>' } }
async function history() { try { const rows = await api('/api/trades'); const data = rows.map(r => ({ id: r[0], time: r[1], pair: r[2], tf: r[3], strategy: r[4], type: r[5], entry: r[6], tp: r[7], sl: r[8], score: r[9], outcome: r[11] })); $('#history-table').innerHTML = data.length ? `<table><thead><tr><th>Trade</th><th>Market</th><th>Strategy</th><th>Side</th><th>Entry</th><th>Outcome</th><th></th></tr></thead><tbody>${data.map(r => `<tr><td>#${r.id}<br><small class="muted">${r.time}</small></td><td>${r.pair}<br><small class="muted">${r.tf}</small></td><td>${r.strategy}</td><td class="${r.type === 'BUY' ? 'buy' : 'sell'}">${r.type}</td><td>${Number(r.entry).toFixed(5)}</td><td><span class="status ${r.outcome === 'TP Hit' ? 'win' : r.outcome === 'SL Hit' ? 'loss' : 'pending'}">${r.outcome}</span></td><td>${r.outcome === 'pending' ? `<button class="table-action" onclick="markOutcome(${r.id},'TP Hit')">TP</button> <button class="table-action" onclick="markOutcome(${r.id},'SL Hit')">SL</button>` : ''}</td></tr>`).join('')}</tbody></table>` : '<div class="empty-state"><h3>No trades yet</h3><p>Your completed analyses will appear here.</p></div>' } catch (e) { toast(e.message) } }
async function markOutcome(id, outcome) { try { await api(`/api/trades/${id}/outcome`, { method: 'POST', body: JSON.stringify({ outcome }) }); toast('Outcome saved'); history(); } catch (e) { toast(e.message) } }
function safe(value) { const node = document.createElement('span'); node.textContent = String(value ?? ''); return node.innerHTML }
async function admin() { if (!currentUser?.is_admin) return; try { const [x, strategies] = await Promise.all([api('/api/admin/stats'), api('/api/admin/strategies')]); const userRows = x.users.map(u => `<tr><td data-label="User">${safe(u[2])}</td><td data-label="Access code"><code>${safe(u[9] || 'Not available')}</code></td><td data-label="Status">${u[3] ? 'Active' : 'Disabled'}</td><td data-label="Expiry">${safe(u[5] || 'No expiry')}</td><td data-label="Logins">${u[7]}</td><td data-label="Actions"><button class="table-action" onclick="toggleUser(${u[0]},${u[3] ? 'false' : 'true'})">${u[3] ? 'Disable' : 'Enable'}</button> <button class="table-action danger-action" onclick="deleteUser(${u[0]})">Delete</button></td></tr>`).join(''); const reviews = strategies.filter(s => s.status === 'pending').map(s => `<tr><td>${safe(s.owner_name)}</td><td>${safe(s.name)}</td><td>${s.verified_win_rate}%</td><td>$${s.price_usd}</td><td><button class="table-action" onclick="reviewStrategy(${s.id},'approved')">Approve</button> <button class="table-action danger-action" onclick="reviewStrategy(${s.id},'rejected')">Reject</button></td></tr>`).join('') || '<tr><td colspan="5">No strategies waiting for review.</td></tr>'; $('#admin-content').innerHTML = `<div class="stats-grid">${Object.entries(x.stats).map(([k, v]) => `<div class="stat"><small>${safe(k.replaceAll('_', ' '))}</small><strong>${v}</strong></div>`).join('')}</div><div class="control-card"><h3>Create user access</h3><form id="new-user"><div class="control-grid"><label>Username<input name="username" required></label><label>Expiry<input name="expiry_date" type="date"></label><label>Notes<input name="notes"></label><button class="primary">Create user</button></div></form><p id="new-code" class="accent"></p></div><div class="table-wrap"><h3>Users</h3><p class="muted">Codes created after this update are visible here. Earlier codes were saved as one-way hashes and cannot be shown.</p><table><thead><tr><th>User</th><th>Access code</th><th>Status</th><th>Expiry</th><th>Logins</th><th>Actions</th></tr></thead><tbody>${userRows || '<tr><td colspan="6">No users yet.</td></tr>'}</tbody></table></div><div class="table-wrap"><h3>Strategy approvals</h3><table><thead><tr><th>Trader</th><th>Strategy</th><th>Win rate</th><th>Price</th><th>Review</th></tr></thead><tbody>${reviews}</tbody></table></div>`; $('#new-user').onsubmit = async e => { e.preventDefault(); const f = new FormData(e.target); try { const r = await api('/api/admin/users', { method: 'POST', body: JSON.stringify(Object.fromEntries(f)) }); $('#new-code').textContent = `${r.username}: ${r.access_code}`; toast('User created'); admin() } catch (err) { toast(err.message) } } } catch (e) { toast(e.message) } }
async function toggleUser(id, active) { try { await api(`/api/admin/users/${id}/${active}`, { method: 'PATCH' }); toast('User updated'); admin() } catch (e) { toast(e.message) } }
async function deleteUser(id) { if (!confirm('Delete this user? This cannot be undone.')) return; try { await api(`/api/admin/users/${id}`, { method: 'DELETE' }); toast('User deleted'); admin() } catch (e) { toast(e.message) } }
async function reviewStrategy(id, status) { try { await api(`/api/admin/strategies/${id}/${status}`, { method: 'PATCH' }); toast(`Strategy ${status}`); admin() } catch (e) { toast(e.message) } }
async function marketplace() { try { const rows = await api('/api/marketplace/strategies'); $('#marketplace-content').innerHTML = rows.length ? rows.map(s => `<article class="strategy-card"><p class="eyebrow accent">${safe(s.owner_name)} · ★ ${Number(s.rating || 0).toFixed(1)}</p><h3>${safe(s.name)}</h3><p class="muted">${safe(s.rules).slice(0, 160)}${s.rules.length > 160 ? '…' : ''}</p><p>${s.subscriber_count} subscribers · ${s.verified_win_rate}% verified win rate</p><p class="price">$${s.price_usd}/month</p><button class="ghost" onclick="toast('Strategy checkout is coming next.')">Add strategy</button></article>`).join('') : '<div class="empty-state"><h3>No approved strategies yet</h3><p>Professional trader submissions will appear here after review.</p></div>' } catch (e) { toast(e.message) } }
async function trader() { try { const stats = await api('/api/trader/dashboard'); $('#trader-stats').innerHTML = Object.entries(stats).map(([key, value]) => `<div class="stat"><small>${safe(key.replaceAll('_', ' '))}</small><strong>${typeof value === 'number' && key.includes('usd') ? '$' : ''}${value}</strong></div>`).join('') } catch (e) { toast(e.message) } }
$$('.nav-item').forEach(b => b.onclick = () => { $$('.nav-item').forEach(x => x.classList.remove('active')); b.classList.add('active'); $$('.view').forEach(x => x.classList.add('hidden')); const v = b.dataset.view; $('#view-' + v).classList.remove('hidden'); $('#view-title').textContent = v.replace('signal', 'signal engine').toUpperCase(); if (v === 'history') history(); if (v === 'learning') api('/api/report').then(renderReport); if (v === 'admin') admin(); if (v === 'marketplace') marketplace(); if (v === 'trader') trader() }); $('#analyze').onclick = analyze; $('#refresh-history').onclick = history; $('#logout').onclick = async () => { await api('/api/auth/logout', { method: 'POST' }); currentUser = null; showAuth() }; $('#buy-access').onclick = () => $('#buy-form').classList.toggle('hidden'); $('#login-form').onsubmit = async e => { e.preventDefault(); try { const r = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ access_code: $('#access-code').value }) }); currentUser = r.user; startDashboard() } catch (err) { showError(err) } }; $('#admin-form').onsubmit = async e => { e.preventDefault(); try { const r = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ admin_password: $('#admin-password').value }) }); currentUser = r.user; startDashboard(); document.querySelector('[data-view="admin"]').click() } catch (err) { showError(err) } }; $('#buy-form').onsubmit = async e => { e.preventDefault(); try { const r = await api('/api/payments/access-code', { method: 'POST', body: JSON.stringify({ name: $('#buy-name').value, email: $('#buy-email').value, plan: $('#buy-plan').value }) }); location.assign(r.checkout_url) } catch (err) { showError(err) } }; $('#strategy-form').onsubmit = async e => { e.preventDefault(); try { const form = Object.fromEntries(new FormData(e.target)); form.price_usd = Number(form.price_usd); form.verified_win_rate = Number(form.verified_win_rate); await api('/api/trader/strategies', { method: 'POST', body: JSON.stringify(form) }); toast('Strategy submitted for approval'); e.target.reset(); trader() } catch (err) { toast(err.message) } }; if (location.pathname === '/admin') { $('#buy-access').classList.add('hidden'); $('#buy-form').classList.add('hidden'); $('#admin-form').classList.remove('hidden'); }
setTimeout(() => { $('#loading').classList.add('hidden'); $('#auth').classList.remove('hidden') }, 1900);
