import React, { useEffect, useState } from 'react'
import { api } from '../lib/api'

export function SystemSettingsPage() {
  const [settings, setSettings] = useState<any>(null)

  useEffect(() => {
    api.get('/admin/settings').then((res) => setSettings(res.data))
  }, [])

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">System Settings & Infrastructure Posture</h1>

      {!settings ? (
        <div className="bg-white border border-slate-300 p-4 text-xs">Loading system configuration...</div>
      ) : (
        <div className="bg-white border border-slate-300 overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Configuration Parameter</th>
                <th>Active Value</th>
                <th>Governance Requirement</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="font-semibold text-xs">Deployment Environment</td>
                <td className="font-mono text-xs">{settings.app_env}</td>
                <td className="text-xs text-slate-600">Environment-driven configuration; demo credentials disabled in production</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Database Dialect</td>
                <td className="font-mono text-xs">{settings.database_dialect}</td>
                <td className="text-xs text-slate-600">PostgreSQL 16 in Docker/Prod; SQLite WAL in local Windows dev</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Object Blob Storage</td>
                <td className="font-mono text-xs">{settings.storage_backend}</td>
                <td className="text-xs text-slate-600">SHA-256 content-addressed MinIO/S3 or local immutable store</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Task Worker Mode</td>
                <td className="font-mono text-xs">{settings.celery_eager_mode ? 'LOCAL_BACKGROUND_EAGER' : 'CELERY_REDIS_DISTRIBUTED'}</td>
                <td className="text-xs text-slate-600">Redis + Celery distributed workers for 500–2,000+ page DPRs</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Air-Gapped Operation</td>
                <td className="font-mono text-xs">{settings.air_gapped_ready ? 'READY (ZERO_EXTERNAL_AI_CALLS)' : 'VISION_ENDPOINT_ACTIVE'}</td>
                <td className="text-xs text-slate-600">Deterministic Python engine operates 100% offline with zero paid APIs</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Max Upload Size</td>
                <td className="font-mono text-xs tabular-nums">{settings.max_upload_size_mb} MB</td>
                <td className="text-xs text-slate-600">Enforced on backend API & Nginx reverse proxy</td>
              </tr>
              <tr>
                <td className="font-semibold text-xs">Public Demo Credentials Exposed</td>
                <td className="font-mono text-xs">{String(settings.demo_credentials_exposed)}</td>
                <td className="text-xs text-slate-600">Must be false in production NHAI deployments</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
