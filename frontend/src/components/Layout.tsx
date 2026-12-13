import React, { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  BookOpenCheck,
  Calculator,
  Compass,
  Cpu,
  FileCheck2,
  FileSearch,
  FolderKanban,
  GitCompare,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Scale,
  Settings,
  ShieldCheck,
  UploadCloud,
  Users,
  X,
} from 'lucide-react'
import { useWorkbench } from '../lib/auth'
import { GateBadge } from './StatusBadge'

const NAV_ITEMS = [
  { to: '/', label: 'Executive Overview', icon: LayoutDashboard },
  { to: '/projects', label: 'Projects & Highway Packages', icon: FolderKanban },
  { to: '/intake', label: 'Document Intake', icon: UploadCloud },
  { to: '/scrutiny', label: 'DPR Scrutiny Engine', icon: Cpu },
  { to: '/schedule-audit', label: 'Technical Schedule Audit', icon: Layers },
  { to: '/gis', label: 'GIS Corridor Intelligence', icon: Compass },
  { to: '/drawings', label: 'Engineering Drawing Inspector', icon: FileSearch },
  { to: '/boq-audit', label: 'BOQ & Cost Audit', icon: Calculator },
  { to: '/irc-compliance', label: 'IRC / MoRTH Compliance', icon: Scale },
  { to: '/findings', label: 'Findings Register', icon: AlertTriangle },
  { to: '/evidence', label: 'Evidence Inspector', icon: BookOpenCheck },
  { to: '/revisions', label: 'Revision Management', icon: GitCompare },
  { to: '/audit-trail', label: 'Audit Trail', icon: ShieldCheck },
  { to: '/reports', label: 'Reports & Exports', icon: FileCheck2 },
  { to: '/users', label: 'User & Role Management', icon: Users },
  { to: '/settings', label: 'System Settings', icon: Settings },
]

export function Layout() {
  const {
    user,
    logout,
    projects,
    activeProjectId,
    setActiveProjectId,
    revisions,
    activeRevisionId,
    setActiveRevisionId,
  } = useWorkbench()
  const [mobileOpen, setMobileOpen] = useState(false)

  const activeProject = projects.find((p) => p.id === activeProjectId)
  const activeRevision = revisions.find((r) => r.id === activeRevisionId)

  const sidebarContent = (
    <div className="flex flex-col h-full bg-nhai-navy text-slate-100 w-64 border-r border-slate-800">
      <div className="px-4 py-3.5 border-b border-slate-800 flex items-center justify-between">
        <div>
          <div className="text-sm font-bold tracking-wide text-white">DPR SENTINEL</div>
          <div className="text-[11px] text-slate-300 font-mono">NHAI Scrutiny Workbench</div>
        </div>
        <button
          className="lg:hidden p-1 text-slate-300 hover:text-white"
          onClick={() => setMobileOpen(false)}
          aria-label="Close navigation"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto py-2 px-2 space-y-0.5" aria-label="Primary workbench navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-2.5 py-2 text-[13px] font-medium rounded-sm transition-colors ${
                  isActive
                    ? 'bg-blue-700 text-white'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" strokeWidth={1.75} />
              <span className="truncate">{item.label}</span>
            </NavLink>
          )
        })}
      </nav>

      <div className="p-3 border-t border-slate-800 bg-slate-950/50 text-xs">
        <div className="font-semibold text-white truncate">{user?.full_name}</div>
        <div className="flex items-center justify-between mt-1">
          <span className="font-mono text-[11px] px-1.5 py-0.5 bg-slate-800 text-blue-200 rounded-sm">
            {user?.role}
          </span>
          <button
            onClick={logout}
            className="inline-flex items-center gap-1 text-slate-300 hover:text-white px-1.5 py-1"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>Sign out</span>
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block shrink-0">{sidebarContent}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-slate-950/60" onClick={() => setMobileOpen(false)} />
          <div className="relative z-10">{sidebarContent}</div>
        </div>
      )}

      {/* Main Content Shell */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Command Header */}
        <header className="bg-white border-b border-slate-300 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 flex-wrap">
            <button
              className="lg:hidden p-1.5 border border-slate-300 rounded-sm text-slate-700"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="w-4 h-4" />
            </button>

            <div className="flex items-center gap-2">
              <label htmlFor="project-select" className="text-xs font-semibold text-slate-600">
                Corridor:
              </label>
              <select
                id="project-select"
                value={activeProjectId}
                onChange={(e) => setActiveProjectId(e.target.value)}
                className="text-xs font-medium border border-slate-300 bg-white px-2.5 py-1.5 rounded-sm min-w-[230px]"
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.project_code} — {p.nh_number} ({p.road_configuration})
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center gap-2">
              <label htmlFor="revision-select" className="text-xs font-semibold text-slate-600">
                Revision:
              </label>
              <select
                id="revision-select"
                value={activeRevisionId}
                onChange={(e) => setActiveRevisionId(e.target.value)}
                className="text-xs font-mono font-medium border border-slate-300 bg-white px-2 py-1.5 rounded-sm"
              >
                {revisions.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.revision_label}
                  </option>
                ))}
              </select>
            </div>

            {activeProject?.is_synthetic_benchmark && (
              <span className="px-2 py-0.5 text-[11px] font-semibold bg-amber-100 text-amber-900 border border-amber-300 rounded-sm">
                SYNTHETIC / SANITIZED BENCHMARK
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {activeRevision && (
              <>
                <GateBadge label="Gate-1" status={activeRevision.gate1_status} />
                <GateBadge label="Gate-2" status={activeRevision.gate2_status} />
              </>
            )}
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold bg-slate-100 text-slate-800 border border-slate-300 rounded-sm">
              <Activity className="w-3.5 h-3.5 text-blue-700" />
              <span>Machine-Generated · For NHAI Officer Review</span>
            </span>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-5 overflow-x-hidden">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
