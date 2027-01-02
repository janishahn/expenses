import { t } from "../../i18n/messages"
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { Dialog as DialogPrimitive } from "radix-ui"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import { registerConfirmHost, type ConfirmRequest } from "../confirm"
import { Button, IconButton } from "./Button"
import { useBottomLayer, useIsDesktop } from "./layout-state"
import { restoreRowFocus } from "./row-focus"
import { useSheetDrag } from "./sheet-drag"
import s from "./kit.module.css"

type DialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  header?: ReactNode
  size?: "narrow" | "default" | "wide"
  warning?: ReactNode
  closable?: boolean
  footer?: ReactNode
  footerStart?: ReactNode
  children?: ReactNode
  onCloseAutoFocus?: (event: Event) => void
}

const sizeClass = { narrow: s.dialogNarrow, default: undefined, wide: s.dialogWide }

const GRAB_AREA = { touchAction: "none", margin: "-12px -12px 0", padding: "8px 12px 4px" } as const
const TOP_GRAB = { touchAction: "none" } as const

function focusReturnTarget() {
  const active = document.activeElement instanceof HTMLElement ? document.activeElement : null
  const menu = active?.matches("[role^='menuitem'], [data-sheet-item]") ? active.closest("[role='menu'], [role='dialog']") : null
  const opener = menu?.id ? document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(menu.id)}"]`) : null
  return opener ?? active
}

const FooterErrors = createContext<HTMLElement | null | undefined>(undefined)

export function ErrorText({ id, form = false, children }: { id?: string; form?: boolean; children: ReactNode }) {
  const slot = useContext(FooterErrors)
  const text = (
    <span id={id} role="alert" data-form={form ? "" : undefined} className={s.errText}>
      {children}
    </span>
  )
  if (slot === undefined) return text
  return slot ? createPortal(text, slot) : null
}

export function Dialog({
  open,
  onOpenChange,
  title,
  header,
  size = "default",
  warning,
  closable = true,
  footer,
  footerStart,
  children,
  onCloseAutoFocus,
}: DialogProps) {
  const isDesktop = useIsDesktop()
  useBottomLayer(open && !isDesktop)
  const { ref: dragRef, overlayRef, handleProps: dragHandleProps, beforeClose } = useSheetDrag(!isDesktop, () => onOpenChange(false))
  const [opener, setOpener] = useState(() => ({ open, element: open ? focusReturnTarget() : null }))
  const [errorSlot, setErrorSlot] = useState<HTMLElement | null>(null)
  if (opener.open !== open) setOpener({ open, element: open ? focusReturnTarget() : opener.element })
  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) beforeClose()
        onOpenChange(next)
      }}
    >
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay ref={overlayRef} className={s.scrim} />
        <DialogPrimitive.Content
          ref={dragRef}
          onClickCapture={beforeClose}
          {...(warning ? {} : { "aria-describedby": undefined })}
          className={clsx(s.floatLayer, s.dialog, sizeClass[size])}
          onCloseAutoFocus={(event) => {
            onCloseAutoFocus?.(event)
            if (event.defaultPrevented) return
            event.preventDefault()
            if (opener.element?.isConnected) opener.element.focus()
          }}
        >
          {isDesktop ? null : (
            <div {...dragHandleProps} style={GRAB_AREA}>
              <div className={s.grabber} />
            </div>
          )}
          <div className={s.dgTop} {...dragHandleProps} style={isDesktop ? undefined : TOP_GRAB}>
            {header ?? <DialogPrimitive.Title className={s.dgTitle}>{title}</DialogPrimitive.Title>}
            {header ? <DialogPrimitive.Title className="sr-only">{title}</DialogPrimitive.Title> : null}
            <span className={s.sp} />
            {closable ? (
              <DialogPrimitive.Close asChild>
                <IconButton icon={XIcon} label={t("Close")} tooltip={false} />
              </DialogPrimitive.Close>
            ) : null}
          </div>
          {warning ? <DialogPrimitive.Description className={s.warn}>{warning}</DialogPrimitive.Description> : null}
          {children != null ? (
            <div className={s.dgBody}>
              <FooterErrors.Provider value={footer ? errorSlot : undefined}>{children}</FooterErrors.Provider>
            </div>
          ) : null}
          {footer ? (
            <div className={s.dgFoot}>
              {footerStart}
              <div ref={setErrorSlot} className={s.dgErrors} />
              {footer}
            </div>
          ) : null}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

export function ConfirmDialogHost() {
  const [request, setRequest] = useState<ConfirmRequest | null>(null)
  const [open, setOpen] = useState(false)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    registerConfirmHost((next) => {
      returnFocusRef.current = focusReturnTarget()
      setRequest(next)
      setOpen(true)
    })
    return () => registerConfirmHost(null)
  }, [])

  const settle = (confirmed: boolean) => {
    if (!open) return
    setOpen(false)
    request?.resolve(confirmed)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) settle(false)
      }}
      title={request?.title ?? ""}
      size="narrow"
      warning={request?.description}
      closable={false}
      onCloseAutoFocus={(event) => {
        event.preventDefault()
        if (returnFocusRef.current?.isConnected) returnFocusRef.current.focus()
        else restoreRowFocus()
        setRequest(null)
      }}
      footer={
        <>
          <span className={s.sp} />
          <Button variant="ghost" onClick={() => settle(false)}>
            {request?.cancelLabel ?? t("Cancel")}
          </Button>
          <Button
            variant={request?.tone === "primary" ? "primary" : "dangerFill"}
            onClick={() => settle(true)}
          >
            {request?.confirmLabel ?? t("Delete")}
          </Button>
        </>
      }
    />
  )
}
