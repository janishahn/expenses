import { useId, useRef, useState, type PointerEvent } from "react"
import { createPortal } from "react-dom"
import { Popover } from "./Popover"
import s from "./kit.module.css"

export function Term({ label, definition }: { label: string; definition: string }) {
  const descriptionId = useId()
  const [open, setOpen] = useState(false)
  const pinned = useRef(false)
  const closing = useRef(0)
  const hover = (next: boolean) => (event: PointerEvent) => {
    if (event.pointerType !== "mouse" || pinned.current) return
    window.clearTimeout(closing.current)
    if (next) setOpen(true)
    else closing.current = window.setTimeout(() => setOpen(false), 120)
  }
  return (
    <>
      <Popover
        note
        label={label}
        open={open}
        onPointerEnter={hover(true)}
        onPointerLeave={hover(false)}
        onOpenChange={(next) => {
          window.clearTimeout(closing.current)
          pinned.current = next
          setOpen(next)
        }}
        trigger={
          <button
            type="button"
            className={s.term}
            aria-describedby={descriptionId}
            onPointerEnter={hover(true)}
            onPointerLeave={hover(false)}
            onClick={(event) => {
              if (!open || pinned.current) return
              event.preventDefault()
              pinned.current = true
            }}
          >
            {label}
          </button>
        }
      >
        {definition}
      </Popover>
      {createPortal(
        <span id={descriptionId} hidden>
          {definition}
        </span>,
        document.body
      )}
    </>
  )
}
