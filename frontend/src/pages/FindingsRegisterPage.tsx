import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, formatChainage, formatINR } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { ProofBadge, SeverityBadge } from '../components/StatusBadge'

export function FindingsRegisterPage() {
  const { activeRevisionId } = useWorkbench()
  const [findings, setFindings] = useState<any[]>([])
  const [severity, setSeverity] = useState('')
  const [proofClass, setProofClass] = useState('')
  const [search, setSearch] = useState('')

  useEffect(() => {
    if (!activeRevisionId) return
    api
      .get(`/findings/revision/${activeRevisionId}`, {
        params: {
          severity: severity || undefined,
          proof_class: proofClass || undefined,
          search: search || undefined,
        },
      })
      .then((res) => setFindings(res.data || []))
  }, [activeRevisionId, severity, proofClass, search])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-bold text-nhai-navy">Findings Register ({findings.length})</h1>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search finding code or text..."
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white w-56"
          />
          <select
            value={severity}
            onChange={(e) => setSeverity(e.target.value)}
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white"
          >
            <option value="">All Severities</option>
            <option value="CRITICAL">CRITICAL</option>
            <option value="MAJOR">MAJOR</option>
            <option value="MINOR">MINOR</option>
            <option value="ADVISORY">ADVISORY</option>
            <option value="INFORMATIONAL">INFORMATIONAL</option>
          </select>
          <select
            value={proofClass}
            onChange={(e) => setProofClass(e.target.value)}
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white"
          >
            <option value="">All Proof Classes</option>
            <option value="CONFIRMED">CONFIRMED</option>
            <option value="POTENTIAL">POTENTIAL</option>
            <option value="UNABLE_TO_VALIDATE">UNABLE_TO_VALIDATE</option>
          </select>
        </div>
      </div>

      <div className="bg-white border border-slate-300 overflow-x-auto">
        <table className="nhai-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Severity</th>
              <th>Proof Class</th>
              <th>Category</th>
              <th>Observation</th>
              <th>Track / Ch</th>
              <th>Impact</th>
              <th>Officer Status</th>
              <th>Evidence</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((f) => (
              <tr key={f.id}>
                <td className="font-mono text-xs font-semibold whitespace-nowrap">{f.finding_code}</td>
                <td><SeverityBadge severity={f.severity} /></td>
                <td><ProofBadge proofClass={f.proof_class} /></td>
                <td className="font-mono text-[11px] text-slate-700">{f.category}</td>
                <td className="text-xs max-w-md">
                  <div className="font-semibold text-slate-900">{f.title}</div>
                  <div className="text-slate-600 mt-0.5 line-clamp-2">{f.description}</div>
                  {f.ai_assisted && (
                    <span className="inline-block mt-1 px-1.5 py-0.5 text-[10px] font-mono bg-amber-100 text-amber-900 border border-amber-300">
                      AI-ASSISTED · AI-TAINTED
                    </span>
                  )}
                </td>
                <td className="font-mono text-xs whitespace-nowrap tabular-nums">
                  {f.track || '—'}<br />{formatChainage(f.chainage_m)}
                </td>
                <td className="font-mono text-xs tabular-nums whitespace-nowrap">
                  {Number(f.financial_impact_inr) > 0 ? formatINR(f.financial_impact_inr) : '—'}
                </td>
                <td className="font-mono text-xs">{f.status}</td>
                <td>
                  <Link
                    to={`/evidence/${f.id}`}
                    className="inline-block px-2.5 py-1 text-xs font-semibold bg-nhai-navy text-white rounded-sm hover:bg-blue-900 whitespace-nowrap"
                  >
                    Inspect
                  </Link>
                </td>
              </tr>
            ))}
            {findings.length === 0 && (
              <tr>
                <td colSpan={9} className="text-center text-xs text-slate-500 py-6">
                  No findings match the current filter criteria.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
