// Cloudflare Worker port of the Django API for the hosted demo. Same routes, same JSON,
// same rules (see ../../warehouse/services.py). Data lives in D1 (SQLite).

import { hashPassword, verifyPassword, newTokenKey } from './crypto'

export interface Env {
  DB: D1Database
  CORS_ALLOWED_ORIGINS: string
  LOGIN_THROTTLE_RATE: string
}

type Role = 'admin' | 'auditor' | 'technician'
type User = { id: number; username: string; role: Role; is_active: number; date_joined: string; last_login: string | null }

const COLUMNS = 'ABCDE'.split('')
const ROWS = '12345'.split('')
const TRANSFER_POINT = 'A1'
const ALL_LOCATIONS = ROWS.flatMap((r) => COLUMNS.map((c) => c + r))
const STORAGE_LOCATIONS = ALL_LOCATIONS.filter((c) => c !== TRANSFER_POINT)
const CODE_RE = /^[A-Z0-9][A-Z0-9-]*$/
const USERNAME_RE = /^[\w.@+-]+$/
const MANAGED_ROLES = ['auditor', 'technician']
const IST_OFFSET_MS = 5.5 * 3600 * 1000 // India has no daylight saving

class HttpError extends Error {
  constructor(public status: number, public body: unknown) {
    super(typeof body === 'string' ? body : 'error')
  }
}
const detail = (status: number, message: string) => new HttpError(status, { detail: message })
const fieldErrors = (errors: Record<string, string>) =>
  new HttpError(400, Object.fromEntries(Object.entries(errors).map(([k, v]) => [k, [v]])))

const json = (body: unknown, status = 200) =>
  new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: body === null ? {} : { 'Content-Type': 'application/json' },
  })

// ---------- auth ----------

async function currentUser(req: Request, env: Env): Promise<User> {
  const header = req.headers.get('Authorization') ?? ''
  const [scheme, key] = header.split(' ')
  if (scheme !== 'Token' || !key) throw detail(401, 'Authentication credentials were not provided.')
  const user = await env.DB.prepare(
    `SELECT u.id, u.username, u.role, u.is_active, u.date_joined, u.last_login
     FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.key = ?`,
  ).bind(key).first<User>()
  if (!user || !user.is_active) throw detail(401, 'Invalid token.')
  return user
}

function requireRole(user: User, roles: Role[]) {
  if (!roles.includes(user.role)) throw detail(403, 'Your role does not allow this action.')
}

async function throttleLogin(req: Request, env: Env) {
  const [count, unit] = env.LOGIN_THROTTLE_RATE.split('/')
  const windowMs = ({ sec: 1000, min: 60_000, hour: 3_600_000 } as Record<string, number>)[unit] ?? 60_000
  const ip = req.headers.get('CF-Connecting-IP') ?? 'local'
  const now = Date.now()
  const [, , recent] = await env.DB.batch([
    env.DB.prepare('DELETE FROM login_attempts WHERE at < ?').bind(now - windowMs),
    env.DB.prepare('INSERT INTO login_attempts (ip, at) VALUES (?, ?)').bind(ip, now),
    env.DB.prepare('SELECT COUNT(*) AS n FROM login_attempts WHERE ip = ?').bind(ip),
  ])
  if ((recent.results[0] as { n: number }).n > Number(count)) {
    throw detail(429, 'Request was throttled. Try again in a minute.')
  }
}

async function login(req: Request, env: Env) {
  await throttleLogin(req, env)
  const body = await readJson(req)
  const username = String(body.username ?? '').trim()
  const row = await env.DB.prepare('SELECT id, username, role, is_active, password FROM users WHERE username = ?')
    .bind(username).first<User & { password: string }>()
  // wrong credentials and deactivated users look the same
  if (!row || !row.is_active || !(await verifyPassword(String(body.password ?? ''), row.password))) {
    throw detail(400, 'Invalid username or password.')
  }
  // One token per user, shared by that user's sessions (same as the Django version).
  const now = new Date().toISOString()
  const [, , tokenRow] = await env.DB.batch([
    env.DB.prepare('INSERT OR IGNORE INTO tokens (key, user_id, created_at) VALUES (?, ?, ?)').bind(newTokenKey(), row.id, now),
    env.DB.prepare('UPDATE users SET last_login = ? WHERE id = ?').bind(now, row.id),
    env.DB.prepare('SELECT key FROM tokens WHERE user_id = ?').bind(row.id),
  ])
  const key = (tokenRow.results[0] as { key: string }).key
  return json({ token: key, user: { id: row.id, username: row.username, role: row.role } })
}

