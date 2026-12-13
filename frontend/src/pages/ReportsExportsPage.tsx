import React, { useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

const REPORT_LABELS: Record<string, { title: string; desc: string }> = {
  executive_summary_pdf: {
    title: 'Executive Scrutiny Summary (PDF)',
    desc: 'High-level Gate-1/Gate-2 posture, document SHA-256 checksums, and summary table.',
  },
  findings_register_pdf: {
    title: 'Detailed Findings Register (PDF)',
    desc: 'Complete observation ledger with rules, clauses, provenance, and officer decisions.',
  },
  observation_register_xlsx: {
    title: 'Excel Engineering Observation Register (XLSX)',
    desc: 'Multi-sheet workbook covering Findings, BOQ, Schedule B, Manifest, and Audit Trail.',
  },
  boq_audit_xlsx: {
    title: 'BOQ Audit Workbook (XLSX)',
    desc: 'Decimal Qty × Rate checks, SoR comparisons, TF-IDF duplicates, and MAD outliers.',
  },
  schedule_audit_xlsx: {
    title: 'Technical Schedule Audit (XLSX)',
    desc: 'Schedule B TCS intervals, continuity audit, and Schedule D exemptions.',
  },
  irc_compliance_xlsx: {
    title: 'IRC Compliance Report (XLSX)',
    desc: 'Versioned IRC:SP:84-2019 / IRC:SP:87-2019 geometry evaluations and clauses.',
  },
  revision_comparison_xlsx: {
    title: 'Revision Comparison Report (XLSX)',
    desc: 'Delta analysis comparing active revision against selected baseline revision.',
  },
  audit_trail_pdf: {
    title: 'Complete Audit Trail (PDF)',
    desc: 'Cryptographically hash-chained officer and system action ledger.',
  },
  findings_csv: {
    title: 'Findings CSV Export (CSV)',
    desc: 'Machine-readable RFC-4180 export of all findings and document checksums.',
  },
}

export function ReportsExportsPage() {
  const { activeRevisionId, revisions } = useWorkbench()
  const [catalog, setCatalog] = useState<any[]>([])
  const [compareRevId, setCompareRevId] = useState('')
  const [downloading, setDownloading] = useState('')

  useEffect(() => {
    api.get('/reports/catalog').then((res) => setCatalog(res.data.reports || []))
  }, [])

  useEffect(() => {
    if (revisions.length > 0 && !compareRevId) {
      setCompareRevId(revisions[0].id)
    }
  }, [revisions])

  const handleDownload = async (reportType: string, filename: string) => {
    if (!activeRevisionId) return
    setDownloading(reportType)
    try {
      const res = await api.get(`/reports/export/${activeRevisionId}/${reportType}`, {
        params: reportType === 'revision_comparison_xlsx' && compareRevId ? { compare_revision_id: compareRevId } : undefined,
        responseType: 'blob',
      })
      const url = URL.createObjectURL(res.data)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      a.click()
      URL.revokeObjectURL(url)
    } finally {
      setDownloading('')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-nhai-navy">Reports & Statutory Exports</h1>
          <p className="text-xs text-slate-600">
            All exports include SHA-256 document checksums, audit metadata, and the notice: &ldquo;Machine-Generated · For NHAI Officer Review&rdquo;.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="font-semibold">Comparison Baseline:</span>
          <select
            value={compareRevId}
            onChange={(e) => setCompareRevId(e.target.value)}
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white font-mono"
          >
            {revisions.map((r) => (
              <option key={r.id} value={r.id}>{r.revision_label}</option>
            ))}
          </select>
        </div>
      </div>

      <div className="bg-white border border-slate-300 overflow-x-auto">
        <table className="nhai-table">
          <thead>
            <tr>
              <th>Deliverable</th>
              <th>Format</th>
              <th>Scope & Contents</th>
              <th>Download</th>
            </tr>
          </thead>
          <tbody>
            {catalog.map((item) => {
              const meta = REPORT_LABELS[item.type] || { title: item.type, desc: '' }
              return (
                <tr key={item.type}>
                  <td className="text-xs font-semibold text-slate-900">{meta.title}</td>
                  <td className="font-mono text-xs">{item.format}</td>
                  <td className="text-xs text-slate-600">{meta.desc}</td>
                  <td>
                    <button
                      onClick={() => handleDownload(item.type, item.filename)}
                      disabled={!activeRevisionId || downloading === item.type}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold bg-nhai-navy hover:bg-blue-900 text-white rounded-sm disabled:opacity-50"
                    >
                      <Download className="w-3.5 h-3.5" />
                      <span>{downloading === item.type ? 'Generating...' : 'Export'}</span>
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
