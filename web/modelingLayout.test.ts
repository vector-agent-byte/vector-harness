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

test("workspace summary saves vertical space without shrinking its text", () => {
  for (const [, rule] of stylesheet.matchAll(/\.model-task-heading\s*\{([^}]*)\}/g)) {
    const padding = rule.match(/padding:\s*(\d+)px/)
    assert.ok(padding && Number(padding[1]) <= 20, "Summary top padding should not exceed 20px")
  }
  for (const [, rule] of stylesheet.matchAll(/\.model-stats\s*\{([^}]*)\}/g)) {
    const padding = rule.match(/padding:\s*(\d+)px/)
    assert.ok(padding && Number(padding[1]) <= 12, "Metric card vertical padding should not exceed 12px")
  }
  assert.match(declarations(".model-task-title h1"), /font-size:\s*16px/)
  assert.match(declarations(".model-stats strong"), /font-size:\s*21px/)
  assert.match(declarations(".model-task-title p"), /margin:\s*4px 0 8px/)
})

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

test("experiment details retain bottom breathing room at every breakpoint", () => {
  const rules = [...stylesheet.matchAll(/\.model-experiment-detail\s*\{([^}]*)\}/g)]
  assert.ok(rules.length >= 3)
  for (const [, rule] of rules) {
    const padding = rule.match(/(?:^|;)\s*padding:\s*([^;]+);/)
    assert.ok(padding)
    const values = padding[1].trim().split(/\s+/)
    const bottom = values.length >= 3 ? values[2] : values[0]
    assert.ok(parseFloat(bottom) >= 48, `Expected at least 48px bottom padding, got ${bottom}`)
  }
})
