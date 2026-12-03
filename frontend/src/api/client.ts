import { computed, shallowRef } from 'vue'
import { safeFieldDetails, type FieldError } from './validation'
export type { FieldError } from './validation'
export type Page<T> = { items: T[]; total: number; limit: number; offset: number }
export type QueryValue = string | number | boolean | null | undefined
export type Query = Record<string, QueryValue | readonly QueryValue[]>
export type ApiOptions = { method?: string; query?: Query; body?: unknown; signal?: AbortSignal }
let resourceNotFound: ((path: string, query: Query | undefined) => void) | undefined
export function setResourceNotFoundHandler(handler: typeof resourceNotFound) {
  resourceNotFound = handler
}
type ErrorPayload = { code?: string; message?: string; details?: { fields?: FieldError[] } | null }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: ErrorPayload['details'] = null) {
    super(message)
    this.name = 'ApiError'
  }
}

export const demoMode = import.meta.env.VITE_API_MODE === 'demo'
const baseUrl = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')
const networkError = 'Не удалось связаться с сервером. Проверьте подключение и повторите попытку.'
const genericError = 'Не удалось выполнить операцию. Попробуйте позже.'
const messages: Record<number, string> = {
  401: 'Сессия истекла. Войдите снова.',
  403: 'Недостаточно прав для этого действия.',
  404: 'Запрошенные данные не найдены.',
  409: 'Данные или состояние изменились. Обновите страницу и проверьте изменения.',
  422: 'Проверьте указанные параметры.',
  429: 'Попробуйте немного позже.',
  500: genericError,
  503: genericError,
}


export type Role = 'viewer' | 'researcher' | 'admin'
export interface UserProfile { id: string; username: string; role: Role; is_active: boolean; created_at: string }
type TokenPair = { access_token: string; refresh_token: string; token_type: 'bearer' }
const profile = shallowRef<UserProfile | null>(null)
export const currentUser = computed(() => profile.value)
export const isAdmin = computed(() => profile.value?.role === 'admin')
export const canResearch = computed(() => demoMode || profile.value?.role === 'researcher' || isAdmin.value)
export const roleNames: Record<Role, string> = { viewer: 'Наблюдатель', researcher: 'Исследователь', admin: 'Администратор' }
export function ownsRun(ownerId?: string | null) {
  return demoMode || Boolean(canResearch.value && ownerId && ownerId === profile.value?.id)
}
let tokens: TokenPair | null = null
let sessionEpoch = 0
let refreshFlight: Promise<void> | null = null
function clearSession() {
  sessionEpoch++
  tokens = null
  profile.value = null
  refreshFlight = null
}
async function raw(path: string, init: RequestInit = {}) {
  const controller = new AbortController()
  const abort = () => controller.abort()
  const timeout = setTimeout(abort, path.startsWith('/auth/') ? 20000 : path.startsWith('/exports') ? 120000 : 60000)
  if (init.signal?.aborted) abort()
  else init.signal?.addEventListener('abort', abort, { once: true })
  try {
    return await fetch(baseUrl + path, { ...init, signal: controller.signal, cache: 'no-store', credentials: 'same-origin' })
  } catch (error) {
    if (init.signal?.aborted) throw error
    if (controller.signal.aborted) throw new ApiError(0, 'NETWORK_ERROR', 'Сервер не ответил вовремя. Повторите попытку.')
    throw new ApiError(0, 'NETWORK_ERROR', networkError)
  } finally {
    clearTimeout(timeout)
    init.signal?.removeEventListener('abort', abort)
  }
}
async function authResponse<T>(path: string, init: RequestInit): Promise<T> {
  const response = await raw(path, init)
  if (!response.ok) {
    const payload: ErrorPayload = await response.json().catch(() => ({}))
    const message = path === '/auth/register' && response.status === 409
      ? 'Имя пользователя уже занято. Выберите другое.'
      : response.status >= 500 ? genericError
      : path === '/auth/login' && (response.status === 401 || response.status === 403)
        ? 'Не удалось войти. Проверьте введённые данные.'
        : messages[response.status] ?? genericError
    throw new ApiError(response.status, payload.code ?? 'HTTP_ERROR', message, path.startsWith('/auth/') ? null : safeFieldDetails(payload))
  }
  return (response.status === 204 ? undefined : await response.json()) as T
}
const bearer = (access: string) => ({ Authorization: 'Bearer ' + access })
export async function register(username: string, password: string, role: 'viewer' | 'researcher') {
  return authResponse<UserProfile>('/auth/register', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password, role }) })
}
export async function signIn(username: string, password: string, adminEntrance = false) {
  clearSession()
  const epoch = sessionEpoch
  const pair = await authResponse<TokenPair>('/auth/login', {
    method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-Radar-Browser': '1' },
    body: new URLSearchParams({ username, password }),
  })
  try {
    const user = await authResponse<UserProfile>('/auth/me', { headers: bearer(pair.access_token) })
    if (!user.is_active || (user.role === 'admin') !== adminEntrance) {
      throw new ApiError(403, 'WRONG_ENTRANCE', 'Не удалось войти. Проверьте введённые данные.')
    }
    if (epoch !== sessionEpoch) throw new ApiError(401, 'SESSION_CHANGED', 'Сессия изменена.')
    tokens = pair
    profile.value = user
    return user
  } catch (error) {
    await authResponse<void>('/auth/logout', { method: 'POST', headers: bearer(pair.access_token) }).catch(() => undefined)
    throw error
  }
}
async function refreshAccess() {
  if (refreshFlight) return refreshFlight
  const epoch = sessionEpoch
  const flight = (async () => {
    try {
      const rotate = () => authResponse<TokenPair>('/auth/browser-refresh', {
        method: 'POST', headers: { 'X-Radar-Browser': '1' },
      })
      const lockWait = new AbortController()
      const lockTimer = setTimeout(() => lockWait.abort(), 15000)
      const pair = await (navigator.locks
        ? navigator.locks.request('radar-refresh', { signal: lockWait.signal }, () => {
            clearTimeout(lockTimer)
            return rotate()
          })
        : rotate()).finally(() => clearTimeout(lockTimer))
      if (epoch !== sessionEpoch) throw new ApiError(401, 'SESSION_CHANGED', messages[401])
      tokens = pair
      const user = await authResponse<UserProfile>('/auth/me', { headers: bearer(pair.access_token) })
      if (epoch !== sessionEpoch) throw new ApiError(401, 'SESSION_CHANGED', messages[401])
      if (!user.is_active) throw new ApiError(401, 'UNAUTHORIZED', messages[401])
      profile.value = user
    } catch (error) {
      if (epoch === sessionEpoch) clearSession()
      throw error
    }
  })()
  refreshFlight = flight
  try { await flight } finally { if (refreshFlight === flight) refreshFlight = null }
}
let restoration: Promise<void> | null = null
export function restoreSession() {
  if (demoMode) return Promise.resolve()
  if (!restoration) restoration = refreshAccess().catch(() => undefined)
  return restoration
}
export async function signOut() {
  try {
    if (tokens) await api<void>('/auth/logout', { method: 'POST' })
  } finally { clearSession() }
}
export async function refreshProfile() {
  const epoch = sessionEpoch
  const user = await api<UserProfile>('/auth/me')
  if (epoch === sessionEpoch) profile.value = user
  return user
}

