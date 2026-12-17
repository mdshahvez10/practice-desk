import { useState, type FormEvent } from 'react'
import { ArrowRight, ArrowLeft, Mail, LockKeyhole, Eye, EyeOff, Ticket } from 'lucide-react'
import { api } from './api'
import { Brand, ErrorBox } from './shared'

function PaperArt() {
  return (
    <svg className="paper-art" viewBox="0 0 570 450" fill="none" aria-hidden>
      <defs>
        <pattern id="grid" width="21" height="21" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1.15" fill="#a5cbbc" opacity=".38" />
        </pattern>
        <linearGradient id="paper" x1="0" y1="0" x2=".7" y2="1">
          <stop stopColor="#fffef6" />
          <stop offset="1" stopColor="#e5ebda" />
        </linearGradient>
        <linearGradient id="lens" x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#fcffff" stopOpacity=".5" />
          <stop offset="1" stopColor="#a0e6cb" stopOpacity=".25" />
        </linearGradient>
      </defs>
      <rect width="570" height="450" fill="url(#grid)" />
      <circle cx="279" cy="224" r="189" stroke="#92c7ab" opacity=".35" />
      <circle cx="279" cy="224" r="214" stroke="#92c7ab" opacity=".18" />
      <g transform="rotate(-16 260 219)">
        <rect x="113" y="80" width="238" height="305" rx="11" fill="#85bba4" />
        <path
          d="M139 118h99m-99 18h150m-150 18h115m-115 169h159m-159 18h100"
          stroke="#518e76"
          strokeWidth="6"
          strokeLinecap="round"
        />
      </g>
      <g transform="rotate(8 310 210)">
        <path
          d="M195 65h181l46 46v242a10 10 0 0 1-10 10H195a10 10 0 0 1-10-10V75a10 10 0 0 1 10-10"
          fill="#072f27"
          opacity=".55"
        />
        <path
          d="M186 54h181l46 46v242a10 10 0 0 1-10 10H186a10 10 0 0 1-10-10V64a10 10 0 0 1 10-10"
          fill="url(#paper)"
        />
        <path d="M367 54v37a9 9 0 0 0 9 9h37Z" fill="#b5d2c0" />
        <rect x="201" y="83" width="36" height="36" rx="7" fill="#236a57" />
        <path d="M209 106v-7m9 7V91m9 15V96" stroke="#effad9" strokeWidth="4" />
        <path d="M253 94h72m-72 13h45" stroke="#427261" strokeWidth="6" strokeLinecap="round" />
        <path
          d="M201 146h185m-185 36h185m-185 36h185m-185 36h185m-185 36h185"
          stroke="#c2d8cc"
          strokeWidth="1.8"
        />
        {[162, 198, 234, 270, 310].map((y, i) => (
          <g key={y}>
            <rect x={201} y={y} width={i === 4 ? 50 : 88 - i * 11} height="6" rx="3" fill="#8da99c" />
            <rect x="336" y={y} width="49" height="6" rx="3" fill="#568473" />
          </g>
        ))}
        <rect x="198" y="224" width="99" height="26" rx="2" fill="#f6c36e" opacity=".58" />
      </g>
      <g transform="rotate(-6 390 260)">
        <path d="m410 294 74 83" stroke="#082e26" strokeWidth="34" strokeLinecap="round" />
        <path d="m411 293 74 83" stroke="#e6a865" strokeWidth="23" strokeLinecap="round" />
        <circle cx="369" cy="245" r="76" fill="#103c32" />
        <circle cx="368" cy="242" r="69" stroke="#85bd9e" strokeWidth="3" />
        <circle cx="368" cy="242" r="60" fill="#f2f3e5" />
        <path d="M315 231h105m-102 36h96" stroke="#bfd3c8" strokeWidth="2" />
        <rect x="322" y="235" width="88" height="26" rx="3" fill="#ffd393" />
        <path d="M332 248h61m-58-36h44" stroke="#254f44" strokeWidth="8" strokeLinecap="round" />
        <circle cx="368" cy="242" r="60" fill="url(#lens)" />
        <path d="M327 216q10-18 30-20" stroke="white" strokeWidth="6" strokeLinecap="round" />
      </g>
      <path
        d="M95 164v36m-18-18h36m342-96v29m-14-15h28M161 374v24m-12-12h24"
        stroke="#edc17b"
        strokeWidth="3.5"
        strokeLinecap="round"
      />
    </svg>
  )
}

