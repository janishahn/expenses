import { useState, type PointerEvent, type ReactElement, type ReactNode } from "react"
import { Popover as PopoverPrimitive } from "radix-ui"
import clsx from "clsx"
import { BottomSheet, type SheetHeading } from "./BottomSheet"
import { useIsDesktop } from "./layout-state"
import s from "./kit.module.css"

function PopoverContent({ render, close }: { render: (close: () => void) => ReactNode; close: () => void }) {
  return render(close)
}

export function Popover({
  trigger,
  label,
  align = "start",
  open: controlledOpen,
  onOpenChange,
  children,
  form = false,
  note = false,
  sheetHeading,
  onPointerEnter,
  onPointerLeave,
  className,
}: {
  trigger: ReactElement
  label: string
  align?: "start" | "center" | "end"
  open?: boolean
  onOpenChange?: (open: boolean) => void
  children: ReactNode | ((close: () => void) => ReactNode)
  form?: boolean
  note?: boolean
  sheetHeading?: SheetHeading
  onPointerEnter?: (event: PointerEvent) => void
  onPointerLeave?: (event: PointerEvent) => void
  className?: string
}) {
  const isDesktop = useIsDesktop()
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false)
  const open = controlledOpen ?? uncontrolledOpen
  const setOpen = (next: boolean) => {
    setUncontrolledOpen(next)
    onOpenChange?.(next)
  }
  const content = typeof children === "function" ? <PopoverContent render={children} close={() => setOpen(false)} /> : children
  if (!isDesktop && !note) {
    return (
      <BottomSheet open={open} onOpenChange={setOpen} title={label} trigger={trigger} form={form} heading={sheetHeading}>
        {content}
      </BottomSheet>
    )
  }
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <PopoverPrimitive.Trigger asChild>{trigger}</PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align={align}
          sideOffset={4}
          collisionPadding={8}
          aria-label={label}
          onOpenAutoFocus={note ? (event) => event.preventDefault() : undefined}
          onPointerEnter={onPointerEnter}
          onPointerLeave={onPointerLeave}
          onCloseAutoFocus={note ? (event) => event.preventDefault() : undefined}
          className={clsx(s.floatLayer, s.popover, form && s.popoverForm, note && s.popoverNote, className)}
        >
          {content}
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

export function PopoverChoices({ children }: { children: ReactNode }) {
  return <div className={s.popoverChoices}>{children}</div>
}

export function PopoverActions({ start, error, children }: { start?: ReactNode; error?: string | null; children: ReactNode }) {
  return (
    <div className={s.popoverActions}>
      {start}
      <div className={s.dgErrors}>{error ? <span role="alert" className={s.errText}>{error}</span> : null}</div>
      {children}
    </div>
  )
}
