import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ArrowRight, CheckCircle2, FileWarning, ShieldAlert } from 'lucide-react'
import { api, formatChainage, formatINR } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { ProofBadge, SeverityBadge } from '../components/StatusBadge'

export function ExecutiveOverviewPage() {
  const { activeProjectId, activeRevisionId } = useWorkbench()
  const [overview, setOverview] = useState<any>(null)
  const [findings, setFindings] = useState<any[]>([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!activeProjectId || !activeRevisionId) return
    setLoading(true)
    Promise.all([
      api.get(`/projects/${activeProjectId}/overview`, { params: { revision_id: activeRevisionId } }),
      api.get(`/findings/revision/${activeRevisionId}`),
    ])
      .then(([ovRes, fRes]) => {
        setOverview(ovRes.data)
        setFindings(fRes.data)
      })
      .finally(() => setLoading(false))
  }, [activeProjectId, activeRevisionId])

  if (!activeProjectId) {
    return <div className="bg-white border border-slate-300 p-6 text-sm text-slate-600">Select or create a highway project to inspect overview telemetry.</div>
  }
  if (loading || !overview) {
    return <div className="bg-white border border-slate-300 p-6 text-sm text-slate-600">Loading deterministic project telemetry...</div>
  }

  const m = overview.metrics
  const p = overview.project
  const rev = overview.active_revision

  const sevData = [
    { name: 'CRITICAL', count: m.severity_counts.CRITICAL || 0, color: '#B91C1C' },
    { name: 'MAJOR', count: m.severity_counts.MAJOR || 0, color: '#B45309' },
    { name: 'MINOR', count: m.severity_counts.MINOR || 0, color: '#0369A1' },
    { name: 'ADVISORY', count: m.severity_counts.ADVISORY || 0, color: '#475569' },
    { name: 'INFO', count: m.severity_counts.INFORMATIONAL || 0, color: '#15803D' },
  ]

  const topBlockers = findings.filter((f) => f.severity === 'CRITICAL' || f.gate_1_blocker).slice(0, 8)

  return (
    <div className="space-y-4">
      <div className="bg-white border border-slate-300 p-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-bold text-nhai-navy heading-balance">{p.name}</h1>
          <div className="text-xs text-slate-600 mt-0.5 font-mono tabular-nums">
            Code: {p.project_code} | {p.nh_number} ({p.state}) | {p.road_configuration} | {p.terrain_type} | {p.design_speed_kmph} km/h | Rule Pack: {p.rule_pack_id} | Span: {formatChainage(p.start_chainage_m)} to {formatChainage(p.end_chainage_m)}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/findings"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold bg-nhai-navy text-white rounded-sm hover:bg-blue-900"
          >
            <span>Inspect Findings Register</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      </div>

      {/* Dense Operational Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-6 border border-slate-300 bg-white divide-y lg:divide-y-0 lg:divide-x divide-slate-300">
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Indexed Artifacts</div>
          <div className="text-xl font-bold tabular-nums mt-1 text-slate-900">{m.documents_count} files</div>
          <div className="text-[11px] text-slate-500 font-mono tabular-nums">{m.pages_indexed} pages/sheets</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Confirmed Violations</div>
          <div className="text-xl font-bold tabular-nums mt-1 text-red-700">{m.proof_counts.CONFIRMED}</div>
          <div className="text-[11px] text-slate-500">Deterministic rule/math proofs</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Potential Anomalies</div>
          <div className="text-xl font-bold tabular-nums mt-1 text-amber-700">{m.proof_counts.POTENTIAL}</div>
          <div className="text-[11px] text-slate-500">Outliers / SoR / review items</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Unable to Validate</div>
          <div className="text-xl font-bold tabular-nums mt-1 text-slate-800">{m.proof_counts.UNABLE_TO_VALIDATE}</div>
          <div className="text-[11px] text-slate-500">Missing / low-DPI / unreadable</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Stated BOQ Total</div>
          <div className="text-lg font-bold tabular-nums mt-1 text-slate-900">{formatINR(m.stated_boq_total_inr)}</div>
          <div className="text-[11px] text-slate-500 tabular-nums">Verified: {formatINR(m.verified_boq_total_inr)}</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Confirmed Cost Exposure</div>
          <div className="text-lg font-bold tabular-nums mt-1 text-red-700">{formatINR(m.confirmed_exposure_inr)}</div>
          <div className="text-[11px] text-amber-700 tabular-nums">Potential: {formatINR(m.potential_exposure_inr)}</div>
        </div>
      </div>

      {/* Gate Status & Severity Distribution */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-5 bg-white border border-slate-300 p-4">
          <h2 className="text-sm font-bold text-slate-900 mb-3">Findings by Statutory Severity ({rev?.revision_label})</h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={sevData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#334155' }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#334155' }} />
                <Tooltip />
                <Bar dataKey="count" radius={[2, 2, 0, 0]}>
                  {sevData.map((entry) => (
                    <Cell key={entry.name} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="lg:col-span-7 bg-white border border-slate-300 p-4">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-bold text-slate-900">Gate-1 Submission Posture & Priority Blockers</h2>
            <div className="flex items-center gap-2 text-xs font-semibold">
              {rev?.gate1_status === 'BLOCKED' ? (
                <span className="inline-flex items-center gap-1 text-red-700">
                  <ShieldAlert className="w-4 h-4" /> Submission Blocked by Deterministic Failures
                </span>
              ) : rev?.gate1_status !== 'PASSED' ? (
                <span className="inline-flex items-center gap-1 text-amber-700">
                  <ShieldAlert className="w-4 h-4" />
                  {rev?.gate1_status === 'UNABLE_TO_VALIDATE'
                    ? 'Not Cleared: Some Content Could Not Be Checked'
                    : 'Scrutiny Not Completed'}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-emerald-700">
                  <CheckCircle2 className="w-4 h-4" /> Gate-1 Cleared for Officer Sign-off
                </span>
              )}
            </div>
          </div>

          {topBlockers.length === 0 ? (
            <div className="p-4 text-xs text-slate-600 border border-slate-200 bg-slate-50">
              No critical deterministic blockers detected on this revision.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="nhai-table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Severity</th>
                    <th>Proof</th>
                    <th>Observation</th>
                    <th>Inspect</th>
                  </tr>
                </thead>
                <tbody>
                  {topBlockers.map((f) => (
                    <tr key={f.id}>
                      <td className="font-mono text-xs font-semibold whitespace-nowrap">{f.finding_code}</td>
                      <td><SeverityBadge severity={f.severity} /></td>
                      <td><ProofBadge proofClass={f.proof_class} /></td>
                      <td className="text-xs text-slate-800">{f.title}</td>
                      <td>
                        <Link
                          to={`/evidence/${f.id}`}
                          className="text-xs font-semibold text-blue-700 hover:underline whitespace-nowrap"
                        >
                          Open Evidence
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {m.proof_counts.UNABLE_TO_VALIDATE > 0 && (
            <div className="mt-3 p-2.5 bg-slate-100 border border-slate-300 text-xs text-slate-800 flex items-center gap-2">
              <FileWarning className="w-4 h-4 text-amber-700 shrink-0" />
              <span>
                <strong>{m.proof_counts.UNABLE_TO_VALIDATE}</strong> document/page item(s) flagged{' '}
                <code className="font-mono">UNABLE_TO_VALIDATE</code> — never silently treated as compliant.
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
