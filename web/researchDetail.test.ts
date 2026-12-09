import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"

const page = readFileSync(new URL("./src/features/deepresearch/DeepResearchPage.tsx", import.meta.url), "utf8")
const hook = readFileSync(new URL("./src/features/deepresearch/useDeepResearch.ts", import.meta.url), "utf8")

test("full research instructions open by default and reset when switching tasks", () => {
  assert.match(page, /<details\s+key=\{[^}]*selectedTask\.id[^}]*\}[^>]*className="research-task-instruction"[^>]*\sopen>/)
  assert.doesNotMatch(page, /className="research-detail-desc"/)
})

test("research detail omits tool activity and query commands while keeping stage logs", () => {
  assert.doesNotMatch(page, /research-tool-history|research-queries-toggle|research-detail-queries/)
  assert.match(page, /<ResearchLogDrawer/)
})

test("research workspace renders execution logs like auto-research", () => {
  assert.match(page, /<ModelExecutionLogs/)
  assert.match(page, /id="research-logs-panel"/)
  assert.match(hook, /appendModelLog/)
  assert.doesNotMatch(hook, /controller\.run\((?:created\.id|openId)\)/)
})
