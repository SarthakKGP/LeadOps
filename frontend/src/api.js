import { useEffect, useState } from 'react'

export class ApiError extends Error {
  constructor(message, status, details) {
    super(message)
    this.status = status
    this.details = details
  }
}

async function request(path, { method = 'GET', data, signal } = {}) {
  const multipart = data instanceof FormData
  const response = await fetch(path, {
    signal, method, headers: data && !multipart ? { 'Content-Type': 'application/json' } : undefined,
    body: data ? (multipart ? data : JSON.stringify(data)) : undefined,
  })
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const details = body?.error
    throw new ApiError(details?.message || `Request failed (HTTP ${response.status})`, response.status, details)
  }
  if (!body) throw new ApiError('The server returned an unreadable response.', response.status)
  return body
}

export const api = {
  get: (path, signal) => request(path, { signal }),
  ingest: (data) => request('/api/ingest', { method: 'POST', data }),
  upload: (file) => {
    const data = new FormData()
    data.append('file', file)
    return request('/api/batches', { method: 'POST', data })
  },
  review: (id, data) => request(`/api/leads/${id}/review`, { method: 'POST', data }),
  configure: (url) => request('/api/settings/webhook', { method: 'PUT', data: { url } }),
  retry: (id) => request(`/api/leads/${id}/webhook/retry`, { method: 'POST' }),
}

export function useResource(path, active, interval = 1500) {
  const [state, setState] = useState({})
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer
    const load = async () => {
      try {
        const data = await api.get(path, controller.signal)
        if (controller.signal.aborted) return
        setState({ path, data })
        if (active?.(data)) timer = setTimeout(load, interval)
      } catch (error) {
        if (!controller.signal.aborted) {
          setState(previous => ({ path, error, data: previous.path === path ? previous.data : undefined }))
        }
      }
    }
    load()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [path, revision, active, interval])
  const current = state.path === path ? state : {}
  return { ...current, loading: Boolean(path && !current.data && !current.error), refresh: () => setRevision(n => n + 1) }
}
