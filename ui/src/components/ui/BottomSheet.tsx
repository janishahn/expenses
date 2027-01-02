import type { ReactElement, ReactNode } from "react"
import { Dialog as DialogPrimitive } from "radix-ui"
import clsx from "clsx"
import { t } from "../../i18n/messages"
import { Button } from "./Button"
import { useBottomLayer } from "./layout-state"
import { useSheetDrag } from "./sheet-drag"
import s from "./kit.module.css"

const GRAB_AREA = { touchAction: "none", margin: "-12px -12px 0", padding: "16px 12px 8px" } as const

export type SheetHeading = { onClear?: () => void }

export function BottomSheet({
  open,
  onOpenChange,
  title,
  trigger,
  children,
  form = false,
  heading,
  onCloseAutoFocus,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  trigger?: ReactElement
  children: ReactNode
  form?: boolean
  heading?: SheetHeading
  onCloseAutoFocus?: (event: Event) => void
}) {
  useBottomLayer(open)
  const { ref: dragRef, overlayRef, handleProps: dragHandleProps, beforeClose } = useSheetDrag(true, () => onOpenChange(false))
  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) beforeClose()
        onOpenChange(next)
      }}
    >
      {trigger ? <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger> : null}
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay ref={overlayRef} className={s.scrim} />
        <DialogPrimitive.Content
          ref={dragRef}
          onClickCapture={beforeClose}
          aria-describedby={undefined}
          className={clsx(s.floatLayer, s.dialog, s.dialogNarrow)}
          onCloseAutoFocus={onCloseAutoFocus}
          onOpenAutoFocus={(event) => {
            if (!window.matchMedia("(pointer: coarse)").matches || !dragRef.current?.querySelector("input[role='combobox']")) return
            event.preventDefault()
            dragRef.current?.focus()
          }}
        >
          <div {...dragHandleProps} style={GRAB_AREA}>
            <div className={s.grabber} />
            {heading ? (
              <div className={s.sheetHead}>
                <DialogPrimitive.Title className={s.dgTitle}>{title}</DialogPrimitive.Title>
                {heading.onClear ? <Button variant="ghost" onClick={heading.onClear}>{t("Clear")}</Button> : null}
              </div>
            ) : (
              <DialogPrimitive.Title className="sr-only">{title}</DialogPrimitive.Title>
            )}
          </div>
          <div className={form ? s.sheetForm : s.sheetMenu}>{children}</div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
