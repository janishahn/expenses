import { Switch as SwitchPrimitive } from "radix-ui"
import s from "./kit.module.css"

export function SwitchField({ checked, onCheckedChange, children }: { checked: boolean; onCheckedChange: (checked: boolean) => void; children: string }) {
  return (
    <label className={s.switchField}>
      <span>{children}</span>
      <Switch label={children} checked={checked} onCheckedChange={onCheckedChange} />
    </label>
  )
}

export function Switch({
  checked,
  onCheckedChange,
  label,
  labelledBy,
  disabled,
  id,
}: {
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  label?: string
  labelledBy?: string
  disabled?: boolean
  id?: string
}) {
  return (
    <SwitchPrimitive.Root
      id={id}
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-label={label}
      aria-labelledby={labelledBy}
      disabled={disabled}
      className={s.sw}
    />
  )
}
