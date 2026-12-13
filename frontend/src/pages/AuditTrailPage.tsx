import React, { useEffect, useState } from 'react'
import { CheckCircle2, ShieldAlert } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

export function AuditTrailPage() {
  const { activeProjectId } = useWorkbench()
  const [events, setEvents] = useState<any[]>([])
  const [integrity, setIntegrity] = useState<any>(null)

  useEffect(() => {
    api
      .get('/audit/events', { params: { project_id: activeProjectId || undefined } })
      .then((res) => {
        setEvents(res.data.events || [])
        setIntegrity(res.data.chain_integrity)
      })
  }, [activeProjectId])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-bold text-nhai-navy">Append-Only Hash-Chained Audit Trail</h1>
        {integrity && (
          <div
            className={`inline-flex items-center gap-2 px-3 py-1.5 text-xs font-semibold border rounded-sm ${
              integrity.valid ? 'bg-emerald-50 text-emerald-800 border-emerald-300' : 'bg-red-50 text-red-800 border-red-300'
            }`}
          >
            {integrity.valid ? <CheckCircle2 className="w-4 h-4" /> : <ShieldAlert className="w-4 h-4" />}
            <span>
              {integrity.valid
                ? `SHA-256 Chain Verified (${integrity.total_events} immutable records)`
                : `Chain Tamper Alert at Seq #${integrity.broken_at_sequence}`}
            </span>
          </div>
        )}
      </div>

      <div className="bg-white border border-slate-300 overflow-x-auto">
        <table className="nhai-table">
          <thead>
            <tr>
              <th>Seq</th>
              <th>Timestamp (UTC)</th>
              <th>Role</th>
              <th>Action</th>
              <th>Justification</th>
              <th>Previous Hash</th>
              <th>Event Hash</th>
            </tr>
          </thead>
          <tbody>
            {events.map((ev) => (
              <tr key={ev.id}>
                <td className="font-mono text-xs tabular-nums">#{ev.sequence_no}</td>
                <td className="font-mono text-xs whitespace-nowrap">{new Date(ev.created_at).toISOString()}</td>
                <td className="font-mono text-xs">{ev.user_role}</td>
                <td className="font-mono text-xs font-semibold text-nhai-navy">{ev.action}</td>
                <td className="text-xs max-w-md">{ev.justification}</td>
                <td className="font-mono text-[11px] text-slate-500">{ev.previous_hash.slice(0, 14)}…</td>
                <td className="font-mono text-[11px] text-slate-800">{ev.event_hash.slice(0, 14)}…</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
