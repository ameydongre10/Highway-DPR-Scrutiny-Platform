import React, { useEffect, useState } from 'react'
import { CheckSquare, Play, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

export function ScrutinyEnginePage() {
  const { user, activeProjectId, activeRevisionId, refreshRevisions } = useWorkbench()
  const [jobs, setJobs] = useState<any[]>([])
  const [running, setRunning] = useState(false)
  const [signoffRemarks, setSignoffRemarks] = useState('')
  const [signoffMsg, setSignoffMsg] = useState('')
  const [signoffErr, setSignoffErr] = useState('')

  const canRun = user && ['ADMIN', 'LEAD_ENGINEER', 'CONSULTANT'].includes(user.role)
  const canSignOff = user && ['ADMIN', 'LEAD_ENGINEER'].includes(user.role)

  const loadJobs = () => {
    if (!activeProjectId) return
    api.get(`/scrutiny/jobs/${activeProjectId}`).then((res) => setJobs(res.data.jobs || []))
  }

  useEffect(() => {
    loadJobs()
  }, [activeProjectId])

  // Poll while a job is RUNNING or QUEUED
  useEffect(() => {
    const active = jobs.some((j) => j.status === 'RUNNING' || j.status === 'QUEUED')
    if (!active) return
    const timer = setInterval(() => {
      loadJobs()
      refreshRevisions(activeProjectId)
    }, 1000)
    return () => clearInterval(timer)
  }, [jobs, activeProjectId])

  const triggerRun = async () => {
    if (!activeProjectId || !activeRevisionId) return
    setRunning(true)
    try {
      await api.post(`/scrutiny/run/${activeProjectId}/${activeRevisionId}`)
      loadJobs()
    } finally {
      setRunning(false)
    }
  }

  const submitGate2 = async (decision: 'SIGNED_OFF' | 'REJECTED') => {
    if (!activeRevisionId) return
    setSignoffMsg('')
    setSignoffErr('')
    try {
      const res = await api.post(`/findings/gate2-signoff/${activeRevisionId}`, {
        decision,
        remarks: signoffRemarks,
      })
      setSignoffMsg(`Gate-2 status updated to ${res.data.gate2_status} by ${res.data.signed_by}.`)
      setSignoffRemarks('')
      refreshRevisions(activeProjectId)
    } catch (e: any) {
      setSignoffErr(e?.response?.data?.detail || 'Gate-2 sign-off blocked.')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-nhai-navy">Five-Stage Deterministic DPR Scrutiny Engine</h1>
          <p className="text-xs text-slate-600">
            Stage 1 Extraction → Stage 2 Normalization → Stage 3 Deterministic Checks → Stage 4 Quality/Bounded Vision → Stage 5 Gates
          </p>
        </div>
        {canRun && (
          <button
            onClick={triggerRun}
            disabled={running || !activeRevisionId}
            className="inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold bg-nhai-navy hover:bg-blue-900 text-white rounded-sm disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            <span>Execute 5-Stage Scrutiny Pipeline</span>
          </button>
        )}
      </div>

      {/* Asynchronous Job Progress Table */}
      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
          Pipeline Execution History & Real-Time Stage Checkpoints
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Job ID</th>
                <th>Status</th>
                <th>Current Stage</th>
                <th>Stages</th>
                <th>Files Processed</th>
                <th>Pages Processed</th>
                <th>Progress</th>
                <th>Findings</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id}>
                  <td className="font-mono text-xs">{j.id.slice(0, 8)}</td>
                  <td className="font-mono text-xs font-semibold">{j.status}</td>
                  <td className="font-mono text-xs">{j.current_stage}</td>
                  <td className="font-mono text-xs tabular-nums">{j.stages_completed} / {j.total_stages}</td>
                  <td className="font-mono text-xs tabular-nums">{j.files_processed} / {j.total_files}</td>
                  <td className="font-mono text-xs tabular-nums">{j.pages_processed} / {j.total_pages}</td>
                  <td className="w-40">
                    <div className="w-full bg-slate-200 h-2 rounded-sm overflow-hidden">
                      <div className="bg-blue-700 h-2" style={{ width: `${j.progress_pct}%` }} />
                    </div>
                    <div className="text-[11px] font-mono tabular-nums mt-0.5">{j.progress_pct}%</div>
                  </td>
                  <td className="font-mono text-xs tabular-nums">
                    {j.checkpoint_data?.findings_count ?? '—'}
                    {j.error_message && <div className="text-red-700">{j.error_message}</div>}
                  </td>
                </tr>
              ))}
              {jobs.length === 0 && (
                <tr>
                  <td colSpan={8} className="text-center text-xs text-slate-500 py-5">
                    No pipeline jobs recorded for this corridor yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Gate-2 Authorized Officer Sign-Off */}
      <div className="bg-white border border-slate-300 p-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <ShieldCheck className="w-4 h-4 text-blue-700" />
          <span>Gate 2 — Authorized NHAI Officer Sign-Off</span>
        </div>
        <p className="text-xs text-slate-600">
          Machine-generated reports never constitute official NHAI certification. Officer Sign-Off requires Gate-1 clearance (zero active CONFIRMED blockers) and documented technical remarks.
        </p>

        {signoffMsg && <div className="p-2.5 text-xs bg-emerald-50 border border-emerald-300 text-emerald-800">{signoffMsg}</div>}
        {signoffErr && <div className="p-2.5 text-xs bg-red-50 border border-red-300 text-red-800">{signoffErr}</div>}

        {canSignOff ? (
          <div className="space-y-2.5">
            <textarea
              rows={2}
              value={signoffRemarks}
              onChange={(e) => setSignoffRemarks(e.target.value)}
              placeholder="Enter mandatory technical sign-off remarks / conditions..."
              className="w-full p-2 text-xs border border-slate-300 rounded-sm"
            />
            <div className="flex gap-2">
              <button
                onClick={() => submitGate2('SIGNED_OFF')}
                disabled={signoffRemarks.trim().length < 5}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold bg-emerald-700 hover:bg-emerald-800 text-white rounded-sm disabled:opacity-50"
              >
                <CheckSquare className="w-3.5 h-3.5" />
                <span>Complete Officer Sign-Off</span>
              </button>
              <button
                onClick={() => submitGate2('REJECTED')}
                disabled={signoffRemarks.trim().length < 5}
                className="px-3 py-1.5 text-xs font-semibold bg-red-700 hover:bg-red-800 text-white rounded-sm disabled:opacity-50"
              >
                Reject Submission
              </button>
            </div>
          </div>
        ) : (
          <div className="text-xs text-slate-600 bg-slate-50 border border-slate-200 p-2.5">
            Only LEAD_ENGINEER or ADMIN officers may execute Gate-2 Sign-Off.
          </div>
        )}
      </div>
    </div>
  )
}
