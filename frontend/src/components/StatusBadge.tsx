import React from 'react'

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    CRITICAL: 'bg-red-50 text-red-800 border-red-300',
    MAJOR: 'bg-amber-50 text-amber-800 border-amber-300',
    MINOR: 'bg-sky-50 text-sky-800 border-sky-300',
    ADVISORY: 'bg-slate-100 text-slate-700 border-slate-300',
    INFORMATIONAL: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 text-[11px] font-semibold border rounded-sm tracking-tight ${styles[severity] || styles.ADVISORY}`}>
      {severity}
    </span>
  )
}

export function ProofBadge({ proofClass }: { proofClass: string }) {
  const styles: Record<string, string> = {
    CONFIRMED: 'bg-red-900 text-white border-red-900',
    POTENTIAL: 'bg-amber-100 text-amber-900 border-amber-400',
    UNABLE_TO_VALIDATE: 'bg-slate-200 text-slate-800 border-slate-400',
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 text-[11px] font-mono font-medium border rounded-sm ${styles[proofClass] || styles.POTENTIAL}`}>
      {proofClass}
    </span>
  )
}

export function GateBadge({ label, status }: { label: string; status: string }) {
  const ok = status === 'PASSED' || status === 'SIGNED_OFF'
  const blocked = status === 'BLOCKED' || status === 'REJECTED'
  const cls = ok
    ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
    : blocked
    ? 'bg-red-50 text-red-800 border-red-300'
    : 'bg-amber-50 text-amber-800 border-amber-300'
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-semibold border rounded-sm tabular-nums ${cls}`}>
      <span>{label}:</span>
      <span className="font-mono">{status}</span>
    </span>
  )
}
