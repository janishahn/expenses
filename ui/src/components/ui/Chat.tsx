import { formatLocale, t } from "../../i18n/messages"
import { formatDayOfMonth } from "../../app/format"
import {
  createContext,
  forwardRef,
  Fragment,
  memo,
  useContext,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ClipboardEvent,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
  type RefObject,
} from "react"
import type { Element, ElementContent, Root, RootContent } from "hast"
import Markdown, { defaultUrlTransform, type Components } from "react-markdown"
import { Link, useSearchParams } from "react-router-dom"
import remarkGfm from "remark-gfm"
import remarkSmartypants from "remark-smartypants"
import { ArrowBendUpLeftIcon } from "@phosphor-icons/react/ArrowBendUpLeft"
import { ArrowDownIcon } from "@phosphor-icons/react/ArrowDown"
import { ArrowUpIcon } from "@phosphor-icons/react/ArrowUp"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { CheckCircleIcon } from "@phosphor-icons/react/CheckCircle"
import { MinusCircleIcon } from "@phosphor-icons/react/MinusCircle"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { StopIcon } from "@phosphor-icons/react/Stop"
import { WarningCircleIcon } from "@phosphor-icons/react/WarningCircle"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import type { AssistantItem } from "../../app/api-types"
import { messageParts, quoteText, removeQuote, type DraftPart } from "../../app/chat-quotes"
import { maskedTextParts, maskTextAmounts, usePrivacy } from "../../app/privacy"
import { Amount } from "./Amount"
import { Button, IconButton } from "./Button"
import { UNCATEGORIZED } from "./nav"
import { CategoryGlyph, UnknownGlyph } from "./CategoryGlyph"
import { Status } from "./EmptyState"
import { TagChips } from "./TagChip"
import { Menu, MenuItem } from "./Menu"
import { ErrorBody } from "./Panel"
import { Tooltip } from "./Tooltip"
import { useLatest } from "./hooks"
import { MARKDOWN_FOOTNOTES } from "./markdown"
import s from "./kit.module.css"

export type ThreadScroll = { to: "end" } | { to: "question"; question: string; answer: string }

export type ChatThreadHandle = { scrollToLatest: () => void }

const THREAD_PADDING = 16
const TURN_GAP = 24
const QUESTION_TOP = 20
const SELECTION_SETTLE_MS = 200

const AnswerReserve = createContext<{ id: string; questionHeight: number } | null>(null)

export const ChatThread = forwardRef<
  ChatThreadHandle,
  {
    empty: boolean
    announcement: string
    scroll: ThreadScroll | null
    onLatestHiddenChange: (hidden: boolean) => void
    onReply: (quote: string) => void
    children: ReactNode
  }
>(function ChatThread({ empty, announcement, scroll, onLatestHiddenChange, onReply, children }, ref) {
  const threadRef = useRef<HTMLDivElement>(null)
  const seen = useRef<{ width: number; height: number; overflow: number | null; readerTop: number; settledTop: number }>({
    width: 0,
    height: 0,
    overflow: null,
    readerTop: 0,
    settledTop: 0,
  })
  const [reserve, setReserve] = useState<{ id: string; questionHeight: number } | null>(null)
  const columnWidth = () => threadRef.current?.firstElementChild?.clientWidth ?? 0
  const latestOverflow = () => {
    const thread = threadRef.current
    const body = thread?.querySelector("[data-turn-id]:last-of-type > [data-turn-body]")
    if (!thread || !body) return null
    return body.getBoundingClientRect().bottom - thread.getBoundingClientRect().bottom
  }
  const reportLatest = useLatest(() => {
    const thread = threadRef.current
    const overflow = latestOverflow()
    const last = seen.current
    const readingAbove = last.overflow !== null && last.overflow > 0 && thread?.scrollTop === last.settledTop
    if (thread?.clientHeight === last.height && columnWidth() === last.width && !readingAbove) {
      seen.current = { ...last, overflow, readerTop: thread.scrollTop, settledTop: thread.scrollTop }
    }
    onLatestHiddenChange(overflow !== null && overflow > 48)
  })
  useImperativeHandle(ref, () => ({
    scrollToLatest() {
      const thread = threadRef.current
      const overflow = latestOverflow()
      if (!thread || overflow === null) return
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches
      thread.scrollTo({ top: thread.scrollTop + overflow + 24, behavior: reduced ? "auto" : "smooth" })
      onLatestHiddenChange(false)
    },
  }))
  useLayoutEffect(() => {
    const thread = threadRef.current
    if (!thread || !scroll) return
    if (scroll.to === "end") {
      thread.scrollTop = thread.scrollHeight
      return
    }
    const question = thread.querySelector<HTMLElement>(`[data-turn-id="${scroll.question}"]`)
    if (!question) return
    seen.current.overflow = null
    setReserve({ id: scroll.answer, questionHeight: question.getBoundingClientRect().height })
    window.requestAnimationFrame(() => {
      const top = question.getBoundingClientRect().top - thread.getBoundingClientRect().top + thread.scrollTop - QUESTION_TOP
      thread.scrollTo({ top: Math.max(0, top) })
    })
  }, [scroll])
  useEffect(() => {
    const thread = threadRef.current
    if (!thread) return
    const observer = new ResizeObserver(() => {
      const height = thread.clientHeight
      const width = columnWidth()
      if (height === 0) return
      const before = seen.current
      const reflowed = width !== before.width
      const resized = reflowed || height !== before.height
      if (resized && before.overflow !== null) {
        if (!reflowed && thread.scrollTop < before.readerTop) thread.scrollTop = before.readerTop
        const overflow = latestOverflow()
        if (overflow !== null && before.overflow <= 0) {
          thread.scrollTop += Math.max(0, Math.round(overflow - Math.max(before.overflow, -THREAD_PADDING)))
        }
      }
      seen.current = {
        width,
        height,
        overflow: resized ? before.overflow : null,
        readerTop: reflowed ? thread.scrollTop : before.readerTop,
        settledTop: thread.scrollTop,
      }
      reportLatest.current()
    })
    observer.observe(thread)
    if (thread.firstElementChild) observer.observe(thread.firstElementChild)
    return () => observer.disconnect()
  }, [reportLatest])
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => reportLatest.current())
    return () => window.cancelAnimationFrame(frame)
  })
  return (
    <>
      <div
        ref={threadRef}
        role={empty ? undefined : "log"}
        aria-live={empty ? undefined : "off"}
        aria-label={empty ? undefined : t("Conversation")}
        className={s.thread}
        onScroll={() => reportLatest.current()}
      >
        <AnswerReserve.Provider value={reserve}>
          <div className={clsx(s.threadCol, !empty && s.threadTurns)}>
            {children}
            {empty ? null : <ReplyToSelection threadRef={threadRef} onReply={onReply} />}
          </div>
        </AnswerReserve.Provider>
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </>
  )
})

