import { useEffect, useRef, type ReactNode } from 'react'
import { X, LoaderCircle, FileText, FileImage } from 'lucide-react'

export function Brand() {
  return (
    <div className="brand">
      <svg width="33" height="34" viewBox="0 0 34 34" fill="none" aria-hidden>
        <path d="M2 9 16 2l16 7-16 7Z" fill="#16755b" />
        <path d="M2 14v5l14 7 16-7v-5l-16 7Z" fill="#30916e" />
        <path d="M2 23v4l14 7 16-7v-4l-16 7Z" fill="#0c473b" />
      </svg>
      Practice Desk
    </div>
  )
}
export function Loading() {
  return (
    <div className="loading" role="status">
      <LoaderCircle size={21} className="spin" /> Loading…
    </div>
  )
}
export function FileIcon({ name }: { name: string }) {
  return name.toLowerCase().endsWith('pdf') ? (
    <span className="file pdf">
      <FileText size={20} />
    </span>
  ) : (
    <span className="file">
      <FileImage size={20} />
    </span>
  )
}
export function Modal({
  title,
  children,
  close,
  wide = false,
}: {
  title: string
  children: ReactNode
  close: () => void
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current!
    d.showModal()
    return () => d.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={wide ? 'wide' : ''}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="dialog-inner">
        <header>
          <h2>{title}</h2>
          <button type="button" aria-label="Close" className="icon" onClick={close}>
            <X size={20} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}
export function ErrorBox({ text }: { text: string }) {
  return text ? (
    <div className="error" role="alert">
      {text}
    </div>
  ) : null
}
