import type { ReactElement, ReactNode } from "react"
import { Tooltip as TooltipPrimitive } from "radix-ui"
import clsx from "clsx"
import s from "./kit.module.css"

export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <TooltipPrimitive.Provider delayDuration={500} skipDelayDuration={400} disableHoverableContent>
      {children}
    </TooltipPrimitive.Provider>
  )
}

export function Tooltip({
  label,
  children,
  side = "bottom",
  disabled = false,
}: {
  label: ReactNode
  children: ReactElement
  side?: "top" | "bottom" | "left" | "right"
  disabled?: boolean
}) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger
        asChild
        onPointerMove={(event) => {
          if (disabled) event.preventDefault()
        }}
        onFocus={(event) => {
          if (disabled || !event.currentTarget.matches(":focus-visible")) event.preventDefault()
        }}
      >
        {children}
      </TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side={side}
          sideOffset={6}
          collisionPadding={8}
          className={clsx(s.floatLayer, s.tip)}
        >
          {label}
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  )
}
