import React, { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { SeverityBadge } from '../components/StatusBadge'

export function RevisionManagementPage() {
  const { user, activeProjectId, revisions, refreshRevisions, setActiveRevisionId } = useWorkbench()
  const [baseId, setBaseId] = useState('')
  const [targetId, setTargetId] = useState('')
  const [diff, setDiff] = useState<any>(null)
  const [newLabel, setNewLabel] = useState('')
  const [newNotes, setNewNotes] = useState('')

  const canCreate = user && ['ADMIN', 'LEAD_ENGINEER', 'CONSULTANT'].includes(user.role)

  useEffect(() => {
    if (revisions.length >= 2) {
      setBaseId(revisions[0].id)
      setTargetId(revisions[revisions.length - 1].id)
    } else if (revisions.length === 1) {
      setBaseId(revisions[0].id)
      setTargetId(revisions[0].id)
    }
  }, [revisions])

  useEffect(() => {
    if (!activeProjectId || !baseId || !targetId) return
    api
      .get(`/projects/${activeProjectId}/revisions/compare`, {
        params: { base_revision_id: baseId, target_revision_id: targetId },
      })
      .then((res) => setDiff(res.data))
  }, [activeProjectId, baseId, targetId])

  const handleCreateRev = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeProjectId) return
    const res = await api.post(`/projects/${activeProjectId}/revisions`, {
      revision_label: newLabel.trim(),
      notes: newNotes,
    })
    setNewLabel('')
    setNewNotes('')
    await refreshRevisions(activeProjectId)
    setActiveRevisionId(res.data.id)
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">Revision Management & Delta Comparison</h1>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-slate-300 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="font-semibold">Compare Base:</span>
            <select
              value={baseId}
              onChange={(e) => setBaseId(e.target.value)}
              className="px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono bg-white"
            >
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>{r.revision_label}</option>
              ))}
            </select>
            <span className="font-semibold">vs Target:</span>
            <select
              value={targetId}
              onChange={(e) => setTargetId(e.target.value)}
              className="px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono bg-white"
            >
              {revisions.map((r) => (
                <option key={r.id} value={r.id}>{r.revision_label}</option>
              ))}
            </select>
          </div>

          {diff && (
            <div className="grid grid-cols-5 border border-slate-300 divide-x divide-slate-300 text-center">
              <div className="p-2.5">
                <div className="text-[11px] text-slate-600">New</div>
                <div className="text-lg font-bold tabular-nums text-red-700">{diff.summary.new_count}</div>
              </div>
              <div className="p-2.5">
                <div className="text-[11px] text-slate-600">Resolved</div>
                <div className="text-lg font-bold tabular-nums text-emerald-700">{diff.summary.resolved_count}</div>
              </div>
              <div className="p-2.5">
                <div className="text-[11px] text-slate-600">Modified</div>
                <div className="text-lg font-bold tabular-nums text-amber-700">{diff.summary.modified_count}</div>
              </div>
              <div className="p-2.5">
                <div className="text-[11px] text-slate-600">Unchanged</div>
                <div className="text-lg font-bold tabular-nums text-slate-800">{diff.summary.unchanged_count}</div>
              </div>
              <div className="p-2.5">
                <div className="text-[11px] text-slate-600">Reconsider</div>
                <div className="text-lg font-bold tabular-nums text-blue-800">{diff.summary.reconsideration_count}</div>
              </div>
            </div>
          )}
        </div>

        <div className="lg:col-span-5 bg-white border border-slate-300 p-4">
          <h2 className="text-xs font-bold text-slate-900 mb-2">Create New DPR Revision</h2>
          {canCreate ? (
            <form onSubmit={handleCreateRev} className="space-y-2 text-xs">
              <input
                required
                value={newLabel}
                onChange={(e) => setNewLabel(e.target.value)}
                placeholder="Revision label (e.g. R3)"
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono"
              />
              <input
                value={newNotes}
                onChange={(e) => setNewNotes(e.target.value)}
                placeholder="Submission summary notes"
                className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
              />
              <button type="submit" className="w-full py-1.5 bg-nhai-navy text-white font-semibold rounded-sm">
                Create Revision
              </button>
            </form>
          ) : (
            <div className="text-xs text-slate-600">Read-only role cannot create revisions.</div>
          )}
        </div>
      </div>

      {diff && (
        <div className="bg-white border border-slate-300 overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Delta Status</th>
                <th>Finding Code</th>
                <th>Severity</th>
                <th>Title</th>
              </tr>
            </thead>
            <tbody>
              {[
                ...diff.resolved_findings.map((x: any) => ({ ...x, bucket: 'RESOLVED' })),
                ...diff.new_findings.map((x: any) => ({ ...x, bucket: 'NEW' })),
                ...diff.modified_findings.map((x: any) => ({ ...x, bucket: 'MODIFIED' })),
                ...diff.requires_reconsideration.map((x: any) => ({ ...x, bucket: 'RECONSIDERATION' })),
                ...diff.unchanged_findings.map((x: any) => ({ ...x, bucket: 'UNCHANGED' })),
              ].map((row: any, i: number) => (
                <tr key={i}>
                  <td className="font-mono text-xs font-bold">{row.bucket}</td>
                  <td className="font-mono text-xs">{row.finding_code}</td>
                  <td><SeverityBadge severity={row.severity} /></td>
                  <td className="text-xs">{row.title}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
