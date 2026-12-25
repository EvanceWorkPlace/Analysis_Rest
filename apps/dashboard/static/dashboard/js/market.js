/* Market tab: ranked opportunities, chart, trade plan (risk ladder) and explanation panel. */
(function () {
  const { h, clear } = Fx;
  const cfg = JSON.parse(document.getElementById('app-config').textContent);
  const state = { tf: cfg.scan_timeframe, opps: [], missing: [], pair: null, markets: [], catalogSource: 'static' };

  const dirClass = (d) => (d === 'BUY' ? 'buy' : d === 'SELL' ? 'sell' : 'wait');
  const BASIS = {
    ml_calibrated_probability: 'Estimated win probability (validated ML model)',
    confluence_score_uncalibrated: 'Confluence score - how much evidence agrees. NOT a probability',
  };

  function renderRanking() {
    const list = clear(document.getElementById('rank-list'));
    const waits = state.opps.filter((item) => item.direction === 'WAIT');
    const reasons = waits.reduce((counts, item) => {
      const reason = item.gate_text || item.gate || 'No qualifying setup';
      counts[reason] = (counts[reason] || 0) + 1;
      return counts;
    }, {});
    const dominantWait = Object.entries(reasons).sort((a, b) => b[1] - a[1])[0];
    document.getElementById('rank-meta').textContent = state.opps.length
      ? `${state.opps.length} pairs · ${state.tf} · as of ${state.now || ''} SAST${dominantWait ? ` · ${waits.length} waiting: ${dominantWait[0]}` : ''}` : '';
    if (!state.opps.length) {
      list.append(h('li', { class: 'empty' }, 'No stored signals yet. Import or ingest candles, then press "Scan market".'));
    }
    state.opps.forEach((o, i) => {
      const trade = o.direction !== 'WAIT';
      list.append(h('li', { class: 'rank-item' + (o.pair === state.pair ? ' selected' : ''), tabindex: 0, role: 'button',
        onclick: () => select(o.pair), onkeydown: (e) => { if (e.key === 'Enter') select(o.pair); } },
        h('span', { class: 'rk' }, trade ? String(i + 1) : '·'),
        h('div', { class: 'rk-main' },
          h('div', { class: 'rk-top' }, h('strong', {}, o.pair), h('span', { class: 'tag ' + dirClass(o.direction) }, o.direction)),
          h('div', { class: 'meter', title: trade ? 'Confluence score' : 'Net lean' },
            h('i', { class: dirClass(o.direction), style: `width:${trade ? o.rule_score : Math.abs(o.net_score) * 100}%` })),
          h('div', { class: 'rk-sub muted small' },
            trade ? `score ${Fx.num(o.rule_score, 0)} · R:R ${Fx.num(o.risk_reward)} · ${o.session}` : (o.gate_text || o.lean)))));
    });
    if (state.missing.length) list.append(h('li', { class: 'empty small' }, 'No signal stored for: ' + state.missing.join(', ')));
  }

  function renderMarketPicker() {
    const category = document.getElementById('market-category').value;
    const query = document.getElementById('market-search').value.trim().toLowerCase();
    const groups = state.markets.filter((group) => !category || group.name === category).map((group) => ({
      name: group.name,
      symbols: group.symbols.filter((item) => `${item.symbol} ${item.display_name}`.toLowerCase().includes(query)),
    })).filter((group) => group.symbols.length);
    const selectBox = clear(document.getElementById('pair-select'));
    groups.forEach((group) => {
      const optionGroup = h('optgroup', { label: group.name });
      group.symbols.forEach((item) => optionGroup.append(h('option', { value: item.symbol },
        item.display_name === item.symbol ? item.symbol : `${item.display_name} (${item.symbol})`)));
      selectBox.append(optionGroup);
    });
    const available = groups.flatMap((group) => group.symbols.map((item) => item.symbol));
    if (!available.length) {
      state.pair = null;
      selectBox.append(h('option', { value: '' }, 'No matching markets'));
      return;
    }
    if (!available.includes(state.pair)) state.pair = available.includes(cfg.active_pairs[0]) ? cfg.active_pairs[0] : available[0];
    selectBox.value = state.pair;
  }

  async function loadMarkets(refresh = false) {
    const status = document.getElementById('market-feed-status');
    status.textContent = refresh ? 'Refreshing market catalogue…' : 'Loading market catalogue…';
    try {
      const data = await Api.get('/api/market-data/pairs/' + Api.qs({ refresh: refresh ? '1' : '' }));
      state.markets = data.markets;
      state.catalogSource = data.catalog_source;
      const category = document.getElementById('market-category');
      const selectedCategory = category.value;
      clear(category).append(h('option', { value: '' }, 'All markets'));
      data.markets.forEach((group) => category.append(h('option', { value: group.name }, group.name)));
      category.value = data.markets.some((group) => group.name === selectedCategory) ? selectedCategory : '';
      renderMarketPicker();
      status.textContent = data.catalog_source === 'deriv' ? 'Live Deriv symbols' :
        `Built-in market list · ${data.catalog_error || 'live catalogue unavailable'}`;
      status.className = 'muted small' + (data.catalog_source === 'deriv' ? ' feed-live' : '');
      return true;
    } catch (error) {
      status.textContent = 'Could not load market symbols: ' + error.message;
      status.className = 'error small';
      return false;
    }
  }

  function filterMarkets() {
    const previous = state.pair;
    renderMarketPicker();
    if (state.pair && state.pair !== previous) select(state.pair);
  }

  async function loadRanking() {
    try {
      const d = await Api.get('/api/signals/opportunities/' + Api.qs({ timeframe: state.tf }));
      state.opps = d.opportunities; state.missing = d.missing; state.now = d.now_sast;
      renderRanking();
      if (!state.pair && state.opps.length) select(state.opps[0].pair);
    } catch (e) { toast(e.message, 'error'); }
  }

  function ladder(sig) {
    const rr = sig.risk_reward, risk = cfg.risk_zar, reward = risk * rr;
    const dec = (v) => Fx.price(v, sig.pair);
    const rewardH = Math.max(36, 220 * rr / (rr + 1)), riskH = Math.max(36, 220 / (rr + 1));
    const seg = (cls, hgt, label, price, zar) => h('div', { class: 'seg ' + cls, style: `height:${hgt}px` },
      h('span', {}, label), h('b', {}, price), h('em', {}, zar));
    const target = seg('target', rewardH, 'Target', dec(sig.take_profit), '+' + Fx.zar(reward));
    const stop = seg('stop', riskH, 'Stop', dec(sig.stop_loss), '−' + Fx.zar(risk));
    const entry = h('div', { class: 'entry-row' }, h('span', {}, 'Entry (next bar open)'), h('b', {}, '≈ ' + dec(sig.entry)));
    return h('div', { class: 'ladder' }, ...(sig.direction === 'BUY' ? [target, entry, stop] : [stop, entry, target]));
  }

  function row(k, v) { return h('div', { class: 'kv' }, h('span', {}, k), h('b', {}, v)); }

  function renderTicket(sig) {
    const box = clear(document.getElementById('ticket'));
    box.append(h('h2', {}, 'Trade plan'));
    const trade = sig.direction !== 'WAIT';
    box.append(h('div', { class: 'verdict ' + dirClass(sig.direction) },
      h('span', {}, sig.pair + ' · ' + sig.timeframe), h('strong', {}, sig.direction)));
    if (!trade) {
      box.append(h('p', {}, sig.gate_text || 'No qualifying setup.'));
      box.append(row('Evidence leans', sig.lean), row('Net score', Fx.num(sig.net_score, 2)));
      return;
    }
    box.append(ladder(sig));
    box.append(h('p', { class: 'muted small' }, `Amounts assume R${cfg.risk_zar.toLocaleString('en-ZA')} risked per trade. Reward applies only if the target is reached; spread is an assumed value.`));
    box.append(row('Risk : reward', '1 : ' + Fx.num(sig.risk_reward)), row('Stop distance', Fx.num(sig.risk_pips, 0) + ' pips'));
    box.append(h('div', { class: 'conf' },
      h('span', {}, 'Confidence'), h('b', {}, Fx.num(sig.confidence, 0) + ' / 100'),
      h('small', {}, BASIS[sig.confidence_basis] || '')));
    const hist = sig.history || {};
    const dur = sig.expected_minutes != null
      ? `~${Fx.duration(sig.expected_minutes)} typical (median of ${hist.trades} past trades), up to ${Fx.duration(sig.max_minutes)}`
      : `Unknown - no measured history yet. The trade is closed after ${Fx.duration(sig.max_minutes)} at most.`;
    box.append(row('Estimated duration', dur));
    box.append(row('Session', sig.session));
    box.append(row('ML filter', sig.ml && sig.ml.available ? `P ${Fx.num(sig.ml.probability * 100, 0)}% (threshold ${Fx.num(sig.ml.threshold * 100, 0)}%)` : 'No approved model'));
    if (hist.available) box.append(row('Backtest history', `${hist.trades} trades · decided win rate ${Fx.pct(hist.decided_win_rate)} · expectancy ${Fx.num(hist.expectancy_r, 2)} R`));
    else box.append(row('Backtest history', hist.reason || 'Unavailable'));
  }

  function renderStrip(sig) {
    const el = clear(document.getElementById('signal-strip'));
    const comps = sig.components || {};
    Object.entries(comps).forEach(([k, v]) => {
      el.append(h('div', { class: 'comp' }, h('span', {}, k),
        h('div', { class: 'bar' }, h('i', { class: v >= 0 ? 'buy' : 'sell', style: `width:${Math.min(100, Math.abs(v) * 100)}%;${v >= 0 ? 'left:50%' : 'right:50%'}` })),
        h('b', {}, (v >= 0 ? '+' : '') + Fx.num(v, 2))));
    });
    el.append(h('div', { class: 'comp mtf' }, h('span', {}, 'bar closed'), h('b', {}, Fx.sast(sig.bar_close_time) + ' SAST')));
  }

  const list = (items) => items && items.length ? h('ul', {}, items.map((x) => h('li', {}, x))) : h('p', { class: 'muted small' }, 'None.');
  function section(title, body) { return h('section', {}, h('h3', {}, title), body); }

  async function loadExplanation(opp, fresh) {
    const box = clear(document.getElementById('explain'));
    box.append(h('h2', {}, 'Analyst explanation'));
    if (!opp) { box.append(h('p', { class: 'muted' }, 'Scan this pair to attach an explanation to its latest signal.')); return; }
    box.append(h('p', { class: 'muted' }, 'Reading the evidence…'));
    try {
      const d = await Api.get(`/api/ai/signals/${opp.id}/explanation/` + (fresh ? '?refresh=1' : ''));
      if (state.pair !== opp.pair) return;
      const e = d.explanation; clear(box);
      box.append(h('h2', {}, 'Analyst explanation'),
        h('span', { class: 'src ' + d.source }, d.source === 'llm' ? 'AI-written text' : 'Rule-based text'),
        h('p', { class: 'note' }, d.banner),
        h('p', { class: 'summary' }, e.summary),
        section('Candlestick', h('p', {}, e.candlestick_explanation)),
        section('Market structure', h('p', {}, e.market_structure)),
        section('Confluence', h('p', {}, e.confluence_analysis)),
        section('Conflicting signals', list(e.conflicts)),
        section('Risks', list(e.risks)),
        section('What would confirm it', list(e.confirmation_needed)),
        section('What would invalidate it', list(e.invalidation_conditions)),
        section('How the decision is made', h('p', {}, e.reasoning)),
        h('button', { class: 'btn small', onclick: () => loadExplanation(opp, true) }, 'Regenerate'));
    } catch (err) { clear(box).append(h('h2', {}, 'Analyst explanation'), h('p', { class: 'error' }, err.message)); }
  }

  async function select(pair, options = {}) {
    state.pair = pair; renderRanking();
    const pairSelect = document.getElementById('pair-select');
    if (pairSelect.value !== pair) pairSelect.value = pair;
    document.getElementById('chart-title').textContent = pair + ' · ' + state.tf;
    try {
      const data = await Api.get('/api/signals/chart/' + Api.qs({ pair, timeframe: state.tf, limit: 250,
        refresh: options.refresh === false ? undefined : '1' }));
      PriceChart.render(data); renderTicket(data.signal); renderStrip(data.signal);
      document.getElementById('chart-status').textContent = data.refresh_error
        ? 'Price refresh unavailable · showing stored candles' : 'Latest closed candle · ' + Fx.sast(data.signal.bar_close_time) + ' SAST';
      const opp = state.opps.find((o) => o.pair === pair);
      if (options.explanation !== false) loadExplanation(opp || null);
    } catch (e) {
      document.getElementById('chart-status').textContent = '';
      clear(document.getElementById('ticket')).append(h('h2', {}, 'Trade plan'), h('p', { class: 'error' }, e.message));
      if (options.quiet !== true) toast(e.message, 'warn');
    }
  }

  async function scan() {
    if (!state.pair) { toast('Choose a market before scanning.', 'warn'); return; }
    const btn = document.getElementById('scan-btn'); btn.disabled = true; btn.textContent = 'Scanning…';
    try {
      const d = await Api.post('/api/signals/scan/', { timeframe: state.tf, pairs: state.pair ? [state.pair] : [] });
      const errs = Object.keys(d.errors);
      const detail = errs.length ? ': ' + Object.values(d.errors).slice(0, 2).join(' · ') : '';
      toast(`Scanned ${d.scanned} pairs` + (errs.length ? ` · ${errs.length} need data${detail}` : ''), errs.length ? 'warn' : 'ok');
      await loadRanking();
      if (state.pair) select(state.pair);
    } catch (e) { toast(e.message, 'error'); } finally { btn.disabled = false; btn.textContent = 'Scan market'; }
  }

  window.Market = { state, loadMarkets, filterMarkets, loadRanking, scan, select, refreshSelected() {
    if (state.pair) select(state.pair, { refresh: true, explanation: false, quiet: true });
  }, showAI() {
    const opp = state.opps.find((item) => item.pair === state.pair);
    loadExplanation(opp || null);
  }, setTf(tf) {
    state.tf = tf;
    loadRanking();
    if (state.pair) select(state.pair);
  } };
})();
