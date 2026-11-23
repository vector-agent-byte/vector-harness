import test from "node:test"
import assert from "node:assert/strict"
import * as options from "./src/features/autoresearch/options.ts"
import {serverOptions} from "./fixtures/modelOptions.ts"

test("real draft starts uninitialized and loading or failed options cannot submit", () => {
  const initial = options.initialModelDraft
  assert.equal(initial?.config, null)
  assert.equal(options.canSubmitModelDraft(initial), false)
  const failed = options.modelDraftReducer(initial, {type: "failed", error: "offline"})
  assert.equal(failed.config, null)
  assert.equal(failed.error, "offline")
  assert.equal(options.canSubmitModelDraft(failed), false)
  assert.equal(options.modelDraftReducer(failed, {type: "reset"}).config, null)
})

test("successful options initialize every field from the server, not a demo or local fallback", () => {
  const state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  assert.deepEqual(state.config, serverOptions.defaults)
  assert.equal(options.canSubmitModelDraft(state), true)
  assert.deepEqual(state.options.templates, serverOptions.templates)
})

test("refresh blocks submission, keeps edits, updates untouched fields, and reset uses latest defaults", () => {
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  state = options.modelDraftReducer(state, {type: "change", key: "description", value: "user draft"})
  state = options.modelDraftReducer(state, {type: "change", key: "algorithms", value: []})
  state = options.modelDraftReducer(state, {type: "loading"})
  assert.equal(options.canSubmitModelDraft(state), false)
  const refreshed = {...serverOptions, defaults: {...serverOptions.defaults, description: "new server text", maxSteps: 82}}
  state = options.modelDraftReducer(state, {type: "loaded", options: refreshed})
  assert.equal(state.config.description, "user draft")
  assert.deepEqual(state.config.algorithms, [])
  assert.equal(state.config.maxSteps, 82)
  state = options.modelDraftReducer(state, {type: "reset"})
  assert.deepEqual(state.config, refreshed.defaults)
  assert.notEqual(state.config.algorithms, refreshed.defaults.algorithms)
  assert.equal(state.edited.size, 0)
})

test("a failed refresh never authorizes a stale draft and retry preserves edits", () => {
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  state = options.modelDraftReducer(state, {type: "change", key: "name", value: "edited name"})
  state = options.modelDraftReducer(state, {type: "loading"})
  state = options.modelDraftReducer(state, {type: "failed", error: "unavailable"})
  assert.equal(options.canSubmitModelDraft(state), false)
  assert.equal(state.config.name, "edited name")
  state = options.modelDraftReducer(state, {type: "loaded", options: serverOptions})
  assert.equal(options.canSubmitModelDraft(state), true)
  assert.equal(state.error, "")
  assert.equal(state.config.name, "edited name")
})

test("initialized drafts remain editable during refresh without authorizing submission", () => {
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  state = options.modelDraftReducer(state, {type: "loading"})
  state = options.modelDraftReducer(state, {type: "change", key: "name", value: "typed while refreshing"})
  assert.equal(state.config.name, "typed while refreshing")
  assert.equal(options.canSubmitModelDraft(state), false)
  state = options.modelDraftReducer(state, {type: "failed", error: "offline"})
  state = options.modelDraftReducer(state, {type: "change", key: "description", value: "offline draft"})
  state = options.modelDraftReducer(state, {type: "loaded", options: serverOptions})
  assert.equal(state.config.name, "typed while refreshing")
  assert.equal(state.config.description, "offline draft")
})

test("task switches and server templates use metadata and preserve their edits on refresh", () => {
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  state = options.modelDraftReducer(state, {type: "task", task: "server-task"})
  assert.equal(state.config.metric, "first-metric")
  assert.equal(state.config.threshold, 12)
  state = options.modelDraftReducer(state, {type: "template", template: serverOptions.templates[0]})
  assert.equal(state.config.metric, "second-metric")
  assert.equal(state.config.description, "Server template description")
  assert.equal(state.config.split, "server-split")
  state = options.modelDraftReducer(state, {type: "loaded", options: serverOptions})
  assert.equal(state.config.metric, "second-metric")
  assert.equal(state.config.threshold, 12)
  assert.equal(state.config.split, "server-split")
})

test("a template without split does not mark an untouched split as user-edited", () => {
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "loaded", options: serverOptions})
  const {split: _split, ...template} = serverOptions.templates[0]
  state = options.modelDraftReducer(state, {type: "template", template})
  state = options.modelDraftReducer(state, {type: "loaded", options: {...serverOptions, defaults: {...serverOptions.defaults, split: "updated-split"}}})
  assert.equal(state.config.split, "updated-split")
})

test("copying a task preserves its entire draft through refresh but cannot bypass options failure", () => {
  const source = {...serverOptions.defaults, name: "existing", maxSteps: 19}
  let state = options.modelDraftReducer(options.initialModelDraft, {type: "reset", source})
  assert.equal(options.canSubmitModelDraft(state), false)
  state = options.modelDraftReducer(state, {type: "loaded", options: serverOptions})
  assert.equal(state.config.name, "existing · 继续探索")
  assert.equal(state.config.maxSteps, 19)
  assert.notEqual(state.config.algorithms, source.algorithms)
})
