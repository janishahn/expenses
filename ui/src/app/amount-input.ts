function parseNumber(token: string): number | null {
  const lastDot = token.lastIndexOf(".")
  const lastComma = token.lastIndexOf(",")
  let decimal: "." | "," | null = null
  let grouping: "." | "," | null = null
  if (lastDot >= 0 && lastComma >= 0) {
    decimal = lastDot > lastComma ? "." : ","
    grouping = decimal === "." ? "," : "."
  } else if (lastDot >= 0 || lastComma >= 0) {
    const separator = lastDot >= 0 ? "." : ","
    if (token.split(separator).length === 2) decimal = separator
    else grouping = separator
  }
  const [whole, fraction = "", ...extra] = decimal ? token.split(decimal) : [token]
  if (extra.length || !/^\d{0,2}$/.test(fraction)) return null
  const groups = grouping ? whole.split(grouping) : [whole]
  if (groups.length > 1 && !(/^\d{1,3}$/.test(groups[0]) && groups.slice(1).every((group) => /^\d{3}$/.test(group)))) {
    return null
  }
  const digits = groups.join("")
  if (!/^\d*$/.test(digits) || (!digits && !fraction)) return null
  return Number(`${digits || "0"}.${fraction || "0"}`)
}

function evaluateAmount(input: string): number | null {
  const tokens = input.match(/[\d.,]+|[-+*/()]|./g) ?? []
  let position = 0

  const expression = (): number | null => {
    let value = term()
    while (value !== null && (tokens[position] === "+" || tokens[position] === "-")) {
      const operator = tokens[position++]
      const right = term()
      value = right === null ? null : operator === "+" ? value + right : value - right
    }
    return value
  }
  const term = (): number | null => {
    let value = factor()
    while (value !== null && (tokens[position] === "*" || tokens[position] === "/")) {
      const operator = tokens[position++]
      const right = factor()
      value = right === null ? null : operator === "*" ? value * right : value / right
    }
    return value
  }
  const factor = (): number | null => {
    const token = tokens[position++]
    if (token === "-") {
      const value = factor()
      return value === null ? null : -value
    }
    if (token === "+") return factor()
    if (token === "(") {
      const value = expression()
      return tokens[position++] === ")" ? value : null
    }
    return token === undefined ? null : parseNumber(token)
  }

  const value = expression()
  return position === tokens.length ? value : null
}

function stripCurrencyMarker(text: string, currency: string): string | null {
  const code = currency.trim().toUpperCase()
  const symbols = code === "EUR" ? ["€", "EUR"] : code === "USD" ? ["$", "USD"] : [code]
  const matchToken = (pattern: RegExp): string | null => {
    const found = text.match(pattern)
    return found ? found[1].toUpperCase() : null
  }
  const signedLead = text.match(/^([+-])([€$]|[A-Za-z]{3})/)
  const lead = signedLead ? signedLead[2].toUpperCase() : matchToken(/^([€$]|[A-Za-z]{3})/)
  const trail = matchToken(/([€$]|[A-Za-z]{3})$/)
  if (lead && trail) return null
  const marker = lead ?? trail
  if (!marker) return text
  if (!symbols.includes(marker)) return null
  if (signedLead) return signedLead[1] + text.slice(signedLead[0].length)
  return lead ? text.slice(marker.length) : text.slice(0, -marker.length)
}

export function parseSignedAmountCents(raw: string, currency = "EUR"): number | null {
  const compact = raw.replace(/\s/g, "").replace(/−/g, "-")
  const normalized = stripCurrencyMarker(compact, currency)
  if (!normalized) return null
  const value = evaluateAmount(normalized)
  if (value === null || !Number.isFinite(value)) return null
  // oxlint-disable-next-line design/no-hand-formatted-numbers -- parses input; nothing is displayed.
  const magnitude = Math.round(Number((Math.abs(value) * 100).toFixed(6)))
  return value < 0 ? -magnitude : magnitude
}

export function parseAmountCents(raw: string, currency = "EUR"): number | null {
  const cents = parseSignedAmountCents(raw, currency)
  return cents === null || cents < 0 ? null : cents
}
