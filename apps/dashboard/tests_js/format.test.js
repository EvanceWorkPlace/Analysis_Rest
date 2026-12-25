// Run: node apps/dashboard/tests_js/format.test.js
const assert = require('assert');
const Fx = require('../static/dashboard/js/format.js');
// 08:00 UTC is 10:00 SAST (UTC+2, no daylight saving)
assert.strictEqual(Fx.sastTime(new Date(Date.UTC(2025, 0, 6, 8, 0, 0))).slice(0, 5), '10:00');
assert.strictEqual(Fx.sastTime(new Date(Date.UTC(2025, 6, 1, 12, 0, 0))).slice(0, 5), '14:00');            // July: still +2
assert.strictEqual(Fx.sast('2025-01-06T22:30:00Z').endsWith('00:30'), true);                       // rolls into next day
assert.ok(Fx.sast('2025-01-06T22:30:00Z').includes('07'), Fx.sast('2025-01-06T22:30:00Z'));   // 07 January in SAST
assert.strictEqual(Fx.sastTime(Date.UTC(2025, 0, 6, 8, 0, 0) / 1000).slice(0, 5), '10:00');       // epoch SECONDS accepted
assert.strictEqual(Fx.sast(Date.UTC(2025, 0, 6, 22, 30, 0) / 1000), Fx.sast('2025-01-06T22:30:00Z'));
assert.strictEqual(Fx.decimals('USD/ZAR'), 4); assert.strictEqual(Fx.decimals('USD/JPY'), 3); assert.strictEqual(Fx.decimals('EUR/USD'), 5);
assert.strictEqual(Fx.decimals('XAU/USD'), 2); assert.strictEqual(Fx.decimals('XAG/USD'), 3);
assert.strictEqual(Fx.price(18.123456, 'USD/ZAR'), '18.1235'); assert.strictEqual(Fx.price(null, 'USD/ZAR'), '—');
assert.ok(/R\s?1\s?000/.test(Fx.zar(1000).replace(/\u00a0/g, ' ')), Fx.zar(1000));
assert.strictEqual(Fx.duration(45), '45 min'); assert.strictEqual(Fx.duration(150), '2h 30m'); assert.strictEqual(Fx.duration(null), '—');
assert.strictEqual(Fx.duration(60 * 24 * 3), '3 days');
assert.strictEqual(Fx.num(NaN), '—'); assert.strictEqual(Fx.pct(33.333), '33.3%'); assert.strictEqual(Fx.ratio(0.4129), '41.3%');
console.log('format.js: all assertions passed');
