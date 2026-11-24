import assert from "node:assert/strict"
import {spawn} from "node:child_process"
import {mkdtemp, readFile, writeFile} from "node:fs/promises"
import {tmpdir} from "node:os"
import {join} from "node:path"
import {createServer} from "node:http"
import {demoConfig, demoSnapshot} from "./src/features/autoresearch/demo.ts"

const researchTask = {id: "summary-research", kind: "deepresearch", status: "stopped", updated_at: Date.now() / 1000 - 2 * 86400 - 10,
    config: {topic: "摘要字体对齐检查", engine: "advanced"}, topic: "摘要字体对齐检查", progress: {done: 3, total: 4},
    tasks: [{id: "task-1", index: 0, title: "研究子任务1", description: "正文样式保持不变", status: "completed"}],
    details: {"task-1": {queries: [], notePath: null, sources: [], summary: "[中文研究笔记](research/notes/01-data-analysis.md)\n\n[缺失文件](research/missing.md)\n\n[外部来源](https://example.com/source)"}}}
const modelTask = {id: "summary-model", kind: "autoresearch", status: "completed",
    config: demoConfig, ...demoSnapshot, updated_at: Date.now() / 1000 - 2 * 86400 - 10}
const agentSessions = [{id: "existing-agent", title: "已有会话标题", updated_at: modelTask.updated_at, mode: "react", skills: null}]
const agentPosts = []
const agentMessages = new Map()
let rejectCreation = false
const server = createServer(async (request, response) => {
    const path = new URL(request.url, "http://localhost").pathname
    if (request.method === "POST" && path.startsWith("/api/sessions")) {
        let raw = ""
        for await (const chunk of request) raw += chunk
        const body = raw ? JSON.parse(raw) : {}
        agentPosts.push({path, body})
        if (path === "/api/sessions") {
            if (rejectCreation) {response.writeHead(500).end(); return}
            await new Promise(resolve => setTimeout(resolve, 200))
            const item = {id: `created-agent-${agentSessions.length}`, title: "新会话", updated_at: Date.now() / 1000, mode: "react", skills: null}
            agentSessions.unshift(item)
            response.writeHead(200, {"Content-Type": "application/json"}).end(JSON.stringify({id: item.id}))
        } else {
            const item = agentSessions.find(item => path.startsWith(`/api/sessions/${item.id}/`))
            if (path.endsWith("/messages")) {
                item.title = body.text
                agentMessages.set(item.id, [{role: "user", content: body.text}])
                response.writeHead(200, {"Content-Type": "text/event-stream"}).end('data: {"kind":"done","status":"complete"}\n\n')
            } else {
                if (path.endsWith("/mode")) item.mode = body.mode
                if (path.endsWith("/skills")) item.skills = body.names
                response.writeHead(200, {"Content-Type": "application/json"}).end(JSON.stringify(item))
            }
        }
        return
    }
    if (request.method !== "GET") {response.writeHead(405).end(); return}
    if (path.startsWith("/api/")) {
        let body = {}
        if (path === "/api/workdir") body = {path: "D:/workspace"}
        if (path === "/api/file") {
            const filePath = new URL(request.url, base).searchParams.get("path")
            const texts = {"D:/workspace/research/notes/01-data-analysis.md": "# 研究笔记预览\n\n[证据记录](../evidence/log.md)",
                "D:/workspace/research/evidence/log.md": "# 证据记录预览"}
            if (!(filePath in texts)) {response.writeHead(404, {"Content-Type": "application/json"}).end(JSON.stringify({error: "not_found"})); return}
            body = {name: filePath.split("/").pop(), kind: "text", text: texts[filePath]}
        }
        if (path === "/api/autoresearch/options") body = {defaults: demoConfig, fields: {}, templates: [],
            enums: {task: [demoConfig.task], metric: [demoConfig.metric], split: [demoConfig.split], strategy: [demoConfig.strategy], algorithms: demoConfig.algorithms}}
        if (path === "/api/sessions") body = {sessions: agentSessions, running_id: null, model: "fixture"}
        if (path.startsWith("/api/sessions/")) {
            const id = path.split("/").pop()
            body = {...agentSessions.find(item => item.id === id), messages: agentMessages.get(id) ?? []}
        }
        for (const task of [researchTask, modelTask]) {
            if (path === `/api/${task.kind}/tasks`) body = {tasks: [task], running_id: null}
            if (path === `/api/${task.kind}/tasks/${task.id}`) body = {task, messages: [], warnings: [],
                runtime: {run_id: "summary-run", started_at: 10, finished_at: 75, observed_at: 75, phase: "finished", worker_active: false, units: []}}
        }
        response.writeHead(200, {"Content-Type": "application/json"}).end(JSON.stringify(body))
        return
    }
    try {
        if (path !== "/" && !/^\/assets\/[\w.-]+$/.test(path)) {response.writeHead(404).end(); return}
        const file = await readFile(new URL(`./dist${path === "/" ? "/index.html" : path}`, import.meta.url))
        response.writeHead(200, {"Content-Type": path.endsWith(".css") ? "text/css" : path.endsWith(".js") ? "text/javascript" : "text/html"}).end(file)
    } catch {response.writeHead(404).end()}
})
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve))
const base = `http://127.0.0.1:${server.address().port}`
const chrome = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe"
const profile = await mkdtemp(join(tmpdir(), "vector-summary-typography-"))
const browser = spawn(chrome, ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--disable-background-networking", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"],
    {windowsHide: true, stdio: "ignore"})
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds))
const pending = new Map()
let sequence = 0
let socket
let launchError
let modelHistoryStyle
browser.on("error", error => {launchError = error})