// ---------- users (admin) ----------

const userOut = (u: User) => ({
  id: u.id, username: u.username, role: u.role, is_active: !!u.is_active, date_joined: u.date_joined, last_login: u.last_login,
})

function validatePassword(value: unknown): string {
  const password = String(value ?? '')
  if (password.length < 12) throw fieldErrors({ password: 'This password is too short. It must contain at least 12 characters.' })
  if (/\s/.test(password)) throw fieldErrors({ password: 'Password must not contain whitespace.' })
  return password
}

function validateRole(value: unknown): string {
  if (!MANAGED_ROLES.includes(String(value))) throw fieldErrors({ role: `"${value}" is not a valid choice.` })
  return String(value)
}

/** Admin accounts are not editable through the API, which rules out lockout and escalation. */
async function managedUser(env: Env, id: string): Promise<User> {
  const user = await env.DB.prepare(
    "SELECT id, username, role, is_active, date_joined, last_login FROM users WHERE id = ? AND role <> 'admin'",
  ).bind(Number(id)).first<User>()
  if (!user) throw detail(404, 'No User matches the given query.')
  return user
}

async function listUsers(env: Env) {
  const { results } = await env.DB.prepare(
    'SELECT id, username, role, is_active, date_joined, last_login FROM users ORDER BY username',
  ).all<User>()
  return json(results.map((u) => ({ ...userOut(u), editable: u.role !== 'admin' })))
}

async function createUser(req: Request, env: Env) {
  const body = await readJson(req)
  const username = String(body.username ?? '').trim()
  if (!username) throw fieldErrors({ username: 'This field is required.' })
  if (username.length > 150 || !USERNAME_RE.test(username)) {
    throw fieldErrors({ username: 'Enter a valid username. This value may contain only letters, numbers, and @/./+/-/_ characters.' })
  }
  const role = validateRole(body.role)
  if (!body.password) throw fieldErrors({ password: 'A password is required.' })
  const password = await hashPassword(validatePassword(body.password))
  try {
    const user = await env.DB.prepare(
      `INSERT INTO users (username, password, role, is_active, date_joined) VALUES (?, ?, ?, 1, ?)
       RETURNING id, username, role, is_active, date_joined, last_login`,
    ).bind(username, password, role, new Date().toISOString()).first<User>()
    return json(userOut(user!), 201)
  } catch (err) {
    if (String(err).includes('UNIQUE')) throw fieldErrors({ username: 'A user with that username already exists.' })
    throw err
  }
}

async function updateUser(req: Request, env: Env, id: string) {
  const user = await managedUser(env, id)
  const body = await readJson(req)
  if ('password' in body) throw fieldErrors({ password: 'Use the set-password endpoint.' })
  if ('username' in body && body.username !== user.username) throw fieldErrors({ username: 'Usernames cannot be changed.' })
  const role = 'role' in body ? validateRole(body.role) : user.role
  let active = user.is_active
  if ('is_active' in body) {
    if (typeof body.is_active !== 'boolean') throw fieldErrors({ is_active: 'Must be a valid boolean.' })
    active = body.is_active ? 1 : 0
  }
  const stmts = [env.DB.prepare('UPDATE users SET role = ?, is_active = ? WHERE id = ?').bind(role, active, user.id)]
  if (!active) stmts.push(env.DB.prepare('DELETE FROM tokens WHERE user_id = ?').bind(user.id))
  await env.DB.batch(stmts)
  return json(userOut({ ...user, role: role as Role, is_active: active }))
}

async function removeUser(env: Env, id: string) {
  // Remove access: deactivate (keeps the audit trail) and end their sessions.
  const user = await managedUser(env, id)
  await env.DB.batch([
    env.DB.prepare('UPDATE users SET is_active = 0 WHERE id = ?').bind(user.id),
    env.DB.prepare('DELETE FROM tokens WHERE user_id = ?').bind(user.id),
  ])
  return json(null, 204)
}

async function setPassword(req: Request, env: Env, id: string) {
  const user = await managedUser(env, id)
  const password = await hashPassword(validatePassword((await readJson(req)).password))
  await env.DB.batch([
    env.DB.prepare('UPDATE users SET password = ? WHERE id = ?').bind(password, user.id),
    env.DB.prepare('DELETE FROM tokens WHERE user_id = ?').bind(user.id), // old sessions end after a reset
  ])
  return json(null, 204)
}

// ---------- warehouse ----------

