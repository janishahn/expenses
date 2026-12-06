import { createContext, useContext, useState, type PointerEvent, type ReactElement, type ReactNode } from "react"
import { ContextMenu as ContextMenuPrimitive, DropdownMenu } from "radix-ui"
import type { Icon } from "@phosphor-icons/react"
import { CheckIcon } from "@phosphor-icons/react/Check"
import { Link } from "react-router-dom"
import clsx from "clsx"
import { BottomSheet } from "./BottomSheet"
import { useIsDesktop } from "./layout-state"
import s from "./kit.module.css"

type MenuMode = { sheet: boolean; context: boolean; close: () => void }
const MenuModeContext = createContext<MenuMode>({ sheet: false, context: false, close: () => {} })

// Desktop: a dropdown from the trigger. Mobile: the same items in a bottom sheet.
export function Menu({
  trigger,
  label,
  align = "end",
  children,
}: {
  trigger: ReactElement
  // Accessible name of the sheet on mobile.
  label: string
  align?: "start" | "end"
  children: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const [open, setOpen] = useState(false)
  if (!isDesktop) {
    return (
      <BottomSheet open={open} onOpenChange={setOpen} title={label} trigger={trigger} onCloseAutoFocus={keepItemFocus}>
        <MenuModeContext.Provider value={{ sheet: true, context: false, close: () => setOpen(false) }}>
          {children}
        </MenuModeContext.Provider>
      </BottomSheet>
    )
  }
  return (
    <DropdownMenu.Root open={open} onOpenChange={setOpen} modal={false}>
      <DropdownMenu.Trigger asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align={align}
          sideOffset={4}
          collisionPadding={8}
          className={clsx(s.floatLayer, s.menu)}
          onCloseAutoFocus={keepItemFocus}
          // Radix can ignore Esc for a few hundred milliseconds after the menu opens on a busy page,
          // so the focused menu closes itself. Stopping the event keeps an open peek open.
          onKeyDown={(event) => {
            if (event.key !== "Escape") return
            event.stopPropagation()
            setOpen(false)
          }}
        >
          <MenuModeContext.Provider value={{ sheet: false, context: false, close: () => setOpen(false) }}>
            {children}
          </MenuModeContext.Provider>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}

// Right-click on desktop opens the same items as a menu at the pointer. Touch layouts keep their
// visible menu buttons, so the trigger is passed through unchanged there.
export function ContextMenu({ items, children }: { items: ReactNode; children: ReactElement }) {
  const isDesktop = useIsDesktop()
  if (!isDesktop) return children
  return (
    <ContextMenuPrimitive.Root modal={false}>
      <ContextMenuPrimitive.Trigger asChild>{children}</ContextMenuPrimitive.Trigger>
      <ContextMenuPrimitive.Portal>
        <ContextMenuPrimitive.Content
          collisionPadding={8}
          className={clsx(s.floatLayer, s.menu)}
          onCloseAutoFocus={keepItemFocus}
          // Keys bubble through the portal to the row; Esc closing this menu must not also close a peek.
          onKeyDown={(event) => {
            if (event.key === "Escape") event.stopPropagation()
          }}
        >
          <MenuModeContext.Provider value={{ sheet: false, context: true, close: () => {} }}>{items}</MenuModeContext.Provider>
        </ContextMenuPrimitive.Content>
      </ContextMenuPrimitive.Portal>
    </ContextMenuPrimitive.Root>
  )
}

type MenuItemProps = {
  icon?: Icon
  children: ReactNode
  onSelect?: () => void
  danger?: boolean
  disabled?: boolean
  // Right-aligned secondary text, such as a count or shortcut.
  end?: ReactNode
  // Present for toggles and single-choice lists; shows a check when true.
  checked?: boolean
}

const OPEN_DIALOG = "[role='dialog'][data-state='open'], [role='alertdialog']"

// An item that opened a dialog or a form hands focus to it; returning focus to the trigger would take it away.
function keepItemFocus(event: Event) {
  if (document.querySelector(OPEN_DIALOG) || document.activeElement?.matches("input, select, textarea")) event.preventDefault()
}

// When an item opens a dialog, the overlay appearing under the pointer counts as leaving the item, and Radix
// would focus the closing menu. Skipping that keeps focus in the dialog.
function keepDialogFocus(event: PointerEvent<HTMLDivElement>) {
  if (document.querySelector(OPEN_DIALOG)) event.preventDefault()
}

function ItemContent({ icon: IconComponent, children, end, checked }: MenuItemProps) {
  return (
    <>
      {IconComponent ? <IconComponent aria-hidden="true" /> : null}
      <span className={s.cell}>{children}</span>
      {end != null ? <span className={s.miEnd}>{end}</span> : null}
      {checked ? <CheckIcon aria-hidden="true" className={s.miCheck} /> : null}
    </>
  )
}

export function MenuItem(props: MenuItemProps) {
  const { sheet, context, close } = useContext(MenuModeContext)
  const Primitive = context ? ContextMenuPrimitive : DropdownMenu
  const className = clsx(s.mi, props.danger && s.miDanger)
  if (sheet) {
    return (
      <button
        type="button"
        role={props.checked === undefined ? "menuitem" : "menuitemcheckbox"}
        aria-checked={props.checked}
        className={className}
        disabled={props.disabled}
        onClick={() => {
          close()
          props.onSelect?.()
        }}
      >
        <ItemContent {...props} />
      </button>
    )
  }
  if (props.checked !== undefined) {
    return (
      <Primitive.CheckboxItem
        className={className}
        checked={props.checked}
        disabled={props.disabled}
        onSelect={() => props.onSelect?.()}
        onPointerLeave={keepDialogFocus}
      >
        <ItemContent {...props} />
      </Primitive.CheckboxItem>
    )
  }
  return (
    <Primitive.Item className={className} disabled={props.disabled} onSelect={() => props.onSelect?.()} onPointerLeave={keepDialogFocus}>
      <ItemContent {...props} />
    </Primitive.Item>
  )
}

export function MenuLink({ to, icon, children }: { to: string; icon?: Icon; children: ReactNode }) {
  const { sheet, context, close } = useContext(MenuModeContext)
  const Primitive = context ? ContextMenuPrimitive : DropdownMenu
  if (sheet) {
    return (
      <Link to={to} className={s.mi} onClick={close}>
        <ItemContent icon={icon}>{children}</ItemContent>
      </Link>
    )
  }
  return (
    <Primitive.Item asChild className={s.mi}>
      <Link to={to}>
        <ItemContent icon={icon}>{children}</ItemContent>
      </Link>
    </Primitive.Item>
  )
}

export function MenuSeparator() {
  const { sheet, context } = useContext(MenuModeContext)
  const Primitive = context ? ContextMenuPrimitive : DropdownMenu
  // oxlint-disable-next-line jsx-a11y/control-has-associated-label -- A separator has no label.
  return sheet ? <div role="separator" className={s.msep} /> : <Primitive.Separator className={s.msep} />
}

export function MenuLabel({ children }: { children: ReactNode }) {
  const { sheet, context } = useContext(MenuModeContext)
  const Primitive = context ? ContextMenuPrimitive : DropdownMenu
  return sheet ? <div className={s.mhead}>{children}</div> : <Primitive.Label className={s.mhead}>{children}</Primitive.Label>
}
