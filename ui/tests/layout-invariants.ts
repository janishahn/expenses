import type { Page } from "@playwright/test"

export function layoutViolations(page: Page, minTarget: 24 | 44): Promise<string[]> {
  return page.evaluate((min) => {
    const CONTROL = [
      "button",
      "a[href]",
      "input:not([type=hidden])",
      "select",
      "textarea",
      "[role=button]",
      "[role=checkbox]",
      "[role=radio]",
      "[role=switch]",
      "[role=tab]",
      "[role=menuitem]",
      "[role=menuitemcheckbox]",
      "[data-clickable]",
      "[role=option]",
      "[role=link]",
    ].join(",")
    const problems: string[] = []
    const px = (value: string) => Number.parseFloat(value) || 0
    type Box = { left: number; top: number; right: number; bottom: number }
    const name = (element: Element) =>
      (
        element.getAttribute("aria-label") ||
        element.textContent?.trim().replace(/\s+/g, " ").slice(0, 40) ||
        element.tagName.toLowerCase()
      ) + ` <${element.tagName.toLowerCase()} class="${element.getAttribute("class") ?? ""}">`
    const hidden = (element: Element) =>
      element.closest(".sr-only, [aria-hidden=true], [inert]") !== null ||
      getComputedStyle(element).visibility === "hidden"

    const clip = (element: Element, box: Box, visible: boolean): Box | null => {
      const result = { ...box }
      let scrolledX = false
      let scrolledY = false
      for (let parent = element.parentElement; parent; parent = parent.parentElement) {
        const style = getComputedStyle(parent)
        const rect = parent.getBoundingClientRect()
        if (style.overflowX !== "visible" && !scrolledX) {
          scrolledX = !visible && /auto|scroll/.test(style.overflowX)
          const left = rect.left - (scrolledX ? parent.scrollLeft : 0)
          result.left = Math.max(result.left, left)
          result.right = Math.min(result.right, scrolledX ? left + parent.scrollWidth : rect.right)
        }
        if (style.overflowY !== "visible" && !scrolledY) {
          scrolledY = !visible && /auto|scroll/.test(style.overflowY)
          const top = rect.top - (scrolledY ? parent.scrollTop : 0)
          result.top = Math.max(result.top, top)
          result.bottom = Math.min(result.bottom, scrolledY ? top + parent.scrollHeight : rect.bottom)
        }
      }
      return result.right - result.left > 0.5 && result.bottom - result.top > 0.5 ? result : null
    }

    const hitArea = (element: Element, visible: boolean): Box | null => {
      const rect = element.getBoundingClientRect()
      if (rect.width === 0 || rect.height === 0) return null
      const box = { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }
      const style = getComputedStyle(element)
      for (const pseudo of ["::before", "::after"]) {
        const area = getComputedStyle(element, pseudo)
        if (area.content === "none" || area.position !== "absolute") continue
        const left = rect.left + px(style.borderLeftWidth) + px(area.left)
        const top = rect.top + px(style.borderTopWidth) + px(area.top)
        box.left = Math.min(box.left, left)
        box.top = Math.min(box.top, top)
        box.right = Math.max(box.right, left + px(area.width))
        box.bottom = Math.max(box.bottom, top + px(area.height))
      }
      const label = element.closest("label")?.getBoundingClientRect()
      if (label) {
        box.left = Math.min(box.left, label.left)
        box.top = Math.min(box.top, label.top)
        box.right = Math.max(box.right, label.right)
        box.bottom = Math.max(box.bottom, label.bottom)
      }
      return clip(element, box, visible)
    }

    const truncated = (element: Element) =>
      !hidden(element) &&
      /[€$]/.test(element.textContent ?? "") &&
      ["hidden", "clip"].includes(getComputedStyle(element).overflowX) &&
      element.scrollWidth > element.clientWidth + 1
    for (const element of document.body.querySelectorAll("*"))
      if (truncated(element))
        problems.push(`Truncated amount: "${element.textContent?.trim().slice(0, 60)}" (${name(element)})`)

    const controls = [...document.body.querySelectorAll(CONTROL)].filter((element) => !hidden(element))
    const areas = new Map<Element, Box>()
    const shown = new Map<Element, Box>()
    for (const control of controls) {
      const area = hitArea(control, false)
      if (area) areas.set(control, area)
      const now = hitArea(control, true)
      if (now) shown.set(control, now)
    }

    const checkControl = (control: Element, area: Box) => {
      const inline = getComputedStyle(control).display === "inline" && control.tagName === "A"
      const width = area.right - area.left
      const height = area.bottom - area.top
      if (!inline && (width < min - 0.5 || height < min - 0.5))
        problems.push(`Hit area ${Math.round(width)}×${Math.round(height)} under ${min}px: ${name(control)}`)
      if (control.tagName !== "BUTTON" || control.textContent?.trim()) return
      const rect = control.getBoundingClientRect()
      for (const svg of control.querySelectorAll(":scope > svg")) {
        const glyph = svg.getBoundingClientRect()
        const dx = glyph.left + glyph.width / 2 - (rect.left + rect.width / 2)
        const dy = glyph.top + glyph.height / 2 - (rect.top + rect.height / 2)
        if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5)
          problems.push(`Icon off centre by ${dx.toFixed(1)},${dy.toFixed(1)}px: ${name(control)}`)
      }
    }
    for (const [control, area] of areas) checkControl(control, area)

    const corners = [
      ["Top", "Left"],
      ["Top", "Right"],
      ["Bottom", "Left"],
      ["Bottom", "Right"],
    ] as const
    const checkRowCorners = (row: Element) => {
      const box = row.getBoundingClientRect()
      if (hidden(row) || box.width === 0 || box.height === 0) return
      for (let parent = row.parentElement; parent; parent = parent.parentElement) {
        const style = getComputedStyle(parent)
        if (style.overflowX !== "visible" || style.overflowY !== "visible") return
        const painted = style.backgroundColor !== "rgba(0, 0, 0, 0)" || style.boxShadow !== "none"
        if (!painted || corners.every(([y, x]) => px(style[`border${y}${x}Radius`]) < 4)) continue
        const outer = parent.getBoundingClientRect()
        for (const [y, x] of corners) {
          const radius = px(style[`border${y}${x}Radius`])
          const flush = Math.abs(y === "Top" ? box.top - outer.top : outer.bottom - box.bottom) < 1
          const inCorner = (x === "Left" ? box.left - outer.left : outer.right - box.right) < radius
          if (radius >= 4 && flush && inCorner && px(getComputedStyle(row)[`border${y}${x}Radius`]) < radius - 1)
            problems.push(`Square ${y.toLowerCase()}-${x.toLowerCase()} corner in a ${radius}px rounded surface: ${name(row)}`)
        }
        return
      }
    }
    for (const row of document.body.querySelectorAll("[data-clickable], [aria-selected=true]")) checkRowCorners(row)

    const scrolls = (element: Element) => {
      for (let parent = element.parentElement; parent; parent = parent.parentElement)
        if (/auto|scroll/.test(getComputedStyle(parent).overflowY)) return true
      return false
    }
    const roundButtonFloatsOverList = (button: Element, other: Element) => {
      const style = getComputedStyle(button)
      return style.position === "absolute" && style.borderTopLeftRadius === "50%" && !scrolls(button) && scrolls(other)
    }

    const entries = [...shown]
    for (let i = 0; i < entries.length; i++) {
      for (let j = i + 1; j < entries.length; j++) {
        const [a, boxA] = entries[i]
        const [b, boxB] = entries[j]
        if (a.contains(b) || b.contains(a) || roundButtonFloatsOverList(a, b) || roundButtonFloatsOverList(b, a)) continue
        const x = Math.min(boxA.right, boxB.right) - Math.max(boxA.left, boxB.left)
        const y = Math.min(boxA.bottom, boxB.bottom) - Math.max(boxA.top, boxB.top)
        if (x > 0.5 && y > 0.5)
          problems.push(`Hit areas overlap by ${x.toFixed(1)}×${y.toFixed(1)}px: ${name(a)} and ${name(b)}`)
      }
    }
    return problems
  }, minTarget)
}