const PALLET_SELECT = `SELECT p.id, p.pallet_number, p.barcode, p.product_name, p.quantity, p.location, p.status,
  p.loaded_at, p.unloaded_at, lu.username AS loaded_by, uu.username AS unloaded_by
  FROM pallets p LEFT JOIN users lu ON lu.id = p.loaded_by LEFT JOIN users uu ON uu.id = p.unloaded_by`

type PalletRow = { id: number; location: string; product_name: string; quantity: number; loaded_at: string; unloaded_at: string | null }

const counts = (occupied: number) => ({ capacity: STORAGE_LOCATIONS.length, occupied, free: STORAGE_LOCATIONS.length - occupied })

async function storedPallets(env: Env) {
  return (await env.DB.prepare(`${PALLET_SELECT} WHERE p.status = 'stored' ORDER BY p.location`).all<PalletRow>()).results
}

async function warehouse(env: Env) {
  const stored = await storedPallets(env)
  const byLocation = new Map(stored.map((p) => [p.location, p]))
  return json({
    columns: COLUMNS,
    rows: ROWS,
    locations: ALL_LOCATIONS.map((code) => ({
      code, kind: code === TRANSFER_POINT ? 'transfer' : 'storage', pallet: byLocation.get(code) ?? null,
    })),
    counts: counts(stored.length),
  })
}

async function pallets(url: URL, env: Env) {
  const where: string[] = []
  const args: unknown[] = []
  const status = url.searchParams.get('status')
  if (status === 'stored' || status === 'unloaded') { where.push('p.status = ?'); args.push(status) }
  const q = (url.searchParams.get('q') ?? '').trim().toLowerCase()
  if (q) {
    where.push('(instr(lower(p.pallet_number), ?) > 0 OR instr(lower(p.barcode), ?) > 0 OR instr(lower(p.product_name), ?) > 0)')
    args.push(q, q, q)
  }
  const sql = `${PALLET_SELECT} ${where.length ? 'WHERE ' + where.join(' AND ') : ''} ORDER BY p.loaded_at DESC LIMIT 200`
  return json((await env.DB.prepare(sql).bind(...args).all()).results)
}

function cleanCode(value: unknown, label: string, field: string, errors: Record<string, string>) {
  const code = String(value ?? '').trim().toUpperCase()
  if (!code) errors[field] = 'This field is required.'
  else if (!CODE_RE.test(code)) errors[field] = `${label} may contain only letters, digits and hyphens.`
  return code
}

async function load(req: Request, env: Env, user: User) {
  const body = await readJson(req)
  const errors: Record<string, string> = {}
  const pallet_number = cleanCode(body.pallet_number, 'Pallet number', 'pallet_number', errors)
  if (pallet_number.length > 40) errors.pallet_number = 'Ensure this field has no more than 40 characters.'
  const barcode = cleanCode(body.barcode, 'Barcode', 'barcode', errors)
  if (!errors.barcode && barcode.length < 4) errors.barcode = 'Ensure this field has at least 4 characters.'
  if (barcode.length > 64) errors.barcode = 'Ensure this field has no more than 64 characters.'
  const product_name = String(body.product_name ?? '').trim()
  if (!product_name) errors.product_name = 'This field may not be blank.'
  else if (product_name.length > 120) errors.product_name = 'Ensure this field has no more than 120 characters.'
  const quantity = Number(body.quantity)
  if (!Number.isInteger(quantity)) errors.quantity = 'A valid integer is required.'
  else if (quantity < 1) errors.quantity = 'Ensure this value is greater than or equal to 1.'
  else if (quantity > 100_000) errors.quantity = 'Ensure this value is less than or equal to 100000.'
  const location = String(body.location ?? '').trim().toUpperCase()
  if (location === TRANSFER_POINT) errors.location = 'A1 is the transfer point, not a storage location.'
  else if (!STORAGE_LOCATIONS.includes(location)) errors.location = 'Location must be a storage location from A2 to E5.'

  // Friendly checks first; the partial unique indexes are the real guarantee.
  const taken = await env.DB.prepare(
    `SELECT pallet_number, barcode, location FROM pallets WHERE status = 'stored'
     AND (pallet_number = ? OR barcode = ? OR location = ?)`,
  ).bind(pallet_number, barcode, location).all<{ pallet_number: string; barcode: string; location: string }>()
  for (const p of taken.results) {
    if (p.pallet_number === pallet_number && !errors.pallet_number) errors.pallet_number = `Pallet ${pallet_number} is already in the warehouse.`
    if (p.barcode === barcode && !errors.barcode) errors.barcode = `Barcode ${barcode} is already on a stored pallet.`
    if (p.location === location && !errors.location) errors.location = `${location} is already occupied.`
  }
  if (Object.keys(errors).length) throw fieldErrors(errors)

  const now = new Date().toISOString()
  try {
    // D1 runs a batch as one transaction: the pallet and its load operation land together.
    const [inserted] = await env.DB.batch([
      env.DB.prepare(
        `INSERT INTO pallets (pallet_number, barcode, product_name, quantity, location, loaded_at, loaded_by)
         VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id`,
      ).bind(pallet_number, barcode, product_name, quantity, location, now, user.id),
      env.DB.prepare(
        "INSERT INTO operations (kind, pallet_id, location, user_id, created_at) VALUES ('load', last_insert_rowid(), ?, ?, ?)",
      ).bind(location, user.id, now),
    ])
    const id = (inserted.results[0] as { id: number }).id
    return json(await env.DB.prepare(`${PALLET_SELECT} WHERE p.id = ?`).bind(id).first(), 201)
  } catch (err) {
    if (String(err).includes('UNIQUE')) {
      throw detail(409, 'Another session just stored a pallet that conflicts with this one. Refresh and retry.')
    }
    throw err
  }
}

