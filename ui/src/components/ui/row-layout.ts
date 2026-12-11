import type { CSSProperties, KeyboardEvent, MouseEvent, ReactNode } from "react"

export type Columns = {
  columns: string
  narrowColumns?: string
  tightColumns?: string
  mobileColumns?: string
}

export function columnStyle({ columns, narrowColumns, tightColumns, mobileColumns }: Columns): CSSProperties {
  return {
    "--cols": columns,
    "--cols-narrow": narrowColumns,
    "--cols-tight": tightColumns,
    "--cols-mobile": mobileColumns ?? tightColumns ?? narrowColumns,
  } as CSSProperties
}

export function columnAttrs({ narrowColumns, tightColumns, mobileColumns }: Columns) {
  return {
    "data-cols-narrow": narrowColumns ? "" : undefined,
    "data-cols-tight": tightColumns ? "" : undefined,
    "data-cols-mobile": mobileColumns || tightColumns || narrowColumns ? "" : undefined,
  }
}

export type RowProps = Columns & {
  children: ReactNode
  onOpen?: (open: { shiftKey: boolean }) => void
  selected?: boolean
  dim?: boolean
  label?: string
}

export function rowProps({ onOpen, selected = false, label, ...columns }: Omit<RowProps, "children" | "dim">) {
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.target !== event.currentTarget) return
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault()
      onOpen?.({ shiftKey: event.shiftKey })
    }
  }
  return {
    role: "listitem",
    ...columnAttrs(columns),
    "data-clickable": onOpen ? "" : undefined,
    "data-selected": selected ? "" : undefined,
    "aria-current": selected ? ("true" as const) : undefined,
    "aria-label": label,
    tabIndex: onOpen ? 0 : undefined,
    onClick: onOpen
      ? (event: MouseEvent<HTMLDivElement>) => {
          if (!event.currentTarget.contains(event.target as Node)) return
          if ((event.target as HTMLElement).closest("button, a, input, [role='checkbox'], [role='switch']") && event.target !== event.currentTarget) return
          onOpen({ shiftKey: event.shiftKey })
        }
      : undefined,
    onKeyDown: onOpen ? onKeyDown : undefined,
  }
}
