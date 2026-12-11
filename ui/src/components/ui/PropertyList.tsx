import { t } from "../../i18n/messages"
import { createContext, forwardRef, useContext, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"
import clsx from "clsx"
import { Term } from "./Term"
import s from "./kit.module.css"

const PropertyLabelContext = createContext<string | undefined>(undefined)

const SAVING_STYLE = { opacity: 0.6, transition: "opacity 150ms var(--ease-out) 150ms" } as const

export function PropertyList({ wide = false, keepRows = false, children }: { wide?: boolean; keepRows?: boolean; children: ReactNode }) {
  return <div className={clsx(s.props, wide && s.propsWide, wide && keepRows && s.propsRows)}>{children}</div>
}

export function Property({
  label,
  definition,
  editable = false,
  empty = false,
  strong = false,
  icon: IconComponent,
  error,
  detail,
  children,
}: {
  label: string
  definition?: string
  editable?: boolean
  empty?: boolean
  strong?: boolean
  icon?: Icon
  error?: string | null
  detail?: ReactNode
  children: ReactNode
}) {
  const labelId = useId()
  return (
    <>
      <span className={s.pl} id={labelId}>
        {definition ? <Term label={label} definition={definition} /> : label}
      </span>
      <div className={s.pvCell}>
        {editable ? (
          <PropertyLabelContext.Provider value={labelId}>{children}</PropertyLabelContext.Provider>
        ) : (
          <div className={clsx(s.pv, empty && s.faint, strong && s.pvStrong)}>
            {IconComponent ? <IconComponent aria-hidden="true" className={s.faint} /> : null}
            {children}
          </div>
        )}
        {detail != null ? <span className={s.pvDetail}>{detail}</span> : null}
        {error ? (
          <span role="alert" className={s.errText}>
            {error}
          </span>
        ) : null}
      </div>
    </>
  )
}

export const PropertyButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { empty?: boolean }>(
  function PropertyButton({ empty = false, className, children, type = "button", id, ...props }, ref) {
    const labelId = useContext(PropertyLabelContext)
    const ownId = useId()
    const buttonId = id ?? ownId
    return (
      <button
        ref={ref}
        type={type}
        id={buttonId}
        aria-labelledby={labelId ? `${labelId} ${buttonId}` : undefined}
        className={clsx(s.pv, s.ed, empty && s.faint, className)}
        {...props}
      >
        {children}
      </button>
    )
  }
)

export function PropertyLink({
  to,
  icon: IconComponent,
  iconTone,
  end,
  children,
}: {
  to: string
  icon?: Icon
  iconTone?: "income"
  end?: ReactNode
  children: ReactNode
}) {
  return (
    <Link to={to} className={s.recLink}>
      {IconComponent ? <IconComponent aria-hidden="true" className={iconTone === "income" ? s.in : s.faint} /> : null}
      <span className={s.recLinkText}>{children}</span>
      {end != null ? <span className={s.recLinkEnd}>{end}</span> : null}
    </Link>
  )
}

export function InlineText({
  value,
  onSave,
  label,
  variant = "plain",
  multiline = false,
  placeholder,
  inputMode,
  display,
  detail,
  error,
  hint,
  onCancel,
}: {
  value: string
  onSave: (next: string) => boolean | void | Promise<boolean | void>
  label: string
  variant?: "title" | "amount" | "plain"
  multiline?: boolean
  placeholder?: string
  inputMode?: "decimal" | "text"
  display?: ReactNode
  detail?: ReactNode
  error?: string | null
  hint?: ReactNode
  onCancel?: () => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const submitting = useRef<string | null>(null)
  const editButton = useRef<HTMLButtonElement>(null)
  const editor = useRef<HTMLDivElement>(null)
  const refocus = useRef(false)
  const showsButton = draft === null && !error
  useEffect(() => {
    if (!showsButton || !refocus.current) return
    refocus.current = false
    editButton.current?.focus()
  }, [showsButton])
  const focusInEditor = () => document.activeElement === document.body || Boolean(editor.current?.contains(document.activeElement))
  const refused = useRef<string | null>(null)
  const type = (text: string) => {
    refused.current = null
    setDraft(text)
  }
  const className = clsx(variant === "title" && s.pkTitle, variant === "amount" && s.pkAmt, variant === "plain" && s.notes)

  const commit = async (leaving = false) => {
    if (draft === null) return
    if (draft === value) {
      refocus.current = !leaving
      setDraft(null)
      return
    }
    if (draft === submitting.current || (leaving && draft === refused.current)) return
    const submitted = draft
    submitting.current = submitted
    let result: boolean | void
    setSaving(true)
    try {
      result = await onSave(submitted)
    } finally {
      if (submitting.current === submitted) submitting.current = null
      setSaving(false)
    }
    refused.current = result === false ? submitted : null
    if (result !== false) {
      refocus.current = !leaving && focusInEditor()
      setDraft((current) => (current === submitted ? null : current))
    }
  }
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (event.key === "Escape") {
      event.preventDefault()
      event.stopPropagation()
      refused.current = null
      refocus.current = true
      setDraft(null)
      onCancel?.()
    } else if (event.key === "Enter" && (!multiline || event.metaKey || event.ctrlKey)) {
      event.preventDefault()
      void commit()
    }
  }

  if (showsButton) {
    return (
      <button
        ref={editButton}
        type="button"
        aria-label={t("Edit {label}", { label })}
        className={clsx(className, s.ed, !value && s.faint)}
        onClick={() => setDraft(value)}
      >
        {value ? (display ?? value) : placeholder}
        {detail != null ? <span className={s.pkAmtDetail}> {detail}</span> : null}
      </button>
    )
  }
  const shared = {
    autoFocus: true,
    "aria-label": label,
    "aria-invalid": error ? true : undefined,
    "aria-busy": saving || undefined,
    style: saving ? SAVING_STYLE : undefined,
    value: draft ?? value,
    placeholder,
    enterKeyHint: multiline ? undefined : ("done" as const),
    onFocus: () => {
      refused.current = null
    },
    onBlur: () => void commit(true),
    onKeyDown,
  }
  return (
    <div ref={editor}>
      {multiline ? (
        <textarea
          {...shared}
          rows={3}
          className={clsx(className, s.inlineInput)}
          onChange={(event) => type(event.target.value)}
        />
      ) : variant === "title" ? (
        <div className={clsx(className, s.inlineInput, s.titleInput)} data-value={draft ?? value}>
          <textarea {...shared} rows={1} onChange={(event) => type(event.target.value.replace(/[\r\n]+/g, " "))} />
        </div>
      ) : (
        <input
          {...shared}
          inputMode={inputMode}
          className={clsx(className, s.inlineInput)}
          onChange={(event) => type(event.target.value)}
        />
      )}
      {hint ? <span className={s.hintText}>{hint}</span> : null}
      {error ? (
        <span role="alert" className={s.errText}>
          {error}
        </span>
      ) : null}
    </div>
  )
}
