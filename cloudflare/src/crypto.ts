// Password hashes use Django's format, pbkdf2_sha256$<iterations>$<salt>$<base64 hash>.
// Workers cap PBKDF2 at 100000 iterations, so that is the count here.
const ITERATIONS = 100_000
const enc = new TextEncoder()
const b64 = (bytes: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(bytes)))
const hex = (bytes: ArrayBuffer) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, '0')).join('')

async function pbkdf2(password: string, salt: string, iterations: number) {
  const key = await crypto.subtle.importKey('raw', enc.encode(password), 'PBKDF2', false, ['deriveBits'])
  return b64(await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: enc.encode(salt), iterations }, key, 256))
}

export async function hashPassword(password: string) {
  const salt = hex(crypto.getRandomValues(new Uint8Array(12)).buffer)
  return `pbkdf2_sha256$${ITERATIONS}$${salt}$${await pbkdf2(password, salt, ITERATIONS)}`
}

export async function verifyPassword(password: string, stored: string) {
  const [algo, iter, salt, expected] = stored.split('$')
  if (algo !== 'pbkdf2_sha256' || !(Number(iter) <= ITERATIONS)) return false
  const actual = await pbkdf2(password, salt, Number(iter))
  let diff = actual.length ^ expected.length // constant-time compare
  for (let i = 0; i < actual.length; i++) diff |= actual.charCodeAt(i) ^ (expected.charCodeAt(i) || 0)
  return diff === 0
}

export const newTokenKey = () => hex(crypto.getRandomValues(new Uint8Array(20)).buffer)
