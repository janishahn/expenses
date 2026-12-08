const TEXT_PROPS = new Set([
  "alt", "aria-description", "aria-label", "aria-roledescription", "aria-valuetext",
  "description", "empty", "hint", "label", "placeholder", "title", "tooltip",
])
const INVARIANT_TEXT = new Set(["Expenses", "EXPENSES", "IBAN", "ISIN", "WKN", "IE00B4L5Y983"])

function inspect(node, check) {
  switch (node?.type) {
    case "JSXText":
    case "Literal":
      if (typeof node.value === "string") check(node, node.value)
      break
    case "JSXExpressionContainer":
      inspect(node.expression, check)
      break
    case "TemplateLiteral":
      for (const part of node.quasis) check(part, part.value.cooked ?? "")
      break
    case "ConditionalExpression":
      inspect(node.consequent, check)
      inspect(node.alternate, check)
      break
    case "LogicalExpression":
      if (node.operator !== "&&") inspect(node.left, check)
      inspect(node.right, check)
      break
  }
}

export default {
  meta: { name: "localization" },
  rules: {
    "jsx-text": {
      meta: {
        type: "problem",
        docs: { description: "Localize visible and accessible JSX text with t()." },
      },
      create(context) {
        const check = (node, text) => {
          const copy = (node.type === "JSXText" ? text.replace(/&(?:nbsp|#160|#xA0);/gi, " ") : text).trim()
          if (!/\p{L}/u.test(copy) || INVARIANT_TEXT.has(copy)) return
          context.report({ node, message: "Localize this JSX text with t()." })
        }
        return {
          JSXElement(node) {
            for (const child of node.children) inspect(child, check)
          },
          JSXFragment(node) {
            for (const child of node.children) inspect(child, check)
          },
          JSXAttribute(node) {
            if (node.name.type === "JSXIdentifier" && TEXT_PROPS.has(node.name.name)) inspect(node.value, check)
          },
        }
      },
    },
  },
}
