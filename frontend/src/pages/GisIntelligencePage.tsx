import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import L from 'leaflet'
import { api, formatChainage } from '../lib/api'
import { useWorkbench } from '../lib/auth'
import { SeverityBadge } from '../components/StatusBadge'

const TRACK_COLORS: Record<string, string> = {
  MCW: '#0F2942',
  SR_LHS: '#1D4ED8',
  SR_RHS: '#0284C7',
  RAMP: '#7C3AED',
}

export function GisIntelligencePage() {
  const { activeRevisionId } = useWorkbench()
  const navigate = useNavigate()
  const mapContainerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layerGroupRef = useRef<L.LayerGroup | null>(null)

  const [gisData, setGisData] = useState<{ tracks: any[]; structures: any[]; findings: any[] }>({
    tracks: [],
    structures: [],
    findings: [],
  })
  const [visibleLayers, setVisibleLayers] = useState({
    MCW: true,
    SR_LHS: true,
    SR_RHS: true,
    RAMP: true,
    STRUCTURES: true,
    FINDINGS: true,
  })
  const [severityFilter, setSeverityFilter] = useState('ALL')
  const [searchQuery, setSearchQuery] = useState('')

  useEffect(() => {
    if (!activeRevisionId) return
    api.get(`/scrutiny/gis/${activeRevisionId}`).then((res) => setGisData(res.data))
  }, [activeRevisionId])

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return
    const map = L.map(mapContainerRef.current, { center: [21.08, 79.09], zoom: 11 })
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 18,
    }).addTo(map)
    layerGroupRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [])

  const filteredFindings = gisData.findings.filter((f) => {
    if (severityFilter !== 'ALL' && f.severity !== severityFilter) return false
    if (searchQuery) {
      const q = searchQuery.toLowerCase()
      const ch = formatChainage(f.chainage_m).toLowerCase()
      return f.title.toLowerCase().includes(q) || f.finding_code.toLowerCase().includes(q) || ch.includes(q)
    }
    return true
  })

  const filteredStructures = gisData.structures.filter((s) => {
    if (!searchQuery) return true
    const q = searchQuery.toLowerCase()
    return s.canonical_id.toLowerCase().includes(q) || formatChainage(s.chainage_m).toLowerCase().includes(q)
  })

  useEffect(() => {
    const map = mapRef.current
    const group = layerGroupRef.current
    if (!map || !group) return
    group.clearLayers()

    const bounds: L.LatLngExpression[] = []

    gisData.tracks.forEach((tr) => {
      const show = (visibleLayers as any)[tr.track] ?? true
      if (!show || !tr.coords?.length) return
      const latlngs: L.LatLngExpression[] = tr.coords.map((c: number[]) => [c[0], c[1]])
      bounds.push(...latlngs)
      L.polyline(latlngs, {
        color: TRACK_COLORS[tr.track] || '#1D4ED8',
        weight: tr.track === 'MCW' ? 5 : 3,
        dashArray: tr.track === 'MCW' ? undefined : '6 4',
      })
        .bindPopup(`<b>${tr.track}</b><br/>${tr.description}<br/>${formatChainage(tr.start_chainage_m)} – ${formatChainage(tr.end_chainage_m)}`)
        .addTo(group)
    })

    if (visibleLayers.STRUCTURES) {
      filteredStructures.forEach((st) => {
        const pt: L.LatLngExpression = [st.lat, st.lon]
        bounds.push(pt)
        L.circleMarker(pt, {
          radius: 6,
          color: '#0F2942',
          fillColor: '#FFFFFF',
          fillOpacity: 1,
          weight: 2,
        })
          .bindPopup(`<b>${st.canonical_id}</b> (${st.entity_type})<br/>Track: ${st.track}<br/>Ch: ${formatChainage(st.chainage_m)}`)
          .addTo(group)
      })
    }

    if (visibleLayers.FINDINGS) {
      filteredFindings.forEach((f) => {
        const pt: L.LatLngExpression = [f.lat, f.lon]
        bounds.push(pt)
        const fill = f.severity === 'CRITICAL' ? '#B91C1C' : f.severity === 'MAJOR' ? '#D97706' : '#1D4ED8'
        const marker = L.circleMarker(pt, {
          radius: 8,
          color: '#FFFFFF',
          fillColor: fill,
          fillOpacity: 0.95,
          weight: 2,
        })
        marker.bindTooltip(`${f.finding_code}: ${f.title}`)
        marker.on('click', () => navigate(`/evidence/${f.id}`))
        marker.addTo(group)
      })
    }

    if (bounds.length > 0) {
      map.fitBounds(L.latLngBounds(bounds), { padding: [30, 30] })
    }
  }, [gisData, visibleLayers, severityFilter, searchQuery])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-nhai-navy">GIS Corridor Intelligence</h1>
          <p className="text-xs text-slate-600">
            Rendered strictly from parsed KML/KMZ coordinates (zero fabricated locations). Click any finding marker to open Evidence Inspector.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <input
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search structure or chainage (e.g. 14+200)"
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white w-60"
          />
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="px-2.5 py-1.5 border border-slate-300 rounded-sm bg-white"
          >
            <option value="ALL">All Severities</option>
            <option value="CRITICAL">CRITICAL</option>
            <option value="MAJOR">MAJOR</option>
            <option value="MINOR">MINOR</option>
          </select>
        </div>
      </div>

      {/* Layer Controls */}
      <div className="bg-white border border-slate-300 px-4 py-2 flex flex-wrap items-center gap-4 text-xs">
        <span className="font-semibold text-slate-700">Layers:</span>
        {Object.keys(visibleLayers).map((layer) => (
          <label key={layer} className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={(visibleLayers as any)[layer]}
              onChange={(e) => setVisibleLayers({ ...visibleLayers, [layer]: e.target.checked })}
            />
            <span className="font-mono">{layer}</span>
          </label>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 bg-white border border-slate-300">
          <div ref={mapContainerRef} className="h-[460px] w-full z-0" />
        </div>

        <div className="lg:col-span-4 bg-white border border-slate-300 flex flex-col max-h-[460px]">
          <div className="px-3.5 py-2.5 border-b border-slate-300 bg-slate-50 text-xs font-bold text-slate-800">
            Geolocated Findings ({filteredFindings.length}) & Structures ({filteredStructures.length})
          </div>
          <div className="overflow-y-auto divide-y divide-slate-200 flex-1">
            {filteredFindings.map((f) => (
              <div
                key={f.id}
                onClick={() => navigate(`/evidence/${f.id}`)}
                className="p-3 hover:bg-blue-50 cursor-pointer space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-blue-800">{f.finding_code}</span>
                  <SeverityBadge severity={f.severity} />
                </div>
                <div className="text-xs font-medium text-slate-900">{f.title}</div>
                <div className="text-[11px] font-mono text-slate-500 tabular-nums">
                  {f.track} · Ch {formatChainage(f.chainage_m)} · ({f.lat.toFixed(4)}, {f.lon.toFixed(4)})
                </div>
              </div>
            ))}
            {filteredFindings.length === 0 && (
              <div className="p-4 text-xs text-slate-500">No geolocated findings match the active filter.</div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
