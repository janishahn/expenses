import { useState, type PointerEvent, type ReactElement, type ReactNode } from "react"
import { Popover as PopoverPrimitive } from "radix-ui"
import clsx from "clsx"
import { BottomSheet } from "./BottomSheet"
import { useIsDesktop } from "./layout-state"
import s from "./kit.module.css"

// Pickers anchored to a value or control. Mobile shows the same content in a bottom sheet.
export function Popover({
  trigger,
  label,
  align = "start",
  open: controlledOpen,
  onOpenChange,
  children,
  form = false,
  note = false,
  onPointerEnter,
  onPointerLeave,
  className,
}: {
  trigger: ReactElement
  // Accessible name of the popover and of the mobile sheet.
  label: string
  align?: "start" | "center" | "end"
  open?: boolean
  onOpenChange?: (open: boolean) => void
  children: ReactNode | ((close: () => void) => ReactNode)
  // Small editors (a date, a durable period) get form padding instead of list padding.
  form?: boolean
  // A short read-only text, such as a term's definition: anchored on phones too, and it leaves focus
  // where it was, so hovering a label never moves it.
  note?: boolean
  // The pointer over the floating content, so a note opened by hover stays while it is read.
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
  const content = typeof children === "function" ? children(() => setOpen(false)) : children
  if (!isDesktop && !note) {
    return (
      <BottomSheet open={open} onOpenChange={setOpen} title={label} trigger={trigger} form={form}>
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

// The buttons that end a popover editor: `start` on the left (such as Stop tracking), the rest right-aligned.
export function PopoverActions({ start, children }: { start?: ReactNode; children: ReactNode }) {
  return (
    <div className={s.popoverActions}>
      {start}
      <span className={s.sp} />
      {children}
    </div>
  )
}
