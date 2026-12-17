import { useEffect, useState, type FormEvent } from 'react'
import { Copy, Check, UserPlus } from 'lucide-react'
import { api, initials, type Member, type User } from './api'
import { ErrorBox, Modal } from './shared'

export function Team({ user, close }: { user: User; close: () => void }) {
  const [people, setPeople] = useState<Member[]>([]),
    [edit, setEdit] = useState<Member | null>(null)
  const [role, setRole] = useState('accountant'),
    [error, setError] = useState(''),
    [link, setLink] = useState('')
  const [adding, setAdding] = useState(false),
    [copied, setCopied] = useState(false)
  async function refresh() {
    try {
      setPeople(await api('/api/team'))
    } catch (e) {
      setError((e as Error).message)
    }
  }
  useEffect(() => {
    void refresh()
  }, [])
  function reset() {
    setAdding(false)
    setEdit(null)
    setError('')
    setLink('')
    setRole('accountant')
    setCopied(false)
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setError('')
    const data = new FormData(e.currentTarget),
      clients = data.getAll('clients')
    try {
      if (edit) {
        await api('/api/team/' + edit.id, { clients }, 'PUT')
        reset()
        await refresh()
      } else {
        const res = await api<{ invitation: string }>('/api/invites', {
          email: data.get('email'),
          role,
          clients,
        })
        setLink(location.origin + '/#join=' + res.invitation)
      }
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Modal
      close={close}
      title={edit ? 'Assign workspaces' : adding ? 'Invite a member' : 'Practice team'}
    >
      <div className="padding">
        {link ? (
          <>
            <p>Share this single-use link privately with the invited person. It expires in 48 hours.</p>
            <input readOnly value={link} onFocus={(e) => e.target.select()} />
            <div className="actions">
              <button className="outline" onClick={reset}>
                Done
              </button>
              <button
                className="primary"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(link)
                    setCopied(true)
                  } catch {
                    setError('Select and copy the link above.')
                  }
                }}
              >
                {copied ? <Check /> : <Copy />}
                {copied ? 'Copied' : 'Copy link'}
              </button>
            </div>
          </>
        ) : adding || edit ? (
          <form onSubmit={submit}>
            {edit ? (
              <p>
                {edit.name} · {role}
              </p>
            ) : (
              <>
                <label>
                  Email address
                  <input name="email" type="email" required placeholder="colleague@practice.com" />
                </label>
                <label>
                  Role
                  <select value={role} onChange={(e) => setRole(e.target.value)}>
                    <option value="accountant">Accountant</option>
                    <option value="client">Client user</option>
                    <option value="admin">Administrator</option>
                  </select>
                </label>
              </>
            )}
            {role === 'admin' ? (
              <p>Administrators have access to all clients and can manage the team.</p>
            ) : (
              <fieldset key={role}>
                <legend>Client workspaces</legend>
                {user.clients.map((c) => (
                  <label className="check" key={c.id}>
                    <input
                      type={role === 'client' ? 'radio' : 'checkbox'}
                      name="clients"
                      defaultChecked={edit?.clients.includes(c.id)}
                      required={role === 'client'}
                      value={c.id}
                    />
                    {c.name}
                  </label>
                ))}
                {!user.clients.length && <p>No clients yet.</p>}
              </fieldset>
            )}
            <div className="actions">
              <button type="button" className="outline" onClick={reset}>
                Cancel
              </button>
              <button className="primary">{edit ? 'Save access' : 'Create invitation'}</button>
            </div>
          </form>
        ) : (
          <>
            {people.map((m) => (
              <div className="person" key={m.id}>
                <span className="avatar">{initials(m.name)}</span>
                <div>
                  <b>{m.name}</b>
                  <small>
                    {m.email} · {m.role}
                  </small>
                </div>
                {['accountant', 'client'].includes(m.role) && (
                  <button
                    className="link"
                    onClick={() => {
                      setEdit(m)
                      setRole(m.role)
                    }}
                  >
                    Assign
                  </button>
                )}
              </div>
            ))}
            <div className="actions">
              <button className="primary" onClick={() => setAdding(true)}>
                <UserPlus />
                Invite member
              </button>
            </div>
          </>
        )}
        <ErrorBox text={error} />
      </div>
    </Modal>
  )
}