function queryString(query?: Query) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== undefined && item !== null && item !== '') params.append(key, String(item))
    }
  }
  return params
}

async function request(path: string, options: ApiOptions) {
  const { method = 'GET', body, signal } = options
  const params = queryString(options.query)
  let response: Response
  try {
    if (demoMode) {
      const { demoRequest } = await import('./demo')
      response = await demoRequest(path, method, params, body, signal)
    } else {
      const suffix = params.size ? '?' + params.toString() : ''
      const epoch = sessionEpoch
      const access = tokens?.access_token
      const isPublic = path === '/health' || path === '/health/'
      if (!isPublic && !access) throw new ApiError(401, 'UNAUTHORIZED', messages[401])
      const send = (token?: string) => raw(path + suffix, {
        method, signal,
        headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(token ? bearer(token) : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
      })
      response = await send(access)
      if (response.status === 401 && !isPublic && epoch === sessionEpoch && tokens) {
        if (access === tokens.access_token) await refreshAccess()
        else if (refreshFlight) await refreshFlight
        if (epoch !== sessionEpoch || signal?.aborted) throw new ApiError(401, 'SESSION_CHANGED', messages[401])
        response = await send(tokens?.access_token)
      }
      if (!isPublic && epoch !== sessionEpoch) throw new ApiError(401, 'SESSION_CHANGED', messages[401])
      if (!isPublic && response.status === 401) clearSession()
    }
  } catch (error) {
    if (signal?.aborted || error instanceof ApiError) throw error
    throw new ApiError(0, 'NETWORK_ERROR', networkError, null)
  }
  if (!response.ok) {
    const payload: ErrorPayload = await response.json().catch(() => ({}))
    const message = demoMode && payload.code === 'DEMO_UNAVAILABLE'
      ? 'Действие доступно при подключении сервера.'
      : response.status >= 500 ? genericError : messages[response.status] ?? genericError
    if (response.status === 404 && method === 'GET' && !signal?.aborted) {
      resourceNotFound?.(path, options.query)
    }
    throw new ApiError(response.status, payload.code ?? 'HTTP_ERROR', message, safeFieldDetails(payload))
  }
  return response
}

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const response = await request(path, options)
  return (response.status === 204 ? undefined : await response.json()) as T
}

export async function download(resource_type: string, resource_id: string, format: 'json' | 'xlsx') {
  const response = await request('/exports', { method: 'POST', body: { resource_type, resource_id, format } })
  await saveDownload(response, `${resource_type}.${format}`)
}

export async function downloadComparison(from_run_id: string, to_run_id: string, format: 'json' | 'xlsx') {
  const response = await request('/exports/comparison', { method: 'POST', body: { from_run_id, to_run_id, format } })
  await saveDownload(response, `snapshot-comparison.${format}`)
}

async function saveDownload(response: Response, fallback: string) {
  const disposition = response.headers.get('content-disposition') ?? ''
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  const normal = disposition.match(/filename="?([^";]+)"?/i)?.[1]
  let name = normal ?? fallback
  if (encoded) {
    try { name = decodeURIComponent(encoded) } catch { /* use fallback */ }
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name.replace(/[/\\]/g, '_')
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
