import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"

const stylesheet = readFileSync(new URL("./src/SelfModeling.css", import.meta.url), "utf8")

function luminance(hex: string): number {
  const channels = hex.match(/[a-f\d]{2}/gi)!.map(channel => {
    const value = parseInt(channel, 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
  return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
}

function contrast(first: string, second: string): number {
  const values = [luminance(first), luminance(second)].sort((left, right) => right - left)
  return (values[0] + 0.05) / (values[1] + 0.05)
}

test("modeling text palette maintains readable contrast on workspace surfaces", () => {
  for (const token of ["ink", "text", "muted", "blue", "green"]) {
    const match = stylesheet.match(new RegExp(`--model-${token}:\\s*(#[a-f\\d]{6})`, "i"))
    assert.ok(match, `Missing color token: ${token}`)
    for (const background of ["#ffffff", "#f0f4fa", "#e5eefb"]) {
      assert.ok(contrast(match[1], background) >= 4.5, `${token} must reach 4.5:1 on ${background}`)
    }
  }
})

test("primary action and best-result badges maintain readable contrast", () => {
  assert.ok(contrast("#ffffff", "#245dc6") >= 4.5)
  assert.ok(contrast("#08785d", "#def3e9") >= 4.5)
})

test("secondary modeling text stays readable without overpowering the page", () => {
  const muted = stylesheet.match(/--model-muted:\s*(#[a-f\d]{6})/i)
  assert.ok(muted)
  for (const background of ["#ffffff", "#f0f4fa", "#e5eefb", "#def3e9"]) {
    assert.ok(contrast(muted[1], background) >= 4.5, `Secondary text must reach 4.5:1 on ${background}`)
  }
  assert.ok(contrast(muted[1], "#ffffff") <= 6, "Secondary text should retain a softer visual hierarchy")
})

test("workspace typography balances readability with a compact hierarchy", () => {
  const expectedSizes = new Map([
    [".model-step-title", 12],
    [".model-step-title small", 11],
    [".model-step footer", 12],
    [".model-step footer span:last-child", 11],
    [".model-plan-content article p", 13],
    [".model-stats > div > span", 12],
    [".model-stats strong small", 11],
    [".model-history-item > span", 12],
    [".model-history-item small", 11],
    [".model-detail-meta", 12],
    [".model-next-hint", 12],
  ])
  for (const [selector, expected] of expectedSizes) {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    const rule = stylesheet.match(new RegExp(`${escaped}\\s*\\{([^}]+)\\}`))
    const size = rule?.[1].match(/font-size:\s*(\d+)px/)
    assert.ok(size && Number(size[1]) === expected, `${selector} must use ${expected}px`)
  }
})

test("selected experiment cards keep their white background", () => {
  const rules = [...stylesheet.matchAll(/\.model-step\.is-selected\s*\{([^}]+)\}/g)]
  assert.ok(rules.length > 0, "Missing selected experiment card styles")
  for (const [, declarations] of rules) {
    assert.match(declarations, /background:\s*#(?:fff|ffffff)\s*;/i)
    assert.match(declarations, /border-color:\s*#[a-f\d]{6}\s*;/i)
    assert.match(declarations, /box-shadow:\s*none\s*;/i)
  }
})

test("plan and result cards use uniform borders without left accents", () => {
  for (const [, declarations] of stylesheet.matchAll(/\.model-plan-content article(?:\.model-result-card)?\s*\{([^}]+)\}/g)) {
    assert.doesNotMatch(declarations, /border-left(?:-color|-width|-style)?:/)
  }
})
