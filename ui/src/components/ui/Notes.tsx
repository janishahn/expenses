import { t } from "../../i18n/messages"
import { lazy, Suspense, useRef, useState, type KeyboardEvent, type MouseEvent } from "react"
import { PencilSimpleIcon } from "@phosphor-icons/react/PencilSimple"
import Markdown from "react-markdown"
import remarkGfm from "remark-gfm"
import clsx from "clsx"
import { confirmDialog } from "../confirm"
import { IconButton } from "./Button"
import { PeekSection } from "./Peek"
import { MARKDOWN_FOOTNOTES } from "./markdown"
import s from "./kit.module.css"

const NotesEditor = lazy(() => import("./NotesEditor"))
const NO_IMAGES = ["img"]

export function Notes({
  value,
  onSave,
  error,
}: {
  value: string
  onSave: (next: string) => boolean | void | Promise<boolean | void>
  error?: string | null
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const editing = draft !== null
  const open = useRef(false)

  const edit = (text: string) => {
    open.current = true
    setDraft(text)
  }
  const close = () => {
    open.current = false
    setDraft(null)
  }
  const commit = async () => {
    if (draft === null || !open.current) return
    if (draft.trim() === value.trim()) {
      close()
      return
    }
    const submitted = draft
    open.current = false
    const result = await onSave(submitted.trim())
    if (result === false) open.current = true
    else setDraft((current) => (current === submitted ? null : current))
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault()
      event.stopPropagation()
      if (draft === null || draft.trim() === value.trim()) {
        close()
        return
      }
      open.current = false
      void confirmDialog({
        title: t("Discard changes to notes?"),
        confirmLabel: t("Discard"),
        cancelLabel: t("Keep editing"),
      }).then((discard) => {
        if (discard) close()
        else open.current = true
      })
    } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault()
      void commit()
    }
  }
  const onTextClick = (event: MouseEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("a")) return
    edit(value)
  }

  return (
    <PeekSection
      title={t("Notes")}
      action={
        editing || !value ? null : (
          <IconButton icon={PencilSimpleIcon} label={t("Edit notes")} size="small" onClick={() => edit(value)} />
        )
      }
    >
      {editing ? (
        // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- Keys from the editor inside bubble up to this wrapper.
        <div className={clsx(s.notes, s.notesEditing)} onKeyDown={onKeyDown}>
          <Suspense fallback={<div className={s.md}>{draft}</div>}>
            <NotesEditor value={draft} label={t("Notes")} onChange={edit} onBlur={() => void commit()} />
          </Suspense>
        </div>
      ) : value ? (
        // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Edit notes is the keyboard path.
        <div className={clsx(s.notes, s.md, s.notesText)} onClick={onTextClick}>
          <Markdown
            remarkPlugins={[remarkGfm]}
            remarkRehypeOptions={MARKDOWN_FOOTNOTES}
            disallowedElements={NO_IMAGES}
            components={{
              a: ({ node, ...props }) => {
                void node
                // oxlint-disable-next-line jsx-a11y/anchor-has-content -- Markdown passes the link text in props.
                return <a {...props} target="_blank" rel="noreferrer" />
              },
            }}
          >
            {value}
          </Markdown>
        </div>
      ) : (
        <button type="button" className={clsx(s.notes, s.ed, s.faint)} onClick={() => edit("")}>{t("Add notes")}</button>
      )}
      {error ? (
        <span role="alert" className={s.errText}>
          {error}
        </span>
      ) : null}
    </PeekSection>
  )
}
