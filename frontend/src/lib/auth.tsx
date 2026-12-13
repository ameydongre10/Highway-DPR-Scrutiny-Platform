import React, { createContext, useContext, useEffect, useState } from 'react'
import { api, clearStoredTokens, getStoredTokens, setStoredTokens } from './api'

export interface UserProfile {
  id: string
  username: string
  email: string
  full_name: string
  role: 'ADMIN' | 'LEAD_ENGINEER' | 'REVIEWER' | 'CONSULTANT' | 'VIEWER'
  is_active: boolean
}

export interface ProjectSummary {
  id: string
  project_code: string
  name: string
  nh_number: string
  state: string
  road_configuration: string
  terrain_type: string
  design_speed_kmph: number
  rule_pack_id: string
  start_chainage_m: number
  end_chainage_m: number
  is_synthetic_benchmark: boolean
}

export interface RevisionSummary {
  id: string
  project_id: string
  revision_label: string
  revision_number: number
  notes: string
  gate1_status: string
  gate2_status: string
  gate2_remarks?: string
}

interface WorkbenchContextValue {
  user: UserProfile | null
  loadingAuth: boolean
  login: (username: string, password: string) => Promise<void>
  register: (payload: { username: string; email: string; full_name: string; password: string }) => Promise<void>
  loginViewerSandbox: () => Promise<void>
  logout: () => Promise<void>
  projects: ProjectSummary[]
  activeProjectId: string
  setActiveProjectId: (id: string) => void
  revisions: RevisionSummary[]
  activeRevisionId: string
  setActiveRevisionId: (id: string) => void
  refreshProjects: () => Promise<void>
  refreshRevisions: (projectId?: string) => Promise<void>
}

const WorkbenchContext = createContext<WorkbenchContextValue | null>(null)

export function WorkbenchProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null)
  const [loadingAuth, setLoadingAuth] = useState(true)
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [activeProjectId, setActiveProjectId] = useState<string>('')
  const [revisions, setRevisions] = useState<RevisionSummary[]>([])
  const [activeRevisionId, setActiveRevisionId] = useState<string>('')

  const loadProjects = async () => {
    const res = await api.get<ProjectSummary[]>('/projects')
    setProjects(res.data)
    if (res.data.length > 0) {
      setActiveProjectId((prev) => (prev && res.data.some((p) => p.id === prev) ? prev : res.data[0].id))
    }
  }

  const loadRevisions = async (projId?: string) => {
    const targetId = projId || activeProjectId
    if (!targetId) return
    const res = await api.get<RevisionSummary[]>(`/projects/${targetId}/revisions`)
    setRevisions(res.data)
    if (res.data.length > 0) {
      setActiveRevisionId((prev) => (prev && res.data.some((r) => r.id === prev) ? prev : res.data[0].id))
    } else {
      setActiveRevisionId('')
    }
  }

  useEffect(() => {
    const init = async () => {
      const { access } = getStoredTokens()
      if (!access) {
        setLoadingAuth(false)
        return
      }
      try {
        const me = await api.get<UserProfile>('/auth/me')
        setUser(me.data)
        await loadProjects()
      } catch {
        clearStoredTokens()
      } finally {
        setLoadingAuth(false)
      }
    }
    init()
  }, [])

  useEffect(() => {
    if (user && activeProjectId) {
      loadRevisions(activeProjectId)
    }
  }, [user, activeProjectId])

  const login = async (username: string, password: string) => {
    const res = await api.post('/auth/login', { username, password })
    setStoredTokens(res.data.access_token, res.data.refresh_token)
    setUser(res.data.user)
    await loadProjects()
  }

  const register = async (payload: { username: string; email: string; full_name: string; password: string }) => {
    const res = await api.post('/auth/register', payload)
    setStoredTokens(res.data.access_token, res.data.refresh_token)
    setUser(res.data.user)
    await loadProjects()
  }

  const loginViewerSandbox = async () => {
    const res = await api.post('/auth/viewer-sandbox')
    setStoredTokens(res.data.access_token, res.data.refresh_token)
    setUser(res.data.user)
    await loadProjects()
  }

  const logout = async () => {
    const { refresh } = getStoredTokens()
    try {
      if (refresh) await api.post('/auth/logout', { refresh_token: refresh })
    } catch {
      // ignore logout transport errors
    }
    clearStoredTokens()
    setUser(null)
    setProjects([])
    setRevisions([])
    setActiveProjectId('')
    setActiveRevisionId('')
  }

  return (
    <WorkbenchContext.Provider
      value={{
        user,
        loadingAuth,
        login,
        register,
        loginViewerSandbox,
        logout,
        projects,
        activeProjectId,
        setActiveProjectId,
        revisions,
        activeRevisionId,
        setActiveRevisionId,
        refreshProjects: loadProjects,
        refreshRevisions: loadRevisions,
      }}
    >
      {children}
    </WorkbenchContext.Provider>
  )
}

export function useWorkbench() {
  const ctx = useContext(WorkbenchContext)
  if (!ctx) throw new Error('useWorkbench must be used within WorkbenchProvider')
  return ctx
}