export default function Auth({ done }: { done: () => Promise<void> }) {
  const [mode, setMode] = useState<'login' | 'signup' | 'join'>(
    location.hash.startsWith('#join=') ? 'join' : 'login',
  )
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [show, setShow] = useState(false)
  const login = mode === 'login',
    join = mode === 'join'
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api(login ? '/api/login' : '/api/signup', Object.fromEntries(new FormData(e.currentTarget)))
      history.replaceState({}, '', location.pathname)
      await done()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="auth">
      <section>
        <Brand />
        <form key={mode} onSubmit={submit}>
          {!login && (
            <button
              type="button"
              className="link back"
              onClick={() => {
                setMode('login')
                setError('')
              }}
            >
              <ArrowLeft size={15} /> Sign in
            </button>
          )}
          <h1>{login ? 'Welcome back' : join ? 'Join a practice' : 'Create your practice'}</h1>
          <p>
            {login
              ? 'Sign in to your accounting workspace.'
              : join
                ? 'Use the email and invitation from your administrator.'
                : 'Set up a private workspace for your team and clients.'}
          </p>
          {!login && (
            <>
              <label>
                Your name
                <input required name="name" autoComplete="name" maxLength={90} placeholder="Full name" />
              </label>
              {join ? (
                <label>
                  Invitation code
                  <input
                    required
                    name="invitation"
                    defaultValue={location.hash.slice(6)}
                    placeholder="Paste code"
                  />
                </label>
              ) : (
                <label>
                  Practice name
                  <input
                    required
                    name="practice"
                    autoComplete="organization"
                    maxLength={90}
                    placeholder="Firm or individual practice"
                  />
                </label>
              )}
            </>
          )}
          <label>
            Email address
            <div className="with-icon">
              <Mail />
              <input
                required
                type="email"
                name="email"
                autoComplete="email"
                placeholder="you@practice.com"
              />
            </div>
          </label>
          <label>
            Password
            <div className="with-icon">
              <LockKeyhole />
              <input
                required
                type={show ? 'text' : 'password'}
                minLength={10}
                maxLength={256}
                name="password"
                autoComplete={login ? 'current-password' : 'new-password'}
                placeholder={login ? 'Enter your password' : 'At least 10 characters'}
              />
              <button
                type="button"
                aria-label={show ? 'Hide password' : 'Show password'}
                className="icon"
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff /> : <Eye />}
              </button>
            </div>
          </label>
          <ErrorBox text={error} />
          <button className="primary" disabled={busy}>
            {busy ? 'One moment…' : login ? 'Sign in' : join ? 'Join practice' : 'Create practice'}
            <ArrowRight size={18} />
          </button>
          {login && (
            <div className="auth-options">
              New to Practice Desk?{' '}
              <button
                type="button"
                className="link"
                onClick={() => {
                  setMode('signup')
                  setError('')
                }}
              >
                Create a practice
              </button>
            </div>
          )}
        </form>
        <button
          type="button"
          className="link invite"
          onClick={() => {
            setMode(join ? 'login' : 'join')
            setError('')
          }}
        >
          <Ticket size={17} />
          {join ? 'Return to sign in' : 'Have an invitation? Join a practice'}
        </button>
      </section>
      <aside>
        <div>
          <PaperArt />
          <h2>
            Every answer, traced
            <br />
            to the page.
          </h2>
          <p>
            Review client documents, reconcile invoices and
            <br /> verify answers against the original records.
          </p>
        </div>
      </aside>
    </main>
  )
}
