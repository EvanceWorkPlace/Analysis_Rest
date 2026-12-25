/* Deriv trading controls. Credentials are write-only from the browser. */
(function () {
  const { h, clear } = Fx;
  let snapshot = null;

  function optionSelect(id, rows, value, labelFor) {
    return h('select', { id }, rows.map((row) => {
      const val = typeof row === 'object' ? row.value : row;
      const label = typeof row === 'object' ? row.label : row;
      return h('option', { value: val, selected: val === value ? '' : null }, labelFor ? labelFor(row) : label);
    }));
  }

  function input(id, value, type = 'number', attrs = {}) {
    return h('input', Object.assign({ id, type, value: value == null ? '' : value }, attrs));
  }

  function labelled(label, control) { return h('label', {}, label, control); }

  function renderSettings(data) {
    const p = data.profile;
    const c = data.choices;
    const root = clear(document.getElementById('trading-settings'));
    root.append(
      labelled('Operating mode', optionSelect('trade-mode', [
        { value: 'manual', label: 'Manual' }, { value: 'semi_auto', label: 'Semi-automatic' },
        { value: 'automatic', label: 'Fully automatic' },
      ], p.mode)),
      labelled('Account balance', input('trade-balance', p.account_balance, 'number', { min: '0', step: '0.01' })),
      labelled('Maximum stake', input('trade-max-stake', p.max_stake, 'number', { min: '0.01', step: '0.01' })),
      labelled('Risk per trade (%)', input('trade-risk', p.risk_percent, 'number', { min: '0.01', max: '5', step: '0.01' })),
      labelled('Stop-loss amount', input('trade-stop-loss', p.stop_loss_amount, 'number', { min: '0', step: '0.01' })),
      labelled('Take-profit amount', input('trade-take-profit', p.take_profit_amount, 'number', { min: '0', step: '0.01' })),
      labelled('Maximum daily loss', input('trade-daily-loss', p.max_daily_loss, 'number', { min: '0', step: '0.01' })),
      labelled('Daily profit target', input('trade-profit-target', p.daily_profit_target, 'number', { min: '0', step: '0.01' })),
      labelled('Minimum confidence (0-100)', input('trade-confidence', p.min_confidence, 'number', { min: '0', max: '100', step: '0.1' })),
      labelled('Signal timeframe', optionSelect('trade-timeframe', c.timeframes, p.timeframe)),
      labelled('Contract type', optionSelect('trade-contract', c.contract_types, p.contract_type)),
      labelled('Duration', input('trade-duration', p.duration, 'number', { min: '1', max: '365', step: '1' })),
      labelled('Duration unit', optionSelect('trade-duration-unit', c.duration_units, p.duration_unit)),
      labelled('Maximum trades per hour', input('trade-frequency', p.max_trades_per_hour, 'number', { min: '0', max: '60', step: '1' })),
      labelled('Maximum concurrent trades', input('trade-concurrent', p.max_concurrent_trades, 'number', { min: '1', max: '10', step: '1' })),
      labelled('Schedule start', input('trade-start', p.schedule_start, 'time')),
      labelled('Schedule end', input('trade-end', p.schedule_end, 'time')),
      labelled('LLM provider', optionSelect('trade-llm-provider', c.llms.map((x) => ({ value: x.provider, label: x.provider })), p.llm_provider)),
      labelled('LLM model', optionSelect('trade-llm-model', c.llms.filter((x) => x.provider === p.llm_provider)
        .map((x) => ({ value: x.model, label: x.model })), p.llm_model)),
      labelled('Approved ML model', optionSelect('trade-ml-model', [{ value: '', label: 'Automatic approved model' },
        ...c.ml_models.map((x) => ({ value: String(x.id), label: `${x.name} (${x.timeframe})` }))],
      p.ml_model_id == null ? '' : String(p.ml_model_id))),
      labelled('Enable automatic cycle', h('input', { id: 'trade-enabled', type: 'checkbox', checked: p.enabled ? '' : null })),
    );
    const pairs = h('fieldset', {}, h('legend', {}, 'Deriv markets'));
    c.pairs.forEach((pair) => pairs.append(labelled(pair, h('input', {
      type: 'checkbox', name: 'trade-pairs', value: pair, checked: p.pairs.includes(pair) ? '' : null,
    }))));
    root.append(pairs);
    document.getElementById('trade-llm-provider').addEventListener('change', () => {
      const provider = document.getElementById('trade-llm-provider').value;
      const models = c.llms.filter((x) => x.provider === provider).map((x) => ({ value: x.model, label: x.model }));
      const model = document.getElementById('trade-llm-model');
      clear(model);
      models.forEach((x) => model.append(h('option', { value: x.value }, x.label)));
    });
  }

  function settingsPayload() {
    const value = (id) => document.getElementById(id).value;
    return {
      mode: value('trade-mode'), enabled: document.getElementById('trade-enabled').checked,
      account_balance: value('trade-balance'), max_stake: value('trade-max-stake'), risk_percent: value('trade-risk'),
      stop_loss_amount: value('trade-stop-loss'), take_profit_amount: value('trade-take-profit'),
      max_daily_loss: value('trade-daily-loss'), daily_profit_target: value('trade-profit-target'),
      min_confidence: value('trade-confidence'), timeframe: value('trade-timeframe'),
      contract_type: value('trade-contract'), duration: value('trade-duration'),
      duration_unit: value('trade-duration-unit'), max_trades_per_hour: value('trade-frequency'),
      max_concurrent_trades: value('trade-concurrent'), schedule_start: value('trade-start'),
      schedule_end: value('trade-end'), llm_provider: value('trade-llm-provider'),
      llm_model: value('trade-llm-model'), ml_model_id: value('trade-ml-model') || null,
      pairs: Array.from(document.querySelectorAll('[name="trade-pairs"]:checked')).map((el) => el.value),
    };
  }

  function renderConnection(data) {
    const el = document.getElementById('deriv-account');
    const account = data.credential;
    if (!account.connected) el.textContent = 'No account connected. Demo trading is the default.';
    else el.textContent = `${account.account_id} · ${account.is_virtual ? 'Demo account' : 'Real account'} · ${account.currency || 'currency unavailable'}`;
  }

  function renderState(profile) {
    const label = profile.emergency_stop ? 'STOPPED' : profile.enabled ? 'ENABLED' : 'DISABLED';
    const type = profile.live_trading_authorized ? 'Live authorization granted' : 'Demo-only until live trading is separately authorized';
    const el = document.getElementById('trading-state');
    el.textContent = `${profile.mode.replace('_', ' ')} · ${label} · ${type} · Daily P/L ${profile.status.daily_pnl}`;
    el.className = 'status-banner';
  }

  function renderOrders(rows) {
    const root = clear(document.getElementById('trading-orders'));
    if (!rows.length) { root.append(h('p', { class: 'muted small' }, 'No trade decisions recorded.')); return; }
    rows.forEach((order) => {
      const actions = h('span', { class: 'order-actions' });
      if (order.status === 'pending_approval') {
        actions.append(h('button', { class: 'btn small', onclick: () => act(`/api/trading/orders/${order.id}/approve/`, {}, 'Trade submitted') }, 'Approve'),
          h('button', { class: 'btn small', onclick: () => act(`/api/trading/orders/${order.id}/reject/`, {}, 'Trade rejected') }, 'Reject'));
      }
      root.append(h('div', { class: 'order-row' },
        h('span', {}, `${order.symbol} ${order.direction} · ${order.status} · ${order.stake} ${order.currency} · ${order.duration}${order.duration_unit}`,
          h('small', { class: 'muted' }, ` · ${order.error_code || order.contract_id || ''}`)), actions));
    });
  }

  function renderPositions(rows) {
    const root = clear(document.getElementById('trading-positions'));
    if (!rows.length) root.append(h('p', { class: 'muted small' }, 'No open positions.'));
    rows.forEach((order) => root.append(h('div', { class: 'order-row' },
      h('span', {}, `${order.symbol} ${order.direction} · ${order.contract_id} · stake ${order.stake} · P/L ${order.profit_loss || 'Monitoring'}`),
      h('button', { class: 'btn small', onclick: () => {
        if (window.confirm(`Close ${order.symbol} contract ${order.contract_id}?`)) {
          act(`/api/trading/positions/${order.id}/close/`, {}, 'Position close requested');
        }
      } }, 'Close'))));
  }

  function renderAudit(events) {
    const root = clear(document.getElementById('trading-audit'));
    if (!events.length) root.append(h('p', { class: 'muted small' }, 'No audit events yet.'));
    events.forEach((event) => root.append(h('div', { class: 'event-row' },
      h('strong', {}, event.event.replaceAll('_', ' ')),
      h('time', {}, Fx.sast(event.created_at)),
      h('span', {}, Object.entries(event.details || {}).map(([key, value]) => `${key}: ${String(value)}`).join(' · ')))));
  }

  async function act(url, body, success) {
    try { await Api.post(url, body); toast(success, 'ok'); await load(); }
    catch (error) { toast(error.message, 'error'); }
  }

  async function load() {
    try {
      const [data, orders, positions, audit] = await Promise.all([
        Api.get('/api/trading/profile/'), Api.get('/api/trading/orders/'),
        Api.get('/api/trading/positions/'), Api.get('/api/trading/audit/'),
      ]);
      snapshot = data;
      renderConnection(data); renderState(data.profile); renderSettings(data);
      renderOrders(orders.orders); renderPositions(positions.positions); renderAudit(audit.events);
    } catch (error) { toast(error.message, 'error'); }
  }

  document.getElementById('save-trading-settings').addEventListener('click', async () => {
    try {
      const data = await fetch('/api/trading/profile/', { method: 'PATCH', credentials: 'same-origin',
        headers: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': (document.cookie.split('; ').find((c) => c.startsWith('csrftoken=')) || '').split('=')[1] || '' },
        body: JSON.stringify(settingsPayload()) });
      const result = await data.json();
      if (!data.ok) throw new Error(result.detail || 'Could not save trading controls.');
      toast('Trading controls saved.', 'ok'); await load();
    } catch (error) { toast(error.message, 'error'); }
  });

  document.getElementById('deriv-token-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const field = document.getElementById('deriv-token');
    const token = field.value;
    field.value = '';
    try {
      await Api.post('/api/trading/credential/', { token });
      toast('Deriv account connected.', 'ok'); await load();
    } catch (error) { toast(error.message, 'error'); }
  });

  document.getElementById('disconnect-deriv').addEventListener('click', async () => {
    try { await Api.del('/api/trading/credential/'); toast('Deriv account disconnected.', 'ok'); await load(); }
    catch (error) { toast(error.message, 'error'); }
  });

  document.getElementById('authorize-live').addEventListener('click', async () => {
    const field = document.getElementById('live-confirmation');
    const confirmation = field.value; field.value = '';
    await act('/api/trading/authorize-live/', { confirmation }, 'Live account authorization recorded. Trading remains stopped.');
  });

  document.getElementById('emergency-stop').addEventListener('click', () => act(
    '/api/trading/emergency-stop/', { stop: true }, 'Emergency stop engaged.'));

  document.getElementById('resume-trading').addEventListener('click', async () => {
    const isLive = snapshot && snapshot.credential.is_virtual === false;
    const field = document.getElementById('resume-confirmation');
    const confirmation = field.value; field.value = '';
    await act('/api/trading/emergency-stop/', { stop: false,
      confirmation: isLive ? 'RESUME LIVE TRADING' : 'RESUME DEMO TRADING' }, 'Trading resumed.');
  });

  document.getElementById('prepare-signal').addEventListener('click', async () => {
    const pair = Market.state.pair;
    const signal = Market.state.opps.find((item) => item.pair === pair);
    if (!signal) { toast('Scan the selected pair before preparing a trade.', 'warn'); return; }
    try { await Api.post('/api/trading/recommend/', { signal_id: signal.id }); toast('Trade decision recorded.', 'ok'); await load(); }
    catch (error) { toast(error.message, 'error'); }
  });

  document.getElementById('refresh-positions').addEventListener('click', () => act(
    '/api/trading/positions/', {}, 'Contract status refreshed.'));

  window.Trading = { load };
})();
