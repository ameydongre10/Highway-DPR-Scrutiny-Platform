import axios from 'axios'

const RAW_API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
export const API_BASE = RAW_API_ORIGIN ? `${RAW_API_ORIGIN}/api/v1` : '/api/v1'

export const api = axios.create({
  baseURL: API_BASE,
  timeout: 60000,
})

const TOKEN_KEY = 'dpr_sentinel_access_token'
const REFRESH_KEY = 'dpr_sentinel_refresh_token'

export function getStoredTokens() {
  return {
    access: localStorage.getItem(TOKEN_KEY),
    refresh: localStorage.getItem(REFRESH_KEY),
  }
}

export function setStoredTokens(access: string, refresh: string) {
  localStorage.setItem(TOKEN_KEY, access)
  localStorage.setItem(REFRESH_KEY, refresh)
}

export function clearStoredTokens() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

api.interceptors.request.use((config) => {
  const { access } = getStoredTokens()
  if (access) {
    config.headers.Authorization = `Bearer ${access}`
  }
  return config
})

let isRefreshing = false
let pendingQueue: Array<(token: string | null) => void> = []

api.interceptors.response.use(
  (resp) => resp,
  async (error) => {
    const original = error.config
    if (error.response?.status === 401 && !original._retry && !original.url?.includes('/auth/')) {
      original._retry = true
      const { refresh } = getStoredTokens()
      if (!refresh) {
        clearStoredTokens()
        return Promise.reject(error)
      }
      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          pendingQueue.push((newToken) => {
            if (!newToken) return reject(error)
            original.headers.Authorization = `Bearer ${newToken}`
            resolve(api(original))
          })
        })
      }
      isRefreshing = true
      try {
        const res = await axios.post(`${API_BASE}/auth/refresh`, { refresh_token: refresh })
        setStoredTokens(res.data.access_token, res.data.refresh_token)
        pendingQueue.forEach((cb) => cb(res.data.access_token))
        pendingQueue = []
        original.headers.Authorization = `Bearer ${res.data.access_token}`
        return api(original)
      } catch (e) {
        clearStoredTokens()
        pendingQueue.forEach((cb) => cb(null))
        pendingQueue = []
        return Promise.reject(e)
      } finally {
        isRefreshing = false
      }
    }
    return Promise.reject(error)
  }
)

export function formatChainage(meters?: number | null): string {
  if (meters === null || meters === undefined || Number.isNaN(meters)) return '—'
  const km = Math.floor(meters / 1000)
  const rem = meters - km * 1000
  const remStr = Math.abs(rem - Math.round(rem)) < 0.01 ? String(Math.round(rem)).padStart(3, '0') : rem.toFixed(2).padStart(6, '0')
  return `${km}+${remStr}`
}

export function formatINR(amount?: number | string | null): string {
  const num = typeof amount === 'string' ? parseFloat(amount) : (amount ?? 0)
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(Number.isFinite(num) ? num : 0)
}