type SelectedPassage = { quote: string; x: number; top: number; bottom: number }

function selectedPassage(thread: HTMLElement, releaseX: number | null): SelectedPassage | null {
  const selection = document.getSelection()
  if (!selection || selection.isCollapsed || selection.rangeCount !== 1) return null
  const range = selection.getRangeAt(0).cloneRange()
  const start = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement
  const answer = start?.closest("[data-quotable]")
  if (!answer || !thread.contains(answer)) return null
  if (!answer.contains(range.endContainer)) {
    const rest = range.cloneRange()
    rest.setStartAfter(answer)
    if (rest.toString().trim()) return null
    range.setEnd(answer, answer.childNodes.length)
  }
  if (Array.from(answer.getElementsByClassName(s.mask)).some((amount) => range.intersectsNode(amount))) return null
  const quote = quoteText(selection.toString())
  const lines = Array.from(range.getClientRects()).filter((line) => line.width > 0)
  if (!quote || lines.length === 0) return null
  return {
    quote,
    x: releaseX ?? lines[lines.length - 1].right,
    top: Math.min(...lines.map((line) => line.top)),
    bottom: Math.max(...lines.map((line) => line.bottom)),
  }
}

function ReplyToSelection({ threadRef, onReply }: { threadRef: RefObject<HTMLDivElement | null>; onReply: (quote: string) => void }) {
  const [passage, setPassage] = useState<SelectedPassage | null>(null)
  const floatRef = useRef<HTMLDivElement>(null)
  const pressedRef = useRef(false)

  useEffect(() => {
    let timer = 0
    let selecting = false
    const show = (delay: number, releaseX: number | null) => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setPassage(threadRef.current && selectedPassage(threadRef.current, releaseX)), delay)
    }
    const onSelectionChange = () => {
      if (selecting || pressedRef.current) return
      if (document.getSelection()?.isCollapsed) setPassage(null)
      show(SELECTION_SETTLE_MS, null)
    }
    const onPointerDown = (event: PointerEvent) => {
      pressedRef.current = event.target instanceof Node && floatRef.current?.contains(event.target) === true
      if (pressedRef.current || event.pointerType !== "mouse" || event.button !== 0) return
      selecting = true
      window.clearTimeout(timer)
      setPassage(null)
    }
    const onPointerEnd = (event: PointerEvent) => {
      if (selecting) show(0, event.clientX)
      selecting = false
    }
    const onResize = () => show(SELECTION_SETTLE_MS, null)
    document.addEventListener("selectionchange", onSelectionChange)
    document.addEventListener("pointerdown", onPointerDown, true)
    document.addEventListener("pointerup", onPointerEnd, true)
    document.addEventListener("pointercancel", onPointerEnd, true)
    window.addEventListener("resize", onResize)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener("selectionchange", onSelectionChange)
      document.removeEventListener("pointerdown", onPointerDown, true)
      document.removeEventListener("pointerup", onPointerEnd, true)
      document.removeEventListener("pointercancel", onPointerEnd, true)
      window.removeEventListener("resize", onResize)
    }
  }, [threadRef])

  useLayoutEffect(() => {
    const float = floatRef.current
    const column = float?.parentElement?.getBoundingClientRect()
    const thread = threadRef.current?.getBoundingClientRect()
    if (!passage || !float || !column || !thread) return
    const touch = window.matchMedia("(pointer: coarse)").matches
    const gap = touch ? 20 : 6
    const below = passage.bottom + gap
    const above = passage.top - gap - float.offsetHeight
    const lowest = thread.bottom - float.offsetHeight - 8
    const top = below <= lowest ? below : !touch && above >= thread.top ? above : lowest
    const left = Math.min(Math.max(passage.x - float.offsetWidth / 2, column.left), column.right - float.offsetWidth)
    float.style.top = `${top - column.top}px`
    float.style.left = `${left - column.left}px`
  }, [passage, threadRef])

  if (!passage) return null
  return (
    <div ref={floatRef} className={clsx(s.floatLayer, s.replyFloat)}>
      <Button
        variant="plain"
        icon={ArrowBendUpLeftIcon}
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => {
          pressedRef.current = false
          document.getSelection()?.removeAllRanges()
          setPassage(null)
          onReply(passage.quote)
        }}
      >
        {t("Reply")}
      </Button>
    </div>
  )
}

