import { createRoot } from 'react-dom/client'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  Building2,
  ChevronRight,
  UploadCloud,
  Plus,
  LogOut,
  Users,
  Folder,
  FileText,
  Search,
  MessageSquareText,
  Menu,
  ArrowUpFromLine,
  RotateCw,
  X,
  TriangleAlert,
  Check,
  SlidersHorizontal,
  LoaderCircle,
  FileUp,
  ChevronDown,
} from 'lucide-react'
import '@fontsource-variable/inter'
import './style.css'
import { api, base, initials, size, type User, type Doc, type Client, type Source } from './api'
import Auth from './auth'
import { Brand, Loading, ErrorBox, Modal, FileIcon } from './shared'
import Inspector from './inspector'
import { Team } from './team'
import Chat from './chat'

function Workspace({ client, user, menu }: { client: Client; user: User; menu: () => void }) {
  const [docs, setDocs] = useState<Doc[]>([]),
    [revision, setRevision] = useState(client.revision)
  const [loading, setLoading] = useState(true),
    [error, setError] = useState(''),
    [notice, setNotice] = useState('')
  const [chat, setChat] = useState(false),
    [filter, setFilter] = useState(''),
    [search, setSearch] = useState('')
  const [view, setView] = useState<{ doc: Doc; source?: Source }>(),
    [drag, setDrag] = useState(false),
    [sending, setSending] = useState(false)
  const chooser = useRef<HTMLInputElement>(null),
    seq = useRef(0),
    cid = client.id
  const url = base(cid) + '/documents'
  const refresh = useCallback(async () => {
    const n = ++seq.current
    try {
      const data = await api<{ documents: Doc[]; revision: number }>(url)
      if (n === seq.current) {
        setDocs(data.documents)
        setRevision(data.revision)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [url])
  const active = docs.some((d) => ['queued', 'processing'].includes(d.status))
  useEffect(() => {
    void refresh()
    const timer = setInterval(refresh, active ? 1700 : 12000)
    return () => clearInterval(timer)
  }, [active, refresh])
  async function upload(files: File[]) {
    if (!files.length || sending) return
    setError('')
    setSending(true)
    setChat(false)
    setFilter('')
    setSearch('')
    let added = 0,
      duplicates = 0
    const errors = []
    for (const f of files) {
      setNotice('Uploading ' + (added + duplicates + errors.length + 1) + ' of ' + files.length + '…')
      try {
        if (f.size > 15 * 1024 * 1024) throw Error('File exceeds 15 MiB.')
        const result = await api<{ duplicate: boolean }>(url + '?name=' + encodeURIComponent(f.name), f)
        if (result.duplicate) duplicates++
        else added++
      } catch (e) {
        errors.push(f.name + ' — ' + (e as Error).message)
      }
      await refresh()
    }
    setNotice(
      [added ? added + ' queued' : '', duplicates ? duplicates + ' already uploaded' : '']
        .filter(Boolean)
        .join(' · '),
    )
    setError(errors.join('\n'))
    setSending(false)
  }
  async function retry(doc: Doc) {
    try {
      await api(url + '/' + doc.id + '/retry', {})
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const visible = docs.filter(
    (d) =>
      (!filter || d.status === filter || (filter === 'review' && d.warnings > 0)) &&
      d.name.toLowerCase().includes(search.toLowerCase()),
  )
  const ready = docs.filter((d) => d.status === 'ready').length
  return (
    <main className="workspace">
      <div className="topbar">
        <button aria-label="Open navigation" className="icon mobile" onClick={menu}>
          <Menu />
        </button>
        <div className="crumb">
          <Building2 />
          {user.practice}
          <ChevronRight />
          <span>{client.name}</span>
        </div>
        <button className="primary" disabled={sending} onClick={() => chooser.current?.click()}>
          <ArrowUpFromLine />
          Upload files
        </button>
        <input
          ref={chooser}
          type="file"
          hidden
          multiple
          accept=".pdf,.png,.jpg,.jpeg"
          onChange={(e) => {
            void upload(Array.from(e.target.files || []))
            e.target.value = ''
          }}
        />
      </div>
      <div className={'content' + (chat ? ' chatting' : '')}>
        <div className="heading">
          <div>
            <h1>{client.name}</h1>
            <p>
              {ready} ready · {docs.length} document{docs.length === 1 ? '' : 's'}
              {active ? ' · Processing uploads' : ''}
            </p>
          </div>
          <div className="segmented">
            <button className={!chat ? 'selected' : ''} onClick={() => setChat(false)}>
              <FileText />
              Documents
            </button>
            <button className={chat ? 'selected' : ''} onClick={() => setChat(true)}>
              <MessageSquareText />
              Ask Desk
            </button>
          </div>
        </div>
        {(notice || error) && (
          <div className="alerts" aria-live="polite">
            {notice && (
              <div className="notice">
                {sending ? <LoaderCircle className="spin" /> : <Check />}
                {notice}
              </div>
            )}
            <ErrorBox text={error} />
            {!sending && (
              <button
                aria-label="Dismiss"
                className="icon"
                onClick={() => {
                  setNotice('')
                  setError('')
                }}
              >
                <X />
              </button>
            )}
          </div>
        )}
        {chat ? (
          <Chat
            cid={cid}
            docs={docs}
            revision={revision}
            refresh={refresh}
            open={(doc, source) => setView({ doc, source })}
          />
        ) : (
          <>
            <button
              disabled={sending}
              className={'drop' + (drag ? ' drag' : '')}
              onDragOver={(e) => {
                e.preventDefault()
                setDrag(true)
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDrag(false)
                void upload(Array.from(e.dataTransfer.files))
              }}
              onClick={() => chooser.current?.click()}
            >
              <span className="upload-art">
                <FileUp strokeWidth={1.65} />
              </span>
              <span>
                <strong>
                  Drop documents here or <u>browse files</u>
                </strong>
                <small>15 MiB per file · 50 PDFs plus 50 PNG or JPEG images per client</small>
              </span>
            </button>
            <div className="tools">
              <h2>
                Documents <span>{visible.length}</span>
              </h2>
              <div className="with-icon">
                <Search />
                <input
                  aria-label="Search files"
                  value={search}
                  placeholder="Find a file…"
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <div className="with-icon">
                <SlidersHorizontal />
                <select
                  aria-label="Filter status"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                >
                  <option value="">All statuses</option>
                  {['ready', 'review', 'queued', 'processing', 'failed'].map((s) => (
                    <option key={s} value={s}>
                      {s[0].toUpperCase() + s.slice(1)}
                    </option>
                  ))}
                </select>
                <ChevronDown />
              </div>
            </div>
            <div className="library">
              {loading ? (
                <Loading />
              ) : !visible.length ? (
                <div className="empty">
                  <Folder />
                  <h3>{docs.length ? 'No matching files' : 'Your document library is empty'}</h3>
                  <p>
                    {docs.length
                      ? 'Try a different name or status.'
                      : 'Upload a document to start reviewing it.'}
                  </p>
                </div>
              ) : (
                <>
                  <div className="docrow labels">
                    <span>File name</span>
                    <span>Type</span>
                    <span>Uploaded</span>
                    <span>Status</span>
                    <span />
                  </div>
                  {visible.map((d) => (
                    <div key={d.id} className={'docrow ' + d.status}>
                      <div className="filename">
                        <FileIcon name={d.name} />
                        <div>
                          <button disabled={d.status !== 'ready'} onClick={() => setView({ doc: d })}>
                            {d.name}
                          </button>
                          <small>
                            {size(d.size)}
                            {d.pages ? ' · ' + d.pages + (d.pages === 1 ? ' page' : ' pages') : ''}
                          </small>
                        </div>
                      </div>
                      <span className="kind">{d.kind || '—'}</span>
                      <span className="date">
                        {new Date(d.created * 1000).toLocaleDateString('en-GB', {
                          day: 'numeric',
                          month: 'short',
                          year: 'numeric',
                        })}
                      </span>
                      <div>
                        <span className="status">
                          {d.status === 'processing' ? (
                            <LoaderCircle className="spin" size={12} />
                          ) : (
                            <i />
                          )}
                          {d.status === 'processing' && d.stage === 'indexing' ? 'indexing' : d.status}
                        </span>
                        {!!d.warnings && d.status === 'ready' && user.role !== 'client' && (
                          <small className="review-label">
                            <TriangleAlert size={12} />
                            {d.warnings} to review
                          </small>
                        )}
                      </div>
                      {d.status === 'ready' ? (
                        <ChevronRight className="go" />
                      ) : d.status === 'failed' && d.attempts < 3 && user.role !== 'client' ? (
                        <button
                          className="icon"
                          aria-label="Retry"
                          title="Retry"
                          onClick={() => retry(d)}
                        >
                          <RotateCw />
                        </button>
                      ) : null}
                      {d.status === 'failed' && (
                        <div className="failure">
                          {d.stage} failed · {d.error} (Attempt {d.attempts}/3)
                        </div>
                      )}
                    </div>
                  ))}
                </>
              )}
            </div>
          </>
        )}
      </div>
      {view && (
        <Inspector
          cid={cid}
          {...view}
          limited={user.role === 'client'}
          close={() => setView(undefined)}
        />
      )}
    </main>
  )
}

function App() {
  const [user, setUser] = useState<User | null>(),
    [cid, setCid] = useState(''),
    [error, setError] = useState('')
  const [modal, setModal] = useState(''),
    [menu, setMenu] = useState(false)
  const load = useCallback(async () => {
    try {
      const u = await api<User>('/api/me')
      setUser(u)
      setCid((prev) => u.clients.find((c) => c.id === prev)?.id || u.clients[0]?.id || '')
    } catch {
      setUser(null)
      setCid('')
    }
  }, [])
  useEffect(() => {
    function expire() {
      setUser(null)
      setCid('')
      setModal('')
      setMenu(false)
      setError('')
    }
    void load()
    window.addEventListener('expired', expire)
    window.addEventListener('desk-access-change', load)
    return () => {
      window.removeEventListener('expired', expire)
      window.removeEventListener('desk-access-change', load)
    }
  }, [load])
  useEffect(() => {
    if (!user) return
    window.addEventListener('focus', load)
    const id = window.setInterval(load, 15000)
    return () => {
      window.removeEventListener('focus', load)
      window.clearInterval(id)
    }
  }, [load, user?.id])
  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    try {
      const result = await api<{ id: string }>(
        '/api/clients',
        Object.fromEntries(new FormData(e.currentTarget)),
      )
      await load()
      setCid(result.id)
      setModal('')
      setMenu(false)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  if (user === undefined) return <Loading />
  if (!user) return <Auth done={load} />
  const admin = ['owner', 'admin'].includes(user.role),
    client = user.clients.find((c) => c.id === cid)
  function create() {
    setError('')
    setModal('add')
    setMenu(false)
  }
  return (
    <div className="app">
      {menu && <button aria-label="Close navigation" className="shade" onClick={() => setMenu(false)} />}
      <aside className={'sidebar' + (menu ? ' open' : '')}>
        <Brand />
        <div className="practice">
          <Building2 />
          <div>
            <b>{user.practice}</b>
            <small>Practice</small>
          </div>
        </div>
        <h4>Client workspaces</h4>
        <nav>
          {user.clients.map((c, i) => (
            <button
              key={c.id}
              className={cid === c.id ? 'current' : ''}
              onClick={() => {
                setCid(c.id)
                setMenu(false)
              }}
            >
              <span className={'avatar color' + (i % 4)}>{initials(c.name)}</span>
              {c.name}
            </button>
          ))}
          {admin && (
            <button onClick={create} className="new">
              <Plus />
              Add client
            </button>
          )}
        </nav>
        {admin && (
          <button
            className="team"
            onClick={() => {
              setModal('team')
              setMenu(false)
            }}
          >
            <Users />
            Practice team
          </button>
        )}
        <div className="account">
          <span className="avatar">{initials(user.name)}</span>
          <div>
            <b>{user.name}</b>
            <small>{user.role}</small>
          </div>
          <button
            className="icon"
            aria-label="Sign out"
            title="Sign out"
            onClick={async () => {
              await api('/api/logout', {})
              window.dispatchEvent(new Event('expired'))
            }}
          >
            <LogOut />
          </button>
        </div>
      </aside>
      {client ? (
        <Workspace key={user.id + client.id} client={client} user={user} menu={() => setMenu(true)} />
      ) : (
        <main className="workspace">
          <div className="topbar">
            <button className="icon mobile" onClick={() => setMenu(true)} aria-label="Open navigation">
              <Menu />
            </button>
            {user.practice}
          </div>
          <div className="welcome">
            <span className="round">
              <UploadCloud />
            </span>
            <h1>{admin ? 'Add your first client' : 'No assigned workspaces'}</h1>
            <p>
              {admin
                ? 'Each client gets a separate document library and chat history.'
                : 'Your administrator can assign a client workspace to you.'}
            </p>
            {admin && (
              <button className="primary" onClick={create}>
                <Plus />
                Add client
              </button>
            )}
          </div>
        </main>
      )}
      {modal === 'add' && (
        <Modal title="New client workspace" close={() => setModal('')}>
          <form className="padding" onSubmit={add}>
            <label>
              Client name
              <input required autoFocus name="name" maxLength={90} placeholder="Company or individual" />
            </label>
            <ErrorBox text={error} />
            <div className="actions">
              <button className="outline" type="button" onClick={() => setModal('')}>
                Cancel
              </button>
              <button className="primary">Create workspace</button>
            </div>
          </form>
        </Modal>
      )}
      {modal === 'team' && <Team user={user} close={() => setModal('')} />}
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
