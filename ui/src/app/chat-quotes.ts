export type DraftPart = { id: number; quote: string | null; text: string }

export const EMPTY_DRAFT: DraftPart[] = [{ id: 0, quote: null, text: "" }]

const MAX_QUOTE_LENGTH = 1000

export function quoteText(selected: string): string {
  const text = selected
    .split("\n")
    .map((line) =>
      line
        .split("\t")
        .map((cell) => cell.replace(/\s+/g, " ").trim())
        .filter(Boolean)
        .join(" | "),
    )
    .filter(Boolean)
    .join("\n")
  return text.length > MAX_QUOTE_LENGTH ? `${text.slice(0, MAX_QUOTE_LENGTH).trimEnd()}…` : text
}

export function addQuote(draft: DraftPart[], quote: string): DraftPart[] {
  return [...draft, { id: draft[draft.length - 1].id + 1, quote, text: "" }]
}

export function removeQuote(draft: DraftPart[], id: number): { draft: DraftPart[]; into: DraftPart; caret: number } {
  const index = draft.findIndex((part) => part.id === id)
  const before = draft[index - 1]
  const { text } = draft[index]
  const joined = before.text && text ? `${before.text}\n${text}` : before.text + text
  const into = { ...before, text: joined }
  return {
    draft: [...draft.slice(0, index - 1), into, ...draft.slice(index + 1)],
    into,
    caret: joined.length - text.length,
  }
}

export function draftMessage(draft: DraftPart[]): string {
  return draft
    .flatMap((part) => [part.quote === null ? "" : part.quote.replace(/^/gm, "> "), part.text.trim()])
    .filter(Boolean)
    .join("\n\n")
}

export function messageParts(message: string): { quoted: boolean; text: string }[] {
  const parts: { quoted: boolean; lines: string[] }[] = []
  for (const line of message.split(/\r?\n/)) {
    const quoted = line.startsWith("> ")
    const last = parts[parts.length - 1]
    if (last?.quoted === quoted) last.lines.push(quoted ? line.slice(2) : line)
    else parts.push({ quoted, lines: [quoted ? line.slice(2) : line] })
  }
  if (!parts.some((part) => part.quoted)) return [{ quoted: false, text: message }]
  return parts
    .map(({ quoted, lines }) => ({ quoted, text: lines.join("\n").replace(/^\n+|\n+$/g, "") }))
    .filter((part) => part.text)
}
