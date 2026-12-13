import React from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { WorkbenchProvider, useWorkbench } from './lib/auth'
import { Layout } from './components/Layout'
import { LoginPage } from './pages/LoginPage'
import { ExecutiveOverviewPage } from './pages/ExecutiveOverviewPage'
import { ProjectsPage } from './pages/ProjectsPage'
import { DocumentIntakePage } from './pages/DocumentIntakePage'
import { ScrutinyEnginePage } from './pages/ScrutinyEnginePage'
import { ScheduleAuditPage } from './pages/ScheduleAuditPage'
import { GisIntelligencePage } from './pages/GisIntelligencePage'
import { DrawingInspectorPage } from './pages/DrawingInspectorPage'
import { BoqAuditPage } from './pages/BoqAuditPage'
import { IrcCompliancePage } from './pages/IrcCompliancePage'
import { FindingsRegisterPage } from './pages/FindingsRegisterPage'
import { EvidenceInspectorPage } from './pages/EvidenceInspectorPage'
import { RevisionManagementPage } from './pages/RevisionManagementPage'
import { AuditTrailPage } from './pages/AuditTrailPage'
import { ReportsExportsPage } from './pages/ReportsExportsPage'
import { UsersRolesPage } from './pages/UsersRolesPage'
import { SystemSettingsPage } from './pages/SystemSettingsPage'

const queryClient = new QueryClient()

function ProtectedApp() {
  const { user, loadingAuth } = useWorkbench()

  if (loadingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-100 text-xs font-mono text-slate-700">
        Verifying NHAI Sentinel session...
      </div>
    )
  }

  if (!user) {
    return <LoginPage />
  }

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<ExecutiveOverviewPage />} />
        <Route path="/projects" element={<ProjectsPage />} />
        <Route path="/intake" element={<DocumentIntakePage />} />
        <Route path="/scrutiny" element={<ScrutinyEnginePage />} />
        <Route path="/schedule-audit" element={<ScheduleAuditPage />} />
        <Route path="/gis" element={<GisIntelligencePage />} />
        <Route path="/drawings" element={<DrawingInspectorPage />} />
        <Route path="/boq-audit" element={<BoqAuditPage />} />
        <Route path="/irc-compliance" element={<IrcCompliancePage />} />
        <Route path="/findings" element={<FindingsRegisterPage />} />
        <Route path="/evidence" element={<EvidenceInspectorPage />} />
        <Route path="/evidence/:findingId" element={<EvidenceInspectorPage />} />
        <Route path="/revisions" element={<RevisionManagementPage />} />
        <Route path="/audit-trail" element={<AuditTrailPage />} />
        <Route path="/reports" element={<ReportsExportsPage />} />
        <Route path="/users" element={<UsersRolesPage />} />
        <Route path="/settings" element={<SystemSettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <WorkbenchProvider>
          <ProtectedApp />
        </WorkbenchProvider>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
