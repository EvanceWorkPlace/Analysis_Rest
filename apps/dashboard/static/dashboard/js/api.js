(function () {
  const csrf = () => (document.cookie.split('; ').find(c => c.startsWith('csrftoken=')) || '').split('=')[1] || '';
  async function call(method, url, body) {
    const opts = { method, headers: { 'Accept': 'application/json' }, credentials: 'same-origin' };
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) opts.headers['X-CSRFToken'] = csrf();
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    const res = await fetch(url, opts);
    let data = null; try { data = await res.json(); } catch (_) { /* non-JSON */ }
    if (res.status === 401 || res.status === 403) { if (res.status === 401) window.location = '/accounts/login/'; }
    if (!res.ok) { const e = new Error((data && (data.detail || JSON.stringify(data))) || res.statusText); e.status = res.status; throw e; }
    return data;
  }
  window.Api = {
    get: (u) => call('GET', u), post: (u, b) => call('POST', u, b || {}), del: (u) => call('DELETE', u),
    qs: (o) => '?' + new URLSearchParams(Object.entries(o).filter(([, v]) => v !== '' && v != null)).toString(),
  };
  window.toast = function (msg, kind) {
    const t = document.getElementById('toast'); t.textContent = msg; t.className = 'toast ' + (kind || ''); t.hidden = false;
    clearTimeout(window.__toast); window.__toast = setTimeout(() => { t.hidden = true; }, 6000);
  };
})();