async function unload(env: Env, user: User, rawCode: string) {
  const code = rawCode.toUpperCase()
  if (!STORAGE_LOCATIONS.includes(code)) throw detail(400, 'Only storage locations A2 to E5 can be unloaded.')
  const now = new Date().toISOString()
  // Conditional update: if two sessions unload at once, only one changes the row.
  // The operation insert only finds a row when this request's update did.
  const [updated] = await env.DB.batch([
    env.DB.prepare(
      "UPDATE pallets SET status = 'unloaded', unloaded_at = ?, unloaded_by = ? WHERE location = ? AND status = 'stored' RETURNING id",
    ).bind(now, user.id, code),
    env.DB.prepare(
      `INSERT INTO operations (kind, pallet_id, location, user_id, created_at)
       SELECT 'unload', id, location, ?, ? FROM pallets
       WHERE location = ? AND status = 'unloaded' AND unloaded_at = ? AND unloaded_by = ?`,
    ).bind(user.id, now, code, now, user.id),
  ])
  const row = updated.results[0] as { id: number } | undefined
  if (!row) throw detail(409, `${code} is already empty.`)
  return json(await env.DB.prepare(`${PALLET_SELECT} WHERE p.id = ?`).bind(row.id).first())
}

/** YYYY-MM-DD of an instant, in IST. */
const istDate = (ms: number) => new Date(ms + IST_OFFSET_MS).toISOString().slice(0, 10)
/** The instant at IST midnight starting `day`. */
const istMidnight = (day: string) => Date.parse(`${day}T00:00:00Z`) - IST_OFFSET_MS

/** Occupied storage at the end of each of the last 7 IST days; today uses now, so it equals the live map. */
export function dailyOccupancy(rows: { loaded_at: string; unloaded_at: string | null }[], nowMs: number, days = 7) {
  const today = istDate(nowMs)
  const firstDayStart = istMidnight(today) - (days - 1) * 86_400_000
  const spans = rows.map((r) => [Date.parse(r.loaded_at), r.unloaded_at ? Date.parse(r.unloaded_at) : Infinity])
  return Array.from({ length: days }, (_, i) => {
    const dayStart = firstDayStart + i * 86_400_000
    const date = istDate(dayStart)
    const cutoff = date === today ? nowMs : dayStart + 86_400_000 - 1
    const occupied = spans.filter(([loaded, unloaded]) => loaded <= cutoff && unloaded > cutoff).length
    return { date, occupied, free: STORAGE_LOCATIONS.length - occupied }
  })
}

async function dashboard(env: Env) {
  const now = Date.now()
  const windowStart = new Date(istMidnight(istDate(now)) - 6 * 86_400_000).toISOString()
  const [stored, history, byProduct, recent] = await Promise.all([
    storedPallets(env),
    // shortcut: loads the window's pallets into memory; fine for a 24-slot floor, use a SQL aggregate if history grows large.
    env.DB.prepare('SELECT loaded_at, unloaded_at FROM pallets WHERE unloaded_at IS NULL OR unloaded_at >= ?')
      .bind(windowStart).all<{ loaded_at: string; unloaded_at: string | null }>(),
    env.DB.prepare(
      `SELECT product_name, COUNT(*) AS pallets, SUM(quantity) AS quantity FROM pallets WHERE status = 'stored'
       GROUP BY product_name ORDER BY pallets DESC, product_name`,
    ).all(),
    env.DB.prepare(
      `SELECT o.id, o.kind, o.location, p.pallet_number, p.product_name, u.username AS user, o.created_at
       FROM operations o JOIN pallets p ON p.id = o.pallet_id LEFT JOIN users u ON u.id = o.user_id
       ORDER BY o.created_at DESC, o.id DESC LIMIT 15`,
    ).all(),
  ])
  return json({
    counts: counts(stored.length),
    history: dailyOccupancy(history.results, now),
    by_product: byProduct.results,
    recent_operations: recent.results,
    stored_pallets: stored,
  })
}