export function ChatTurn({ id, from, children }: { id: string; from: "user" | "assistant"; children: ReactNode }) {
  const reserve = useContext(AnswerReserve)
  return (
    <article
      data-turn-id={id}
      aria-label={from === "user" ? t("You") : t("Assistant")}
      className={clsx(s.turn, from === "user" && s.turnUser)}
      style={reserve?.id === id ? { minHeight: `calc(100cqh - ${reserve.questionHeight + QUESTION_TOP + TURN_GAP - THREAD_PADDING}px)` } : undefined}
    >
      <div data-turn-body="" className={s.turnBody}>
        {children}
      </div>
    </article>
  )
}

export function ChatBubble({ enter = false, children }: { enter?: boolean; children: ReactNode }) {
  const [entering] = useState(enter)
  return <div className={clsx(s.bubble, entering && s.bubbleEnter)}>{children}</div>
}

export function ChatImages({ sources }: { sources: string[] }) {
  return (
    <div className={s.chatImages}>
      {sources.map((src, index) => (
        <a key={src} href={src} target="_blank" rel="noreferrer">
          <img src={src} alt={t("Attachment {value}", { value: index + 1 })} loading="lazy" />
        </a>
      ))}
    </div>
  )
}

export function PrivateText({ text }: { text: string }) {
  const privacy = usePrivacy()
  if (!privacy) return text
  return (
    <>
      {maskedTextParts(text).map((part, index) =>
        part.masked ? (
          <Fragment key={index}>
            <span className={s.mask} aria-hidden="true">
              {part.text}
            </span>
            <span className="sr-only">{t("Hidden amount")}</span>
          </Fragment>
        ) : (
          part.text
        )
      )}
    </>
  )
}

export function ChatMessage({ text }: { text: string }) {
  return messageParts(text).map((part, index) =>
    part.quoted ? (
      <blockquote key={index} className={s.quote}>
        <PrivateText text={part.text} />
      </blockquote>
    ) : (
      <div key={index}>
        <PrivateText text={part.text} />
      </div>
    )
  )
}

function maskAmounts(node: Root | Element) {
  const children: (RootContent | ElementContent)[] = []
  for (const child of node.children) {
    if (child.type === "element") {
      if (typeof child.properties.title === "string") child.properties.title = maskTextAmounts(child.properties.title)
      maskAmounts(child)
    }
    if (child.type !== "text") {
      children.push(child)
      continue
    }
    for (const part of maskedTextParts(child.value)) {
      if (!part.masked) {
        children.push({ type: "text", value: part.text })
        continue
      }
      children.push(
        { type: "element", tagName: "span", properties: { className: [s.mask], ariaHidden: "true" }, children: [{ type: "text", value: part.text }] },
        { type: "element", tagName: "span", properties: { className: ["sr-only"] }, children: [{ type: "text", value: t("Hidden amount") }] }
      )
    }
  }
  node.children = children as Element["children"]
}

function rehypeMaskAmounts() {
  return (tree: Root) => maskAmounts(tree)
}

function splitWords(node: Root | Element) {
  if (node.type === "element" && (node.tagName === "code" || node.tagName === "pre")) return
  const children: (RootContent | ElementContent)[] = []
  for (const child of node.children) {
    if (child.type === "element") splitWords(child)
    if (child.type !== "text") {
      children.push(child)
      continue
    }
    for (const part of child.value.split(/(\s+)/)) {
      if (!part) continue
      children.push(
        /^\s+$/.test(part)
          ? { type: "text", value: part }
          : { type: "element", tagName: "span", properties: { className: [s.word] }, children: [{ type: "text", value: part }] }
      )
    }
  }
  node.children = children as Element["children"]
}

function rehypeWords() {
  return (tree: Root) => splitWords(tree)
}

