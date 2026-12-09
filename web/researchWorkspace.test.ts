import assert from "node:assert/strict"
import {after, before, test} from "node:test"
import {createElement} from "react"
import type {ComponentType} from "react"
import {renderToStaticMarkup} from "react-dom/server"
import {createServer} from "vite"
import type {ViteDevServer} from "vite"
import {readFileSync} from "node:fs"
import type {RunRuntime} from "./src/features/tasks/runtime.ts"

let server: ViteDevServer
let Activity: ComponentType<{runtime?: RunRuntime; lastSyncedAt?: number; syncError: string; onRefresh: () => void;
    progress: {done: number; total: number}; running: boolean; statusLabel: string}>
let Tabs: ComponentType<{tab: "report" | "process" | "artifacts" | "logs"; reportAvailable: boolean; running?: boolean; onChange: () => void}>
before(async () => {
    server = await createServer({server: {middlewareMode: true}, appType: "custom"})
    Tabs = (await server.ssrLoadModule("/src/features/deepresearch/ResearchWorkspaceTabs.tsx")).default
    Activity = (await server.ssrLoadModule("/src/features/deepresearch/ResearchActivityPanel.tsx")).default
})
after(async () => {await server?.close()})

const activityProps = {progress: {done: 3, total: 4}, running: false, statusLabel: "已停止", syncError: "", onRefresh() {}}

test("workspace summary combines progress, phase, duration and sync without historical noise", () => {
    const now = Date.now() / 1000
    const runtime: RunRuntime = {run_id: "done", sequence: 1, started_at: now - 65, observed_at: now,
        last_activity_at: now - 5, finished_at: now, worker_active: false, stop_requested: false, phase: "finished", units: []}
    const html = renderToStaticMarkup(createElement(Activity, {...activityProps, runtime, lastSyncedAt: now}))
    for (const label of ["任务进度", "运行状态", "本轮耗时", "最近同步", "已停止", "刷新状态"]) assert.ok(html.includes(label), label)
    assert.match(html, /3<small>\/ 4/)
    assert.match(html, /1 分 5 秒/)
    assert.doesNotMatch(html, /结束前无活动时长|暂无实时执行观测|历史记录不会补造|本轮执行已结束/)
})

test("historical summaries do not invent duration or activity", () => {
    const html = renderToStaticMarkup(createElement(Activity, activityProps))
    assert.match(html, /未知/)
    assert.match(html, /等待同步/)
    assert.doesNotMatch(html, /暂无实时执行观测|结束前无活动时长|运行详情/)
})

test("a restarting summary does not reuse the previous run's phase or duration", () => {
    const runtime: RunRuntime = {run_id: "done", sequence: 1, started_at: 10, observed_at: 75,
        last_activity_at: 70, finished_at: 75, worker_active: false, stop_requested: false, phase: "finished", units: []}
    const html = renderToStaticMarkup(createElement(Activity, {...activityProps, runtime, running: true}))
    assert.match(html, /准备研究/)
    assert.match(html, /未知/)
    assert.doesNotMatch(html, /已停止|本轮执行已结束|1 分 5 秒/)
})

test("integrated activity retains offline warnings and freezes the observed duration", () => {
    const now = Date.now() / 1000
    const runtime: RunRuntime = {run_id: "active", sequence: 1, started_at: now - 125, observed_at: now - 60,
        last_activity_at: now - 70, finished_at: null, worker_active: true, stop_requested: false, phase: "waiting_model", units: []}
    const html = renderToStaticMarkup(createElement(Activity, {...activityProps, runtime, running: true, syncError: "offline"}))
    assert.match(html, /连接异常/)
    assert.match(html, /role="status"/)
    assert.match(html, /1 分 5 秒/)
})

