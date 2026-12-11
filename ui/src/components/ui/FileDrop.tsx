import { useEffect, useRef, useState, type DragEvent, type ReactNode } from "react"
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import clsx from "clsx"
import { useLatest } from "./hooks"
import s from "./kit.module.css"

type Files =
  | { multiple?: false; onFile: (file: File) => void }
  | { multiple: true; onFiles: (files: File[]) => void }

const carriesFiles = (event: globalThis.DragEvent) => Boolean(event.dataTransfer?.types.includes("Files"))
const dialogOpen = () => document.querySelector('[role="dialog"]') !== null

export function PageFileDrop({ onFiles, children }: { onFiles: (files: File[]) => void; children: ReactNode }) {
  const [dragging, setDragging] = useState(false)
  const take = useLatest(onFiles)
  useEffect(() => {
    let depth = 0
    const enter = (event: globalThis.DragEvent) => {
      if (!carriesFiles(event) || dialogOpen()) return
      depth += 1
      setDragging(true)
    }
    const leave = (event: globalThis.DragEvent) => {
      if (!carriesFiles(event)) return
      depth = Math.max(0, depth - 1)
      if (!depth) setDragging(false)
    }
    const over = (event: globalThis.DragEvent) => {
      if (carriesFiles(event)) event.preventDefault()
    }
    const drop = (event: globalThis.DragEvent) => {
      depth = 0
      setDragging(false)
      if (!carriesFiles(event)) return
      const taken = event.defaultPrevented
      event.preventDefault()
      if (taken || dialogOpen()) return
      const files = [...(event.dataTransfer?.files ?? [])]
      if (files.length) take.current(files)
    }
    window.addEventListener("dragenter", enter)
    window.addEventListener("dragleave", leave)
    window.addEventListener("dragover", over)
    window.addEventListener("drop", drop)
    return () => {
      window.removeEventListener("dragenter", enter)
      window.removeEventListener("dragleave", leave)
      window.removeEventListener("dragover", over)
      window.removeEventListener("drop", drop)
    }
  }, [take])
  return dragging ? (
    <div className={s.pageDrop} aria-hidden="true">
      <span className={s.pageDropChip}>
        <UploadSimpleIcon />
        {children}
      </span>
    </div>
  ) : null
}

export function FileDrop({
  accept,
  label,
  disabled = false,
  children,
  ...files
}: {
  accept: string
  label: string
  disabled?: boolean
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
