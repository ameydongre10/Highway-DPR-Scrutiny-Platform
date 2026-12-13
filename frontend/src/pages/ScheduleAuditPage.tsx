import React, { useEffect, useState } from 'react'
import { api, formatChainage } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { SeverityBadge } from '../components/StatusBadge'

export function ScheduleAuditPage() {
  const { user, activeProjectId, activeRevisionId } = useWorkbench()
  const [segments, setSegments] = useState<any[]>([])
  const [auditFindings, setAuditFindings] = useState<any[]>([])
  const [deviations, setDeviations] = useState<any[]>([])
  const [form, setForm] = useState({
    track: 'MCW',
    start_chainage_m: 0,
    end_chainage_m: 1000,
    parameter: 'horizontal_radius_m',
    approved_value: 300,
    unit: 'm',
    approval_reference: '',
    notes: '',
  })

  const canAddDev = user && ['ADMIN', 'LEAD_ENGINEER'].includes(user.role)

  const loadData = () => {
    if (!activeRevisionId) return
    api.get(`/scrutiny/schedule-b/${activeRevisionId}`).then((res) => {
      setSegments(res.data.segments || [])
      setAuditFindings(res.data.audit_findings || [])
    })
    api.get(`/scrutiny/deviations/${activeRevisionId}`).then((res) => {
      setDeviations(res.data.deviations || [])
    })
  }

  useEffect(() => {
    loadData()
  }, [activeRevisionId])

  const handleAddDeviation = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeProjectId || !activeRevisionId) return
    await api.post(`/scrutiny/deviations/${activeProjectId}/${activeRevisionId}`, form)
    setForm({ ...form, approval_reference: '', notes: '' })
    loadData()
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">Technical Schedule Audit (Schedule B & Schedule D)</h1>

      {/* Schedule B Continuity Findings */}
      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
          Schedule B Continuity & Arithmetic Discrepancies ({auditFindings.length})
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Severity</th>
                <th>Track</th>
                <th>Chainage</th>
                <th>Finding</th>
                <th>Extracted vs Expected</th>
              </tr>
            </thead>
            <tbody>
              {auditFindings.map((f) => (
                <tr key={f.id}>
                  <td className="font-mono text-xs">{f.finding_code}</td>
                  <td><SeverityBadge severity={f.severity} /></td>
                  <td className="font-mono text-xs">{f.track}</td>
                  <td className="font-mono text-xs tabular-nums">{formatChainage(f.chainage_m)}</td>
                  <td className="text-xs font-medium">{f.title}</td>
                  <td className="text-xs font-mono">
                    <div>{f.extracted_value}</div>
                    <div className="text-slate-500">Expected: {f.expected_value}</div>
                  </td>
                </tr>
              ))}
              {auditFindings.length === 0 && (
                <tr>
                  <td colSpan={6} className="text-center text-xs text-slate-500 py-4">
                    No Schedule B gaps, overlaps, or arithmetic mismatches detected.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Extracted TCS Segments */}
      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
          Parsed Carriageway & TCS Intervals ({segments.length})
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Source</th>
                <th>Track</th>
                <th>From Chainage</th>
                <th>To Chainage</th>
                <th>Computed Length</th>
                <th>Stated Length</th>
                <th>TCS ID</th>
              </tr>
            </thead>
            <tbody>
              {segments.map((s) => (
                <tr key={s.id}>
                  <td className="font-mono text-xs">{s.source_type}</td>
                  <td className="font-mono text-xs font-semibold">{s.track}</td>
                  <td className="font-mono text-xs tabular-nums">{formatChainage(s.start_chainage_m)}</td>
                  <td className="font-mono text-xs tabular-nums">{formatChainage(s.end_chainage_m)}</td>
                  <td className="font-mono text-xs tabular-nums">{s.computed_length_m.toFixed(1)} m</td>
                  <td className="font-mono text-xs tabular-nums">{s.stated_length_m != null ? `${s.stated_length_m} m` : '—'}</td>
                  <td className="font-mono text-xs">{s.tcs_id || 'Missing'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Schedule-D Exception Registry */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-slate-300">
          <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
            Schedule-D Approved Deviations ({deviations.length})
          </div>
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Track</th>
                <th>Span</th>
                <th>Parameter</th>
                <th>Approved Limit</th>
                <th>Approval Reference</th>
              </tr>
            </thead>
            <tbody>
              {deviations.map((d) => (
                <tr key={d.id}>
                  <td className="font-mono text-xs">{d.track}</td>
                  <td className="font-mono text-xs tabular-nums">
                    {formatChainage(d.start_chainage_m)} – {formatChainage(d.end_chainage_m)}
                  </td>
                  <td className="font-mono text-xs">{d.parameter}</td>
                  <td className="font-mono text-xs tabular-nums">{d.approved_value} {d.unit}</td>
                  <td className="font-mono text-xs text-blue-800">{d.approval_reference}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="lg:col-span-5 bg-white border border-slate-300 p-4">
          <h2 className="text-xs font-bold text-slate-900 mb-2.5">Register Schedule-D Deviation</h2>
          {canAddDev ? (
            <form onSubmit={handleAddDeviation} className="space-y-2 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <input
                  value={form.track}
                  onChange={(e) => setForm({ ...form, track: e.target.value })}
                  placeholder="Track (MCW)"
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
                <input
                  required
                  value={form.approval_reference}
                  onChange={(e) => setForm({ ...form, approval_reference: e.target.value })}
                  placeholder="Ref: NHAI/SCH-D/..."
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="number"
                  value={form.start_chainage_m}
                  onChange={(e) => setForm({ ...form, start_chainage_m: Number(e.target.value) })}
                  placeholder="Start (m)"
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
                <input
                  type="number"
                  value={form.end_chainage_m}
                  onChange={(e) => setForm({ ...form, end_chainage_m: Number(e.target.value) })}
                  placeholder="End (m)"
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  value={form.parameter}
                  onChange={(e) => setForm({ ...form, parameter: e.target.value })}
                  placeholder="Parameter"
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
                <input
                  type="number"
                  step="0.1"
                  value={form.approved_value}
                  onChange={(e) => setForm({ ...form, approved_value: Number(e.target.value) })}
                  placeholder="Approved Value"
                  className="px-2 py-1.5 border border-slate-300 rounded-sm font-mono"
                />
              </div>
              <button type="submit" className="w-full py-1.5 bg-nhai-navy text-white font-semibold rounded-sm">
                Save Approved Deviation
              </button>
            </form>
          ) : (
            <div className="text-xs text-slate-600">Only LEAD_ENGINEER or ADMIN can register Schedule-D deviations.</div>
          )}
        </div>
      </div>
    </div>
  )
}
