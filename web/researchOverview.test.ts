import assert from "node:assert/strict"
import {after, before, test} from "node:test"
import {createElement} from "react"
import type {ComponentType} from "react"
import {renderToStaticMarkup} from "react-dom/server"
import {createServer} from "vite"
import type {ViteDevServer} from "vite"
import type {RunRuntime} from "./src/features/tasks/runtime.ts"

let server: ViteDevServer
let Overview: ComponentType<{progress: {done: number; total: number}; runtime?: RunRuntime | null;
    running: boolean; reportAvailable: boolean; statusLabel: string; syncError: string; lastSyncedAt?: number}>
const props = {progress: {done: 3, total: 5}, running: false, reportAvailable: true, statusLabel: "研究完成", syncError: ""}
const runtime: RunRuntime = {run_id: "finished", sequence: 1, started_at: 10, observed_at: 75,
    last_activity_at: 70, finished_at: 75, worker_active: false, stop_requested: false, phase: "finished", units: []}
before(async () => {
    server = await createServer({server: {middlewareMode: true}, appType: "custom"})
    Overview = (await server.ssrLoadModule("/src/features/deepresearch/ResearchOverview.tsx")).default
})
after(async () => {await server?.close()})

test("overview presents real completion, observed duration and final-report availability", () => {
    const html = renderToStaticMarkup(createElement(Overview, {...props, runtime}))
    for (const label of ["任务进度", "研究阶段", "本轮耗时", "研究报告", "研究完成", "1 分 5 秒", "已生成"]) assert.ok(html.includes(label), label)
    assert.match(html, /3<small>\/ 5/)
})

test("a restarted run cannot inherit a completed phase, duration or report", () => {
    const html = renderToStaticMarkup(createElement(Overview, {...props, runtime, running: true, statusLabel: "研究进行中"}))
    assert.match(html, /准备研究/)
    assert.match(html, /研究中/)
    assert.match(html, /未知/)
    assert.doesNotMatch(html, /已生成|研究完成|1 分 5 秒/)
})

test("unknown observations stay unknown and interrupted tasks do not become completed", () => {
    const html = renderToStaticMarkup(createElement(Overview, {...props, runtime: null, statusLabel: "执行中断", reportAvailable: false}))
    assert.match(html, /执行中断/)
    assert.match(html, /未知/)
    assert.match(html, /未生成/)
    assert.doesNotMatch(html, /已生成|研究完成/)
})

test("offline overview labels last observation and does not advance its duration", () => {
    const active = {...runtime, worker_active: true, finished_at: null, phase: "running_tools"}
    const html = renderToStaticMarkup(createElement(Overview, {...props, running: true, runtime: active, syncError: "offline"}))
    assert.match(html, /连接异常/)
    assert.match(html, /1 分 5 秒/)
})
