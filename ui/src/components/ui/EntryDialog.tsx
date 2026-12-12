import { t } from "../../i18n/messages"
import { forwardRef, useEffect, useId, useImperativeHandle, useRef, type FormEvent, type InputHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from "react"
import clsx from "clsx"
import { confirmDialog } from "../confirm"
import { Button } from "./Button"
import { Dialog, ErrorText } from "./Dialog"
import s from "./kit.module.css"

export function EntryDialog({
  open,
  onOpenChange,
  title,
  direction,
  templates,
  submitLabel,
  onSubmit,
  pending = false,
  submitDisabled = false,
  error,
  children,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  direction?: ReactNode
  templates?: ReactNode
  submitLabel: string
  onSubmit: () => void
  pending?: boolean
  submitDisabled?: boolean
  error?: string | null
  children: ReactNode
}) {
  const formId = useId()
  const edited = useRef(false)
  const asking = useRef(false)
  useEffect(() => {
    if (open) edited.current = false
  }, [open])
  const dismiss = async () => {
    if (edited.current) {
      if (asking.current) return
      asking.current = true
      const discard = await confirmDialog({
        title: t("Discard this entry?"),
        confirmLabel: t("Discard"),
        cancelLabel: t("Keep editing"),
      })
      asking.current = false
      if (!discard) return
    }
    onOpenChange(false)
  }
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!pending && !submitDisabled) onSubmit()
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) onOpenChange(next)
        else if (!pending) void dismiss()
      }}
      title={title}
      closable={!pending}
      header={direction ? <fieldset className={s.entryFields} disabled={pending}>{direction}</fieldset> : null}
      footer={
        <>
          <Button variant="ghost" disabled={pending} onClick={() => onOpenChange(false)}>{t("Cancel")}</Button>
          <Button type="submit" form={formId} variant="primary" disabled={pending || submitDisabled} aria-busy={pending || undefined}>
            {submitLabel}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} onInput={() => (edited.current = true)}>
        <fieldset className={s.entryFields} disabled={pending}>
          {templates ? <div className={s.tplRow}>{templates}</div> : null}
          {children}
        </fieldset>
        {error ? <ErrorText>{error}</ErrorText> : null}
      </form>
    </Dialog>
  )
}

type EntryInputProps = InputHTMLAttributes<HTMLInputElement> & { error?: string | null; income?: boolean }

export const EntryAmount = forwardRef<HTMLInputElement, EntryInputProps>(function EntryAmount(
  { error, income = false, ...props },
  ref
) {
  const errorId = useId()
  return (
    <>
      <input
        ref={ref}
        inputMode="decimal"
        autoComplete="off"
        aria-label={t("Amount")}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        className={clsx(s.dgAmt, income && s.dgAmtIn)}
        {...props}
      />
      {error ? <ErrorText id={errorId}>{error}</ErrorText> : null}
    </>
  )
})

export const EntryName = forwardRef<HTMLInputElement, EntryInputProps>(function EntryName({ error, ...props }, ref) {
  const errorId = useId()
  const input = useRef<HTMLInputElement>(null)
  useImperativeHandle(ref, () => input.current as HTMLInputElement)
  const { autoFocus } = props
  useEffect(() => {
    const field = input.current
    if (!autoFocus || !field || document.activeElement !== field) return
    field.setSelectionRange(0, 0)
    field.scrollLeft = 0
  }, [autoFocus])
  return (
    <>
      <input
        ref={input}
        autoComplete="off"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        className={s.dgName}
        {...props}
      />
      {error ? <ErrorText id={errorId}>{error}</ErrorText> : null}
    </>
  )
})

export function EntryChips({ children }: { children: ReactNode }) {
  return <div className={s.dgChips}>{children}</div>
}

export function EntryPreview({ children }: { children: ReactNode }) {
  return <div className={s.dgPreview}>{children}</div>
}

export function EntryNotes(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea rows={2} aria-label={t("Notes")} placeholder={t("Notes")} className={s.dgNotes} {...props} />
}
