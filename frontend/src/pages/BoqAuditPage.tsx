import React, { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Download } from 'lucide-react'
import { api, formatINR } from '../lib/api'
import { useWorkbench } from '../lib/auth'

export function BoqAuditPage() {
  const { activeRevisionId } = useWorkbench()
  const [data, setData] = useState<any>(null)
  const [category, setCategory] = useState('')
  const [search, setSearch] = useState('')

  useEffect(() => {
    if (!activeRevisionId) return
    api
      .get(`/scrutiny/boq/${activeRevisionId}`, {
        params: {
          category: category || undefined,
          search: search || undefined,
        },
      })
      .then((res) => setData(res.data))
  }, [activeRevisionId, category, search])

  const downloadBoqExcel = async () => {
    if (!activeRevisionId) return
    const res = await api.get(`/reports/export/${activeRevisionId}/boq_audit_xlsx`, { responseType: 'blob' })
    const url = URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `BOQ_Audit_Workbook.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  }

  if (!data) {
    return <div className="bg-white border border-slate-300 p-6 text-sm text-slate-600">Loading BOQ financial audit...</div>
  }

  const s = data.summary

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-nhai-navy">BOQ & Cost Intelligence Audit</h1>
          <p className="text-xs text-slate-600">
            Exact Decimal verification (Qty × Rate = Amount), TF-IDF duplicate screening, MoRTH SoR comparison, and stratified MAD outliers (N &ge; 8, k = 3.5).
          </p>
        </div>
        <button
          onClick={downloadBoqExcel}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold bg-nhai-navy text-white rounded-sm hover:bg-blue-900"
        >
          <Download className="w-3.5 h-3.5" />
          <span>Export BOQ Audit Workbook (.xlsx)</span>
        </button>
      </div>

      {/* Financial Metrics Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 border border-slate-300 bg-white divide-y lg:divide-y-0 lg:divide-x divide-slate-300">
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Stated vs Verified BOQ</div>
          <div className="text-base font-bold tabular-nums mt-1">{formatINR(s.stated_boq_total_inr)}</div>
          <div className="text-[11px] text-emerald-800 font-mono tabular-nums">Verified: {formatINR(s.verified_boq_total_inr)}</div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Confirmed Arithmetic & Duplicate Exposure</div>
          <div className="text-base font-bold tabular-nums mt-1 text-red-700">
            {formatINR(s.arithmetic_variance_inr + s.duplicate_billing_exposure_inr)}
          </div>
          <div className="text-[11px] text-slate-600 font-mono tabular-nums">
            Arith: {formatINR(s.arithmetic_variance_inr)} | Dup: {formatINR(s.duplicate_billing_exposure_inr)}
          </div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Potential SoR & MAD Anomalies</div>
          <div className="text-base font-bold tabular-nums mt-1 text-amber-700">
            {formatINR(s.sor_deviation_exposure_inr + s.statistical_outlier_exposure_inr)}
          </div>
          <div className="text-[11px] text-slate-600 font-mono tabular-nums">
            SoR: {formatINR(s.sor_deviation_exposure_inr)} | MAD: {formatINR(s.statistical_outlier_exposure_inr)}
          </div>
        </div>
        <div className="p-3.5">
          <div className="text-xs font-semibold text-slate-600">Unverified / Formula-Error / Lump-Sum</div>
          <div className="text-base font-bold tabular-nums mt-1 text-slate-900">{formatINR(s.unverified_items_total_inr)}</div>
          <div className="text-[11px] text-slate-500 font-mono tabular-nums">{s.total_items} audited line items</div>
        </div>
      </div>

      {/* Cost Leakage Waterfall & Category Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white border border-slate-300 p-4">
          <h2 className="text-sm font-bold text-slate-900 mb-3">Cost Leakage & Exposure Waterfall (INR)</h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.waterfall}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="stage" tick={{ fontSize: 10, fill: '#334155' }} />
                <YAxis tick={{ fontSize: 10, fill: '#334155' }} />
                <Tooltip formatter={(v: any) => formatINR(v)} />
                <Bar dataKey="amount">
                  {data.waterfall.map((w: any, idx: number) => (
                    <Cell
                      key={idx}
                      fill={
                        w.type === 'CONFIRMED_EXPOSURE'
                          ? '#B91C1C'
                          : w.type === 'POTENTIAL_ANOMALY'
                          ? '#D97706'
                          : w.type === 'TOTAL'
                          ? '#15803D'
                          : '#0F2942'
                      }
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="lg:col-span-5 bg-white border border-slate-300 p-4 overflow-x-auto">
          <h2 className="text-sm font-bold text-slate-900 mb-3">Category-Wise Breakdown</h2>
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Category</th>
                <th>Items</th>
                <th>Stated</th>
                <th>Verified</th>
              </tr>
            </thead>
            <tbody>
              {data.category_breakdown.map((c: any) => (
                <tr key={c.category}>
                  <td className="font-mono text-xs">{c.category}</td>
                  <td className="font-mono text-xs tabular-nums">{c.count}</td>
                  <td className="font-mono text-xs tabular-nums">{formatINR(c.stated_amount)}</td>
                  <td className="font-mono text-xs tabular-nums">{formatINR(c.verified_amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Item-wise Audit Table */}
      <div className="bg-white border border-slate-300">
        <div className="px-4 py-2.5 border-b border-slate-300 bg-slate-50 flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-bold text-slate-800">Item-Wise Decimal BOQ Audit ({data.items.length})</span>
          <div className="flex items-center gap-2 text-xs">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter item no or description..."
              className="px-2.5 py-1 border border-slate-300 rounded-sm bg-white"
            />
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="px-2 py-1 border border-slate-300 rounded-sm bg-white"
            >
              <option value="">All Categories</option>
              {data.category_breakdown.map((c: any) => (
                <option key={c.category} value={c.category}>
                  {c.category}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Item</th>
                <th>Description</th>
                <th>Unit</th>
                <th>Qty</th>
                <th>Rate</th>
                <th>SoR Ref</th>
                <th>Stated Amt</th>
                <th>Verified Amt</th>
                <th>Audit Flags</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((it: any) => (
                <tr key={it.id} className={Math.abs(it.arithmetic_variance) > 1 || it.formula_error ? 'bg-red-50/40' : ''}>
                  <td className="font-mono text-xs font-semibold">{it.item_no}</td>
                  <td className="text-xs max-w-xs">{it.description}</td>
                  <td className="font-mono text-xs">{it.unit}</td>
                  <td className="font-mono text-xs tabular-nums">{it.stated_quantity}</td>
                  <td className="font-mono text-xs tabular-nums">{formatINR(it.stated_rate)}</td>
                  <td className="font-mono text-xs tabular-nums">
                    {it.sor_code ? `${it.sor_code} (${formatINR(it.sor_reference_rate)})` : '—'}
                  </td>
                  <td className="font-mono text-xs tabular-nums">{formatINR(it.stated_amount)}</td>
                  <td className="font-mono text-xs tabular-nums">{formatINR(it.verified_amount)}</td>
                  <td className="text-xs font-mono space-y-0.5">
                    {it.is_lump_sum && <div className="text-slate-600">LUMP_SUM_EXEMPT</div>}
                    {it.formula_error && <div className="text-red-700 font-bold">{it.formula_error}</div>}
                    {Math.abs(it.arithmetic_variance) > 1 && (
                      <div className="text-red-700 font-bold">VAR {formatINR(it.arithmetic_variance)}</div>
                    )}
                    {it.duplicate_cluster_id && <div className="text-amber-800">{it.duplicate_cluster_id}</div>}
                    {it.is_statistical_outlier && <div className="text-amber-800">MAD Z={it.mad_z_score} (POTENTIAL)</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
