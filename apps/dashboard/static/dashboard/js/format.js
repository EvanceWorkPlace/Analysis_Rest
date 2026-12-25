/* Formatting + tiny DOM helper. No innerHTML anywhere: API text (incl. LLM output) is untrusted. */
(function (root) {
  const TZ = 'Africa/Johannesburg';
  const dt = new Intl.DateTimeFormat('en-ZA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
  const tm = new Intl.DateTimeFormat('en-ZA', { timeZone: TZ, hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  const dayFmt = new Intl.DateTimeFormat('en-ZA', { timeZone: TZ, day: '2-digit', month: 'short' });
  const zar = new Intl.NumberFormat('en-ZA', { style: 'currency', currency: 'ZAR', maximumFractionDigits: 0 });

  // numbers are epoch SECONDS (as used by the chart API); Date objects and ISO strings are also accepted
  const toDate = (ts) => (ts instanceof Date ? ts : new Date(typeof ts === 'number' ? ts * 1000 : ts));

  const Fx = {
    TZ,
    sast(ts) { return dt.format(toDate(ts)).replace(',', ''); },
    sastTime(ts) { return tm.format(toDate(ts)); },
    sastDay(ts) { return dayFmt.format(toDate(ts)); },
    zar(v) { return v == null ? '—' : zar.format(v); },
    decimals(pair) { return pair === 'XAU/USD' ? 2 : pair === 'XAG/USD' || pair.endsWith('/JPY') ? 3 : pair.endsWith('/ZAR') ? 4 : 5; },
    price(v, pair) { return v == null ? '—' : Number(v).toFixed(Fx.decimals(pair)); },
    num(v, d = 2) { return v == null || Number.isNaN(v) ? '—' : Number(v).toFixed(d); },
    pct(v, d = 1) { return v == null ? '—' : Number(v).toFixed(d) + '%'; },
    ratio(v, d = 1) { return v == null ? '—' : (Number(v) * 100).toFixed(d) + '%'; },
    duration(min) {
      if (min == null) return '—';
      if (min < 60) return min + ' min';
      const h = Math.floor(min / 60), m = min % 60;
      return h < 48 ? h + 'h' + (m ? ' ' + m + 'm' : '') : Math.round(h / 24) + ' days';
    },
    h(tag, attrs, ...kids) {
      const el = document.createElement(tag);
      for (const [k, v] of Object.entries(attrs || {})) {
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v; else if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
      }
      for (const kid of kids.flat()) { if (kid == null || kid === false) continue; el.append(kid.nodeType ? kid : document.createTextNode(String(kid))); }
      return el;
    },
    clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = Fx; else root.Fx = Fx;
})(typeof window !== 'undefined' ? window : globalThis);
