import React, { useEffect, useState } from 'react'
import { AlertCircle, CheckCircle, FileUp, Shield } from 'lucide-react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

const CATEGORIES = [
  { id: 'DPR', label: 'DPR Main Reports (PDF)' },
  { id: 'SCHEDULES', label: 'Technical Schedules A/B/C/D (PDF, XLSX, XLS)' },
  { id: 'BOQ', label: 'BOQ & Cost Estimates (XLSX, XLS, CSV, PDF)' },
  { id: 'ALIGNMENT', label: 'Alignment & GIS (KMZ, KML, XLSX, CSV)' },
  { id: 'DRAWINGS', label: 'GADs & Engineering Drawings (PDF, PNG, JPG)' },
  { id: 'CAD', label: 'CAD Drawings (DXF; DWG tracked as future)' },
]

export function DocumentIntakePage() {
  const { user, activeProjectId, activeRevisionId } = useWorkbench()
  const [category, setCategory] = useState('DPR')
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [dragActive, setDragActive] = useState(false)
  const [uploadPct, setUploadPct] = useState<number>(0)
  const [uploading, setUploading] = useState(false)
  const [manifest, setManifest] = useState<any[]>([])
  const [statusMsg, setStatusMsg] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  const canUpload = user && ['ADMIN', 'LEAD_ENGINEER', 'CONSULTANT'].includes(user.role)

  const loadManifest = () => {
    if (!activeProjectId || !activeRevisionId) return
    api.get(`/documents/manifest/${activeProjectId}/${activeRevisionId}`).then((res) => {
      setManifest(res.data.documents || [])
    })
  }

  useEffect(() => {
    loadManifest()
  }, [activeProjectId, activeRevisionId])

  const handleUpload = async () => {
    if (!activeProjectId || !activeRevisionId || selectedFiles.length === 0) return
    setUploading(true)
    setErrorMsg('')
    setStatusMsg('')
    setUploadPct(0)

    const formData = new FormData()
    formData.append('category', category)
    selectedFiles.forEach((f) => formData.append('files', f))

    try {
      const res = await api.post(`/documents/upload/${activeProjectId}/${activeRevisionId}`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (ev) => {
          if (ev.total) setUploadPct(Math.round((ev.loaded / ev.total) * 100))
        },
      })
      const count = res.data.uploaded?.length || 0
      setStatusMsg(`Uploaded and fingerprinted ${count} file(s) with SHA-256 integrity verification.`)
      setSelectedFiles([])
      loadManifest()
    } catch (e: any) {
      setErrorMsg(e?.response?.data?.detail || 'Document upload failed validation.')
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">Document Intake & Package Manifest</h1>

      {canUpload && (
        <div className="bg-white border border-slate-300 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <label className="text-xs font-semibold text-slate-700">Document Category:</label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="text-xs border border-slate-300 px-2.5 py-1.5 rounded-sm bg-white"
            >
              {CATEGORIES.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault()
              setDragActive(true)
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragActive(false)
              if (e.dataTransfer.files) {
                setSelectedFiles(Array.from(e.dataTransfer.files))
              }
            }}
            className={`border border-dashed p-6 text-center transition-colors ${
              dragActive ? 'border-blue-700 bg-blue-50' : 'border-slate-400 bg-slate-50'
            }`}
          >
            <FileUp className="w-6 h-6 text-slate-600 mx-auto mb-2" />
            <div className="text-xs font-medium text-slate-800">
              Drag & drop DPR, Schedule, BOQ, KML/KMZ, Drawing, or DXF files here
            </div>
            <input
              type="file"
              multiple
              onChange={(e) => setSelectedFiles(e.target.files ? Array.from(e.target.files) : [])}
              className="mt-3 text-xs"
            />
          </div>

          {selectedFiles.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-100 p-2.5 border border-slate-300">
              <div className="text-xs font-mono text-slate-800">
                {selectedFiles.length} file(s) staged: {selectedFiles.map((f) => f.name).join(', ')}
              </div>
              <button
                onClick={handleUpload}
                disabled={uploading}
                className="px-4 py-1.5 text-xs font-semibold bg-nhai-navy hover:bg-blue-900 text-white rounded-sm disabled:opacity-50"
              >
                {uploading ? `Uploading (${uploadPct}%)...` : 'Upload & Verify Checksums'}
              </button>
            </div>
          )}

          {statusMsg && <div className="p-2.5 text-xs bg-emerald-50 border border-emerald-300 text-emerald-800">{statusMsg}</div>}
          {errorMsg && <div className="p-2.5 text-xs bg-red-50 border border-red-300 text-red-800">{errorMsg}</div>}
        </div>
      )}

      {/* Document Manifest Table */}
      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 flex items-center justify-between bg-slate-50">
          <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
            <Shield className="w-4 h-4 text-blue-700" />
            <span>Cryptographic Document Manifest ({manifest.length} artifacts)</span>
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Doc ID</th>
                <th>Filename</th>
                <th>Category</th>
                <th>Rev</th>
                <th>Pages</th>
                <th>Size</th>
                <th>SHA-256 Checksum</th>
                <th>Status & Integrity</th>
                <th>Uploaded By</th>
              </tr>
            </thead>
            <tbody>
              {manifest.map((d) => (
                <tr key={d.id}>
                  <td className="font-mono text-xs text-slate-600">{d.id.slice(0, 8)}</td>
                  <td className="text-xs font-semibold text-slate-900">
                    {d.original_filename}
                    {d.is_duplicate_of_doc_id && (
                      <div className="text-[11px] text-amber-800 font-normal">
                        Duplicate content of {d.is_duplicate_of_doc_id.slice(0, 8)}
                      </div>
                    )}
                  </td>
                  <td className="font-mono text-xs">{d.category}</td>
                  <td className="font-mono text-xs">{d.revision_label}</td>
                  <td className="font-mono text-xs tabular-nums">{d.page_count}</td>
                  <td className="font-mono text-xs tabular-nums">{(d.size_bytes / 1024).toFixed(1)} KB</td>
                  <td className="font-mono text-[11px] text-slate-700" title={d.sha256}>
                    {d.sha256.slice(0, 16)}…{d.sha256.slice(-8)}
                  </td>
                  <td className="text-xs">
                    {d.extraction_status === 'COMPLETED' ? (
                      <span className="inline-flex items-center gap-1 text-emerald-700 font-semibold">
                        <CheckCircle className="w-3.5 h-3.5" /> COMPLETED
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-amber-800 font-semibold">
                        <AlertCircle className="w-3.5 h-3.5" /> {d.extraction_status}
                      </span>
                    )}
                    {d.extraction_error && <div className="text-[11px] text-red-700 mt-0.5">{d.extraction_error}</div>}
                  </td>
                  <td className="text-xs text-slate-600">{d.uploaded_by}</td>
                </tr>
              ))}
              {manifest.length === 0 && (
                <tr>
                  <td colSpan={9} className="text-center text-xs text-slate-500 py-6">
                    No documents uploaded for this revision yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
