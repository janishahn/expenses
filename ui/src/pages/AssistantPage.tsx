import { formatLocale, t } from "../i18n/messages"
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useSearchParams } from "react-router-dom"
import { ArrowClockwiseIcon } from "@phosphor-icons/react/ArrowClockwise"
import { CheckIcon } from "@phosphor-icons/react/Check"
import { ClockCounterClockwiseIcon } from "@phosphor-icons/react/ClockCounterClockwise"
import { CopyIcon } from "@phosphor-icons/react/Copy"
import { MinusCircleIcon } from "@phosphor-icons/react/MinusCircle"
import { NotePencilIcon } from "@phosphor-icons/react/NotePencil"
import { WarningCircleIcon } from "@phosphor-icons/react/WarningCircle"
import {
  assistantImageUrl,
  fetchAssistantCapabilities,
  fetchAssistantChat,
  fetchAssistantChats,
  followAssistantTurn,
  getApiErrorMessage,
  isApiErrorStatus,
  stopAssistantTurn,
  streamAssistantDecision,
  streamAssistantMessage,
  streamAssistantRetry,
} from "../app/api"
import type { AssistantChat, AssistantChatSummary, AssistantItem, AssistantStreamEvent, AssistantTurnStatus } from "../app/api-types"
import { copyText } from "../app/clipboard"
import { invalidateTransactionData } from "../app/transactions"
import { maskTextAmounts, usePrivacy } from "../app/privacy"
import { useCategoryColors } from "../app/category-colors"
import { Button, IconButton } from "../components/ui/Button"
import {
  ChatActions,
  ChatActivity,
  ChatApproval,
  ChatBubble,
  ChatComposer,
  ChatImages,
  ChatLoadError,
  ChatMarkdown,
  ChatRecent,
  ChatRecentMenu,
  ChatThread,
  ChatTurn,
  PrivateText,
  type ChatRecentEntry,
} from "../components/ui/Chat"
import { Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { LoadingBody, Panel } from "../components/ui/Panel"
import { PeekLayout } from "../components/ui/Peek"

// An image shown with a question. One attached on this page keeps its file, so a
// message the server never received can be sent again.
type Attachment = { src: string; file?: File }

type Turn = {
  key: string
  userText: string
  images: Attachment[]
  items: AssistantItem[]
  status: AssistantTurnStatus | "streaming"
  error: string | null
  // Streamed on this page, so its question and words animate in.
  live: boolean
  // The server has the question, so Retry answers it again there.
  received: boolean
}

type ActivityItem = Exclude<AssistantItem, { kind: "text" } | { kind: "approval" }>
type TextItem = Extract<AssistantItem, { kind: "text" }>
type ApprovalItem = Extract<AssistantItem, { kind: "approval" }>
type Segment =
  | { kind: "activity"; key: string; items: ActivityItem[] }
  | { kind: "text"; key: string; item: TextItem }
  | { kind: "approval"; key: string; item: ApprovalItem }

const CHATS_KEY = ["assistant", "chats"]
// The most images one question carries, as the server allows.
const MAX_IMAGES = 4
const SAVED_FAILURE = t("This answer didn't finish.")
const LOST_CONNECTION = t("The connection to the server was lost. Try again.")

let turnCounter = 0
function scrollBehavior(): ScrollBehavior {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"
}

function nextTurnKey(): string {
  turnCounter += 1
  return `live-${turnCounter}`
}

// The chat's saved turns, then the one still running, which a stream then follows.
function savedTurns(chat: AssistantChat): Turn[] {
  const turns: Turn[] = chat.turns.map((turn) => ({
    key: `turn-${turn.id}`,
    userText: turn.user_text,
    images: turn.images.map((id) => ({ src: assistantImageUrl(id) })),
    items: turn.items,
    status: turn.status,
    error: turn.status === "failed" ? (turn.error ?? SAVED_FAILURE) : null,
    live: false,
    received: true,
  }))
  if (!chat.running) return turns
  return [
    ...turns,
    {
      key: nextTurnKey(),
      userText: chat.running.user_text,
      images: chat.running.images.map((id) => ({ src: assistantImageUrl(id) })),
      items: chat.running.items,
      status: "streaming",
      error: null,
      live: true,
      received: true,
    },
  ]
}

// The first activity line takes over from the placeholder shown before any step arrives.
const FIRST_ACTIVITY = "activity"

// Steps between answer text and approval cards fold into one activity line each.
function segments(items: AssistantItem[]): Segment[] {
  const result: Segment[] = []
  for (const item of items) {
    if (item.kind === "text" || item.kind === "approval") {
      result.push(item.kind === "text" ? { kind: "text", key: item.id, item } : { kind: "approval", key: item.id, item })
      continue
    }
    const last = result[result.length - 1]
    if (last?.kind === "activity") last.items.push(item)
    else result.push({ kind: "activity", key: result.length === 0 ? FIRST_ACTIVITY : item.id, items: [item] })
  }
  return result
}

function applyEvents(turn: Turn, events: AssistantStreamEvent[]): Turn {
  let { items, status, error } = turn
  for (const event of events) {
    if (event.type === "item") {
      const found = items.some((item) => item.id === event.item.id)
      items = found ? items.map((item) => (item.id === event.item.id ? event.item : item)) : [...items, event.item]
    } else if (event.type === "delta") {
      items = items.map((item) =>
        item.id === event.id && item.kind !== "tool" && item.kind !== "approval" ? { ...item, text: item.text + event.text } : item
      )
    } else if (event.type === "end") {
      status = event.status
      error = event.status === "failed" ? (event.message ?? SAVED_FAILURE) : null
    }
  }
  return { ...turn, items, status, error }
}

// What a stopped or broken stream leaves open, settled the way the server saves it.
function settle(items: AssistantItem[], status: AssistantTurnStatus): AssistantItem[] {
  return items.map((item) => {
    if (item.kind === "tool" && item.state === "running") return { ...item, state: status === "stopped" ? "stopped" : "failed" }
    if ((item.kind === "thinking" || item.kind === "note") && item.state === "active") return { ...item, state: "done" }
    if (item.kind === "text" && item.state === "streaming") return { ...item, state: "done" }
    if (item.kind === "approval" && item.state === "pending") return { ...item, state: "dismissed" }
    return item
  })
}

function answerText(items: AssistantItem[]): string {
  return items
    .filter((item) => item.kind === "text")
    .map((item) => item.text)
    .join("\n\n")
}

// What a screen reader hears when an answer ends: its words without Markdown, then the
// changes it proposes.
function announcedAnswer(items: AssistantItem[]): string {
  const words = answerText(items)
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^[\s|:-]+$/gm, "")
    .replace(/^\s*(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "")
    .replace(/[*_`~|]/g, "")
  const changes = items.flatMap((item) => (item.kind === "approval" && item.state === "pending" ? [item.card.title] : []))
  return [words, ...changes].join(" ").replace(/\s+/g, " ").trim()
}

// Sending a new message leaves open cards undecided; the server dismisses them the same way.
function dismissPending(turn: Turn): Turn {
  if (!turn.items.some((item) => item.kind === "approval" && item.state === "pending")) return turn
  return { ...turn, items: turn.items.map((item) => (item.kind === "approval" && item.state === "pending" ? { ...item, state: "dismissed" } : item)) }
}

function changedData(items: AssistantItem[]): boolean {
  return items.some((item) => item.kind === "approval" && item.state === "applied")
}

const WEEKDAY = new Intl.DateTimeFormat(formatLocale("en-US"), { weekday: "short" })
// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short" })

// "Today", "Yesterday", "Mon", "8 Oct", "8 Oct 2025". The server stores UTC without a zone.
function chatWhen(updatedAt: string, now: Date): string {
  const date = new Date(/(Z|[+-]\d\d:\d\d)$/.test(updatedAt) ? updatedAt : `${updatedAt}Z`)
  const days = Math.round(
    (new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() -
      new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()) /
      86_400_000
  )
  if (days <= 0) return t("Today")
  if (days === 1) return t("Yesterday")
  if (days < 7) return WEEKDAY.format(date)
  const dayMonth = `${date.getDate()} ${SHORT_MONTH.format(date)}`
  return date.getFullYear() === now.getFullYear() ? dayMonth : `${dayMonth} ${date.getFullYear()}`
}

function recentEntries(chats: AssistantChatSummary[] | undefined): ChatRecentEntry[] {
  const now = new Date()
  return (chats ?? []).map((chat) => ({ id: chat.id, title: chat.title, when: chatWhen(chat.updated_at, now) }))
}

function CopyButton({ copied, label, onCopy }: { copied: boolean; label: string; onCopy: () => void }) {
  return <IconButton icon={copied ? CheckIcon : CopyIcon} size="small" label={copied ? t("Copied") : label} onClick={onCopy} />
}

// One chat. The page remounts it to open another chat, so its state never mixes two chats.
function Conversation({
  initialChat,
  recent,
  onOpen,
  onChatStarted,
}: {
  initialChat: string | null
  recent: ChatRecentEntry[]
  onOpen: (id: string) => void
  onChatStarted: (id: string) => void
}) {
  const categoryColors = useCategoryColors()
  const queryClient = useQueryClient()
  const [turns, setTurns] = useState<Turn[]>([])
  const [loading, setLoading] = useState(initialChat !== null)
  // A missing chat, such as one past its retention, can't come back with Retry.
  const [loadError, setLoadError] = useState<{ message: string; missing: boolean } | null>(null)
  const [input, setInput] = useState("")
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [busy, setBusy] = useState(false)
  const [showScrollToBottom, setShowScrollToBottom] = useState(false)
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState("")
  const [answerReserve, setAnswerReserve] = useState<{ key: string; px: number } | null>(null)
  const chatIdRef = useRef(initialChat)
  const abortRef = useRef<AbortController | null>(null)
  // Stop was pressed for the answer being read; a turn the server starts after it stops too.
  const stopRef = useRef(false)
  // The connection dropped mid-answer and the chat couldn't be reloaded, so it reloads
  // when the page is visible again.
  const lostRef = useRef(false)
  // Follows the chat's running answer; set once runStream exists.
  const followRef = useRef<(id: string) => void>(() => {})
  const inputRef = useRef<HTMLTextAreaElement | null>(null)
  const threadRef = useRef<HTMLDivElement | null>(null)
  const pendingScrollRef = useRef<string | null>(null)
  const scrollToEndRef = useRef(false)
  const copyTimerRef = useRef<number | null>(null)
  const queueRef = useRef<AssistantStreamEvent[]>([])
  const frameRef = useRef<number | null>(null)
  // Previews of attached files, released when the chat closes.
  const objectUrlsRef = useRef<string[]>([])
  const capabilities = useQuery({ queryKey: ["assistant", "capabilities"], queryFn: fetchAssistantCapabilities })
  // Privacy mode masks amounts in the conversation; copying keeps the exact text.
  const privacy = usePrivacy()
  const isDesktop = useIsDesktop()
  // A chat that is loading or failed to load takes no new message.
  const blocked = loading || loadError !== null

  // Leaving the chat stops reading its answer; the server runs it on and saves it.
  useEffect(() => {
    // The list grows in place as images are attached.
    const objectUrls = objectUrlsRef.current
    return () => {
      abortRef.current?.abort()
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current)
      if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current)
      for (const url of objectUrls) URL.revokeObjectURL(url)
    }
  }, [])

  useEffect(() => {
    if (!initialChat) return
    let cancelled = false
    fetchAssistantChat(initialChat)
      .then((chat) => {
        if (cancelled) return
        scrollToEndRef.current = true
        setTurns(savedTurns(chat))
        if (chat.running) followRef.current(chat.id)
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setLoadError({ message: getApiErrorMessage(error, t("This chat couldn't be loaded.")), missing: isApiErrorStatus(error, 404) })
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [initialChat])

  // Sending scrolls the question to the top of the thread and reserves just enough
  // space below it for the reply to render in reading position; the reserve is
  // consumed as the answer grows. An opened chat starts at its latest turn.
  useLayoutEffect(() => {
    const thread = threadRef.current
    if (!thread) return
    if (scrollToEndRef.current) {
      scrollToEndRef.current = false
      thread.scrollTop = thread.scrollHeight
      return
    }
    const key = pendingScrollRef.current
    const userEl = key ? thread.querySelector<HTMLElement>(`[data-turn-id="${key}-q"]`) : null
    if (!key || !userEl) return
    pendingScrollRef.current = null
    setAnswerReserve({ key, px: Math.max(0, thread.clientHeight - userEl.offsetHeight - 60) })
    window.requestAnimationFrame(() => {
      const top = userEl.getBoundingClientRect().top - thread.getBoundingClientRect().top + thread.scrollTop - 20
      thread.scrollTo({ top: Math.max(0, top) })
    })
  }, [turns])

  // The newest turn can be taller than its content (the answer reserve),
  // so the return-to-latest control keys off where rendered content actually ends.
  const latestContentOverflow = useCallback(() => {
    const thread = threadRef.current
    const body = thread?.querySelector("[data-turn-id]:last-of-type > [data-turn-body]")
    if (!thread || !body) return null
    return body.getBoundingClientRect().bottom - thread.getBoundingClientRect().bottom
  }, [])

  const updateScrollPill = useCallback(() => {
    const overflow = latestContentOverflow()
    setShowScrollToBottom(overflow !== null && overflow > 48)
  }, [latestContentOverflow])

  useEffect(() => {
    const frame = window.requestAnimationFrame(updateScrollPill)
    return () => window.cancelAnimationFrame(frame)
  }, [turns, updateScrollPill])

  const scrollToBottom = useCallback(() => {
    const thread = threadRef.current
    const overflow = latestContentOverflow()
    if (!thread || overflow === null) return
    thread.scrollTo({ top: thread.scrollTop + overflow + 24, behavior: scrollBehavior() })
    setShowScrollToBottom(false)
  }, [latestContentOverflow])

  // Stream events land once per frame, so a fast stream renders at most one update per frame.
  const flush = useCallback(() => {
    if (frameRef.current !== null) {
      window.cancelAnimationFrame(frameRef.current)
      frameRef.current = null
    }
    const events = queueRef.current
    if (events.length === 0) return
    queueRef.current = []
    setTurns((prev) => prev.map((turn, index) => (index === prev.length - 1 ? applyEvents(turn, events) : turn)))
  }, [])

  const runStream = useCallback(
    async (stream: (signal: AbortSignal) => AsyncGenerator<AssistantStreamEvent>, following = false) => {
      const controller = new AbortController()
      abortRef.current = controller
      stopRef.current = false
      lostRef.current = false
      setBusy(true)
      setAnnouncement(t("Thinking"))
      const fresh: Turn = { key: "", userText: "", images: [], items: [], status: "streaming", error: null, live: true, received: true }
      // A copy of the turn's events, for the announcement once it ends.
      let local = fresh
      let failure: string | null = null
      // Once the server has the turn, it answers whether or not this page reads along.
      let received = following
      const started = (chatId: string) => {
        received = true
        // Following replays the start line; only a new chat changes the URL and Recents.
        if (chatIdRef.current !== chatId) {
          chatIdRef.current = chatId
          onChatStarted(chatId)
          void queryClient.invalidateQueries({ queryKey: CHATS_KEY })
        }
        setTurns((prev) => prev.map((turn, index) => (index === prev.length - 1 ? { ...turn, received: true } : turn)))
        if (stopRef.current) void stopAssistantTurn(chatId).catch(() => {})
      }
      // Leaving skips the refresh at the end, but an approved change already touched the ledger.
      const detach = () => {
        if (changedData(local.items)) invalidateTransactionData(queryClient)
        return local
      }
      let open: typeof stream | null = stream
      while (open) {
        const current = open
        open = null
        let events = 0
        try {
          for await (const event of current(controller.signal)) {
            events += 1
            if (event.type === "start") {
              started(event.chat_id)
              continue
            }
            local = applyEvents(local, [event])
            queueRef.current.push(event)
            if (frameRef.current === null) frameRef.current = window.requestAnimationFrame(flush)
          }
        } catch (error) {
          if (!controller.signal.aborted) failure = error instanceof Error ? error.message : LOST_CONNECTION
        }
        if (controller.signal.aborted) return detach()
        flush()
        const id = chatIdRef.current
        if (local.status !== "streaming" || !received || !id) break
        // The stream broke off mid-answer, so the chat shows what the server saved, or
        // follows the answer if it is still running.
        try {
          const chat = await fetchAssistantChat(id)
          if (controller.signal.aborted) return detach()
          setTurns(savedTurns(chat))
          if (chat.running && events > 0) {
            local = fresh
            failure = null
            open = (signal) => followAssistantTurn(id, signal)
          } else if (!chat.running) {
            const last = chat.turns[chat.turns.length - 1]
            if (last) local = { ...fresh, items: last.items, status: last.status, error: last.error }
          }
        } catch {
          // Retry then reloads instead of answering again.
          failure = LOST_CONNECTION
          lostRef.current = true
        }
      }
      flush()
      abortRef.current = null
      setBusy(false)
      void queryClient.invalidateQueries({ queryKey: CHATS_KEY })
      // An approved change touched the ledger, so the views showing it refetch.
      if (local.items.some((item) => item.kind === "approval" && item.state === "applied")) invalidateTransactionData(queryClient)
      let status: AssistantTurnStatus = "failed"
      let error = failure ?? LOST_CONNECTION
      if (local.status !== "streaming") {
        status = local.status
        error = local.error ?? SAVED_FAILURE
      }
      setTurns((prev) =>
        prev.map((turn, index) =>
          index === prev.length - 1
            ? { ...turn, status, error: status === "failed" ? error : null, items: status === "completed" ? turn.items : settle(turn.items, status) }
            : turn
        )
      )
      if (status === "completed") setAnnouncement(announcedAnswer(local.items))
      else if (status === "stopped") setAnnouncement(t("Stopped"))
      else setAnnouncement(error)
      return local
    },
    [flush, onChatStarted, queryClient]
  )

  // Shows the chat as the server has it, and follows its answer if one is still running.
  const reload = useCallback(
    (id: string) => {
      if (abortRef.current) return
      // Send, Retry, and approvals wait for the transcript, whose answer may still run.
      const controller = new AbortController()
      abortRef.current = controller
      setBusy(true)
      const settle = () => {
        if (abortRef.current !== controller) return false
        abortRef.current = null
        setBusy(false)
        return chatIdRef.current === id
      }
      void fetchAssistantChat(id).then(
        (chat) => {
          if (!settle()) return
          setTurns(savedTurns(chat))
          if (chat.running) void runStream((signal) => followAssistantTurn(id, signal), true)
        },
        () => {
          if (settle()) lostRef.current = true
        }
      )
    },
    [runStream]
  )

  useEffect(() => {
    followRef.current = (id) => void runStream((signal) => followAssistantTurn(id, signal), true)
  }, [runStream])

  // A phone can drop the connection while the page is in the background.
  useEffect(() => {
    const onVisible = () => {
      const id = chatIdRef.current
      if (document.visibilityState !== "visible" || !lostRef.current || !id || abortRef.current) return
      lostRef.current = false
      reload(id)
    }
    document.addEventListener("visibilitychange", onVisible)
    return () => document.removeEventListener("visibilitychange", onVisible)
  }, [reload])

  const stop = useCallback(() => {
    stopRef.current = true
    const id = chatIdRef.current
    if (id) void stopAssistantTurn(id).catch(() => {})
  }, [])

  const sendMessage = useCallback(
    (raw: string, images: Attachment[]) => {
      const text = raw.trim()
      if (!text || abortRef.current || blocked) return
      const key = nextTurnKey()
      pendingScrollRef.current = key
      setTurns((prev) => [
        ...prev.map(dismissPending),
        { key, userText: text, images, items: [], status: "streaming", error: null, live: true, received: false },
      ])
      setInput("")
      setAttachments([])
      if (isDesktop) window.requestAnimationFrame(() => inputRef.current?.focus())
      const id = chatIdRef.current
      const files = images.flatMap((image) => (image.file ? [image.file] : []))
      void runStream((signal) => streamAssistantMessage(id, text, files, signal))
    },
    [blocked, isDesktop, runStream]
  )

  const addImages = useCallback((files: File[]) => {
    setAttachments((prev) => {
      const added = files.slice(0, MAX_IMAGES - prev.length).map((file) => ({ src: URL.createObjectURL(file), file }))
      objectUrlsRef.current.push(...added.map((image) => image.src))
      return [...prev, ...added]
    })
  }, [])

  // Answers the last question again, replacing its answer.
  const retryLast = useCallback(() => {
    const id = chatIdRef.current
    const last = turns[turns.length - 1]
    if (!last || abortRef.current) return
    // A message the server never received has no turn to retry, so it is sent again.
    if (!id || !last.received) {
      setTurns((prev) => prev.slice(0, -1))
      sendMessage(last.userText, last.images)
      return
    }
    // The server had the question when the connection dropped, so its answer may have
    // finished or still be running.
    if (last.status === "failed" && last.error === LOST_CONNECTION) {
      reload(id)
      return
    }
    pendingScrollRef.current = last.key
    setTurns((prev) =>
      prev.map((turn, index) => (index === prev.length - 1 ? { ...turn, items: [], status: "streaming", error: null, live: true } : turn))
    )
    void runStream((signal) => streamAssistantRetry(id, signal))
  }, [reload, runStream, sendMessage, turns])

  // Approving applies the change on the server before the same turn continues.
  const decide = useCallback(
    (itemId: string, approve: boolean) => {
      const id = chatIdRef.current
      if (!id || abortRef.current) return
      setTurns((prev) => prev.map((turn, index) => (index === prev.length - 1 ? { ...turn, status: "streaming", error: null, live: true } : turn)))
      void runStream((signal) => streamAssistantDecision(id, itemId, approve, signal)).then((received) => {
        if (received.items.some((item) => item.id === itemId)) return
        // The stream ended before the card's new state arrived, but the server may have
        // applied it already, so show the saved chat. If that fails too, the card stays.
        if (approve) invalidateTransactionData(queryClient)
        reload(id)
      })
    },
    [queryClient, reload, runStream]
  )

  const handleCopy = useCallback((key: string, content: string) => {
    void copyText(content).then((copied) => {
      if (!copied) return
      setCopiedKey(key)
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current)
      copyTimerRef.current = window.setTimeout(() => setCopiedKey(null), 2000)
    })
  }, [])

  const empty = turns.length === 0
  const lastIndex = turns.length - 1
  let body: ReactNode
  if (loading) {
    body = <LoadingBody label={t("Loading chat")} />
  } else if (loadError) {
    body = <ChatLoadError message={loadError.message} missing={loadError.missing} />
  } else if (empty) {
    body = <ChatRecent chats={recent.slice(0, 5)} onOpen={onOpen} />
  } else {
    body = turns.map((turn, index) => {
      const streaming = turn.status === "streaming"
      const parts = segments(turn.items)
      if (streaming && parts.length === 0) parts.push({ kind: "activity", key: FIRST_ACTIVITY, items: [] })
      const answer = answerText(turn.items)
      const isLast = index === lastIndex
      // An answer that changed data can't run again; undoing goes through the Assistant.
      // A question with images can't run on a model that takes none.
      const canRetry =
        isLast && !changedData(turn.items) && !(turn.images.length > 0 && capabilities.data?.images === false)
      return [
        <ChatTurn key={`${turn.key}-q`} id={`${turn.key}-q`} from="user">
          <ChatBubble enter={turn.live}>
            {turn.images.length > 0 ? <ChatImages sources={turn.images.map((image) => image.src)} /> : null}
            <PrivateText text={turn.userText} />
          </ChatBubble>
          <ChatActions>
            <CopyButton copied={copiedKey === `${turn.key}-q`} label={t("Copy message")} onCopy={() => handleCopy(`${turn.key}-q`, turn.userText)} />
          </ChatActions>
        </ChatTurn>,
        <ChatTurn key={turn.key} id={turn.key} from="assistant" reserve={answerReserve?.key === turn.key ? answerReserve.px : undefined}>
          {parts.map((part, partIndex) =>
            part.kind === "activity" ? (
              <ChatActivity key={part.key} items={part.items} working={streaming && partIndex === parts.length - 1} />
            ) : part.kind === "approval" ? (
              <ChatApproval
                key={part.key}
                item={part.item}
                enter={turn.live}
                disabled={busy}
                categoryColor={categoryColors}
                onDecide={(approve) => decide(part.item.id, approve)}
              />
            ) : (
              <ChatMarkdown key={part.key} content={part.item.text} animate={turn.live} partial={part.item.state === "streaming"} />
            )
          )}
          {turn.status === "stopped" ? <Status icon={MinusCircleIcon}>{t("Stopped")}</Status> : null}
          {turn.status === "failed" ? (
            <Status icon={WarningCircleIcon} tone="bad" wrap>
              {turn.error ?? SAVED_FAILURE}
            </Status>
          ) : null}
          {!streaming && (answer || canRetry) ? (
            <ChatActions>
              {answer ? (
                <CopyButton copied={copiedKey === turn.key} label={t("Copy response")} onCopy={() => handleCopy(turn.key, answer)} />
              ) : null}
              {canRetry && turn.status === "failed" ? (
                <Button variant="ghost" size="small" icon={ArrowClockwiseIcon} disabled={busy} onClick={retryLast}>{t("Retry")}</Button>
              ) : canRetry ? (
                <IconButton icon={ArrowClockwiseIcon} size="small" label={t("Retry")} disabled={busy} onClick={retryLast} />
              ) : null}
            </ChatActions>
          ) : null}
        </ChatTurn>,
      ]
    })
  }

  return (
    <>
      <ChatThread ref={threadRef} empty={empty} announcement={privacy ? maskTextAmounts(announcement) : announcement} onScroll={updateScrollPill}>
        {body}
      </ChatThread>
      <ChatComposer
        ref={inputRef}
        value={input}
        onChange={setInput}
        onSend={() => sendMessage(input, attachments)}
        onStop={stop}
        busy={busy}
        disabled={blocked}
        label={t("Message the Assistant")}
        placeholder={t("Ask anything")}
        onScrollToLatest={showScrollToBottom ? scrollToBottom : undefined}
        images={
          capabilities.data?.images
            ? {
                sources: attachments.map((image) => image.src),
                full: attachments.length >= MAX_IMAGES,
                onAdd: addImages,
                onRemove: (index) => {
                  URL.revokeObjectURL(attachments[index].src)
                  setAttachments((prev) => prev.filter((_, at) => at !== index))
                },
              }
            : undefined
        }
      />
    </>
  )
}

// Loaded on first use: the transaction record brings the map library.
const TransactionPeek = lazy(() => import("./TransactionRecord").then((module) => ({ default: module.TransactionPeek })))

// The URL names the open chat and the transaction open beside it, so a reload returns to both.
function AssistantPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedChat = searchParams.get("chat")
  const peekId = Number(searchParams.get("peek")) || null
  const chatsQuery = useQuery({ queryKey: CHATS_KEY, queryFn: fetchAssistantChats })
  const recent = recentEntries(chatsQuery.data)
  const recentStatus = chatsQuery.data ? "loaded" : chatsQuery.isError ? "failed" : "loading"
  const [view, setView] = useState({ key: 0, chat: requestedChat })
  // The chat the conversation shows. A chat it starts gets its id after the first message.
  const [openChatId, setOpenChatId] = useState(requestedChat)
  const [seenChat, setSeenChat] = useState(requestedChat)
  // Back, forward, and links change the URL without going through this page.
  if (requestedChat !== seenChat) {
    setSeenChat(requestedChat)
    if (requestedChat !== openChatId) {
      setOpenChatId(requestedChat)
      setView({ key: view.key + 1, chat: requestedChat })
    }
  }

  const open = (id: string | null) => {
    setOpenChatId(id)
    setView({ key: view.key + 1, chat: id })
    setSearchParams(id ? { chat: id } : {})
  }

  const closePeek = () => {
    const next = new URLSearchParams(searchParams)
    next.delete("peek")
    setSearchParams(next, { replace: true })
  }
  const peekLink = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set("peek", String(id))
    return `/assistant?${next.toString()}`
  }
  const chatHref = requestedChat ? `/assistant?chat=${requestedChat}` : "/assistant"

  // The id is recorded before the URL changes, so the URL change is not taken for a new chat.
  const onChatStarted = useCallback(
    (id: string) => {
      setOpenChatId(id)
      setSearchParams({ chat: id }, { replace: true })
    },
    [setSearchParams]
  )

  return (
    <Panel
      title={t("Assistant")}
      layout="fill"
      peekOpen={peekId !== null}
      actions={
        <>
          <ChatRecentMenu
            chats={recent}
            status={recentStatus}
            onOpen={open}
            trigger={<IconButton icon={ClockCounterClockwiseIcon} label={t("Recent chats")} />}
          />
          <IconButton icon={NotePencilIcon} label={t("New chat")} onClick={() => open(null)} />
        </>
      }
    >
      <PeekLayout
        flush
        main={<Conversation key={view.key} initialChat={view.chat} recent={recent} onOpen={open} onChatStarted={onChatStarted} />}
        peek={
          peekId ? (
            <Suspense fallback={null}>
              <TransactionPeek
                key={peekId}
                id={peekId}
                onClose={closePeek}
                linkTo={peekLink}
                fullViewTo={`/transactions/${peekId}`}
                fullViewState={{ returnTo: chatHref, returnLabel: t("Assistant") }}
                parent={t("Assistant")}
              />
            </Suspense>
          ) : null
        }
      />
    </Panel>
  )
}

export default AssistantPage
