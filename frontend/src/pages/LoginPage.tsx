import React, { useEffect, useState } from 'react'
import { Lock, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

interface DemoInfo {
  demo_enabled: boolean
  notice?: string
  accounts?: Array<{ username: string; role: string }>
}

export function LoginPage() {
  const { login } = useWorkbench()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [demoInfo, setDemoInfo] = useState<DemoInfo>({ demo_enabled: false })

  useEffect(() => {
    api
      .get<DemoInfo>('/auth/demo-info')
      .then((res) => setDemoInfo(res.data))
      .catch(() => setDemoInfo({ demo_enabled: false }))
  }, [])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await login(username.trim(), password)
    } catch (err: any) {
      const status = err?.response?.status
      const detail = err?.response?.data?.detail
      if (detail) {
        setError(detail)
      } else if (!err?.response || status >= 500) {
        setError('Cannot reach DPR SENTINEL backend API. Ensure FastAPI is running on 127.0.0.1:8000.')
      } else {
        setError('Authentication failed. Verify credentials and role status.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white border border-slate-300 shadow-sm">
        <div className="bg-nhai-navy text-white px-6 py-4 border-b border-slate-800 flex items-center gap-3">
          <ShieldCheck className="w-6 h-6 text-blue-300 shrink-0" />
          <div>
            <h1 className="text-base font-bold tracking-wide">DPR SENTINEL</h1>
            <p className="text-xs text-slate-300">NHAI Deterministic Highway DPR Scrutiny Workbench</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {error && (
            <div className="p-3 text-xs bg-red-50 border border-red-300 text-red-800 rounded-sm">
              {error}
            </div>
          )}

          <div>
            <label htmlFor="login-user" className="block text-xs font-semibold text-slate-700 mb-1">
              Officer / User ID
            </label>
            <input
              id="login-user"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm focus:border-blue-700"
              placeholder="e.g. lead_eng"
            />
          </div>

          <div>
            <label htmlFor="login-pass" className="block text-xs font-semibold text-slate-700 mb-1">
              Password
            </label>
            <input
              id="login-pass"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm focus:border-blue-700"
              placeholder="Enter credential"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-2 bg-nhai-navy hover:bg-blue-900 disabled:opacity-60 text-white text-sm font-semibold py-2.5 px-4 rounded-sm transition-colors"
          >
            <Lock className="w-4 h-4" />
            <span>{submitting ? 'Authenticating...' : 'Sign In to Workbench'}</span>
          </button>

          {demoInfo.demo_enabled && demoInfo.accounts && (
            <div className="pt-3 border-t border-slate-200">
              <div className="text-[11px] font-semibold text-amber-900 bg-amber-50 border border-amber-200 px-2.5 py-1.5 mb-2">
                {demoInfo.notice}
              </div>
              <div className="text-[11px] text-slate-600 mb-1.5">
                Quick-fill evaluation username (enter local password <code className="font-mono">Sentinel@2026!</code>):
              </div>
              <div className="flex flex-wrap gap-1.5">
                {demoInfo.accounts.map((acc) => (
                  <button
                    key={acc.username}
                    type="button"
                    onClick={() => {
                      setUsername(acc.username)
                      setPassword('Sentinel@2026!')
                    }}
                    className="px-2 py-1 text-[11px] font-mono border border-slate-300 bg-slate-50 hover:bg-slate-100 text-slate-800 rounded-sm"
                  >
                    {acc.username} ({acc.role})
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>
      </div>
    </div>
  )
}
