import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"

const stylesheet = readFileSync(new URL("./src/SelfModeling.css", import.meta.url), "utf8")

function declarations(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const match = stylesheet.match(new RegExp(`${escaped}\\s*\\{([^}]*)\\}`))
  assert.ok(match, `Missing style rule: ${selector}`)
  return match[1]
}

test("experiment workspace constrains both panes to the available height", () => {
  const layout = declarations(".model-experiment-layout")
  assert.match(layout, /(?:^|[;\s])height:\s*100%\s*;/)
  assert.match(layout, /min-height:\s*0\s*;/)
  assert.match(layout, /overflow:\s*hidden\s*;/)
})

test("experiment cards and details scroll independently without scroll chaining", () => {
  const list = declarations(".model-experiment-list")
  assert.match(list, /display:\s*flex\s*;/)
  assert.match(list, /flex-direction:\s*column\s*;/)
  assert.match(list, /min-height:\s*0\s*;/)
  for (const selector of [".model-step-scroll", ".model-experiment-detail"]) {
    const pane = declarations(selector)
    assert.match(pane, /min-height:\s*0\s*;/)
    assert.match(pane, /overflow-y:\s*auto\s*;/)
    assert.match(pane, /overscroll-behavior:\s*contain\s*;/)
  }
})
