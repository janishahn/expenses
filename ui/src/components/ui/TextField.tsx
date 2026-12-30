import { t } from "../../i18n/messages"
import {
  createContext,
  forwardRef,
  useContext,
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react"
import type { Icon } from "@phosphor-icons/react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import { IconButton } from "./Button"
import { ErrorText } from "./Dialog"
import s from "./kit.module.css"

const FieldContext = createContext<{ id?: string; errorId?: string; invalid: boolean }>({ invalid: false })

type TextFieldProps = InputHTMLAttributes<HTMLInputElement> & {
  icon?: Icon
  suffix?: ReactNode
  invalid?: boolean
  short?: boolean
  onClear?: () => void
}

const SEARCH_KEYBOARD = {
  enterKeyHint: "search",
  autoComplete: "off",
  autoCapitalize: "none",
  autoCorrect: "off",
  spellCheck: false,
} as const

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { icon: IconComponent, suffix, invalid, short, onClear, id, className, ...props },
  ref
) {
  const field = useContext(FieldContext)
  const isInvalid = invalid ?? field.invalid
  return (
    <span className={clsx(s.input, isInvalid && s.inputErr, short && s.inputShort, className)}>
      {IconComponent ? <IconComponent aria-hidden="true" /> : null}
      <input
        ref={ref}
        id={id ?? field.id}
        aria-invalid={isInvalid || undefined}
        aria-describedby={isInvalid ? field.errorId : undefined}
        {...(props.type === "search" ? SEARCH_KEYBOARD : null)}
        {...props}
      />
      {suffix != null ?<span className={s.inputSuffix}>{suffix}</span> : null}
      {onClear ? (
        <IconButton
          icon={XIcon}
          label={t("Clear")}
          size="small"
          onClick={onClear}
          className={props.value ? undefined : s.inputClearIdle}
        />
      ) : null}
    </span>
  )
})

export const TextArea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }>(
  function TextArea({ invalid, id, ...props }, ref) {
    const field = useContext(FieldContext)
    const isInvalid = invalid ?? field.invalid
    return (
      <span className={clsx(s.textarea, isInvalid && s.inputErr)}>
        <textarea
          ref={ref}
          id={id ?? field.id}
          aria-invalid={isInvalid || undefined}
          aria-describedby={isInvalid ? field.errorId : undefined}
          {...props}
        />
      </span>
    )
  }
)

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(function Select(
  { id, children, ...props },
  ref
) {
  const field = useContext(FieldContext)
  return (
    <span className={clsx(s.input, field.invalid && s.inputErr)}>
      <select ref={ref} id={id ?? field.id} {...props}>
        {children}
      </select>
      <CaretDownIcon aria-hidden="true" />
    </span>
  )
})

export function FieldGrid({
  narrow = false,
  stacked = false,
  children,
}: {
  narrow?: boolean
  stacked?: boolean
  children: ReactNode
}) {
  return <div className={clsx(s.form, narrow && s.formNarrow, stacked && s.formStacked)}>{children}</div>
}

export function Field({
  label,
  error,
  full = false,
  children,
}: {
  label: ReactNode
  error?: string | null
  full?: boolean
  children: ReactNode
}) {
  const id = useId()
  const errorId = `${id}-error`
  return (
    <FieldContext.Provider value={{ id, errorId, invalid: Boolean(error) }}>
      <label htmlFor={id} className={clsx(s.fl, full && s.formFull)}>
        {label}
      </label>
      <div className={clsx(s.fieldCtl, full && s.formFull)}>
        {children}
        {error ? <ErrorText id={errorId}>{error}</ErrorText> : null}
      </div>
    </FieldContext.Provider>
  )
}

export function FieldPair({ children }: { children: ReactNode }) {
  return <div className={s.fieldPair}>{children}</div>
}

export function FieldError({ children }: { children: ReactNode }) {
  return (
    <span role="alert" className={s.errText}>
      {children}
    </span>
  )
}
