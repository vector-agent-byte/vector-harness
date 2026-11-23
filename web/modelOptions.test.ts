import test from "node:test"
import assert from "node:assert/strict"
import {serverOptions as options} from "./fixtures/modelOptions.ts"
import {fieldChoices, fieldInputProps, taskDraft, applyServerDefaults} from "./src/features/autoresearch/options.ts"

test("form choices and task-switch defaults are supplied entirely by metadata", () => {
  const draft = taskDraft(options.defaults, "server-task", options)
  assert.equal(draft.metric, "first-metric")
  assert.equal(draft.threshold, 12)
  assert.deepEqual(fieldChoices(options, "metric", draft), ["first-metric", "second-metric"])
  assert.deepEqual(fieldChoices(options, "task", draft), ["server-task"])
  assert.deepEqual(fieldChoices(options, "split", draft), ["server-random", "server-split"])
  assert.deepEqual(fieldChoices(options, "strategy", draft), ["server-strategy"])
  assert.deepEqual(fieldChoices(options, "algorithms", draft), ["server-algorithm"])
})

test("input ranges, metric-specific maxima, and conditional required state follow metadata", () => {
  const draft = taskDraft(options.defaults, "server-task", options)
  const threshold = fieldInputProps(options, "threshold", draft)
  assert.equal(threshold.min, -10)
  assert.equal(threshold.max, 22)
  assert.equal(threshold.step, "any")
  assert.equal(fieldInputProps(options, "maxSteps", draft).max, 83)
  assert.equal(fieldInputProps(options, "maxSteps", draft).step, 1)
  assert.equal(fieldInputProps(options, "hours", draft).max, 9.5)
  assert.equal(fieldInputProps(options, "timeColumn", {...draft, split: "server-split"}).required, true)
  assert.equal(fieldInputProps(options, "timeColumn", draft).required, false)
  assert.equal(fieldInputProps(options, "threshold", {...draft, metric: "unbounded"}).max, undefined)
})

test("refreshed options preserve edited drafts while replacing untouched server values", () => {
  const draft = {...options.defaults, description: "user draft", maxSteps: 10}
  const hydrated = applyServerDefaults(draft, options.defaults, new Set(["description"]))
  assert.equal(hydrated.description, "user draft")
  assert.equal(hydrated.maxSteps, 71)
  assert.equal(hydrated.metric, "server-metric")
  assert.deepEqual(fieldChoices(null, "algorithms", draft), [])
})

test("server defaults create an independent draft without sharing mutable arrays", () => {
  const draft = applyServerDefaults(null, options.defaults, new Set())
  assert.deepEqual(draft, options.defaults)
  assert.notEqual(draft, options.defaults)
  assert.notEqual(draft.algorithms, options.defaults.algorithms)
})
