export type Client = { id: string; name: string; revision: number }
export type Member = { id: string; name: string; email: string; role: string; clients: string[] }
export type User = Omit<Member, 'clients'> & { practice: string; clients: Client[] }
export type Doc = {
  id: string
  name: string
  size: number
  created: number
  status: string
  pages: number
  warnings: number
  kind: string
  error?: string
  stage: string
  attempts: number
}
export type Source = { document_id: string; page: number; anchor: string; box: number[] }
export type Citation = Source & { name: string; section: string; context: string }
export type Message = {
  question: string
  answer: string
  cache: string
  document_id?: string
  citations: Citation[]
  revision: number
}
export type Extraction = {
  fields: Record<string, { value: string; source: Source }>
  items: {
    description: string
    quantity: string | null
    unit: string | null
    amount: string | null
    unit_price: string | null
    source: Source
  }[]
  pages: {
    method: string
    lines: { text: string; confidence: number; box: number[]; ink?: boolean }[]
  }[]
  warnings: { message: string; source: Source; code: string }[]
  adjustments: { type: string; value: string; source: Source }[]
  tables: { header: string[]; source: Source; rows: { cells: string[]; source: Source }[] }[]
  reconciliation: { row_sum: string; difference: string | null; expected: string; source: Source } | null
}
export const base = (id: string) => '/api/clients/' + id
export async function api<T>(
  url: string,
  body?: unknown,
  method = body === undefined ? 'GET' : 'POST',
): Promise<T> {
  const file = body instanceof File
  const res = await fetch(url, {
    method,
    headers: { 'X-Desk': '1', 'Content-Type': file ? 'application/octet-stream' : 'application/json' },
    body: file ? body : JSON.stringify(body),
  })
  const result = await res.json().catch(() => ({ detail: 'An unexpected response was received.' }))
  if (!res.ok) {
    if (res.status === 404 && url.startsWith('/api/clients/'))
      window.dispatchEvent(new Event('desk-access-change'))
    if (res.status === 401 && !['/api/login', '/api/me'].includes(url))
      window.dispatchEvent(new Event('expired'))
    throw new Error(result.detail || 'Please try again.')
  }
  return result
}
export const initials = (s: string) =>
  s
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()
export const size = (n: number) =>
  n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.ceil(n / 1024) + ' KB'
