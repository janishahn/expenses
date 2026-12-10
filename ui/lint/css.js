// CSS rules from DESIGN.md "Enforcement" that oxlint cannot see. Run by `npm run lint`.
import { readFileSync, readdirSync } from "node:fs"
import { join, relative } from "node:path"
import postcss from "postcss"

const SRC = new URL("../src", import.meta.url).pathname
const TYPE_TOKEN = /var\(--(text|print-text)-[a-z0-9]+\)/
const WEIGHTS = new Set(["400", "500", "600", "inherit"])
const STATE = /\[aria-(current|selected|pressed|checked)|\[data-state="?(checked|active|on)|\[data-selected|:checked/
const HOVER_MEDIA = /hover:\s*hover/
const MOTION_PROPS = new Set(["transform", "opacity", "none"])
// The Assistant's working highlight is the one gradient and the one animated background (DESIGN.md, Banned).
const GRADIENT_RULE = ".working"
const GRADIENT_KEYFRAMES = "shimmer"

const files = readdirSync(SRC, { recursive: true }).filter((file) => file.endsWith(".css"))
const problems = []

// The innermost class names of each selector part: what a rule styles, rather than its context.
function targets(selector) {
  return selector.split(",").flatMap((part) => {
    const compound = part.trim().split(/[\s>+~]+/).pop() ?? ""
    return [...compound.matchAll(/\.([\w-]+)/g)].map((match) => match[1])
  })
}

function inHoverMedia(node) {
  for (let parent = node.parent; parent; parent = parent.parent)
    if (parent.type === "atrule" && parent.name === "media" && HOVER_MEDIA.test(parent.params)) return true
  return false
}

// A shadow layer with a nonzero blur radius: offset-x offset-y blur.
function blurredShadow(value) {
  return value.split(/,(?![^(]*\))/).some((layer) => {
    const lengths = layer.replace(/var\([^)]*\)|rgba?\([^)]*\)|inset/g, "").match(/-?[\d.]+/g) ?? []
    return lengths.length >= 3 && Number(lengths[2]) !== 0
  })
}

function declarationProblems(decl, selector) {
  const value = decl.value.trim()
  const problems = []
  if (decl.prop === "font-size" && !TYPE_TOKEN.test(value) && !["inherit", "0"].includes(value))
    problems.push(`font-size: ${value}: use a size token from theme/tokens.css (var(--text-12) … var(--text-26)).`)
  if (decl.prop === "font" && value !== "inherit" && !TYPE_TOKEN.test(value))
    problems.push(`font: ${value}: write the size as a token, such as var(--text-13)/1.4.`)
  if (decl.prop === "font-weight" && !WEIGHTS.has(value)) problems.push(`font-weight: ${value}: use 400, 500, or 600.`)
  if (decl.prop === "font-weight" && STATE.test(selector))
    problems.push(`${selector}: selection and current state never change the weight; use the selected tone.`)
  if (/^(transition|transition-property)$/.test(decl.prop) && /(^|,)\s*all\b/.test(value))
    problems.push(`transition: all: name the properties, and animate only transform and opacity.`)
  if (/^(transition|animation)/.test(decl.prop) && /\bease-in\b(?!-)/.test(value))
    problems.push(`${decl.prop}: ${value}: ease-in starts slow; use var(--ease-out) or var(--ease-drawer).`)
  if (/scale\(\s*0\s*[,)]/.test(value)) problems.push(`scale(0): nothing appears from nothing; start from scale(0.97) with opacity.`)
  return [...problems, ...paintProblems(decl, selector, value)]
}

function paintProblems(decl, selector, value) {
  const problems = []
  if (decl.prop === "transition-property" || decl.prop === "transition") {
    const animated = value.split(",").map((part) => part.trim().split(/\s+/)[0])
    for (const prop of animated)
      if (!MOTION_PROPS.has(prop)) problems.push(`transition: ${prop}: animate only transform and opacity; layout and paint properties jank.`)
  }
  if (decl.prop === "box-shadow" && blurredShadow(value))
    problems.push(`box-shadow: ${value}: in-flow surfaces take no shadow; draw a line with a 0 blur shadow, or use var(--float-shadow) on a floating layer.`)
  if (decl.prop === "backdrop-filter" || decl.prop === "-webkit-backdrop-filter")
    problems.push(`${decl.prop}: glass and decorative blur are banned; use an opaque surface token.`)
  if (/gradient\(/.test(value) && !/^(-webkit-)?mask/.test(decl.prop) && selector !== GRADIENT_RULE)
    problems.push(`${decl.prop}: gradients are banned outside the Assistant's working highlight; use a flat color token.`)
  if (/url\(\s*["']?(https?:)?\/\//.test(value)) problems.push(`${decl.prop}: the app loads no remote assets; bundle the file instead.`)
  return problems
}

for (const file of files) {
  const root = postcss.parse(readFileSync(join(SRC, file), "utf8"), { from: file })
  const report = (node, message) => problems.push(`${relative(process.cwd(), join(SRC, file))}:${node.source.start.line}  ${message}`)
  const revealed = new Set()
  const hiddenAtRest = []

  root.walkDecls((decl) => {
    const selector = decl.parent.type === "rule" ? decl.parent.selector : ""
    for (const message of declarationProblems(decl, selector)) report(decl, message)
    if (decl.parent.type !== "rule" || decl.parent.parent?.name?.endsWith("keyframes")) return
    const value = decl.value.trim()
    const hides = (decl.prop === "opacity" && Number(value) === 0) || (decl.prop === "visibility" && value === "hidden")
    if (selector.includes(":hover") && !hides) for (const name of targets(selector)) revealed.add(name)
    if (hides && !inHoverMedia(decl)) hiddenAtRest.push({ decl, selector })
  })

  root.walkAtRules("import", (rule) => {
    if (rule.params !== '"tailwindcss"') report(rule, `@import ${rule.params}: the app loads no remote styles; import local files only.`)
  })

  root.walkAtRules(/keyframes$/, (rule) => {
    if (rule.params === GRADIENT_KEYFRAMES) return
    rule.walkDecls((decl) => {
      if (!MOTION_PROPS.has(decl.prop)) report(decl, `@keyframes ${rule.params}: ${decl.prop}: animate only transform and opacity.`)
    })
  })

  root.walkRules((rule) => {
    if (rule.selector.includes(":hover") && !inHoverMedia(rule))
      report(rule, `${rule.selector}: put :hover rules inside @media (hover: hover) and (pointer: fine).`)
  })

  // Content revealed on hover hides only where hover exists, so touch screens always show it.
  for (const { decl, selector } of hiddenAtRest)
    if (targets(selector).some((name) => revealed.has(name)))
      report(decl, `${selector}: hover reveals this, so hide it inside @media (hover: hover) and (pointer: fine); touch screens must always show it.`)
}

for (const problem of problems) console.error(problem)
if (problems.length) {
  console.error(`\n${problems.length} CSS design rule ${problems.length === 1 ? "violation" : "violations"} (DESIGN.md, Enforcement).`)
  process.exit(1)
}
