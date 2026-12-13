import React, { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import * as pdfjsLib from 'pdfjs-dist'
import pdfWorker from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from 'lucide-react'
import { api, formatChainage, formatINR } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { ProofBadge, SeverityBadge } from '../components/StatusBadge'

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorker

function PdfCanvasViewer({
  documentId,
  initialPage,
  highlightBbox,
  coordinatesAvailable,
  label,
}: {
  documentId: string
  initialPage: number
  highlightBbox?: { x0: number; y0: number; x1: number; y1: number } | null
  coordinatesAvailable: boolean
  label: string
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [pdfDoc, setPdfDoc] = useState<any>(null)
  const [pageNum, setPageNum] = useState(initialPage || 1)
  const [numPages, setNumPages] = useState(1)
  const [zoom, setZoom] = useState(1.2)
  const [nonPdfText, setNonPdfText] = useState<string>('')
  const [loadErr, setLoadErr] = useState<string>('')
  const [canvasDims, setCanvasDims] = useState({ w: 0, h: 0 })

  useEffect(() => {
    setPageNum(initialPage || 1)
  }, [documentId, initialPage])

  useEffect(() => {
    let active = true
    setPdfDoc(null)
    setNonPdfText('')
    setLoadErr('')
    if (!documentId) return

    api
      .get(`/documents/${documentId}/content`, { responseType: 'arraybuffer' })
      .then(async (res) => {
        if (!active) return
        const contentType = String(res.headers['content-type'] || '')
        if (contentType.includes('pdf')) {
          const loadingTask = pdfjsLib.getDocument({ data: new Uint8Array(res.data) })
          const doc = await loadingTask.promise
          if (!active) return
          setPdfDoc(doc)
          setNumPages(doc.numPages)
        } else {
          // Non-PDF artifact: display indexed page excerpt from API
          const pagesRes = await api.get(`/documents/${documentId}/pages`)
          if (!active) return
          const pg = (pagesRes.data.pages || []).find((p: any) => p.page_number === (initialPage || 1)) || pagesRes.data.pages?.[0]
          setNonPdfText(pg?.text_excerpt || `Structured non-PDF artifact (${pagesRes.data.filename})`)
        }
      })
      .catch(() => {
        if (active) setLoadErr('Unable to stream authenticated document preview.')
      })

    return () => {
      active = false
    }
  }, [documentId])

  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return
    let cancelled = false
    const safePage = Math.max(1, Math.min(pageNum, pdfDoc.numPages))
    pdfDoc.getPage(safePage).then((page: any) => {
      if (cancelled || !canvasRef.current) return
      const viewport = page.getViewport({ scale: zoom })
      const canvas = canvasRef.current
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      canvas.width = viewport.width
      canvas.height = viewport.height
      setCanvasDims({ w: viewport.width, h: viewport.height })
      page.render({ canvasContext: ctx, viewport })
    })
    return () => {
      cancelled = true
    }
  }, [pdfDoc, pageNum, zoom])

  return (
    <div className="border border-slate-300 bg-white flex flex-col">
      <div className="px-3 py-2 border-b border-slate-300 bg-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-slate-800">{label}</span>
        <div className="flex items-center gap-1.5">
          {pdfDoc && (
            <>
              <button
                onClick={() => setPageNum((p) => Math.max(1, p - 1))}
                disabled={pageNum <= 1}
                className="p-1 border border-slate-300 bg-white rounded-sm disabled:opacity-40"
                title="Previous page"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <span className="font-mono tabular-nums px-1.5">
                {pageNum} / {numPages}
              </span>
              <button
                onClick={() => setPageNum((p) => Math.min(numPages, p + 1))}
                disabled={pageNum >= numPages}
                className="p-1 border border-slate-300 bg-white rounded-sm disabled:opacity-40"
                title="Next page"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.2).toFixed(2)))}
                className="p-1 border border-slate-300 bg-white rounded-sm ml-1"
                title="Zoom out"
              >
                <ZoomOut className="w-3.5 h-3.5" />
              </button>
              <span className="font-mono tabular-nums text-[11px]">{Math.round(zoom * 100)}%</span>
              <button
                onClick={() => setZoom((z) => Math.min(2.4, +(z + 0.2).toFixed(2)))}
                className="p-1 border border-slate-300 bg-white rounded-sm"
                title="Zoom in"
              >
                <ZoomIn className="w-3.5 h-3.5" />
              </button>
            </>
          )}
        </div>
      </div>

      {!coordinatesAvailable && (
        <div className="px-3 py-1.5 bg-amber-50 border-b border-amber-200 text-[11px] text-amber-900">
          Bounding box coordinates unavailable for this evidence record (coordinates never fabricated).
        </div>
      )}

      <div className="overflow-auto max-h-[540px] bg-slate-200 p-3 flex justify-center">
        {loadErr ? (
          <div className="p-4 text-xs text-red-700 bg-white border border-red-300">{loadErr}</div>
        ) : nonPdfText ? (
          <div className="p-4 bg-white border border-slate-300 text-xs font-mono whitespace-pre-wrap w-full">
            {nonPdfText}
          </div>
        ) : (
          <div className="relative inline-block shadow-sm bg-white">
            <canvas ref={canvasRef} />
            {coordinatesAvailable && highlightBbox && pageNum === initialPage && canvasDims.w > 0 && (
              <div
                style={{
                  position: 'absolute',
                  left: `${highlightBbox.x0 * canvasDims.w}px`,
                  top: `${highlightBbox.y0 * canvasDims.h}px`,
                  width: `${Math.max(8, (highlightBbox.x1 - highlightBbox.x0) * canvasDims.w)}px`,
                  height: `${Math.max(12, (highlightBbox.y1 - highlightBbox.y0) * canvasDims.h)}px`,
                  border: '2px solid #B91C1C',
                  backgroundColor: 'rgba(185, 28, 28, 0.16)',
                  pointerEvents: 'none',
                }}
              />
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export function EvidenceInspectorPage() {
  const { findingId } = useParams()
  const navigate = useNavigate()
  const { user, activeRevisionId, refreshRevisions, activeProjectId } = useWorkbench()

  const [findings, setFindings] = useState<any[]>([])
  const [selectedFinding, setSelectedFinding] = useState<any>(null)
  const [activeEvIdx, setActiveEvIdx] = useState(0)
  const [sideBySide, setSideBySide] = useState(false)
  const [decision, setDecision] = useState<'APPROVED' | 'REJECTED' | 'COMMENT'>('APPROVED')
  const [justification, setJustification] = useState('')
  const [feedback, setFeedback] = useState('')

  const canDecide = user && ['ADMIN', 'LEAD_ENGINEER', 'REVIEWER'].includes(user.role)

  useEffect(() => {
    if (!activeRevisionId) return
    api.get(`/findings/revision/${activeRevisionId}`).then((res) => {
      const list = res.data || []
      setFindings(list)
      if (findingId) {
        const match = list.find((f: any) => f.id === findingId)
        if (match) setSelectedFinding(match)
      } else if (list.length > 0 && !selectedFinding) {
        setSelectedFinding(list[0])
      }
    })
  }, [activeRevisionId, findingId])

  const loadSingle = (id: string) => {
    api.get(`/findings/${id}`).then((res) => {
      setSelectedFinding(res.data)
      setActiveEvIdx(0)
      setSideBySide((res.data.evidences || []).length > 1)
    })
  }

  useEffect(() => {
    if (findingId) loadSingle(findingId)
  }, [findingId])

  const handleSubmitDecision = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedFinding) return
    setFeedback('')
    await api.post(`/findings/${selectedFinding.id}/decisions`, { decision, justification })
    setJustification('')
    setFeedback(`Recorded ${decision} decision in hash-chained audit trail.`)
    loadSingle(selectedFinding.id)
    refreshRevisions(activeProjectId)
  }

  const evidences = selectedFinding?.evidences || []
  const primaryEv = evidences[activeEvIdx] || evidences[0]
  const comparisonEv = evidences.length > 1 ? evidences[1] : null

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-bold text-nhai-navy">Dual-Pane Evidence Inspector</h1>
        <div className="flex items-center gap-2 text-xs">
          <select
            value={selectedFinding?.id || ''}
            onChange={(e) => {
              navigate(`/evidence/${e.target.value}`)
            }}
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white max-w-md font-mono"
          >
            {findings.map((f) => (
              <option key={f.id} value={f.id}>
                {f.finding_code} [{f.severity}] — {f.title}
              </option>
            ))}
          </select>
          {evidences.length > 1 && (
            <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 border border-slate-300 bg-white rounded-sm cursor-pointer">
              <input
                type="checkbox"
                checked={sideBySide}
                onChange={(e) => setSideBySide(e.target.checked)}
              />
              <span>Side-by-Side Comparison</span>
            </label>
          )}
        </div>
      </div>

      {!selectedFinding ? (
        <div className="bg-white border border-slate-300 p-6 text-xs text-slate-600">
          Select a finding to inspect primary source documents, bounding boxes, and officer review decisions.
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          {/* LEFT PANE: PDF.js & Bounding Box Viewer */}
          <div className="xl:col-span-7 space-y-3">
            {evidences.length === 0 ? (
              <div className="bg-white border border-slate-300 p-6 text-xs text-slate-600">
                No source document attached (e.g., missing package category finding).
              </div>
            ) : sideBySide && comparisonEv ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <PdfCanvasViewer
                  documentId={evidences[0].document_id}
                  initialPage={evidences[0].page_number}
                  highlightBbox={evidences[0].bbox}
                  coordinatesAvailable={evidences[0].coordinates_available}
                  label={`Primary: ${evidences[0].document_filename || evidences[0].document_id.slice(0, 8)}`}
                />
                <PdfCanvasViewer
                  documentId={comparisonEv.document_id}
                  initialPage={comparisonEv.page_number}
                  highlightBbox={comparisonEv.bbox}
                  coordinatesAvailable={comparisonEv.coordinates_available}
                  label={`Comparison: ${comparisonEv.document_filename || comparisonEv.document_id.slice(0, 8)}`}
                />
              </div>
            ) : (
              <>
                {evidences.length > 1 && (
                  <div className="flex gap-1.5">
                    {evidences.map((ev: any, idx: number) => (
                      <button
                        key={ev.id}
                        onClick={() => setActiveEvIdx(idx)}
                        className={`px-2.5 py-1 text-xs font-mono border rounded-sm ${
                          idx === activeEvIdx ? 'bg-nhai-navy text-white border-nhai-navy' : 'bg-white text-slate-700 border-slate-300'
                        }`}
                      >
                        {ev.comparison_role}: {ev.document_filename || ev.document_id.slice(0, 8)} (p.{ev.page_number})
                      </button>
                    ))}
                  </div>
                )}
                {primaryEv && (
                  <PdfCanvasViewer
                    documentId={primaryEv.document_id}
                    initialPage={primaryEv.page_number}
                    highlightBbox={primaryEv.bbox}
                    coordinatesAvailable={primaryEv.coordinates_available}
                    label={`${primaryEv.comparison_role}: ${primaryEv.document_filename || primaryEv.document_id.slice(0, 8)} (Page ${primaryEv.page_number})`}
                  />
                )}
              </>
            )}
          </div>

          {/* RIGHT PANE: Structured Engineering Evidence & Officer Decision */}
          <div className="xl:col-span-5 space-y-3">
            <div className="bg-white border border-slate-300 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs font-bold text-nhai-navy">{selectedFinding.finding_code}</span>
                <div className="flex items-center gap-1.5">
                  <SeverityBadge severity={selectedFinding.severity} />
                  <ProofBadge proofClass={selectedFinding.proof_class} />
                </div>
              </div>

              <h2 className="text-sm font-bold text-slate-900">{selectedFinding.title}</h2>
              <p className="text-xs text-slate-700 leading-relaxed">{selectedFinding.description}</p>

              <div className="border-t border-slate-200 pt-2.5 grid grid-cols-2 gap-2.5 text-xs">
                <div>
                  <div className="text-[11px] font-semibold text-slate-500">Extracted / Observed</div>
                  <div className="font-mono text-red-800 bg-red-50 border border-red-200 px-2 py-1 mt-0.5 break-words">
                    {selectedFinding.extracted_value || '—'}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] font-semibold text-slate-500">Expected / Statutory</div>
                  <div className="font-mono text-emerald-900 bg-emerald-50 border border-emerald-200 px-2 py-1 mt-0.5 break-words">
                    {selectedFinding.expected_value || '—'}
                  </div>
                </div>
              </div>

              <dl className="border-t border-slate-200 pt-2.5 space-y-1.5 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Verification Rule:</dt>
                  <dd className="font-mono text-right">{selectedFinding.rule_id || selectedFinding.verification_method}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">IRC / MoRTH Clause:</dt>
                  <dd className="text-right font-medium">{selectedFinding.clause_ref || 'Deterministic Cross-Check'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Corridor Track / Station:</dt>
                  <dd className="font-mono tabular-nums">
                    {selectedFinding.track || '—'} · Ch {formatChainage(selectedFinding.chainage_m)}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Financial Impact:</dt>
                  <dd className="font-mono font-semibold tabular-nums">
                    {Number(selectedFinding.financial_impact_inr) > 0 ? formatINR(selectedFinding.financial_impact_inr) : 'N/A'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Finding Fingerprint:</dt>
                  <dd className="font-mono text-[11px]">{selectedFinding.fingerprint_sha256.slice(0, 20)}…</dd>
                </div>
                {primaryEv && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500">Document SHA-256:</dt>
                    <dd className="font-mono text-[11px]">{primaryEv.document_sha256.slice(0, 20)}…</dd>
                  </div>
                )}
              </dl>
            </div>

            {/* Officer Decision Form */}
            <div className="bg-white border border-slate-300 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold text-slate-900">Officer Review Decision</h3>
                <span className="font-mono text-xs px-2 py-0.5 bg-slate-100 border border-slate-300">
                  Status: {selectedFinding.status}
                </span>
              </div>

              {feedback && (
                <div className="p-2 text-xs bg-emerald-50 border border-emerald-300 text-emerald-800">{feedback}</div>
              )}

              {canDecide ? (
                <form onSubmit={handleSubmitDecision} className="space-y-2.5 text-xs">
                  <div className="flex gap-2">
                    {(['APPROVED', 'REJECTED', 'COMMENT'] as const).map((opt) => (
                      <button
                        type="button"
                        key={opt}
                        onClick={() => setDecision(opt)}
                        className={`flex-1 py-1.5 font-semibold border rounded-sm ${
                          decision === opt
                            ? 'bg-nhai-navy text-white border-nhai-navy'
                            : 'bg-white text-slate-700 border-slate-300'
                        }`}
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                  <textarea
                    required
                    rows={2}
                    value={justification}
                    onChange={(e) => setJustification(e.target.value)}
                    placeholder="Enter engineering justification for audit ledger..."
                    className="w-full p-2 border border-slate-300 rounded-sm"
                  />
                  <button
                    type="submit"
                    className="w-full py-2 bg-blue-700 hover:bg-blue-800 text-white font-semibold rounded-sm"
                  >
                    Record Decision in Audit Trail
                  </button>
                </form>
              ) : (
                <div className="text-xs text-slate-600">
                  Only REVIEWER, LEAD_ENGINEER, or ADMIN roles can submit officer decisions.
                </div>
              )}

              {(selectedFinding.decisions || []).length > 0 && (
                <div className="border-t border-slate-200 pt-2.5 space-y-1.5">
                  <div className="text-[11px] font-semibold text-slate-600">Decision History</div>
                  {selectedFinding.decisions.map((d: any) => (
                    <div key={d.id} className="p-2 bg-slate-50 border border-slate-200 text-xs">
                      <div className="flex justify-between font-mono text-[11px]">
                        <span className="font-semibold">{d.decision} ({d.user_role})</span>
                        <span>{new Date(d.created_at).toLocaleString()}</span>
                      </div>
                      <div className="text-slate-700 mt-0.5">{d.justification}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
