import assert from "node:assert/strict"
import test from "node:test"
import {hasResearchReport, resolveResearchView} from "./src/features/deepresearch/researchView.ts"
import type {ResearchViewState, ResearchViewTask} from "./src/features/deepresearch/researchView.ts"

const empty: ResearchViewState = {id: null, tab: "process"}
const completed: ResearchViewTask = {id: "first", status: "completed", report: "# Report"}

test("completed instances open their report; absent, blank and running reports open process", () => {
    assert.deepEqual(resolveResearchView(empty, completed), {id: "first", tab: "report"})
    for (const task of [{...completed, report: "  "}, {...completed, report: undefined}, {...completed, status: "running" as const}]) {
        assert.equal(resolveResearchView(empty, task).tab, "process")
    }
    assert.equal(hasResearchReport({...completed, report: " \n "}), false)
    assert.equal(hasResearchReport(null), false)
})

test("report arrival and completion do not interrupt process or manual view choice", () => {
    const process = resolveResearchView(empty, {...completed, status: "running", report: undefined})
    assert.equal(resolveResearchView(process, completed), process)
    const report = {...process, tab: "report" as const}
    assert.equal(resolveResearchView(report, {...completed, status: "running"}).tab, "process")
    assert.equal(resolveResearchView(report, {...completed, report: "updated"}), report)
})

test("planning text and previous reports are unavailable until the current research completes", () => {
    for (const status of ["idle", "running", "stopped", "error", "interrupted"] as const) {
        assert.equal(hasResearchReport({...completed, status}), false, status)
    }
    assert.equal(hasResearchReport(completed), true)
})

test("switching instances resets defaults and delayed snapshots initialize when available", () => {
    const process: ResearchViewState = {id: "first", tab: "process"}
    assert.deepEqual(resolveResearchView(process, {...completed, id: "second"}), {id: "second", tab: "report"})
    assert.deepEqual(resolveResearchView(process, null), empty)
    assert.equal(resolveResearchView(resolveResearchView(process, null), completed).tab, "report")
    assert.equal(resolveResearchView({id: "first", tab: "report"}, {...completed, report: ""}).tab, "process")
})

test("completed history waits for its first detail before choosing the default", () => {
    const summary = {...completed, report: undefined}
    const pending = resolveResearchView(empty, summary, false)
    assert.equal(pending.tab, "process")
    assert.equal(resolveResearchView(pending, completed, true).tab, "report")
    assert.equal(resolveResearchView(pending, summary, true).tab, "process")
    const manual: ResearchViewState = {id: completed.id, tab: "process"}
    assert.equal(resolveResearchView(manual, completed, true).tab, "process")
})
