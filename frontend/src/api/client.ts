export type Page<T> = { items: T[]; total: number; limit: number; offset: number }
export type QueryValue = string | number | boolean | null | undefined
export type Query = Record<string, QueryValue | readonly QueryValue[]>
export type ApiOptions = { method?: string; query?: Query; body?: unknown; signal?: AbortSignal }
export type FieldError = { field: (string | number)[]; code: string; message: string }
type ErrorPayload = { code?: string; message?: string; details?: { fields?: FieldError[] } | null }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: ErrorPayload['details'] = null) {
    super(message)
    this.name = 'ApiError'
  }
}

export const demoMode = import.meta.env.VITE_API_MODE === 'demo'
const baseUrl = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/$/, '')
const messages: Record<number, string> = {
  404: 'Запрошенные данные не найдены.',
  409: 'Данные или состояние изменились. Обновите страницу и проверьте изменения.',
  422: 'Проверьте указанные параметры.',
  500: 'Не удалось выполнить запрос. Попробуйте ещё раз.',
  503: 'Сервис временно недоступен.',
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
      response = await fetch(baseUrl + path + suffix, {
        method, signal,
        headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      })
    }
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(0, 'NETWORK_ERROR', 'Не удалось подключиться к backend. Проверьте соединение.', null)
  }
  if (!response.ok) {
    const payload: ErrorPayload = await response.json().catch(() => ({}))
    const message = payload.code === 'PIPELINE_UNAVAILABLE'
      ? 'Конвейер мониторинга пока не подключён. Можно открыть существующий выпуск.'
      : payload.code === 'RUN_RECOVERY_UNAVAILABLE'
        ? 'Подготовка конвейера ещё не завершена. Повторите попытку позже.'
        : response.status >= 500
          ? messages[response.status] ?? messages[500]
          : payload.message ?? messages[response.status] ?? 'Ошибка запроса.'
    throw new ApiError(response.status, payload.code ?? 'HTTP_ERROR', message, payload.details)
  }
  return response
}

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const response = await request(path, options)
  return (response.status === 204 ? undefined : await response.json()) as T
}

export async function download(resource_type: string, resource_id: string, format: 'json' | 'xlsx') {
  const response = await request('/exports', { method: 'POST', body: { resource_type, resource_id, format } })
  const disposition = response.headers.get('content-disposition') ?? ''
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  const normal = disposition.match(/filename="?([^";]+)"?/i)?.[1]
  let name = normal ?? `${resource_type}.${format}`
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
