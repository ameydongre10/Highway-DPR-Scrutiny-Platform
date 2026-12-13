import React, { useState } from 'react'
import { FolderPlus, RefreshCw } from 'lucide-react'
import { api, formatChainage } from '../lib/api'
import { useWorkbench } from '../lib/auth'

export function ProjectsPage() {
  const { user, projects, activeProjectId, setActiveProjectId, refreshProjects } = useWorkbench()
  const [form, setForm] = useState({
    project_code: '',
    name: '',
    nh_number: 'NH-48',
    state: 'Maharashtra',
    road_configuration: '4-LANE_DIVIDED',
    terrain_type: 'PLAIN',
    design_speed_kmph: 100,
    rule_pack_id: 'IRC:SP:84-2019',
    start_chainage_m: 0,
    end_chainage_m: 25000,
    consultant_name: '',
  })
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const canCreate = user && ['ADMIN', 'LEAD_ENGINEER', 'CONSULTANT'].includes(user.role)
  const canSeed = user && ['ADMIN', 'LEAD_ENGINEER'].includes(user.role)

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setMsg('')
    setErr('')
    setBusy(true)
    try {
      const res = await api.post('/projects', form)
      await refreshProjects()
      setActiveProjectId(res.data.id)
      setMsg(`Created project ${res.data.project_code} with Revision R1.`)
      setForm({ ...form, project_code: '', name: '' })
    } catch (e: any) {
      setErr(e?.response?.data?.detail || 'Failed to create project.')
    } finally {
      setBusy(false)
    }
  }

  const handleReseed = async () => {
    setBusy(true)
    setMsg('')
    setErr('')
    try {
      await api.post('/admin/benchmarks/seed')
      await refreshProjects()
      setMsg('Synthetic NH-44 & Sanitized NH-753B benchmark packages re-verified.')
    } catch (e: any) {
      setErr(e?.response?.data?.detail || 'Benchmark seed failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-bold text-nhai-navy">Projects & Highway Packages</h1>
        {canSeed && (
          <button
            onClick={handleReseed}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold border border-slate-300 bg-white hover:bg-slate-100 rounded-sm"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Re-run Synthetic NH-44 & NH-753B Benchmarks</span>
          </button>
        )}
      </div>

      {msg && <div className="p-3 text-xs bg-emerald-50 border border-emerald-300 text-emerald-800">{msg}</div>}
      {err && <div className="p-3 text-xs bg-red-50 border border-red-300 text-red-800">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-slate-300 overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Project Code</th>
                <th>Highway & State</th>
                <th>Configuration</th>
                <th>Rule Pack</th>
                <th>Span</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.id} className={p.id === activeProjectId ? 'bg-blue-50/70' : ''}>
                  <td className="font-mono text-xs font-semibold">
                    <div>{p.project_code}</div>
                    {p.is_synthetic_benchmark && (
                      <span className="text-[10px] text-amber-800 font-sans font-semibold">SYNTHETIC BENCHMARK</span>
                    )}
                  </td>
                  <td>
                    <div className="font-semibold text-xs text-slate-900">{p.name}</div>
                    <div className="text-[11px] text-slate-600">{p.nh_number} · {p.state}</div>
                  </td>
                  <td className="text-xs font-mono">
                    {p.road_configuration}<br />
                    <span className="text-slate-500">{p.terrain_type} / {p.design_speed_kmph} km/h</span>
                  </td>
                  <td className="text-xs font-mono">{p.rule_pack_id}</td>
                  <td className="text-xs font-mono tabular-nums whitespace-nowrap">
                    {formatChainage(p.start_chainage_m)} – {formatChainage(p.end_chainage_m)}
                  </td>
                  <td>
                    <button
                      onClick={() => setActiveProjectId(p.id)}
                      className={`px-2.5 py-1 text-xs font-semibold rounded-sm border ${
                        p.id === activeProjectId
                          ? 'bg-nhai-navy text-white border-nhai-navy'
                          : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-100'
                      }`}
                    >
                      {p.id === activeProjectId ? 'Active' : 'Select'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="lg:col-span-5 bg-white border border-slate-300 p-4">
          <h2 className="text-sm font-bold text-slate-900 mb-3 flex items-center gap-2">
            <FolderPlus className="w-4 h-4 text-blue-700" />
            <span>Register Highway Project & Package</span>
          </h2>
          {!canCreate ? (
            <div className="text-xs text-slate-600 p-3 bg-slate-50 border border-slate-200">
              Your role ({user?.role}) has read-only access. Project creation requires CONSULTANT, LEAD_ENGINEER, or ADMIN.
            </div>
          ) : (
            <form onSubmit={handleCreate} className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Project Code</label>
                  <input
                    required
                    value={form.project_code}
                    onChange={(e) => setForm({ ...form, project_code: e.target.value })}
                    placeholder="NH48-PKG-02"
                    className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">NH Number</label>
                  <input
                    required
                    value={form.nh_number}
                    onChange={(e) => setForm({ ...form, nh_number: e.target.value })}
                    className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Corridor Title</label>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="Four-Laning of Highway Corridor Section"
                  className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">State</label>
                  <input
                    required
                    value={form.state}
                    onChange={(e) => setForm({ ...form, state: e.target.value })}
                    className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Rule Pack</label>
                  <select
                    value={form.rule_pack_id}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        rule_pack_id: e.target.value,
                        road_configuration: e.target.value === 'IRC:SP:87-2019' ? '6-LANE_DIVIDED' : '4-LANE_DIVIDED',
                      })
                    }
                    className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
                  >
                    <option value="IRC:SP:84-2019">IRC:SP:84-2019 (4-Lane)</option>
                    <option value="IRC:SP:87-2019">IRC:SP:87-2019 (6-Lane)</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-3 gap-2.5">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Terrain</label>
                  <select
                    value={form.terrain_type}
                    onChange={(e) => setForm({ ...form, terrain_type: e.target.value })}
                    className="w-full px-2 py-1.5 border border-slate-300 rounded-sm"
                  >
                    <option value="PLAIN">PLAIN</option>
                    <option value="ROLLING">ROLLING</option>
                    <option value="MOUNTAINOUS">MOUNTAINOUS</option>
                    <option value="STEEP">STEEP</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Start (m)</label>
                  <input
                    type="number"
                    value={form.start_chainage_m}
                    onChange={(e) => setForm({ ...form, start_chainage_m: Number(e.target.value) })}
                    className="w-full px-2 py-1.5 border border-slate-300 rounded-sm font-mono tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">End (m)</label>
                  <input
                    type="number"
                    value={form.end_chainage_m}
                    onChange={(e) => setForm({ ...form, end_chainage_m: Number(e.target.value) })}
                    className="w-full px-2 py-1.5 border border-slate-300 rounded-sm font-mono tabular-nums"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={busy}
                className="w-full py-2 px-4 bg-nhai-navy hover:bg-blue-900 text-white font-semibold rounded-sm"
              >
                Create Project & Initial Revision R1
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
