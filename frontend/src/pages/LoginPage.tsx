import React, { useEffect, useState } from 'react'
import axios from 'axios'
import { ArrowRight, CheckCircle2, Eye, EyeOff, FileCheck2, Layers, Lock, Scale, ShieldCheck } from 'lucide-react'
import { API_BASE, api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

interface DemoInfo {
  demo_enabled: boolean
  viewer_sandbox_enabled?: boolean
  notice?: string
  accounts?: Array<{ username: string; role: string }>
}

const ROLE_PROFILES = [
  {
    role: 'ADMIN',
    label: 'Admin',
    defaultUsername: 'admin_nhai',
    scope: 'Full platform governance, RBAC user provisioning, and system configuration.',
  },
  {
    role: 'LEAD_ENGINEER',
    label: 'Lead Engineer',
    defaultUsername: 'lead_eng',
    scope: 'Project setup, document intake, 5-stage scrutiny execution, and Gate-2 sign-off.',
  },
  {
    role: 'REVIEWER',
    label: 'Reviewer',
    defaultUsername: 'reviewer_1',
    scope: 'Dual-pane PDF evidence inspection, Approve/Reject decisions, and audit exports.',
  },
  {
    role: 'CONSULTANT',
    label: 'Consultant',
    defaultUsername: 'consultant_dpr',
    scope: 'DPR/Schedule/BOQ/KML upload, revision drafts, and Gate-1 pre-submission checks.',
  },
  {
    role: 'VIEWER',
    label: 'Viewer',
    defaultUsername: 'viewer_hq',
    scope: 'Read-only access to dashboards, GIS corridor, findings register, and exports.',
  },
] as const

export function LoginPage() {
  const { login, register, loginViewerSandbox } = useWorkbench()
  const [authTab, setAuthTab] = useState<'login' | 'register'>('login')
  const [selectedRole, setSelectedRole] = useState<(typeof ROLE_PROFILES)[number]['role']>('LEAD_ENGINEER')
  const [username, setUsername] = useState('lead_eng')
  const [password, setPassword] = useState('')
  const [regForm, setRegForm] = useState({
    username: '',
    email: '',
    full_name: '',
    password: '',
  })
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [sandboxBusy, setSandboxBusy] = useState(false)
  const [demoInfo, setDemoInfo] = useState<DemoInfo>({ demo_enabled: false, viewer_sandbox_enabled: true })
  const [apiHealth, setApiHealth] = useState<'checking' | 'online' | 'offline'>('checking')

  const healthUrl = API_BASE.startsWith('http')
    ? API_BASE.replace(/\/api\/v1$/, '/health')
    : '/health'

  useEffect(() => {
    axios
      .get(healthUrl, { timeout: 15000 })
      .then(() => setApiHealth('online'))
      .catch(() => setApiHealth('offline'))

    api
      .get<DemoInfo>('/auth/demo-info')
      .then((res) => setDemoInfo(res.data))
      .catch(() => setDemoInfo({ demo_enabled: false, viewer_sandbox_enabled: true }))
  }, [])

  const selectProfile = (profile: (typeof ROLE_PROFILES)[number]) => {
    setSelectedRole(profile.role)
    setUsername(profile.defaultUsername)
    setError('')
    if (demoInfo.demo_enabled) {
      setPassword('Sentinel@2026!')
    } else {
      setPassword('')
    }
  }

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
        setError(
          `Cannot reach backend API (${API_BASE}). Verify Render service is awake and CORS_ORIGINS includes ${window.location.origin} (no trailing slash).`
        )
      } else {
        setError('Authentication failed. Verify Officer ID/Email, password, and active role status.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const handleViewerSandbox = async () => {
    setError('')
    setSandboxBusy(true)
    try {
      await loginViewerSandbox()
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      setError(
        detail ||
          `Unable to start Read-Only Viewer Sandbox via ${API_BASE}. Ensure Render is awake and CORS_ORIGINS includes ${window.location.origin}.`
      )
    } finally {
      setSandboxBusy(false)
    }
  }

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await register(regForm)
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      setError(
        detail ||
          `Registration failed via ${API_BASE}. Ensure Render backend is awake and CORS_ORIGINS includes ${window.location.origin}.`
      )
    } finally {
      setSubmitting(false)
    }
  }

  const activeProfile = ROLE_PROFILES.find((p) => p.role === selectedRole) || ROLE_PROFILES[1]

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-12 bg-white">
      {/* Left Hero Panel — NHAI Engineering Scrutiny Overview */}
      <section className="lg:col-span-7 bg-[#0B192C] text-slate-100 p-8 lg:p-12 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-slate-800">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 bg-blue-700/30 border border-blue-400/40 rounded-sm flex items-center justify-center">
              <ShieldCheck className="w-5 h-5 text-blue-300" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-wide text-white">DPR SENTINEL</div>
              <div className="text-xs text-slate-300 font-mono">NHAI Engineering Appraisal Platform</div>
            </div>
          </div>

          <div className="inline-flex items-center gap-2 px-3 py-1.5 text-xs font-mono border border-slate-700 bg-slate-900/70 rounded-sm">
            <span
              className={`w-2 h-2 rounded-full ${
                apiHealth === 'online'
                  ? 'bg-emerald-400'
                  : apiHealth === 'checking'
                  ? 'bg-amber-400'
                  : 'bg-red-400'
              }`}
            />
            <span>
              {apiHealth === 'online'
                ? 'Live API Connected'
                : apiHealth === 'checking'
                ? 'Connecting Live API...'
                : 'API Unreachable / Check CORS'}
            </span>
          </div>
        </div>

        <div className="my-10 space-y-6 max-w-2xl">
          <h1 className="text-3xl lg:text-4xl font-bold tracking-tight text-white heading-balance leading-tight">
            Verify every kilometer before a single rupee is sanctioned.
          </h1>
          <p className="text-sm lg:text-base text-slate-300 leading-relaxed">
            Deterministic scrutiny across Technical Schedules (A–D), Civil 3D curve spreadsheets, GIS KML/KMZ
            corridors, General Arrangement Drawings, and BOQ abstracts—with zero-hallucination Python math and
            dual-pane PDF bounding-box evidence.
          </p>

          {/* Corridor Verification Pipeline Strip */}
          <div className="border border-slate-700 bg-slate-900/70 p-4 rounded-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono text-slate-300">
              <span>End-to-End Corridor Verification Flow</span>
              <span className="text-blue-300">IRC:SP:84 · IRC:SP:87 · MoRTH SoR</span>
            </div>
            <div className="relative flex items-center justify-between pt-2 pb-1">
              <div className="absolute left-2 right-2 top-3.5 h-px bg-slate-700" />
              {[
                { label: 'Km 0+000', color: 'bg-amber-400' },
                { label: '3-Way GIS & Schedule Sync', color: 'bg-emerald-400' },
                { label: 'IRC + Schedule-D Check', color: 'bg-blue-400' },
                { label: 'Mismatch Flagged', color: 'bg-red-400' },
              ].map((node) => (
                <div key={node.label} className="relative z-10 flex flex-col items-center text-center">
                  <span className={`w-2.5 h-2.5 rounded-full ${node.color}`} />
                  <span className="mt-2 text-[11px] font-mono text-slate-300">{node.label}</span>
                </div>
              ))}
            </div>
          </div>

          {/* 3 Operational Capability Blocks */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="border border-slate-700 bg-slate-900/50 p-3.5 rounded-sm">
              <Layers className="w-4 h-4 text-blue-300 mb-2" />
              <div className="text-xs font-bold text-white">Multi-Modal Intake</div>
              <p className="text-[11px] text-slate-300 mt-1">
                Indexes PDFs, XLSX formulas, KML/KMZ tracks, and DXF layers with SHA-256 checksums.
              </p>
            </div>
            <div className="border border-slate-700 bg-slate-900/50 p-3.5 rounded-sm">
              <Scale className="w-4 h-4 text-emerald-300 mb-2" />
              <div className="text-xs font-bold text-white">IRC &amp; Schedule-D</div>
              <p className="text-[11px] text-slate-300 mt-1">
                Exact Decimal BOQ math, MAD outlier screening, and Schedule-D exemption intelligence.
              </p>
            </div>
            <div className="border border-slate-700 bg-slate-900/50 p-3.5 rounded-sm">
              <FileCheck2 className="w-4 h-4 text-amber-300 mb-2" />
              <div className="text-xs font-bold text-white">Officer Governance</div>
              <p className="text-[11px] text-slate-300 mt-1">
                Dual-pane PDF.js bounding boxes, Gate-1/Gate-2 sign-off, and hash-chained audit logs.
              </p>
            </div>
          </div>
        </div>

        <div className="text-[11px] font-mono text-slate-400">
          Machine-Generated · For NHAI Officer Review · Deterministic Neuro-Symbolic Architecture
        </div>
      </section>

      {/* Right Auth & Role-Profile Panel */}
      <section className="lg:col-span-5 bg-white p-8 lg:p-12 flex items-center justify-center">
        <div className="w-full max-w-md space-y-5">
          <div>
            <h2 className="text-2xl font-bold text-slate-900">
              {authTab === 'login' ? 'Welcome back' : 'Register Officer Account'}
            </h2>
            <p className="text-xs text-slate-600 mt-1">
              {authTab === 'login'
                ? 'Select your NHAI role profile and sign in, or launch the Read-Only Viewer Sandbox.'
                : 'Public registration creates a read-only VIEWER account. An ADMIN can update your role later.'}
            </p>
          </div>

          {/* Log In | Register Switcher */}
          <div className="grid grid-cols-2 p-1 bg-slate-100 border border-slate-200 rounded-sm text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setAuthTab('login')
                setError('')
              }}
              className={`py-1.5 rounded-sm transition-colors ${
                authTab === 'login' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Log In
            </button>
            <button
              type="button"
              onClick={() => {
                setAuthTab('register')
                setError('')
              }}
              className={`py-1.5 rounded-sm transition-colors ${
                authTab === 'register' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Register
            </button>
          </div>

          {authTab === 'login' && (
          <>
          {/* 5 RBAC Role Profile Tabs */}
          <div>
            <div className="text-xs font-semibold text-slate-700 mb-1.5">Officer Role Profile</div>
            <div className="grid grid-cols-5 border border-slate-300 rounded-sm overflow-hidden bg-slate-50">
              {ROLE_PROFILES.map((p) => {
                const active = selectedRole === p.role
                return (
                  <button
                    key={p.role}
                    type="button"
                    onClick={() => selectProfile(p)}
                    className={`py-2 px-1 text-[11px] font-semibold border-r last:border-r-0 border-slate-300 transition-colors ${
                      active ? 'bg-nhai-navy text-white' : 'text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    {p.label}
                  </button>
                )
              })}
            </div>
            <div className="mt-2 p-2.5 bg-slate-50 border border-slate-200 text-[11px] text-slate-700 flex items-start gap-2">
              <CheckCircle2 className="w-3.5 h-3.5 text-blue-700 shrink-0 mt-0.5" />
              <div>
                <span className="font-mono font-semibold text-nhai-navy">{activeProfile.role}</span>:{' '}
                {activeProfile.scope}
              </div>
            </div>
          </div>

          {error && (
            <div className="p-3 text-xs bg-red-50 border border-red-300 text-red-800 rounded-sm break-words">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="login-user" className="block text-xs font-semibold text-slate-700 mb-1">
                Officer ID or Email
              </label>
              <input
                id="login-user"
                type="text"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm focus:border-blue-700 font-mono"
                placeholder="e.g. lead_eng or officer@nhai.gov.in"
              />
            </div>

            <div>
              <label htmlFor="login-pass" className="block text-xs font-semibold text-slate-700 mb-1">
                Password
              </label>
              <div className="relative">
                <input
                  id="login-pass"
                  type={showPassword ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full px-3 py-2 pr-10 text-sm border border-slate-300 rounded-sm focus:border-blue-700"
                  placeholder="Enter your password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute right-2.5 top-2 text-slate-500 hover:text-slate-800"
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                >
                  {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full inline-flex items-center justify-center gap-2 bg-nhai-navy hover:bg-blue-900 disabled:opacity-60 text-white text-sm font-semibold py-2.5 px-4 rounded-sm transition-colors"
            >
              <Lock className="w-4 h-4" />
              <span>{submitting ? 'Authenticating...' : `Sign In as ${activeProfile.label}`}</span>
            </button>
          </form>
          </>
          )}

          {authTab === 'register' && (
          <>
          {error && (
            <div className="p-3 text-xs bg-red-50 border border-red-300 text-red-800 rounded-sm break-words">
              {error}
            </div>
          )}
          <form onSubmit={handleRegister} className="space-y-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Officer ID (Username)</label>
              <input
                type="text"
                required
                minLength={3}
                value={regForm.username}
                onChange={(e) => setRegForm({ ...regForm, username: e.target.value })}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm font-mono"
                placeholder="e.g. er_sharma"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Official Email</label>
              <input
                type="email"
                required
                value={regForm.email}
                onChange={(e) => setRegForm({ ...regForm, email: e.target.value })}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm"
                placeholder="officer@nhai.org"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={regForm.full_name}
                onChange={(e) => setRegForm({ ...regForm, full_name: e.target.value })}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm"
                placeholder="Er. R. Sharma"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Password (min 8 characters)</label>
              <input
                type="password"
                required
                minLength={8}
                value={regForm.password}
                onChange={(e) => setRegForm({ ...regForm, password: e.target.value })}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-sm"
                placeholder="Create a strong password"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full inline-flex items-center justify-center gap-2 bg-nhai-navy hover:bg-blue-900 disabled:opacity-60 text-white text-sm font-semibold py-2.5 px-4 rounded-sm"
            >
              <span>{submitting ? 'Creating Account...' : 'Register as Viewer →'}</span>
            </button>
          </form>
          </>
          )}

          {demoInfo.viewer_sandbox_enabled !== false && (
            <div className="pt-3 border-t border-slate-200 space-y-2">
              <div className="text-[11px] text-slate-500 text-center">
                No password required for public benchmark inspection
              </div>
              <button
                type="button"
                onClick={handleViewerSandbox}
                disabled={sandboxBusy}
                className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 text-xs font-semibold border border-slate-300 bg-slate-50 hover:bg-slate-100 text-slate-900 rounded-sm disabled:opacity-60"
              >
                <span>
                  {sandboxBusy
                    ? 'Launching Sandbox...'
                    : 'Explore Public NH-44 & NH-753B Sandbox (Read-Only Viewer)'}
                </span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {demoInfo.demo_enabled && (
            <div className="p-2.5 text-[11px] bg-amber-50 border border-amber-200 text-amber-900 rounded-sm">
              {demoInfo.notice} Selecting any role profile tab above auto-fills local evaluation credentials (<code className="font-mono">Sentinel@2026!</code>).
            </div>
          )}

          <div className="text-[11px] text-slate-500 border-t border-slate-200 pt-3">
            Officer accounts are provisioned strictly by an NHAI <code className="font-mono">ADMIN</code> under User &amp; Role Management to prevent unauthorized role escalation.
          </div>
        </div>
      </section>
    </div>
  )
}
