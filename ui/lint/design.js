// Local design rules from DESIGN.md "Enforcement". Loaded by .oxlintrc.json as a JS plugin.

// Tailwind is only the CSS reset; its single utility in use hides text visually but keeps it for assistive technology.
const ALLOWED_CLASSES = new Set(["sr-only"])

// Strings that end up as class names: literals in value positions of conditionals,
// logical fallbacks, arrays, clsx-style calls and objects, never conditions or comparisons.
function classParts(node, parts) {
  switch (node?.type) {
    case "Literal":
      if (typeof node.value === "string") parts.push({ node, text: node.value })
      break
    case "TemplateLiteral":
      for (const quasi of node.quasis) parts.push({ node: quasi, text: quasi.value.cooked ?? "" })
      for (const expression of node.expressions) classParts(expression, parts)
      break
    case "JSXExpressionContainer":
      classParts(node.expression, parts)
      break
    case "ConditionalExpression":
      classParts(node.consequent, parts)
      classParts(node.alternate, parts)
      break
    case "LogicalExpression":
      if (node.operator !== "&&") classParts(node.left, parts)
      classParts(node.right, parts)
      break
    case "CallExpression":
      for (const argument of node.arguments) classParts(argument, parts)
      break
    case "ArrayExpression":
      for (const element of node.elements) classParts(element, parts)
      break
    case "ObjectExpression":
      for (const property of node.properties) {
        if (property.type !== "Property" || property.computed) continue
        if (property.key.type === "Identifier") parts.push({ node: property.key, text: property.key.name })
        else classParts(property.key, parts)
      }
      break
  }
  return parts
}

const noRawVisualClasses = {
  meta: {
    type: "problem",
    docs: { description: "Style through the kit's CSS module, never with literal class names." },
  },
  create(context) {
    return {
      JSXAttribute(node) {
        if (node.name.type !== "JSXIdentifier" || node.name.name !== "className" || !node.value) return
        for (const part of classParts(node.value, [])) {
          const classes = part.text.split(/\s+/).filter((name) => name && !ALLOWED_CLASSES.has(name))
          if (classes.length)
            context.report({
              node: part.node,
              message: `Literal class "${classes.join(" ")}": use a class from kit.module.css, or a variant on the kit primitive.`,
            })
        }
      },
    }
  },
}

// DESIGN.md: three icon sizes, as constants, so a page cannot invent a fourth.
const iconSize = {
  meta: {
    type: "problem",
    docs: { description: "Size Phosphor icons with the ICON_SIZE constants." },
  },
  create(context) {
    return {
      JSXAttribute(node) {
        if (node.name.type !== "JSXIdentifier" || node.name.name !== "size") return
        const element = node.parent.name
        if (element?.type !== "JSXIdentifier" || !/^[A-Z]\w*Icon$/.test(element.name)) return
        const value = node.value?.type === "JSXExpressionContainer" ? node.value.expression : null
        if (value?.type === "MemberExpression" && value.object.type === "Identifier" && value.object.name === "ICON_SIZE") return
        context.report({
          node,
          message: "Icon size: use ICON_SIZE.chrome (16), ICON_SIZE.tab (20), or ICON_SIZE.chip (12) from components/ui/tokens.ts.",
        })
      },
    }
  },
}

const SIGN = /^[+\u2212-]\s?$/
const FORMAT_HINT = "app/format.ts: formatPercent for percentages, formatSigned or formatAmount for signs, formatRatio, formatCurrency, or formatAmountInput."

