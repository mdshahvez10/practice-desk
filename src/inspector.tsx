import { useState, useEffect, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  TriangleAlert,
  Download,
  ZoomIn,
  ZoomOut,
  FileJson,
  SquareArrowOutUpRight,
} from 'lucide-react'
import { api, base, type Doc, type Extraction, type Source } from './api'
import { Modal, ErrorBox, Loading } from './shared'

type Props = { cid: string; doc: Doc; source?: Source; close: () => void; limited: boolean }
export default function Inspector({ cid, doc, source, close, limited }: Props) {
  const [page, setPage] = useState(source?.page || 1),
    [focus, setFocus] = useState(source)
  const [data, setData] = useState<Extraction>(),
    [error, setError] = useState('')
  const [tab, setTab] = useState('Overview'),
    [zoom, setZoom] = useState(1)
  const target = useRef<HTMLDivElement>(null)
  const url = base(cid) + '/documents/' + doc.id
  useEffect(() => {
    if (!limited)
      api<Extraction>(url + '/extraction')
        .then((x) => {
          setData(x)
          if (!Object.keys(x.fields).length) setTab('Transcription')
        })
        .catch((e) => setError(e.message))
  }, [url, limited])
  function show(s: Source) {
    setPage(s.page)
    setFocus(s)
  }
  function scroll() {
    target.current?.scrollIntoView({ block: 'center', inline: 'nearest' })
  }
  useEffect(scroll, [focus, zoom])
  const box = focus?.box,
    p = data?.pages[page - 1],
    rec = data?.reconciliation
  const tabs = ['Overview', 'Transcription', ...(data?.tables.length ? ['Tables'] : []), 'Review']
  return (
    <Modal title={doc.name} close={close} wide>
      <div className={'inspection' + (limited ? ' limited' : '')}>
        <section className="preview">
          <div className="toolbar">
            <button
              className="icon"
              aria-label="Previous page"
              disabled={page <= 1}
              onClick={() => {
                setFocus(undefined)
                setPage(page - 1)
              }}
            >
              <ArrowLeft />
            </button>
            <span>
              Page {page} of {doc.pages}
            </span>
            <button
              className="icon"
              aria-label="Next page"
              disabled={page >= doc.pages}
              onClick={() => {
                setFocus(undefined)
                setPage(page + 1)
              }}
            >
              <ArrowRight />
            </button>
            <span className="spacer" />
            <button
              className="icon"
              aria-label="Zoom out"
              disabled={zoom === 1}
              onClick={() => setZoom(zoom - 0.25)}
            >
              <ZoomOut />
            </button>
            <button
              className="icon"
              aria-label="Zoom in"
              disabled={zoom === 2.5}
              onClick={() => setZoom(zoom + 0.25)}
            >
              <ZoomIn />
            </button>
            <a
              className="icon"
              aria-label="Open source page"
              title="Open source page in a new tab"
              href={url + '/pages/' + page}
              target="_blank"
              rel="noopener noreferrer"
            >
              <SquareArrowOutUpRight />
            </a>
            <a className="outline" href={url + '/original'}>
              <Download />
              Original
            </a>
          </div>
          {limited && <ErrorBox text={error} />}
          <div className="canvas" key={page}>
            <div style={{ width: zoom * 100 + '%' }}>
              <img
                src={url + '/pages/' + page}
                alt={'Original page ' + page}
                onLoad={scroll}
                onError={() => setError('Page unavailable. Please check your access.')}
              />
              {box && (
                <div
                  ref={target}
                  className="highlight"
                  style={{
                    left: box[0] * 100 + '%',
                    top: box[1] * 100 + '%',
                    width: (box[2] - box[0]) * 100 + '%',
                    height: (box[3] - box[1]) * 100 + '%',
                  }}
                />
              )}
            </div>
          </div>
        </section>
        {!limited && (
          <section className="extracted">
            <div className="toolbar">
              <b>{doc.kind}</b>
              <span className="chip">
                {p?.method === 'ocr' ? 'OCR' : p?.method === 'mixed' ? 'Mixed' : 'Text'}
              </span>
              <span className="spacer" />
              <a href={url + '/extraction?download=true'} className="outline">
                <FileJson />
                Export JSON
              </a>
            </div>
            <div className="tabs">
              {tabs.map((t) => (
                <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
                  {t}
                  {t === 'Review' ? ' (' + doc.warnings + ')' : ''}
                </button>
              ))}
            </div>
            <div className="inspect-body" key={tab + (tab === 'Transcription' ? page : '')}>
              <ErrorBox text={error} />
              {!data && !error && <Loading />}
              {data && tab === 'Overview' && (
                <>
                  {rec?.difference != null && Number(rec.difference) !== 0 && (
                    <button className="warning" onClick={() => setTab('Review')}>
                      <TriangleAlert />
                      Total differs by {rec.difference}. Check the amounts.
                    </button>
                  )}
                  {!Object.keys(data.fields).length && (
                    <p>Use Transcription or Tables to inspect this document.</p>
                  )}
                  {Object.entries(data.fields).map(([k, f]) => (
                    <button className="field" key={k} onClick={() => show(f.source)}>
                      <span>{k.replaceAll('_', ' ').replace('gstin', 'GSTIN')}</span>
                      <b>{f.value}</b>
                      <SquareArrowOutUpRight />
                    </button>
                  ))}
                  {!!data.items.length && (
                    <>
                      <h3>Line items ({data.items.length})</h3>
                      <div className="scroll">
                        <table>
                          <thead>
                            <tr>
                              <th>Item</th>
                              <th>Qty</th>
                              <th>Price</th>
                              <th>Amount</th>
                            </tr>
                          </thead>
                          <tbody>
                            {data.items.map((r, i) => (
                              <tr key={i} onClick={() => show(r.source)}>
                                <td>
                                  <button>{r.description}</button>
                                </td>
                                <td>
                                  {r.quantity ?? '–'} {r.unit}
                                </td>
                                <td>{r.unit_price ?? '–'}</td>
                                <td>{r.amount ?? '–'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                  {rec && (
                    <div className="summary">
                      <b>Row sum {rec.row_sum}</b>
                      {data.adjustments.map((a, i) => (
                        <button key={i} className="link" onClick={() => show(a.source)}>
                          {a.type} {a.value} · p. {a.source.page}
                        </button>
                      ))}
                      <span>With adjustments {rec.expected}</span>
                      <button className="link" onClick={() => show(rec.source)}>
                        Difference {rec.difference ?? 'unavailable'}
                      </button>
                    </div>
                  )}
                </>
              )}
              {data && tab === 'Transcription' && (
                <>
                  <p>Page {page} · Select a line to locate it on the page.</p>
                  {p?.lines.map((l, i) => (
                    <button
                      className={'line' + (l.ink || l.confidence < 0.91 ? ' uncertain' : '')}
                      key={i}
                      onClick={() => show({ document_id: doc.id, page, box: l.box, anchor: l.text })}
                    >
                      {l.text}
                    </button>
                  ))}
                </>
              )}
              {data && tab === 'Review' && (
                <>
                  {!data.warnings.length && (
                    <p>No automatic warnings. Check the original before filing.</p>
                  )}
                  {[...data.warnings]
                    .sort((a, b) => Number(b.code === 'mismatch') - Number(a.code === 'mismatch'))
                    .map((w, i) => (
                      <button className="review" key={i} onClick={() => show(w.source)}>
                        <b>
                          Page {w.source.page} · {w.message}
                        </b>
                        <span>{w.source.anchor}</span>
                      </button>
                    ))}
                </>
              )}
              {data &&
                tab === 'Tables' &&
                data.tables.map((t, i) => (
                  <div key={i}>
                    <h3>
                      <button className="link" onClick={() => show(t.source)}>
                        Page {t.source.page} · {t.rows.length} rows <SquareArrowOutUpRight />
                      </button>
                    </h3>
                    <div className="scroll">
                      <table>
                        <thead>
                          <tr>
                            {t.header.map((h, j) => (
                              <th key={j}>{h}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {t.rows.map((r, k) => (
                            <tr key={k} onClick={() => show(r.source)}>
                              {r.cells.map((cell, j) => (
                                <td key={j}>{j ? <>{cell}</> : <button>{cell}</button>}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ))}
            </div>
          </section>
        )}
      </div>
    </Modal>
  )
}