async function waitUntil(check) {
    for (let attempt = 0; attempt < 100; attempt++) {
        if (launchError) throw launchError
        const result = await check()
        if (result) return result
        await delay(100)
    }
    throw new Error("Timed out waiting for browser or workspace")
}

function send(method, params = {}) {
    return new Promise((resolve, reject) => {
        const id = ++sequence
        const timer = setTimeout(() => {pending.delete(id); reject(new Error(`CDP timeout: ${method}`))}, 15000)
        pending.set(id, {resolve, reject, timer})
        socket.send(JSON.stringify({id, method, params}))
    })
}

async function evaluate(expression) {
    const result = await send("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true})
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text)
    return result.result?.value
}

async function openWorkspace(view, key, taskId, selector) {
    await evaluate(`localStorage.setItem('vh-app-view', ${JSON.stringify(view)}); localStorage.setItem(${JSON.stringify(key)}, ${JSON.stringify(taskId)})`)
    await send("Page.reload", {ignoreCache: true})
    if (view === "modeling") {
        await waitUntil(() => evaluate("!!document.querySelector('.model-history-item')"))
        await evaluate("document.querySelector('.model-history-item').click()")
    }
    await waitUntil(() => evaluate(`!!document.querySelector(${JSON.stringify(selector)})`))
    await evaluate("document.fonts.ready.then(() => true)")
}

async function snapshot(selector) {
    return evaluate(`(() => {
        const root = document.querySelector(${JSON.stringify(selector)});
        const properties = ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'fontVariantNumeric', 'color'];
        const style = element => Object.fromEntries(properties.map(property => [property, getComputedStyle(element)[property]]));
        const rect = root.getBoundingClientRect();
        return {label: style(root.querySelector(':scope > div > span')), value: style(root.querySelector('strong:not(.model-score):not(.research-summary-progress)')),
            accent: style(root.querySelector('.model-score, .research-summary-progress')), helper: style(root.querySelector('strong small')),
            rect: {x: rect.x, y: rect.y, width: rect.width, height: rect.height}};
    })()`)
}

async function historyStyle(selector, titleSelector, metaSelector) {
    return evaluate(`(() => {
        const root = document.querySelector(${JSON.stringify(selector)});
        const style = element => Object.fromEntries(['fontFamily','fontSize','fontWeight','lineHeight','letterSpacing','color'].map(key => [key,getComputedStyle(element)[key]]));
        return {title:style(root.querySelector(${JSON.stringify(titleSelector)})),meta:style(root.querySelector(${JSON.stringify(metaSelector)})),height:root.getBoundingClientRect().height};
    })()`)
}