// Numbers are formatted in app/format.ts only, so every page writes percentages, signs and decimals
// the same way ("43 %", "−4,20 €", "+12 %").
const noHandFormattedNumbers = {
  meta: {
    type: "problem",
    docs: { description: "Format percentages, signs and decimals with the helpers in app/format.ts." },
  },
  create(context) {
    const report = (node, what) => context.report({ node, message: `${what}: use ${FORMAT_HINT}` })
    return {
      CallExpression(node) {
        if (node.callee.type === "MemberExpression" && node.callee.property.name === "toFixed") report(node, "toFixed()")
      },
      TemplateLiteral(node) {
        if (!node.expressions.length) return
        const last = node.quasis[node.quasis.length - 1].value.cooked ?? ""
        if (/^[\s\u00a0\u202f]*%/.test(last)) report(node, "A percent built in a template")
        // A sign that opens the template, or follows a space: "+${amount}", "vs −${change}".
        node.quasis.slice(0, -1).forEach((quasi, index) => {
          const text = quasi.value.cooked ?? ""
          if ((index === 0 && SIGN.test(text)) || /\s[+\u2212]\s?$/.test(text)) report(quasi, "A sign built in a template")
        })
      },
      BinaryExpression(node) {
        if (node.operator !== "+") return
        for (const side of [node.left, node.right])
          if (side.type === "Literal" && typeof side.value === "string" && (/^\s*%/.test(side.value) || SIGN.test(side.value)))
            report(side, "A percent or sign concatenated to a number")
      },
      ConditionalExpression(node) {
        for (const branch of [node.consequent, node.alternate])
          if (branch.type === "Literal" && typeof branch.value === "string" && SIGN.test(branch.value)) report(branch, "A sign chosen by hand")
      },
      JSXText(node) {
        const siblings = node.parent.children
        const index = siblings.indexOf(node)
        if (/^[\s\u00a0]*%/.test(node.value) && siblings[index - 1]?.type === "JSXExpressionContainer")
          report(node, "A percent written after a number")
        if (/^[+\u2212]$/.test(node.value) && siblings[index + 1]?.type === "JSXExpressionContainer")
          report(node, "A sign written before a number")
      },
    }
  },
}

// DESIGN.md "Copy": one label says one thing, so a middle dot never joins two facts.
const DOT = String.fromCharCode(0xb7)
const noDotSeparator = {
  meta: {
    type: "problem",
    docs: { description: "Don't join two facts in one label with a middle dot." },
  },
  create(context) {
    const report = (node) =>
      context.report({
        node,
        message:
          "A middle dot joins two facts: give the second its own place (property, column, row flag, muted line), connect them with real words, or drop it.",
      })
    return {
      Literal(node) {
        if (typeof node.value === "string" && node.value.includes(DOT)) report(node)
      },
      TemplateElement(node) {
        if ((node.value.cooked ?? "").includes(DOT)) report(node)
      },
      JSXText(node) {
        if (node.value.includes(DOT)) report(node)
      },
    }
  },
}

// Effects belong to the kit's DOM, browser and lifecycle adapters; product code derives what it
// shows in render and does its work in event handlers. An effect hook imported under its own name
// from any module counts, so a re-export cannot pass one through.
const EFFECT_HOOKS = new Set(["useEffect", "useLayoutEffect", "useInsertionEffect"])
const EFFECT_HINT =
  "load data with useQuery, compute values in render, do the work in the event handler, or use a kit primitive or hook from src/components/ui/."
const noProductEffect = {
  meta: {
    type: "problem",
    docs: { description: "Keep effect hooks inside the kit in src/components/ui/." },
  },
  create(context) {
    const report = (node, name) => context.report({ node, message: `${name} outside the kit: ${EFFECT_HINT}` })
    // Names bound to the React module itself, such as `React` in `import * as React from "react"`.
    const reactNames = new Set()
    return {
      ImportDeclaration(node) {
        for (const specifier of node.specifiers) {
          if (specifier.type === "ImportSpecifier" && EFFECT_HOOKS.has(specifier.imported.name)) report(specifier, specifier.imported.name)
          else if (specifier.type !== "ImportSpecifier" && node.source.value === "react") reactNames.add(specifier.local.name)
        }
      },
      MemberExpression(node) {
        if (node.object.type !== "Identifier" || !reactNames.has(node.object.name)) return
        const name = node.computed ? node.property.value : node.property.name
        if (EFFECT_HOOKS.has(name)) report(node, `${node.object.name}.${name}`)
      },
    }
  },
}

export default {
  meta: { name: "design" },
  rules: {
    "no-product-effect": noProductEffect,
    "no-raw-visual-classes": noRawVisualClasses,
    "icon-size": iconSize,
    "no-hand-formatted-numbers": noHandFormattedNumbers,
    "no-dot-separator": noDotSeparator,
  },
}
