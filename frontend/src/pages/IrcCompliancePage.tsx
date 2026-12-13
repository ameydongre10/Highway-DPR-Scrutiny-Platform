import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { SeverityBadge } from '../components/StatusBadge'

export function IrcCompliancePage() {
  const { activeRevisionId } = useWorkbench()
  const [packs, setPacks] = useState<any[]>([])
  const [geoFindings, setGeoFindings] = useState<any[]>([])

  useEffect(() => {
    api.get('/scrutiny/rules').then((res) => setPacks(res.data.packs || []))
  }, [])

  useEffect(() => {
    if (!activeRevisionId) return
    api.get(`/findings/revision/${activeRevisionId}`).then((res) => {
      setGeoFindings(
        (res.data || []).filter((f: any) => f.category === 'GEOMETRY_COMPLIANCE' || f.category === 'SCHEDULE_D_EXCEPTION')
      )
    })
  }, [activeRevisionId])

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">IRC / MoRTH Statutory Rule Compliance</h1>

      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
          Geometry & Schedule-D Evaluation Results ({geoFindings.length})
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Finding</th>
                <th>Severity</th>
                <th>Clause</th>
                <th>Actual</th>
                <th>Required / Schedule-D</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {geoFindings.map((f) => (
                <tr key={f.id}>
                  <td>
                    <div className="font-mono text-xs font-semibold">{f.finding_code}</div>
                    <div className="text-xs text-slate-800">{f.title}</div>
                  </td>
                  <td><SeverityBadge severity={f.severity} /></td>
                  <td className="text-xs font-mono">{f.clause_ref || '—'}</td>
                  <td className="text-xs font-mono">{f.extracted_value}</td>
                  <td className="text-xs font-mono">{f.expected_value}</td>
                  <td>
                    <Link to={`/evidence/${f.id}`} className="text-xs font-semibold text-blue-700 hover:underline">
                      Inspect
                    </Link>
                  </td>
                </tr>
              ))}
              {geoFindings.length === 0 && (
                <tr>
                  <td colSpan={6} className="text-center text-xs text-slate-500 py-4">
                    No geometric non-compliance findings recorded on active revision.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Versioned JSON Rule Packs */}
      {packs
        .filter((p) => p.rules)
        .map((pack) => (
          <div key={pack.pack_id} className="bg-white border border-slate-300">
            <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-bold text-slate-900">
                {pack.pack_id} — {pack.title} (v{pack.version})
              </div>
              <div className="text-[11px] font-mono text-slate-600">SHA-256: {pack.checksum_sha256?.slice(0, 20)}...</div>
            </div>
            <div className="overflow-x-auto">
              <table className="nhai-table">
                <thead>
                  <tr>
                    <th>Rule ID</th>
                    <th>Clause Reference</th>
                    <th>Parameter</th>
                    <th>Threshold</th>
                    <th>Applicability</th>
                    <th>Severity</th>
                  </tr>
                </thead>
                <tbody>
                  {pack.rules.map((r: any) => (
                    <tr key={r.rule_id}>
                      <td className="font-mono text-xs font-semibold">{r.rule_id}</td>
                      <td className="text-xs">{r.clause_ref}</td>
                      <td className="font-mono text-xs">{r.parameter}</td>
                      <td className="font-mono text-xs tabular-nums">
                        {r.operator} {r.threshold} {r.unit}
                      </td>
                      <td className="text-[11px] font-mono text-slate-600">
                        {(r.applicability?.terrain_types || []).join('/')} · {r.applicability?.design_speed_kmph ? `${r.applicability.design_speed_kmph} km/h` : 'All speeds'} · {(r.applicability?.tracks || []).join(',')}
                      </td>
                      <td><SeverityBadge severity={r.severity} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
    </div>
  )
}
