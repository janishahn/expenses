import { t } from "../../i18n/messages"
import type { FormEvent, ReactNode } from "react"
import { WalletIcon } from "@phosphor-icons/react/Wallet"
import clsx from "clsx"
import { Button } from "./Button"
import { FieldError } from "./TextField"
import { useLoadingDelayElapsed } from "./layout-state"
import s from "./kit.module.css"

export function BarePage({ children }: { children: ReactNode }) {
  return (
    <div className={clsx(s.frame, s.bare)}>
      <main className={s.bareMain}>{children}</main>
    </div>
  )
}

export function BareLoading() {
  const visible = useLoadingDelayElapsed()
  return (
    <BarePage>
      <div data-testid="app-loading-fallback">
        {visible ? (
          <p role="status" className={s.barePath}>{t("Loading…")}</p>
        ) : null}
      </div>
    </BarePage>
  )
}

export function BareBrand() {
  return (
    <div className={s.bareBrand}>
      <WalletIcon aria-hidden="true" />
      Expenses
    </div>
  )
}

export function AuthCard({
  title,
  onSubmit,
  submitLabel,
  submitting,
  error,
  notice,
  children,
  footer,
}: {
  title: string
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  submitLabel: string
  submitting: boolean
  error?: string
  notice?: string
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <BarePage>
      <div className={s.auth}>
        <BareBrand />
        <form noValidate className={clsx(s.card, s.authCard)} onSubmit={onSubmit}>
          <h1 className={s.authTitle}>{title}</h1>
          {notice ? (
            <p role="status" className={s.authNotice}>
              {notice}
            </p>
          ) : null}
          {children}
          <div className={s.authError}>{error ? <FieldError>{error}</FieldError> : null}</div>
          <Button type="submit" variant="primary" className={s.authSubmit} disabled={submitting}>
            {submitLabel}
          </Button>
        </form>
        {footer ? <div className={s.authFoot}>{footer}</div> : null}
      </div>
    </BarePage>
  )
}

export function BareMessage({ art, title, detail, action }: { art: ReactNode; title: string; detail: string; action: ReactNode }) {
  return (
    <BarePage>
      <div className={s.bareMessage}>
        <BareBrand />
        <div className={s.bareArt} aria-hidden="true">
          {art}
        </div>
        <h1 className={s.authTitle}>{title}</h1>
        <p className={s.barePath}>{detail}</p>
        {action}
      </div>
    </BarePage>
  )
}
