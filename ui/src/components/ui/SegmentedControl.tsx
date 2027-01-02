import type { Icon } from "@phosphor-icons/react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { useRef, type KeyboardEvent } from "react"
import { t } from "../../i18n/messages"
import { Button } from "./Button"
import { useInlineSize } from "./chart-pointer"
import { useIsDesktop } from "./layout-state"
import { Menu, MenuItem } from "./Menu"
import s from "./kit.module.css"

export type SegmentOption<T extends string> = {
  value: T
  label: string
  accessibleLabel?: string
  icon?: Icon
  iconOnly?: boolean
  count?: number | "–"
  disabled?: boolean
}

export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  label,
  fullWidth = false,
}: {
  value: T
  options: ReadonlyArray<SegmentOption<T>>
  onChange: (value: T) => void
  label: string
  fullWidth?: boolean
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([])
  const onKeyDown = (event: KeyboardEvent, index: number) => {
    const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0
    if (!step) return
    event.preventDefault()
    let next = (index + step + options.length) % options.length
    while (options[next].disabled && next !== index) next = (next + step + options.length) % options.length
    if (next === index) return
    onChange(options[next].value)
    refs.current[next]?.focus()
  }
  return (
    <span role="radiogroup" aria-label={label} className={s.seg} data-full={fullWidth || undefined}>
      {options.map((option, index) => {
        const checked = option.value === value
        const IconComponent = option.icon
        const accessibleLabel = option.iconOnly ? option.label : option.accessibleLabel
        return (
          <button
            key={option.value}
            ref={(node) => {
              refs.current[index] = node
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={accessibleLabel}
            title={accessibleLabel}
            tabIndex={checked ? 0 : -1}
            disabled={option.disabled}
            className={s.segItem}
            onClick={() => onChange(option.value)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {IconComponent ? <IconComponent aria-hidden="true" /> : null}
            {option.iconOnly ? null : option.label}
            {option.count != null ? <span className={s.segCount}>{option.count}</span> : null}
          </button>
        )
      })}
    </span>
  )
}

export type RangeOption<T extends string> = {
  value: T
  label: string
  menuLabel: string
  compact?: { label: string; accessibleLabel: string } | { icon: Icon; iconOnly: true }
}

export function ChartRangeControl<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T
  options: RangeOption<T>[]
  onChange: (value: T) => void
}) {
  const isDesktop = useIsDesktop()
  const row = useRef<HTMLSpanElement>(null)
  const width = useInlineSize(row, !isDesktop)
  const label = t("Range")
  if (isDesktop) return <SegmentedControl label={label} value={value} options={options} onChange={onChange} />

  const requiredWidth = 44 * options.length + 2 * (options.length - 1) + 4
  return (
    <span ref={row} className={s.chartRange}>
      {width > 0 && width < requiredWidth ? (
        <Menu
          label={label}
          trigger={
            <Button className={s.rangeTrigger}>
              {label}
              <span className={s.sp} />
              {options.find((option) => option.value === value)?.menuLabel}
              <CaretDownIcon aria-hidden="true" />
            </Button>
          }
        >
          {options.map((option) => (
            <MenuItem key={option.value} checked={value === option.value} onSelect={() => onChange(option.value)}>
              {option.menuLabel}
            </MenuItem>
          ))}
        </Menu>
      ) : (
        <SegmentedControl
          label={label}
          value={value}
          options={options.map((option) => ({ ...option, ...option.compact }))}
          onChange={onChange}
          fullWidth
        />
      )}
    </span>
  )
}
