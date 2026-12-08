import { useId, useRef, useState, type PointerEvent } from "react"
import { createPortal } from "react-dom"
import { Popover } from "./Popover"
import s from "./kit.module.css"

// A Glossary term's label with a dotted underline. Hovering it, tapping it, or pressing Enter on it
// opens its definition; a click keeps a hovered definition open until a click elsewhere or Esc.
export function Term({ label, definition }: { label: string; definition: string }) {
  const descriptionId = useId()
  const [open, setOpen] = useState(false)
  const pinned = useRef(false)
  const closing = useRef(0)
  // A hovered note stays while the pointer crosses from the label into it.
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
            // A screen reader hears the definition with the label; the popover is for the eye.
            aria-describedby={descriptionId}
            onPointerEnter={hover(true)}
            onPointerLeave={hover(false)}
            onClick={(event) => {
              if (!open || pinned.current) return
              // Open from hovering: the click pins it instead of closing it.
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
      {/* Outside the label, so a field's label text stays its name. */}
      {createPortal(
        <span id={descriptionId} hidden>
          {definition}
        </span>,
        document.body
      )}
    </>
  )
}
