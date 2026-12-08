import { t } from "../../i18n/messages"
import { createContext, forwardRef, useContext, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"
import clsx from "clsx"
import { Term } from "./Term"
import s from "./kit.module.css"

// The property's label id, so a value button reads as "Type Expense".
const PropertyLabelContext = createContext<string | undefined>(undefined)

// A save that takes longer than a moment dims the field it came from.
const SAVING_STYLE = { opacity: 0.6, transition: "opacity 150ms var(--ease-out) 150ms" } as const

// `wide` takes a 140px label column, and below 420px puts each value under its label. With
// `keepRows`, a wide list keeps each value on its label's row there instead, at the right edge:
// for figures that add up to a total, and for switches.
export function PropertyList({ wide = false, keepRows = false, children }: { wide?: boolean; keepRows?: boolean; children: ReactNode }) {
  return <div className={clsx(s.props, wide && s.propsWide, wide && keepRows && s.propsRows)}>{children}</div>
}

// One label and value. Editable values pass a PropertyButton (usually a picker trigger) or an
// InlineText as children and set `editable`; static values are plain children.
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
  // A Glossary term's definition, opened from the label.
  definition?: string
  editable?: boolean
  // A static value that reads "None" or similar, in ink-3.
  empty?: boolean
  // The value that sums up the others, such as Net.
  strong?: boolean
  // A faint leading icon for a static value, such as the pin before coordinates.
  icon?: Icon
  // A failed save keeps the entered value and shows the error at the field.
  error?: string | null
  // A muted line under a static value, such as a comparison's figure.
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

// A value that opens its editor. Empty values read "None" in ink-3.
export const PropertyButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { empty?: boolean }>(
  function PropertyButton({ empty = false, className, children, type = "button", id, ...props }, ref) {
    const labelId = useContext(PropertyLabelContext)
    const ownId = useId()
    // Menu and popover triggers bring their own id.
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

// A linked record inside a value: a reimbursement, an allocation, the bank row.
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
  // Trailing figure, such as the linked amount.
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

// Text edited in place: click to edit, Enter or blur saves, Esc cancels. Used for titles,
// amounts, and notes in peeks and full views.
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
  // Returns false when the value is invalid; the editor then stays open with the entered text.
  onSave: (next: string) => boolean | void | Promise<boolean | void>
  label: string
  variant?: "title" | "amount" | "plain"
  multiline?: boolean
  placeholder?: string
  inputMode?: "decimal" | "text"
  // How the value reads when not editing; defaults to the raw value.
  display?: ReactNode
  // Muted text after the shown value, such as "every month" after an amount.
  detail?: ReactNode
  error?: string | null
  // Shown under the editor, such as what a save changes beyond this value.
  hint?: ReactNode
  // Esc discards the entered text; the owner clears its error here.
  onCancel?: () => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const submitting = useRef<string | null>(null)
  // Enter and Esc return focus to the value; leaving the field keeps focus where it went.
  const editButton = useRef<HTMLButtonElement>(null)
  const editor = useRef<HTMLDivElement>(null)
  const refocus = useRef(false)
  const showsButton = draft === null && !error
  useEffect(() => {
    if (!showsButton || !refocus.current) return
    refocus.current = false
    editButton.current?.focus()
  }, [showsButton])
  // A save that finishes after focus moved on leaves focus there.
  const focusInEditor = () => document.activeElement === document.body || Boolean(editor.current?.contains(document.activeElement))
  // The text the last save refused. Leaving the field sends it again only after the field
  // was entered again or the text changed; Enter sends it.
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
    // Enter and the blur that follows it submit the same text once.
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
    // Text typed while the save ran stays open for its own save.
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
        // A title wraps as it does when shown: a hidden copy of the text sizes the field.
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