test("integrated activity keeps quiet warnings and live tool details available", () => {
    const now = Date.now() / 1000
    const runtime: RunRuntime = {run_id: "active", sequence: 1, started_at: now - 200, observed_at: now,
        last_activity_at: now - 190, finished_at: null, worker_active: true, stop_requested: false, phase: "running_tools", units: [
            {id: "main", origin: "main", parent_tool_call_id: "", phase: "running_tools", last_activity_at: now - 190,
                active_tools: [{tool_call_id: "search-1", name: "web_search", started_at: now - 20}]}]}
    const html = renderToStaticMarkup(createElement(Activity, {...activityProps, runtime, running: true, lastSyncedAt: now}))
    assert.match(html, /role="status"/)
    assert.match(html, /长时间没有新活动/)
    assert.match(html, /<details class="research-activity-details">/)
    assert.match(html, /web_search/)
    assert.match(html, /20 秒/)
})

test("report and process have accessible selected tabs and associated panels", () => {
    const html = renderToStaticMarkup(createElement(Tabs, {tab: "report", reportAvailable: true, onChange() {}}))
    assert.match(html, /role="tablist" aria-label="研究内容"/)
    assert.ok(html.indexOf('id="research-process-tab"') < html.indexOf('id="research-report-tab"'), "process appears before report")
    assert.match(html, /id="research-report-tab" role="tab" aria-controls="research-report-panel" aria-selected="true" tabindex="0"/)
    assert.match(html, /id="research-process-tab" role="tab" aria-controls="research-process-panel" aria-selected="false" tabindex="-1"/)
    assert.match(html, /已生成/)
    assert.doesNotMatch(html, /查看报告/)
})

test("execution logs follow artifacts as an always-available tab", () => {
    const html = renderToStaticMarkup(createElement(Tabs, {tab: "logs", reportAvailable: false, onChange() {}}))
    assert.ok(html.indexOf('id="research-artifacts-tab"') < html.indexOf('id="research-logs-tab"'), "logs appear after artifacts")
    assert.match(html, /id="research-logs-tab" role="tab" aria-controls="research-logs-panel" aria-selected="true" tabindex="0"/)
    assert.match(html, />执行日志</)
})

test("process advertises an available report but cannot open a missing report", () => {
    const available = renderToStaticMarkup(createElement(Tabs, {tab: "process", reportAvailable: true, onChange() {}}))
    assert.match(available, /role="status">研究报告已生成/)
    assert.match(available, /查看报告/)
    const missing = renderToStaticMarkup(createElement(Tabs, {tab: "process", reportAvailable: false, onChange() {}}))
    assert.match(missing, /tabindex="-1" disabled=""/)
    assert.match(missing, /未生成/)
    assert.doesNotMatch(missing, /查看报告/)
})

test("running research keeps the report disabled without announcing completion", () => {
    const html = renderToStaticMarkup(createElement(Tabs, {tab: "process", reportAvailable: false, running: true, onChange() {}}))
    assert.match(html, /tabindex="-1" disabled=""/)
    assert.match(html, /研究中/)
    assert.match(html, /研究完成后可查看最终报告/)
    assert.doesNotMatch(html, /已生成|查看报告|research-report-ready/)
})

test("a running follow-up marks the report as updating while keeping the earlier one open", () => {
    const html = renderToStaticMarkup(createElement(Tabs, {tab: "report", reportAvailable: true, running: true, onChange() {}}))
    assert.match(html, /aria-selected="true" tabindex="0"/)
    assert.doesNotMatch(html, /id="research-report-tab"[^>]*disabled/)
    assert.match(html, /更新中/)
    assert.match(html, /title="正在更新研究报告，可查看之前的报告"/)
    const process = renderToStaticMarkup(createElement(Tabs, {tab: "process", reportAvailable: true, running: true, onChange() {}}))
    assert.match(process, /role="status">正在更新研究报告，可查看之前的报告/)
    assert.match(process, /查看报告/)
})

test("report fills available space and hidden process panels cannot consume it", () => {
    const css = readFileSync(new URL("./src/features/deepresearch/ResearchWorkspace.css", import.meta.url), "utf8")
    assert.match(css, /\.research-workspace-panel\[hidden\]\s*\{\s*display: none;/)
    assert.match(css, /\.research-report-reader\s*\{[^}]*flex: 1;[^}]*min-height: 0;[^}]*overflow: auto;/)
    assert.doesNotMatch(css, /max-height:\s*260px/)
})