async function shuttle(env: Env) {
  const row = await env.DB.prepare('SELECT identifier, status, battery_percent, updated_at FROM shuttles ORDER BY id LIMIT 1').first()
  if (!row) throw detail(404, 'No shuttle configured. Run the seed.')
  return json(row)
}

// ---------- routing ----------

async function readJson(req: Request): Promise<Record<string, unknown>> {
  try {
    const body = await req.json()
    if (body && typeof body === 'object' && !Array.isArray(body)) return body as Record<string, unknown>
  } catch { /* fall through */ }
  throw detail(400, 'Request body must be a JSON object.')
}

async function route(req: Request, env: Env): Promise<Response> {
  const url = new URL(req.url)
  const path = url.pathname.endsWith('/') ? url.pathname : url.pathname + '/'
  const m = req.method

  if (path === '/health/' && m === 'GET') return json({ status: 'ok' })
  if (path === '/api/auth/login/' && m === 'POST') return login(req, env)

  const user = await currentUser(req, env)
  if (path === '/api/auth/logout/' && m === 'POST') {
    await env.DB.prepare('DELETE FROM tokens WHERE user_id = ?').bind(user.id).run()
    return json(null, 204)
  }
  if (path === '/api/auth/me/' && m === 'GET') return json({ id: user.id, username: user.username, role: user.role })
  if (path === '/api/warehouse/' && m === 'GET') return warehouse(env)
  if (path === '/api/pallets/' && m === 'GET') return pallets(url, env)
  if (path === '/api/shuttle/' && m === 'GET') return shuttle(env)
  if (path === '/api/pallets/load/' && m === 'POST') { requireRole(user, ['admin', 'technician']); return load(req, env, user) }
  const unloadMatch = path.match(/^\/api\/locations\/([^/]+)\/unload\/$/)
  if (unloadMatch && m === 'POST') { requireRole(user, ['admin', 'technician']); return unload(env, user, decodeURIComponent(unloadMatch[1])) }
  if (path === '/api/dashboard/' && m === 'GET') { requireRole(user, ['admin', 'auditor']); return dashboard(env) }

  if (path === '/api/users/') {
    requireRole(user, ['admin'])
    if (m === 'GET') return listUsers(env)
    if (m === 'POST') return createUser(req, env)
  }
  const userMatch = path.match(/^\/api\/users\/(\d+)\/(set-password\/)?$/)
  if (userMatch) {
    requireRole(user, ['admin'])
    if (userMatch[2] && m === 'POST') return setPassword(req, env, userMatch[1])
    if (!userMatch[2] && m === 'PATCH') return updateUser(req, env, userMatch[1])
    if (!userMatch[2] && m === 'DELETE') return removeUser(env, userMatch[1])
  }
  throw detail(404, 'Not found.')
}

function withCors(res: Response, req: Request, env: Env) {
  const origin = req.headers.get('Origin')
  const allowed = env.CORS_ALLOWED_ORIGINS.split(',').map((s) => s.trim())
  if (origin && allowed.includes(origin)) {
    res.headers.set('Access-Control-Allow-Origin', origin)
    res.headers.set('Vary', 'Origin')
    res.headers.set('Access-Control-Allow-Headers', 'Authorization, Content-Type, Accept')
    res.headers.set('Access-Control-Allow-Methods', 'GET, POST, PATCH, DELETE, OPTIONS')
    res.headers.set('Access-Control-Max-Age', '86400')
  }
  return res
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    if (req.method === 'OPTIONS') return withCors(new Response(null, { status: 204 }), req, env)
    let res: Response
    try {
      res = await route(req, env)
    } catch (err) {
      if (err instanceof HttpError) res = json(err.body, err.status)
      else {
        console.error(err)
        res = json({ detail: 'Server error.' }, 500)
      }
    }
    return withCors(res, req, env)
  },
}
