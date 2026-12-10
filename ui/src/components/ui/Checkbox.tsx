import { useRef, type ReactNode } from "react"
import { Checkbox as CheckboxPrimitive } from "radix-ui"
import { CheckIcon } from "@phosphor-icons/react/Check"
import { MinusIcon } from "@phosphor-icons/react/Minus"
import clsx from "clsx"
import s from "./kit.module.css"

export function Checkbox({
  checked,
  onCheckedChange,
  label,
  disabled,
  rowSelect = false,
}: {
  checked: boolean | "indeterminate"
  // `shiftKey`: Shift was held, such as to select a range of rows.
  onCheckedChange: (checked: boolean, toggle: { shiftKey: boolean }) => void
  label: string
  disabled?: boolean
  // Row selection boxes stay hidden until the row is hovered or a selection exists.
  rowSelect?: boolean
}) {
  // The click that toggles the box runs before Radix reports the new state.
  const shiftKey = useRef(false)
  return (
    <CheckboxPrimitive.Root
      checked={checked}
      onCheckedChange={(next) => onCheckedChange(next === true, { shiftKey: shiftKey.current })}
      aria-label={label}
      disabled={disabled}
      onClick={(event) => {
        event.stopPropagation()
        shiftKey.current = event.shiftKey
      }}
      className={clsx(s.cbx, rowSelect && s.cb)}
    >
      <CheckboxPrimitive.Indicator>
        {checked === "indeterminate" ? <MinusIcon aria-hidden="true" weight="bold" /> : <CheckIcon aria-hidden="true" weight="bold" />}
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  )
}

// A checkbox with a visible label, for option groups.
export function CheckboxField({
  checked,
  onCheckedChange,
  children,
  disabled,
}: {
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  children: ReactNode
  disabled?: boolean
}) {
  return (
    <label className={s.chk}>
      <CheckboxPrimitive.Root
        checked={checked}
        onCheckedChange={(next) => onCheckedChange(next === true)}
        disabled={disabled}
        className={s.cbx}
      >
        <CheckboxPrimitive.Indicator>
          <CheckIcon aria-hidden="true" weight="bold" />
        </CheckboxPrimitive.Indicator>
      </CheckboxPrimitive.Root>
      <span>{children}</span>
    </label>
  )
}

// Labeled checkboxes that wrap onto as many lines as they need.
export function CheckGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className={s.checks}>
      {children}
    </div>
  )
}
