import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

const modeling = readFileSync(new URL("./src/SelfModeling.css", import.meta.url), "utf8")
const research = readFileSync(new URL("./src/features/deepresearch/ResearchCreateForm.css", import.meta.url), "utf8")

function property(stylesheet: string, selector: string, name: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const rule = stylesheet.match(new RegExp(`${escaped}\\s*\\{([^}]*)\\}`))
  assert.ok(rule, `Missing ${selector}`)
  const declaration = rule[1].match(new RegExp(`(?:^|;)\\s*${name}:\\s*([^;]+);`))
  assert.ok(declaration, `Missing ${name} in ${selector}`)
  return declaration[1].replace(/\s*!important$/, "").trim()
}

test("model creation typography matches the research creation page", () => {
  for (const [modelSelector, researchSelector] of [
    [".model-intro h1", ".research-create-intro h1"],
    [".model-intro p", ".research-create-intro p"],
    [".model-card-heading h2", ".research-create-heading h2"],
    [".model-card-heading p", ".research-create-heading p"],
    [".model-field", ".research-create-card .research-field-label"],
    [".model-field select", ".research-create-card .research-engine-select"],
    [".model-workflow h2", ".research-create-guide h2"],
    [".model-process b", ".research-create-guide li"],
    [".model-process span", ".research-create-guide p"],
  ]) {
    assert.equal(property(modeling, modelSelector, "font-size"), property(research, researchSelector, "font-size"), modelSelector)
  }
  assert.equal(property(modeling, ".model-intro p", "line-height"), property(research, ".research-create-intro p", "line-height"))
  assert.equal(property(modeling, ".model-process span", "line-height"), property(research, ".research-create-guide p", "line-height"))
})

test("creation hints, advanced settings and examples remain readable", () => {
  for (const selector of [".model-field small", ".model-advanced-toggle", ".model-advanced-toggle span:last-child", ".model-algorithms", ".model-algorithms legend", ".model-algorithms legend small", ".model-budget-note", ".model-submit-row > span", ".model-example-button", ".model-templates h3", ".model-templates h3 span", ".model-templates b", ".model-templates small", ".model-page-footnote"]) {
    assert.ok(parseFloat(property(modeling, selector, "font-size")) >= 12, selector)
  }
  for (const selector of [".model-workflow > .model-kicker", ".model-orbit-core span", ".model-orbit-node", ".model-process li::before"]) {
    assert.ok(parseFloat(property(modeling, selector, "font-size")) >= 11, selector)
  }
  assert.equal(property(modeling, ".model-primary", "font-size"), "13px")
})
