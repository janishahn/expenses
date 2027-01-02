import { createContext, useContext, useRef, useState, type PointerEvent, type ReactElement, type ReactNode } from "react"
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

export function Menu({
  trigger,
  label,
  align = "end",
  children,
}: {
  trigger: ReactElement
  label: string
  align?: "start" | "end"
  children: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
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
      <DropdownMenu.Trigger ref={triggerRef} asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align={align}
          sideOffset={4}
          collisionPadding={8}
          className={clsx(s.floatLayer, s.menu)}
          onCloseAutoFocus={keepItemFocus}
          onPointerDownOutside={(event) => {
            if (triggerRef.current?.contains(event.target as Node)) event.preventDefault()
          }}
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
  end?: ReactNode
  checked?: boolean
}

const OPEN_DIALOG = "[role='dialog'][data-state='open'], [role='alertdialog']"

function keepItemFocus(event: Event | PointerEvent<HTMLDivElement>) {
  if (document.querySelector(OPEN_DIALOG) || document.activeElement?.matches("input, select, textarea")) event.preventDefault()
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
        data-sheet-item=""
        aria-pressed={props.checked}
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
        onPointerLeave={keepItemFocus}
      >
        <ItemContent {...props} />
      </Primitive.CheckboxItem>
    )
  }
  return (
    <Primitive.Item className={className} disabled={props.disabled} onSelect={() => props.onSelect?.()} onPointerLeave={keepItemFocus}>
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
