// Prints seed SQL for D1, the same data seed_demo makes for Django. Safe to run repeatedly.
//   node seed.mjs > seed.sql && npx wrangler d1 execute iitb-wms --remote --file seed.sql
// - Demo accounts from EVAL_<ROLE>_USERNAME and EVAL_<ROLE>_PASSWORD, created or updated. No default password.
// - Shuttle SH-01 is created once.
// - Sample history uses fixed ids 1 to 999 with INSERT OR IGNORE, so a rerun never duplicates it,
//   and it is skipped once any real pallet (id above 1000) exists.
import { pbkdf2Sync, randomBytes } from 'node:crypto'

const q = (v) => (typeof v === 'number' ? String(v) : `'${String(v).replaceAll("'", "''")}'`)
const out = []
const now = new Date()

for (const role of ['admin', 'auditor', 'technician']) {
  const username = process.env[`EVAL_${role.toUpperCase()}_USERNAME`] || `demo_${role}`
  const password = process.env[`EVAL_${role.toUpperCase()}_PASSWORD`]
  if (!password) {
    console.error(`EVAL_${role.toUpperCase()}_PASSWORD not set, ${username} skipped`)
    continue
  }
  if (password.length < 12 || /\s/.test(password)) throw new Error(`${role} password needs 12 or more characters and no spaces`)
  const salt = randomBytes(12).toString('hex')
  const hash = `pbkdf2_sha256$100000$${salt}$${pbkdf2Sync(password, salt, 100000, 32, 'sha256').toString('base64')}`
  out.push(
    `INSERT INTO users (username, password, role, is_active, date_joined) VALUES (${q(username)}, ${q(hash)}, ${q(role)}, 1, ${q(now.toISOString())}) ` +
      `ON CONFLICT(username) DO UPDATE SET password = excluded.password, role = excluded.role, is_active = 1;`,
  )
}
out.push(`INSERT OR IGNORE INTO shuttles (identifier, status, battery_percent, updated_at) VALUES ('SH-01', 'idle', 87, ${q(now.toISOString())});`)

// Deterministic replay of loads and unloads over the 8 IST days before today (fixed seed).
let s = 2026
const rand = () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648
const randint = (a, b) => a + Math.floor(rand() * (b - a + 1))
const choice = (arr) => arr[Math.floor(rand() * arr.length)]
const PRODUCTS = ['Basmati rice 25 kg', 'Sunflower oil 15 L', 'Wheat flour 10 kg', 'Detergent 5 kg',
  'Bottled water 24 x 1 L', 'Tea leaves 1 kg x 20', 'Notebook A4 x 100', 'LED bulb 9 W x 50']
const TARGETS = [5, 8, 11, 9, 13, 16, 14, 12] // end-of-day occupied storage, oldest first
const STORAGE = '12345'.split('').flatMap((r) => 'ABCDE'.split('').map((c) => c + r)).filter((c) => c !== 'A1')
const IST = 5.5 * 3600e3
const todayIst = new Date(now.getTime() + IST).toISOString().slice(0, 10)
const tech = `(SELECT id FROM users WHERE role = 'technician' ORDER BY id LIMIT 1)`
const noRealData = `NOT EXISTS (SELECT 1 FROM pallets WHERE id > 1000)`
const stored = new Map()
let serial = 0
let opId = 0

TARGETS.forEach((target, i) => {
  const start = Date.parse(`${todayIst}T08:00:00Z`) - IST - (TARGETS.length - i) * 86400e3
  const churn = stored.size ? randint(1, 3) : 0 // some movement even on flat days
  const gap = target - stored.size
  const moves = [...Array(churn).fill('unload'), ...Array(churn).fill('load'), ...Array(Math.abs(gap)).fill(gap > 0 ? 'load' : 'unload')]
  for (let k = moves.length - 1; k > 0; k--) {
    const j = Math.floor(rand() * (k + 1))
    ;[moves[k], moves[j]] = [moves[j], moves[k]]
  }
  moves.forEach((move, n) => {
    const at = q(new Date(start + (30 * n + randint(0, 20)) * 60e3).toISOString())
    if (move === 'unload' && stored.size) {
      const loc = choice([...stored.keys()].sort())
      const id = stored.get(loc)
      stored.delete(loc)
      out.push(`UPDATE pallets SET status = 'unloaded', unloaded_at = ${at}, unloaded_by = ${tech} WHERE id = ${id} AND status = 'stored' AND ${noRealData};`)
      out.push(`INSERT OR IGNORE INTO operations (id, kind, pallet_id, location, user_id, created_at) SELECT ${++opId}, 'unload', ${id}, ${q(loc)}, ${tech}, ${at} WHERE EXISTS (SELECT 1 FROM pallets WHERE id = ${id});`)
    } else if (move === 'load' && stored.size < STORAGE.length) {
      serial++
      const loc = choice(STORAGE.filter((c) => !stored.has(c)))
      out.push(
        `INSERT OR IGNORE INTO pallets (id, pallet_number, barcode, product_name, quantity, location, loaded_at, loaded_by) ` +
          `SELECT ${serial}, ${q(`PLT-${String(serial).padStart(4, '0')}`)}, ${q(`890${String(serial).padStart(10, '0')}`)}, ` +
          `${q(choice(PRODUCTS))}, ${randint(10, 400)}, ${q(loc)}, ${at}, ${tech} WHERE ${noRealData};`,
      )
      out.push(`INSERT OR IGNORE INTO operations (id, kind, pallet_id, location, user_id, created_at) SELECT ${++opId}, 'load', ${serial}, ${q(loc)}, ${tech}, ${at} WHERE EXISTS (SELECT 1 FROM pallets WHERE id = ${serial});`)
      stored.set(loc, serial)
    }
  })
})
// Real rows get ids above 1000 so they never collide with the sample ids.
for (const table of ['pallets', 'operations']) {
  out.push(`INSERT INTO sqlite_sequence (name, seq) SELECT '${table}', 1000 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = '${table}');`)
  out.push(`UPDATE sqlite_sequence SET seq = 1000 WHERE name = '${table}' AND seq < 1000;`)
}
console.log(out.join('\n'))
console.error(`sample history: ${serial} pallets, ${stored.size} in stock at the end`)
