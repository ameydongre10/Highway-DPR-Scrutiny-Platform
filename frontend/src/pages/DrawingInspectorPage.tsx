import React, { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, FileSearch } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

export function DrawingInspectorPage() {
  const { activeProjectId, activeRevisionId } = useWorkbench()
  const [docs, setDocs] = useState<any[]>([])
  const [selectedDocId, setSelectedDocId] = useState<string>('')
  const [pages, setPages] = useState<any[]>([])

  useEffect(() => {
    if (!activeProjectId || !activeRevisionId) return
    api.get(`/documents/manifest/${activeProjectId}/${activeRevisionId}`).then((res) => {
      const list = res.data.documents || []
      setDocs(list)
      if (list.length > 0 && !selectedDocId) setSelectedDocId(list[0].id)
    })
  }, [activeProjectId, activeRevisionId])

  useEffect(() => {
    if (!selectedDocId) return
    api.get(`/documents/${selectedDocId}/pages`).then((res) => setPages(res.data.pages || []))
  }, [selectedDocId])

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">Engineering Drawing & Digital Quality Gate Inspector</h1>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 bg-white border border-slate-300">
          <div className="px-3.5 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
            Indexed Package Documents ({docs.length})
          </div>
          <div className="divide-y divide-slate-200">
            {docs.map((d) => (
              <button
                key={d.id}
                onClick={() => setSelectedDocId(d.id)}
                className={`w-full text-left p-3 text-xs hover:bg-slate-50 ${
                  d.id === selectedDocId ? 'bg-blue-50 font-semibold' : ''
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-slate-900">{d.original_filename}</span>
                  <span className="font-mono text-[11px] text-slate-500">{d.category}</span>
                </div>
                <div className="text-[11px] font-mono text-slate-500 mt-1">
                  {d.page_count} pages · {d.extraction_status}
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 bg-white border border-slate-300">
          <div className="px-3.5 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800 flex items-center gap-2">
            <FileSearch className="w-4 h-4 text-blue-700" />
            <span>Page-Level Quality & Raster Audit</span>
          </div>
          <div className="overflow-x-auto">
            <table className="nhai-table">
              <thead>
                <tr>
                  <th>Page / Sheet</th>
                  <th>Est. DPI</th>
                  <th>Chars</th>
                  <th>Digital Quality Gate</th>
                  <th>Excerpt</th>
                </tr>
              </thead>
              <tbody>
                {pages.map((pg) => {
                  const hasIssue = pg.is_scanned_low_dpi || pg.is_empty || pg.has_raster_table
                  return (
                    <tr key={pg.page_number}>
                      <td className="font-mono text-xs tabular-nums">Page {pg.page_number}</td>
                      <td className="font-mono text-xs tabular-nums">{pg.estimated_dpi ? `${pg.estimated_dpi} DPI` : 'Vector'}</td>
                      <td className="font-mono text-xs tabular-nums">{pg.char_count}</td>
                      <td className="text-xs">
                        {hasIssue ? (
                          <span className="inline-flex items-center gap-1 text-amber-800 font-semibold">
                            <AlertTriangle className="w-3.5 h-3.5" />
                            {pg.is_empty ? 'EMPTY_ANNEXURE' : pg.is_scanned_low_dpi ? 'LOW_DPI_SCAN' : 'RASTER_TABLE'}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-emerald-700 font-semibold">
                            <CheckCircle2 className="w-3.5 h-3.5" /> PASS
                          </span>
                        )}
                      </td>
                      <td className="text-xs text-slate-600 max-w-md truncate">{pg.text_excerpt || '—'}</td>
                    </tr>
                  )
                })}
                {pages.length === 0 && (
                  <tr>
                    <td colSpan={5} className="text-center text-xs text-slate-500 py-5">
                      Run the Scrutiny Pipeline to index page-level geometry and DPI metrics.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}
