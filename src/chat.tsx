import { useState, useEffect, useRef } from 'react'
import { ArrowUp, BookOpen, Layers3, MessageSquareText, ChevronRight, Quote } from 'lucide-react'
import { api, base, type Doc, type Message, type Source } from './api'
import { ErrorBox, Loading } from './shared'

export default function Chat({
  cid,
  docs,
  revision,
  refresh,
  open,
}: {
  cid: string
  docs: Doc[]
  revision: number
  refresh: () => Promise<void>
  open: (d: Doc, s?: Source) => void
}) {
  const [history, setHistory] = useState<Message[]>([]),
    [loading, setLoading] = useState(true)
  const [q, setQ] = useState(''),
    [filter, setFilter] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  const url = base(cid) + '/chat',
    ready = docs.filter((d) => d.status === 'ready')
  useEffect(() => {
    api<Message[]>(url)
      .then(setHistory)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [url])
  useEffect(() => {
    const last = end.current?.parentElement?.querySelector('article:last-of-type')
    if (busy) end.current?.scrollIntoView({ block: 'end' })
    else last?.scrollIntoView({ block: 'start' })
  }, [history, busy])
  async function send(question: string) {
    if (busy || loading || !question.trim() || !ready.length) return
    setBusy(true)
    setError('')
    try {
      const answer = await api<Message>(url, { question, document_id: filter || null })
      if (answer.revision !== revision) await refresh()
      setHistory((s) => [...s, answer])
      setQ('')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const kinds = ready.filter((d) => !filter || d.id === filter).map((d) => d.kind)
  const suggestions = [
    ...(kinds.includes('Invoice') ? ['Who is the supplier?', 'What is the printed invoice total?'] : []),
    ...(kinds.includes('Registration') ? ['Who is the registrant?'] : []),
    ...(kinds.includes('Credit note') ? ['What original invoice does the credit note reference?'] : []),
    ...(kinds.includes('Agreement') || kinds.includes('Notice')
      ? ['What is the claim deadline?', 'When is a claim received?']
      : []),
  ]
  return (
    <div className="chat">
      <div className="scope">
        <Layers3 size={17} />
        <select
          aria-label="Search scope"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          disabled={busy}
        >
          <option value="">All ready documents ({ready.length})</option>
          {ready.map((d) => (
            <option value={d.id} key={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </div>
      <div className="messages">
        {loading ? (
          <Loading />
        ) : !history.length && !busy ? (
          <section className="empty-chat">
            <span className="round">
              <MessageSquareText size={28} />
            </span>
            <h2>Ask your documents</h2>
            <p>
              {ready.length
                ? 'Ask a question to see the answer and the passages that support it.'
                : 'Upload a file first. You can ask questions as soon as it’s ready.'}
            </p>
            {suggestions.map((s) => (
              <button key={s} className="outline" onClick={() => send(s)}>
                {s}
                <ChevronRight size={16} />
              </button>
            ))}
          </section>
        ) : (
          history.map((m, i) => {
            function cite(n: number) {
              const s = m.citations[n]
              const d = ready.find((d) => d.id === s.document_id)
              if (d) open(d, s)
              else setError('This source is unavailable. Refresh the workspace to check access.')
            }
            return (
              <article key={i}>
                <div className="bubble">{m.question}</div>
                <div className="answer-title">
                  <BookOpen />
                  Practice Desk
                  <span>
                    {m.cache === 'hit' ? 'Reused search' : 'Fresh search'} ·{' '}
                    {m.document_id
                      ? docs.find((d) => d.id === m.document_id)?.name
                      : 'All ready documents'}
                  </span>
                </div>
                {m.revision !== revision && (
                  <small>
                    Workspace updated since this answer.{' '}
                    <button
                      className="link"
                      onClick={() => {
                        setFilter(m.document_id || '')
                        setQ(m.question)
                      }}
                    >
                      Ask again
                    </button>
                  </small>
                )}
                <div className="answer">
                  {m.answer.split(/(\[\d+\])/).map((part, j) => {
                    const n = Number(part.slice(1, -1)) - 1
                    return j % 2 && m.citations[n] ? (
                      <button key={j} onClick={() => cite(n)} className="ref">
                        {n + 1}
                      </button>
                    ) : (
                      part
                    )
                  })}
                </div>
                {!!m.citations.length && (
                  <details open={i === history.length - 1}>
                    <summary>
                      {m.citations.length} supporting passage{m.citations.length === 1 ? '' : 's'}
                    </summary>
                    {m.citations.map((s, j) => (
                      <div key={j} className="evidence">
                        <button onClick={() => cite(j)}>
                          <span className="ref">{j + 1}</span>
                          <b>
                            {s.name} · p. {s.page}
                          </b>
                          <ChevronRight size={17} />
                        </button>
                        <small>{s.section}</small>
                        <div>
                          <Quote size={13} /> {s.anchor}
                        </div>
                        {s.context !== s.anchor && (
                          <details>
                            <summary>Surrounding text</summary>
                            <p>{s.context}</p>
                          </details>
                        )}
                      </div>
                    ))}
                  </details>
                )}
              </article>
            )
          })
        )}
        {busy && <Loading />}
        <div ref={end} />
      </div>
      <ErrorBox text={error} />
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          send(q)
        }}
      >
        <input
          aria-label="Question"
          placeholder="Ask about this client’s documents…"
          maxLength={600}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          disabled={busy || !ready.length}
        />
        <button
          aria-label="Send question"
          className="primary"
          disabled={busy || loading || !ready.length || !q.trim()}
        >
          <ArrowUp />
        </button>
      </form>
    </div>
  )
}
