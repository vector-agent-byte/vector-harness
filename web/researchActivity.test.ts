import assert from "node:assert/strict"
import test from "node:test"
import {describeResearchActivity, buildResearchLog} from "./src/features/deepresearch/activity.ts"
import {mergeRuntime, type RunRuntime} from "./src/features/tasks/runtime.ts"
import {normalizeMessages} from "./src/api.ts"

const runtime: RunRuntime = {run_id: "one", sequence: 1, started_at: 10, observed_at: 20, last_activity_at: 20,
  finished_at: null, worker_active: true, stop_requested: false, phase: "waiting_model", units: []}

test("activity distinguishes silence, offline, unknown and finished", () => {
  for (const [seconds, level] of [[89, "normal"], [90, "quiet"], [179, "quiet"], [180, "stale"]] as const) {
    assert.equal(describeResearchActivity(runtime, 20 + seconds, "", 20 + seconds).level, level)
  }
  assert.equal(describeResearchActivity(runtime, 20, "offline", 200).level, "offline")
  assert.equal(describeResearchActivity(null, null, "", 200).elapsed, null)
  assert.equal(describeResearchActivity({...runtime, worker_active: false, finished_at: 50}, 200, "", 200).elapsed, 40)
})

test("runtime merge rejects old sequences and previous runs", () => {
  assert.equal(mergeRuntime(runtime, {...runtime, sequence: 0}), runtime)
  const next = {...runtime, run_id: "two", started_at: 30}
  assert.equal(mergeRuntime(next, runtime), next)
  assert.deepEqual(mergeRuntime(runtime, next), next)
  assert.equal(mergeRuntime(next, null), next)
})

test("logs show child tools even when parent message count stays fixed", () => {
  const messages = normalizeMessages([{role: "assistant", content: "", tool_calls: [
    {id: "parent-one", name: "delegate", args: {task: "分析"}, child: {tools: [
      {id: "shell-one", name: "shell", args: {command: "node search"}, status: "error", started_at: 20, finished_at: 21, result: "exit_code=1", duration_ms: 1000}
    ]}},
    {id: "parent-two", name: "delegate", args: {task: "建模"}, child: {tools: [{id: "shell-two", name: "shell", status: "running", started_at: 22}]}}
  ]}])
  const logs = buildResearchLog(messages)
  assert.equal(logs.length, 3)
  assert.equal(logs.filter(log => log.scope === "child").length, 2)
  assert.equal(logs.filter(log => log.error).length, 1)
  assert.equal(logs.find(log => log.id.includes("shell-one"))?.duration, 1000)
  assert.equal(logs.find(log => log.id.includes("shell-two"))?.status, "running")
})

test("interrupted runs do not keep accumulating duration", () => {
  const interrupted = {...runtime, worker_active: false, finished_at: null, run_id: null}
  assert.equal(describeResearchActivity(interrupted, 30, "", 100).elapsed, null)
  assert.equal(describeResearchActivity(interrupted, 30, "", 1000).elapsed, null)
})

test("latest concurrent child activity stays in the tail window", () => {
  const messages = normalizeMessages([{role: "assistant", tool_calls: [
    {id: "a", name: "delegate", child: {tools: [{id: "latest", name: "shell", started_at: 999}]}},
    {id: "b", name: "delegate", child: {tools: Array.from({length: 201}, (_, index) => ({id: String(index), name: "shell", started_at: index + 1}))}}
  ]}])
  assert.ok(buildResearchLog(messages).slice(-200).some(item => item.id.includes("latest")))
})

test("child failure before text is visible in errors", () => {
  const messages = normalizeMessages([{role: "assistant", tool_calls: [{id: "failed", name: "delegate", child: {status: "error", text: "", tools: []}}]}])
  assert.equal(buildResearchLog(messages).filter(item => item.error).length, 1)
})

test("shell exit failures are distinguished from arbitrary tool content", () => {
  const messages = normalizeMessages([
    {role: "assistant", tool_calls: [{id: "shell", name: "shell"}, {id: "read", name: "read_file"}]},
    {role: "tool", tool_call_id: "shell", content: "exit_code=1\nstdout:"},
    {role: "tool", tool_call_id: "read", content: "Error: an example quoted in the document"},
  ])
  assert.deepEqual(buildResearchLog(messages).filter(item => item.error).map(item => item.id), ["main-1"])
})