try {
    const port = await waitUntil(async () => {
        try {return (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]} catch {return null}
    })
    const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json()
    socket = new WebSocket(targets.find(target => target.type === "page").webSocketDebuggerUrl)
    await new Promise((resolve, reject) => {socket.onopen = resolve; socket.onerror = reject})
    socket.onmessage = event => {
        const message = JSON.parse(event.data)
        if (message.method === "Runtime.exceptionThrown") console.error(JSON.stringify(message.params.exceptionDetails))
        const request = pending.get(message.id)
        if (!request) return
        clearTimeout(request.timer)
        pending.delete(message.id)
        if (message.error) request.reject(new Error(JSON.stringify(message.error)))
        else request.resolve(message.result)
    }
    await send("Page.enable")
    await send("Runtime.enable")
    await send("Page.navigate", {url: base})
    await waitUntil(() => evaluate("location.origin !== 'null' && document.readyState === 'complete'"))
    const research = await (await fetch(`${base}/api/deepresearch/tasks`)).json()
    const modeling = await (await fetch(`${base}/api/autoresearch/tasks`)).json()
    assert.ok(research.tasks?.length && modeling.tasks?.length)
    const results = []
    for (const width of [1920, 1100, 850, 600]) {
        await send("Emulation.setDeviceMetricsOverride", {width, height: 1080, deviceScaleFactor: 1, mobile: false})
        await openWorkspace("modeling", "vh-autoresearch-open", modeling.tasks[0].id, ".model-stats")
        if (width === 1920) {
            await send("Page.reload", {ignoreCache: true})
            await waitUntil(() => evaluate("!!document.querySelector('.model-stats')"))
            assert.equal(await evaluate("document.querySelector('.model-history-item.is-active')?.textContent.includes('信贷风险')"), true, "refresh restores the selected modeling task")
        }
        assert.equal(await evaluate("document.querySelector('.model-history-item small').textContent"), "执行结束 · 2天", "modeling history shows time since update, not a calendar date")
        const reference = await snapshot(".model-stats")
        if (width === 1920) {
            modelHistoryStyle = await historyStyle('.model-history-item', ':scope > span', 'small')
            const image = await send("Page.captureScreenshot", {format: "png", clip: {...reference.rect, scale: 1}})
            await writeFile(join(profile, "model-summary.png"), Buffer.from(image.data, "base64"))
        }
        await openWorkspace("deepresearch", "vh-research-open", research.tasks[0].id, ".research-summary-grid")
        const history = await evaluate(`(() => {
            const item = document.querySelector('.research-history-item');
            const title = item.querySelector('.research-history-topic');
            const metadata = item.querySelector('.research-history-meta');
            return {text: metadata?.textContent, secondRow: !!metadata && metadata.getBoundingClientRect().top >= title.getBoundingClientRect().bottom};
        })()`)
        assert.deepEqual(history, {text: "已停止 · 2天", secondRow: true}, "research history keeps status and relative time on the second row")
        const actual = await snapshot(".research-summary-grid")
        if (width === 1920) {
            const beforeUrl = await evaluate("location.href")
            await evaluate("[...document.querySelectorAll('.research-summary-body a')].find(link => link.textContent === '中文研究笔记').click()")
            await waitUntil(() => evaluate("document.querySelector('dialog[open]')?.textContent.includes('研究笔记预览')"))
            assert.equal(await evaluate("location.href"), beforeUrl, "opening a deliverable must not navigate away")
            assert.equal(await evaluate("document.querySelector('dialog[open] a[download]').getAttribute('href')"), "/api/file/bytes?path=D%3A%2Fworkspace%2Fresearch%2Fnotes%2F01-data-analysis.md")
            await evaluate("[...document.querySelectorAll('dialog[open] a')].find(link => link.textContent === '证据记录').click()")
            await waitUntil(() => evaluate("document.querySelector('dialog[open]')?.textContent.includes('证据记录预览')"))
            await send("Input.dispatchKeyEvent", {type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27})
            await waitUntil(() => evaluate("!document.querySelector('dialog[open]')"))
            await evaluate("[...document.querySelectorAll('.research-summary-body a')].find(link => link.textContent === '缺失文件').click()")
            await waitUntil(() => evaluate("document.querySelector('dialog[open] [role=alert]')?.textContent.includes('文件不存在')"))
            assert.equal(await evaluate("location.href"), beforeUrl)
            await evaluate("document.querySelector('dialog[open] button[aria-label=关闭预览]').click()")
            assert.equal(await evaluate("[...document.querySelectorAll('.research-summary-body a')].find(link => link.textContent === '外部来源').getAttribute('href')"), "https://example.com/source")
        }
        const titles = await evaluate(`({card: getComputedStyle(document.querySelector('.research-task-card-title')).fontSize,
            detail: getComputedStyle(document.querySelector('.research-detail-title')).fontSize})`)
        if (width === 1920) {
            const image = await send("Page.captureScreenshot", {format: "png", clip: {...actual.rect, scale: 1}})
            await writeFile(join(profile, "research-summary.png"), Buffer.from(image.data, "base64"))
        }
        results.push({width, reference, actual, titles})
    }
    for (const {width, reference, actual, titles} of results) console.log(JSON.stringify({width, titles,
        differences: Object.fromEntries(['label', 'value', 'accent', 'helper'].map(role => [role,
            Object.keys(reference[role]).filter(property => reference[role][property] !== actual[role][property])]))}))
    console.log(`Screenshots: ${profile}`)
    for (const {width, reference, actual, titles} of results) {
        for (const role of ["label", "value", "accent", "helper"]) assert.deepEqual(actual[role], reference[role], `${role} typography at ${width}px`)
        assert.deepEqual(titles, {card: "12px", detail: "15px"}, `task title sizes at ${width}px`)
    }
    console.log("PASS: research and modeling summary computed typography matches at all four widths")
    await send("Emulation.setDeviceMetricsOverride", {width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false})
    await openWorkspace("agent", "unused-agent-key", "", ".session-open")
    await evaluate("document.querySelector('.session-open').click()")
    await waitUntil(() => evaluate("!!document.querySelector('.composer textarea')"))
    const sidebar = await evaluate(`(() => {
        const button = document.querySelector('.session-open');
        const title = button.querySelector('.session-title');
        const meta = button.querySelector('.session-history-meta');
        return {titleSize: getComputedStyle(title).fontSize, metaSize: meta && getComputedStyle(meta).fontSize,
            secondRow: !!meta && meta.getBoundingClientRect().top >= title.getBoundingClientRect().bottom,
            padding: getComputedStyle(button).padding, background: getComputedStyle(button).backgroundColor,
            time: meta?.textContent};
    })()`)
    assert.deepEqual(sidebar, {titleSize: "12px", metaSize: "11px", secondRow: true, padding: "10px 8px", background: "rgb(230, 239, 255)", time: "未运行 · 2天"})
    assert.deepEqual(await historyStyle('.session-open', '.session-title', '.session-history-meta'), modelHistoryStyle, "harness list typography and height match auto-research")
    await evaluate("document.querySelector('.new-session').click()")
    await delay(350)
    assert.equal(agentPosts.length, 0, "new conversation must not create an empty server session")
    assert.equal(await evaluate("document.querySelectorAll('.session-open').length"), 1)
    assert.equal(await evaluate("document.querySelector('.current-title').textContent"), "新会话")
    assert.equal(await evaluate("sessionStorage.getItem('vector-open-session')"), null)
    await send("Page.reload", {ignoreCache: true})
    await waitUntil(() => evaluate("!!document.querySelector('.composer textarea')"))
    assert.equal(await evaluate("document.querySelector('.current-title').textContent"), "新会话", "reload must not restore the previous conversation")
    async function setDraft(text) {
        await evaluate(`(() => {const input = document.querySelector('.composer textarea');
            Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(input, ${JSON.stringify(text)});
            input.dispatchEvent(new Event('input', {bubbles:true}));})()`)
        await delay(50)
    }
    const submitDraft = () => evaluate("document.querySelector('.composer').dispatchEvent(new Event('submit', {bubbles:true,cancelable:true}))")
    await setDraft("   ")
    await submitDraft()
    assert.equal(agentPosts.length, 0, "whitespace must not create a session")
    rejectCreation = true
    await setDraft("首次提交任务")
    await submitDraft()
    await waitUntil(() => evaluate("!!document.querySelector('.error-banner')"))
    assert.equal(await evaluate("document.querySelector('.composer textarea').value"), "首次提交任务", "creation failure preserves input")
    assert.equal(agentSessions.length, 1)
    rejectCreation = false
    const beforeSend = agentPosts.length
    await evaluate("document.querySelector('.modes button:nth-child(2)').click()")
    const selectedMode = await evaluate("document.querySelector('.modes [aria-checked=true]').textContent")
    assert.notEqual(selectedMode, "ReAct")
    await submitDraft()
    await submitDraft()
    await waitUntil(() => agentPosts.some(item => item.path.endsWith("/messages")))
    await waitUntil(() => evaluate("!document.querySelector('.composer textarea').disabled"))
    assert.equal(agentPosts.slice(beforeSend).filter(item => item.path === "/api/sessions").length, 1, "double submit creates exactly one session")
    assert.equal(agentPosts.filter(item => item.path.endsWith("/messages")).length, 1)
    assert.equal(agentSessions[0].title, "首次提交任务")
    assert.equal(agentPosts.find(item => item.path.endsWith("/mode"))?.body.mode, "plan")
    assert.equal(await evaluate("document.querySelectorAll('.session-open').length"), 2)
    const image = await send("Page.captureScreenshot", {format: "png"})
    await writeFile(join(profile, "agent-sidebar.png"), Buffer.from(image.data, "base64"))
    console.log("PASS: harness sidebar alignment, draft-only new conversation, failure retry, mode selection, duplicate-submit guard")
} catch (error) {
    if (socket?.readyState === WebSocket.OPEN) console.error(await evaluate("({view: localStorage.getItem('vh-app-view'), body: document.body.innerText.slice(0,2000)})").catch(() => null))
    throw error
} finally {
    if (socket?.readyState === WebSocket.OPEN) {
        await send("Browser.close").catch(() => {})
        socket.close()
    }
    browser.kill()
    server.closeAllConnections()
    await new Promise(resolve => server.close(resolve))
}