function healPartial(text: string): string {
  if ((text.match(/```/g)?.length ?? 0) % 2) return `${text}\n\`\`\``
  let healed = text
  if ((healed.match(/`/g)?.length ?? 0) % 2) healed += "`"
  if ((healed.match(/\*\*/g)?.length ?? 0) % 2) healed = healed.endsWith("**") ? healed.slice(0, -2) : `${healed}**`
  return healed
}

const TRANSACTION_HREF = /^transaction:(\d+)$/

function TransactionLink({ id, children }: { id: string; children: ReactNode }) {
  const [searchParams] = useSearchParams()
  const next = new URLSearchParams(searchParams)
  next.set("peek", id)
  return (
    <Link to={{ search: next.toString() }} replace={searchParams.has("peek")}>
      {children}
    </Link>
  )
}

const PAGE_PREFIX = "page:"
const PAGE_PATHS = new Map([
  ["dashboard", "/"],
  ["transactions", "/transactions"],
  ["uncategorized", UNCATEGORIZED],
  ["trash", "/transactions/deleted"],
  ["budgets", "/budgets"],
  ["insights", "/insights"],
  ["forecast", "/forecast"],
  ["recurring", "/recurring"],
  ["templates", "/templates"],
  ["rules", "/rules"],
  ["categories", "/categories"],
  ["tags", "/tags"],
  ["what-if", "/scenarios"],
  ["reconcile", "/reconciliation"],
  ["reports", "/reports/builder"],
  ["digest", "/digest"],
  ["settings", "/settings"],
])

const urlTransform = (url: string) =>
  TRANSACTION_HREF.test(url) || url.startsWith(PAGE_PREFIX) ? url : defaultUrlTransform(url)
const REMARK_PLUGINS = [remarkGfm, remarkSmartypants]
const WORD_PLUGINS = [rehypeWords]
const MASK_PLUGINS = [rehypeMaskAmounts]
const MASK_WORD_PLUGINS = [rehypeMaskAmounts, rehypeWords]
const NO_IMAGES = ["img"]
function heading(Tag: "h3" | "h4" | "h5" | "h6"): Components["h1"] {
  return ({ node, ...props }) => {
    void node
    return <Tag {...props} />
  }
}

const MARKDOWN_COMPONENTS: Components = {
  a: ({ node, href, ...props }) => {
    void node
    const transaction = href?.match(TRANSACTION_HREF)
    if (transaction) return <TransactionLink id={transaction[1]}>{props.children}</TransactionLink>
    if (href?.startsWith(PAGE_PREFIX)) {
      const path = PAGE_PATHS.get(href.slice(PAGE_PREFIX.length))
      return path ? <Link to={path}>{props.children}</Link> : props.children
    }
    // oxlint-disable-next-line jsx-a11y/anchor-has-content -- Markdown passes the link text in props.
    if (href?.startsWith("#")) return <a href={href} {...props} />
    return props.children
  },
  h1: heading("h3"),
  h2: heading("h4"),
  h3: heading("h5"),
  h4: heading("h6"),
  h5: heading("h6"),
  table: ({ node, ...props }) => {
    void node
    return (
      <div className={s.chatTable}>
        <table {...props} />
      </div>
    )
  },
}

export const ChatMarkdown = memo(function ChatMarkdown({
  content,
  animate = false,
  partial = false,
}: {
  content: string
  animate?: boolean
  partial?: boolean
}) {
  const [fadeWords] = useState(animate)
  const privacy = usePrivacy()
  return (
    <div data-quotable={partial ? undefined : ""} className={clsx(s.md, s.chatMd)}>
      <Markdown
        remarkPlugins={REMARK_PLUGINS}
        remarkRehypeOptions={MARKDOWN_FOOTNOTES}
        rehypePlugins={privacy ? (fadeWords ? MASK_WORD_PLUGINS : MASK_PLUGINS) : fadeWords ? WORD_PLUGINS : undefined}
        components={MARKDOWN_COMPONENTS}
        urlTransform={urlTransform}
        disallowedElements={NO_IMAGES}
      >
        {partial ? healPartial(content) : content}
      </Markdown>
    </div>
  )
})

export function ChatActions({ children }: { children: ReactNode }) {
  return <div className={s.msgActions}>{children}</div>
}

type ActivityItem = Exclude<AssistantItem, { kind: "text" } | { kind: "approval" }>
type ApprovalItem = Extract<AssistantItem, { kind: "approval" }>

function liveLabel(item: ActivityItem): string {
  if (item.kind === "thinking") return t("Thinking")
  if (item.kind === "note") return item.text
  return item.label
}

function doneLabel(items: ActivityItem[]): string {
  const reads = items.filter((item) => item.kind === "tool").filter((item) => item.state === "done")
  if (reads.length > 1) return t("Reviewed {length} ledger views", { length: reads.length })
  if (reads.length === 1) return reads[0].label
  const seconds = items.reduce((total, item) => total + (item.kind === "thinking" ? (item.seconds ?? 0) : 0), 0)
  if (seconds > 0) return t("Thought for {seconds}s", { seconds })
  const last = items[items.length - 1]
  return !last || last.kind === "thinking" ? t("Thought") : liveLabel(last)
}

function ActivityLabel({ labelKey, text, working }: { labelKey: string; text: string; working: boolean }) {
  const [shown, setShown] = useState({ key: labelKey, text, n: 0 })
  const [leaving, setLeaving] = useState<{ text: string; n: number } | null>(null)
  const [changed, setChanged] = useState(false)
  if (shown.key !== labelKey && shown.text !== text) {
    setLeaving(shown)
    setShown({ key: labelKey, text, n: shown.n + 1 })
    setChanged(true)
  } else if (shown.key !== labelKey || shown.text !== text) {
    setShown({ ...shown, key: labelKey, text })
  }
  return (
    <span className={s.actLabel}>
      {leaving ? (
        <span key={`out-${leaving.n}`} aria-hidden="true" className={clsx(s.actText, s.actOut)} onAnimationEnd={() => setLeaving(null)}>
          <PrivateText text={leaving.text} />
        </span>
      ) : null}
      <span key={shown.n} className={clsx(s.actText, changed && s.actIn, working && s.working)}>
        <PrivateText text={shown.text} />
      </span>
    </span>
  )
}

function StepLead({ item }: { item: ActivityItem }) {
  if (item.kind === "note") return <span className={s.stepLead} />
  if ((item.kind === "tool" && item.state === "running") || (item.kind === "thinking" && item.state === "active")) {
    return <span role="img" aria-label={t("Running")} className={s.stepLead} />
  }
  if (item.kind === "tool" && item.state === "failed") {
    return <WarningCircleIcon role="img" aria-label={t("Failed")} className={clsx(s.stepLead, s.stepFailed)} />
  }
  if (item.kind === "tool" && item.state === "stopped") {
    return <MinusCircleIcon role="img" aria-label={t("Stopped")} className={s.stepLead} />
  }
  return <CheckCircleIcon role="img" aria-label={t("Done")} className={s.stepLead} />
}

function ActivityStep({ item, enter, working }: { item: ActivityItem; enter: boolean; working: boolean }) {
  const [entering] = useState(enter)
  const [summaryOpen, setSummaryOpen] = useState(false)
  const running = working && ((item.kind === "tool" && item.state === "running") || (item.kind === "thinking" && item.state === "active"))
  const privacy = usePrivacy()
  let label: ReactNode
  if (item.kind !== "thinking") label = <PrivateText text={liveLabel(item)} />
  else label = item.state === "active" ? t("Thinking") : item.seconds === null ? t("Thought") : t("Thought for {seconds}s", { seconds: item.seconds })
  if (item.kind === "thinking" && item.text) {
    label = (
      <button type="button" className={s.stepToggle} aria-expanded={summaryOpen} onClick={() => setSummaryOpen((open) => !open)}>
        {label}
        <CaretRightIcon aria-hidden="true" className={s.actCaret} />
      </button>
    )
  }
  return (
    <div className={clsx(s.step, entering && s.stepEnter)}>
      <StepLead item={item} />
      <div>
        <div className={clsx(s.stepLabel, running && s.working)}>{label}</div>
        {item.kind === "tool" && item.detail ? (
          <div className={s.stepDetail}>
            <PrivateText text={item.detail} />
          </div>
        ) : null}
        {item.kind === "thinking" && item.text && summaryOpen ? (
          <div className={clsx(s.md, s.stepDetail, s.stepSummary)}>
            <Markdown
              remarkPlugins={REMARK_PLUGINS}
              remarkRehypeOptions={MARKDOWN_FOOTNOTES}
              rehypePlugins={privacy ? MASK_PLUGINS : undefined}
              components={MARKDOWN_COMPONENTS}
              urlTransform={urlTransform}
              disallowedElements={NO_IMAGES}
            >
              {item.text}
            </Markdown>
          </div>
        ) : null}
      </div>
    </div>
  )
}

export function ChatActivity({ items, working }: { items: ActivityItem[]; working: boolean }) {
  const [open, setOpen] = useState(false)
  const [openedWith, setOpenedWith] = useState<ReadonlySet<string>>(new Set())
  const last = items[items.length - 1]
  const labelKey = working ? (last?.id ?? "start") : "done"
  const text = working ? (last ? liveLabel(last) : t("Thinking")) : doneLabel(items)
  const expandable = items.length > 1 || (last?.kind === "thinking" && last.text !== "") || last?.kind === "tool"
  if (open && items.length === 0) setOpen(false)
  const head = (
    <>
      <ActivityLabel labelKey={labelKey} text={text} working={working} />
      <CaretRightIcon aria-hidden="true" className={clsx(s.actCaret, !expandable && s.actCaretHidden)} />
    </>
  )
  return (
    <div className={s.act}>
      {expandable ? (
        <button
          type="button"
          className={s.actHead}
          aria-expanded={open}
          onClick={() => {
            setOpenedWith(new Set(items.map((item) => item.id)))
            setOpen(!open)
          }}
        >
          {head}
        </button>
      ) : (
        <div className={s.actHead}>{head}</div>
      )}
      {open && expandable ? (
        <div className={s.steps}>
          {items.map((item) => (
            <ActivityStep key={item.id} item={item} enter={working && !openedWith.has(item.id)} working={working} />
          ))}
        </div>
      ) : null}
    </div>
  )
}

const CARD_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })

function cardDate(isoDate: string): string {
  const date = new Date(`${isoDate}T00:00:00Z`)
  const dayMonth = `${formatDayOfMonth(date.getUTCDate())} ${CARD_MONTH.format(date)}`
  return date.getUTCFullYear() === new Date().getFullYear() ? dayMonth : `${dayMonth} ${date.getUTCFullYear()}`
}

const CARD_ROWS = 8

export function ChatApproval({
  item,
  enter,
  disabled,
  categoryColor,
  onDecide,
}: {
  item: ApprovalItem
  enter: boolean
  disabled: boolean
  categoryColor: (categoryId: number) => number | null
  onDecide: (approve: boolean) => void
}) {
  const [entering] = useState(enter)
  const [decidedHere] = useState(item.state === "pending")
  const [allRows, setAllRows] = useState(false)
  const privacy = usePrivacy()
  const { card } = item
  const rows = allRows ? card.rows : card.rows.slice(0, CARD_ROWS)
  let outcome: ReactNode = null
  if (item.state === "applied") {
    outcome = (
      <Status icon={CheckCircleIcon} tone="ok">
        {card.done}
      </Status>
    )
  } else if (item.state === "dismissed") {
    outcome = <Status icon={MinusCircleIcon}>{t("Dismissed")}</Status>
  } else if (item.state === "failed") {
    outcome = (
      <Status icon={WarningCircleIcon} tone="bad" wrap>
        <PrivateText text={item.message ?? t("Not applied")} />
      </Status>
    )
  }
  return (
    <section aria-label={privacy ? maskTextAmounts(card.title) : card.title} data-state={item.state} className={clsx(s.approval, entering && s.approvalEnter)}>
      <div className={s.approvalHead}>
        <b>
          <PrivateText text={card.title} />
        </b>
        {card.meta ? (
          <span>
            <PrivateText text={card.meta} />
          </span>
        ) : null}
      </div>
      <div className={s.approvalRows}>
        {rows.map((row, index) => (
          <div key={index} className={s.approvalRow}>
            {row.category ? (
              <CategoryGlyph color={categoryColor(row.category.id)} icon={row.category.icon} name={row.category.name} />
            ) : row.date ? (
              <UnknownGlyph />
            ) : (
              <span />
            )}
            <div className={s.approvalText}>
              <b>
                <PrivateText text={row.title} />
              </b>
              {row.detail ? (
                <span>
                  <PrivateText text={row.detail} />
                </span>
              ) : null}
              {row.tags.length ? <TagChips names={row.tags} max={row.tags.length} /> : null}
              {row.lines.map((line, index) => (
                <div key={index}>
                  <PrivateText text={line} />
                </div>
              ))}
              {row.date ? <span className={s.approvalSubDate}>{cardDate(row.date)}</span> : null}
            </div>
            <span className={s.approvalDate}>{row.date ? cardDate(row.date) : null}</span>
            <span className={s.approvalAmount}>
              {row.amount_cents !== null ? <Amount cents={row.amount_cents} kind={row.income ? "income" : "expense"} /> : null}
              {row.of_cents !== null ? (
                <span className={s.approvalOf}>
                  {t(" of ")}
                  <Amount cents={row.of_cents} kind="expense" />
                </span>
              ) : null}
            </span>
          </div>
        ))}
        {rows.length < card.rows.length ? (
          <div className={s.approvalMore}>
            <Button variant="ghost" size="small" onClick={() => setAllRows(true)}>{t("Show {value} more", { value: card.rows.length - rows.length })}</Button>
          </div>
        ) : null}
      </div>
      <div className={s.approvalFoot}>
        <span className={s.approvalTotal}>
          {card.total_cents !== null && card.total_of_cents !== null ? (
            <>
              <b>
                <Amount cents={card.total_cents} kind="expense" />
              </b>
              <span className={s.approvalOf}>
                {t(" of ")}
                <Amount cents={card.total_of_cents} kind="expense" />
              </span>
            </>
          ) : null}
        </span>
        {item.state === "pending" ? (
          <div className={s.approvalChoices}>
            <Button variant="ghost" disabled={disabled} onClick={() => onDecide(false)}>{t("Dismiss")}</Button>
            <Button variant="primary" disabled={disabled} onClick={() => onDecide(true)}>
              {card.verb}
            </Button>
          </div>
        ) : (
          <span className={clsx(s.approvalStatus, decidedHere && s.approvalStatusEnter)}>{outcome}</span>
        )}
      </div>
    </section>
  )
}

export type ChatRecentEntry = { id: string; title: string; when: string }

export function ChatRecent({ chats, onOpen }: { chats: ChatRecentEntry[]; onOpen: (id: string) => void }) {
  return (
    <div className={s.chatEmpty}>
      {chats.length > 0 ? (
        <section aria-labelledby="chat-recent-title" className={s.recent}>
          <h2 id="chat-recent-title" className={s.recentTitle}>{t("Recent chats")}</h2>
          {chats.map((chat) => (
            <button key={chat.id} type="button" className={s.recentRow} onClick={() => onOpen(chat.id)}>
              <span className={s.recentText}>
                <PrivateText text={chat.title} />
              </span>
              <span className={s.recentWhen}>{chat.when}</span>
            </button>
          ))}
        </section>
      ) : null}
    </div>
  )
}

export function ChatLoadError({ message, missing }: { message: string; missing: boolean }) {
  return (
    <div className={s.chatEmpty}>
      <ErrorBody message={message} returnTo={missing ? { label: t("New chat"), to: "/assistant" } : undefined} />
    </div>
  )
}

export function ChatRecentMenu({
  chats,
  status,
  onOpen,
  trigger,
}: {
  chats: ChatRecentEntry[]
  status: "loading" | "failed" | "loaded"
  onOpen: (id: string) => void
  trigger: ReactElement
}) {
  let placeholder = t("No chats yet")
  if (status === "loading") placeholder = t("Loading chats")
  else if (status === "failed") placeholder = t("Couldn't load chats")
  return (
    <Menu label={t("Recent chats")} trigger={trigger}>
      {chats.length > 0 ? (
        chats.map((chat) => (
          <MenuItem key={chat.id} end={<span className={s.tab}>{chat.when}</span>} onSelect={() => onOpen(chat.id)}>
            <span className={s.recentText}>
              <PrivateText text={chat.title} />
            </span>
          </MenuItem>
        ))
      ) : (
        <MenuItem disabled>{placeholder}</MenuItem>
      )}
    </Menu>
  )
}

const MAX_COMPOSER_HEIGHT = 160
const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"]

const ComposerField = forwardRef<
  HTMLTextAreaElement,
  {
    part: DraftPart
    label: string
    placeholder?: string
    onChange: (text: string) => void
    onRemoveQuote: () => void
    onSend: () => void
    onPasteImages: (event: ClipboardEvent<HTMLTextAreaElement>) => void
    onFocus?: () => void
    onBlur?: () => void
  }
>(function ComposerField({ part, label, placeholder, onChange, onRemoveQuote, onSend, onPasteImages, onFocus, onBlur }, ref) {
  const fieldRef = useRef<HTMLTextAreaElement>(null)
  useImperativeHandle(ref, () => fieldRef.current as HTMLTextAreaElement)

  useLayoutEffect(() => {
    const element = fieldRef.current
    if (!element) return
    const form = element.form
    if (form) form.style.minHeight = `${form.offsetHeight}px`
    element.style.height = "auto"
    element.style.height = `${Math.min(element.scrollHeight, MAX_COMPOSER_HEIGHT)}px`
    if (form) form.style.minHeight = ""
  }, [part.text])

  return (
    <textarea
      ref={fieldRef}
      data-part={part.id}
      aria-label={label}
      placeholder={placeholder}
      rows={1}
      enterKeyHint="send"
      value={part.text}
      onFocus={onFocus}
      onBlur={onBlur}
      onChange={(event: ChangeEvent<HTMLTextAreaElement>) => onChange(event.target.value)}
      onPaste={onPasteImages}
      onKeyDown={(event: KeyboardEvent<HTMLTextAreaElement>) => {
        if (event.nativeEvent.isComposing) return
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault()
          onSend()
        } else if (event.key === "Backspace" && part.quote !== null && event.currentTarget.selectionEnd === 0) {
          event.preventDefault()
          onRemoveQuote()
        }
      }}
    />
  )
})

export const ChatComposer = forwardRef<
  HTMLTextAreaElement,
  {
    draft: DraftPart[]
    onDraftChange: (draft: DraftPart[]) => void
    onSend: () => void
    onStop: () => void
    busy: boolean
    disabled: boolean
    label: string
    placeholder: string
    onScrollToLatest?: () => void
    images?: { sources: string[]; disabled: boolean; onAdd: (files: File[]) => void; onRemove: (index: number) => void }
  }
>(function ChatComposer({ draft, onDraftChange, onSend, onStop, busy, disabled, label, placeholder, onScrollToLatest, images }, ref) {
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const partsRef = useRef<HTMLDivElement>(null)
  const caretRef = useRef<{ part: number; at: number } | null>(null)
  const [openPart, setOpenPart] = useState<number | null>(null)
  useImperativeHandle(ref, () => inputRef.current as HTMLTextAreaElement)

  useLayoutEffect(() => {
    if (partsRef.current) partsRef.current.scrollTop = partsRef.current.scrollHeight
  }, [draft.length])

  useLayoutEffect(() => {
    const caret = caretRef.current
    if (!caret) return
    caretRef.current = null
    const field = partsRef.current?.querySelector<HTMLTextAreaElement>(`textarea[data-part="${caret.part}"]`) ?? inputRef.current
    field?.focus()
    field?.setSelectionRange(caret.at, caret.at)
  }, [draft, openPart])

  const main = draft[draft.length - 1]
  const canSend = draft.some((part) => part.text.trim()) && !busy && !disabled
  const send = () => {
    if (canSend) onSend()
  }
  const change = (id: number, text: string) => onDraftChange(draft.map((part) => (part.id === id ? { ...part, text } : part)))
  const remove = (id: number) => {
    const { draft: next, into, caret } = removeQuote(draft, id)
    const last = next[next.length - 1]
    const emptyStart = into.quote === null && !into.text
    caretRef.current = emptyStart ? { part: last.id, at: last.text.length } : { part: into.id, at: caret }
    setOpenPart(emptyStart || into === last ? null : into.id)
    onDraftChange(next)
  }
  const reply = (part: DraftPart) => {
    const field = part === main ? inputRef.current : partsRef.current?.querySelector<HTMLTextAreaElement>(`textarea[data-part="${part.id}"]`)
    if (field) {
      field.focus()
      field.setSelectionRange(part.text.length, part.text.length)
      return
    }
    caretRef.current = { part: part.id, at: part.text.length }
    setOpenPart(part.id)
  }
  const pasteImages = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = Array.from(event.clipboardData.files).filter((file) => IMAGE_TYPES.includes(file.type))
    if (!images || images.disabled || disabled || pasted.length === 0) return
    event.preventDefault()
    images.onAdd(pasted)
  }
  return (
    <form
      className={s.composer}
      onSubmit={(event: FormEvent<HTMLFormElement>) => {
        event.preventDefault()
        send()
      }}
    >
      {onScrollToLatest ? (
        <Tooltip label={t("Scroll to latest message")} side="top">
          <button
            type="button"
            aria-label={t("Scroll to latest message")}
            className={s.toLatest}
            onMouseDown={(event) => event.preventDefault()}
            onClick={onScrollToLatest}
          >
            <ArrowDownIcon aria-hidden="true" />
          </button>
        </Tooltip>
      ) : null}
      <div className={s.cmp} data-images={images ? "" : undefined} data-quotes={draft.length > 1 ? "" : undefined}>
        {images && images.sources.length > 0 ? (
          <div className={s.cmpImages}>
            {images.sources.map((src, index) => (
              <div key={src} className={s.cmpImage}>
                <img src={src} alt={t("Attachment {value}", { value: index + 1 })} />
                <IconButton
                  icon={XIcon}
                  size="small"
                  label={t("Remove attachment {value}", { value: index + 1 })}
                  className={s.cmpRemove}
                  onClick={() => images.onRemove(index)}
                />
              </div>
            ))}
          </div>
        ) : null}
        {draft.length > 1 ? (
          <div ref={partsRef} className={s.cmpParts}>
            {draft.map((part, index) => (
              <Fragment key={part.id}>
                {part.quote !== null ? (
                  <div className={s.cmpQuote}>
                    <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => reply(part)}>
                      <span className={s.quote}>
                        <PrivateText text={part.quote} />
                      </span>
                    </button>
                    <IconButton
                      icon={XIcon}
                      size="small"
                      label={t("Remove quote {value}", { value: index })}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => remove(part.id)}
                    />
                  </div>
                ) : null}
                {part !== main && (part.text || openPart === part.id) ? (
                  <ComposerField
                    part={part}
                    label={part.quote === null ? t("Start of the message") : t("Reply to quote {value}", { value: index })}
                    onChange={(text) => change(part.id, text)}
                    onRemoveQuote={() => remove(part.id)}
                    onSend={send}
                    onPasteImages={pasteImages}
                    onFocus={() => setOpenPart(part.id)}
                    onBlur={() => setOpenPart(null)}
                  />
                ) : null}
              </Fragment>
            ))}
          </div>
        ) : null}
        {images ? (
          <>
            <input
              ref={fileRef}
              type="file"
              accept={IMAGE_TYPES.join(",")}
              multiple
              hidden
              onChange={(event: ChangeEvent<HTMLInputElement>) => {
                images.onAdd(Array.from(event.target.files ?? []).filter((file) => IMAGE_TYPES.includes(file.type)))
                event.target.value = ""
              }}
            />
            <IconButton icon={PlusIcon} label={t("Attach images")} disabled={disabled || images.disabled} onClick={() => fileRef.current?.click()} />
          </>
        ) : null}
        <ComposerField
          ref={inputRef}
          part={main}
          label={label}
          placeholder={placeholder}
          onChange={(text) => change(main.id, text)}
          onRemoveQuote={() => remove(main.id)}
          onSend={send}
          onPasteImages={pasteImages}
        />
        <Tooltip label={busy ? t("Stop") : t("Send")} side="top">
          <button
            type={busy ? "button" : "submit"}
            aria-label={busy ? t("Stop") : t("Send")}
            data-busy={busy}
            className={s.send}
            disabled={!busy && !canSend}
            onClick={
              busy
                ? (event) => {
                    event.preventDefault()
                    onStop()
                  }
                : undefined
            }
          >
            <ArrowUpIcon aria-hidden="true" weight="bold" className={s.sendGo} />
            <StopIcon aria-hidden="true" weight="fill" className={s.sendStop} />
          </button>
        </Tooltip>
      </div>
    </form>
  )
})
