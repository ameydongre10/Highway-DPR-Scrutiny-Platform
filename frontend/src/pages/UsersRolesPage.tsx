import React, { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { useWorkbench } from '../lib/auth'

const ROLES = ['ADMIN', 'LEAD_ENGINEER', 'REVIEWER', 'CONSULTANT', 'VIEWER'] as const

export function UsersRolesPage() {
  const { user } = useWorkbench()
  const [users, setUsers] = useState<any[]>([])
  const [form, setForm] = useState({
    username: '',
    email: '',
    full_name: '',
    role: 'REVIEWER',
    password: '',
  })
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const isAdmin = user?.role === 'ADMIN'

  const loadUsers = () => {
    if (!isAdmin) return
    api.get('/admin/users').then((res) => setUsers(res.data || []))
  }

  useEffect(() => {
    loadUsers()
  }, [isAdmin])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setMsg('')
    setErr('')
    try {
      await api.post('/admin/users', form)
      setMsg(`Created user ${form.username} (${form.role}).`)
      setForm({ username: '', email: '', full_name: '', role: 'REVIEWER', password: '' })
      loadUsers()
    } catch (e: any) {
      setErr(e?.response?.data?.detail || 'User creation failed.')
    }
  }

  const toggleActive = async (u: any) => {
    setMsg('')
    await api.patch(`/admin/users/${u.id}`, { is_active: !u.is_active })
    setMsg(`Updated status for ${u.username}.`)
    loadUsers()
  }

  const changeRole = async (u: any, newRole: string) => {
    setMsg('')
    await api.patch(`/admin/users/${u.id}`, { role: newRole })
    setMsg(`Updated role for ${u.username} to ${newRole}.`)
    loadUsers()
  }

  if (!isAdmin) {
    return (
      <div className="bg-white border border-slate-300 p-6 text-xs text-slate-700">
        <h1 className="text-base font-bold text-nhai-navy mb-2">User & Role Management</h1>
        <p>
          Access restricted by backend RBAC. Your active role is <code className="font-mono font-semibold">{user?.role}</code>; only <code className="font-mono font-semibold">ADMIN</code> officers may manage accounts.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-bold text-nhai-navy">User & Role Management (RBAC)</h1>
      {msg && <div className="p-2.5 text-xs bg-emerald-50 border border-emerald-300 text-emerald-800">{msg}</div>}
      {err && <div className="p-2.5 text-xs bg-red-50 border border-red-300 text-red-800">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 bg-white border border-slate-300 overflow-x-auto">
          <table className="nhai-table">
            <thead>
              <tr>
                <th>Username</th>
                <th>Officer Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="font-mono text-xs font-semibold">{u.username}</td>
                  <td className="text-xs">{u.full_name}</td>
                  <td className="text-xs font-mono">{u.email}</td>
                  <td>
                    <select
                      value={u.role}
                      onChange={(e) => changeRole(u, e.target.value)}
                      className="px-2 py-1 text-xs font-mono border border-slate-300 bg-white rounded-sm"
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>{r}</option>
                      ))}
                    </select>
                  </td>
                  <td className="font-mono text-xs">{u.is_active ? 'ACTIVE' : 'DISABLED'}</td>
                  <td>
                    <button
                      onClick={() => toggleActive(u)}
                      className="px-2 py-1 text-xs border border-slate-300 bg-white hover:bg-slate-100 rounded-sm"
                    >
                      {u.is_active ? 'Disable' : 'Activate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="lg:col-span-4 bg-white border border-slate-300 p-4">
          <h2 className="text-xs font-bold text-slate-900 mb-3">Provision Authorized Officer</h2>
          <form onSubmit={handleCreate} className="space-y-2.5 text-xs">
            <input
              required
              value={form.username}
              onChange={(e) => setForm({ ...form, username: e.target.value })}
              placeholder="Username"
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono"
            />
            <input
              required
              type="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              placeholder="Official email"
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
            />
            <input
              required
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              placeholder="Full name & designation"
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
            />
            <select
              value={form.role}
              onChange={(e) => setForm({ ...form, role: e.target.value })}
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm font-mono bg-white"
            >
              {ROLES.map((r) => (
                <option key={r} value={r}>{r}</option>
              ))}
            </select>
            <input
              required
              minLength={8}
              type="password"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              placeholder="Password (min 8 chars)"
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-sm"
            />
            <button type="submit" className="w-full py-2 bg-nhai-navy text-white font-semibold rounded-sm">
              Create Officer Account
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}
