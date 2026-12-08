import { useRef, useState, type DragEvent, type ReactNode } from "react"
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import clsx from "clsx"
import s from "./kit.module.css"

type Files =
  | { multiple?: false; onFile: (file: File) => void }
  // Several files at once, such as a batch of broker statements.
  | { multiple: true; onFiles: (files: File[]) => void }

// Shown while files are dragged over a page that takes them anywhere; the page's own handler
// takes the drop, so the cue never catches the pointer.
export function PageDropCue({ children }: { children: ReactNode }) {
  return (
    <div className={s.pageDrop} aria-hidden="true">
      <span className={s.pageDropChip}>
        <UploadSimpleIcon />
        {children}
      </span>
    </div>
  )
}

// A dashed target that takes dropped files or opens the file picker.
export function FileDrop({
  accept,
  label,
  disabled = false,
  children,
  ...files
}: {
  accept: string
  // Accessible name of the hidden file input, such as "CSV file".
  label: string
  disabled?: boolean
  // The visible prompt, such as "Drop a CSV file or choose one".
  children: ReactNode
} & Files) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const take = (list: FileList | null | undefined) => {
    const chosen = [...(list ?? [])]
    if (!chosen.length) return
    if (files.multiple) files.onFiles(chosen)
    else files.onFile(chosen[0])
  }
  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={files.multiple}
        aria-label={label}
        hidden
        onChange={(event) => {
          const chosen = event.target.files
          take(chosen)
          event.target.value = ""
        }}
      />
      <button
        type="button"
        className={clsx(s.drop, dragging && s.dropActive)}
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event: DragEvent) => {
          if (!event.dataTransfer.types.includes("Files")) return
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event: DragEvent) => {
          event.preventDefault()
          setDragging(false)
          if (!disabled) take(event.dataTransfer.files)
        }}
      >
        <UploadSimpleIcon aria-hidden="true" />
        {children}
      </button>
    </>
  )
}
