import assert from "node:assert/strict"
import {spawn} from "node:child_process"
import {mkdtemp, mkdir, readFile, writeFile} from "node:fs/promises"
import {tmpdir} from "node:os"
import {join, resolve} from "node:path"
import {fileURLToPath} from "node:url"

const root = fileURLToPath(new URL("../", import.meta.url))
const temporary = await mkdtemp(join(tmpdir(), "vector-image-preview-"))
const workspace = join(temporary, "workspace")
const downloads = join(temporary, "downloads")
await mkdir(workspace)
await mkdir(downloads)
const imageName = "小猫 #1.svg"
const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="1000" viewBox="0 0 320 200"><script>document.documentElement.setAttribute("data-script-ran","yes")</script><rect width="320" height="200" fill="orange"/><circle cx="160" cy="100" r="60" fill="white"/></svg>'
await writeFile(join(workspace, imageName), svg)
await writeFile(join(workspace, "pixel.png"), Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64"))
await mkdir(join(workspace, "notes"))
await writeFile(join(workspace, "notes", "report.md"), `![小猫插画](../${encodeURIComponent(imageName)})`)
const markdown = `![小猫插画](${encodeURIComponent(imageName)})\n\n[下载 SVG 图片](${encodeURIComponent(imageName)})\n\n![PNG 图片](pixel.png)\n\n[笔记](notes/report.md)`
await writeFile(join(temporary, "messages.json"), JSON.stringify([{role: "user", content: "生成图片"}, {role: "assistant", content: markdown}]))
const fixtureCode = `
import json, sys
from pathlib import Path
from vector_harness.web.server import WebServer, WebSettings
from vector_harness.agent.infrastructure.sessions import create_session, session_path
workspace = Path(sys.argv[1])
session_id = create_session(workspace)
messages = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
session_path(workspace, session_id).write_text("\\n".join(json.dumps(message) for message in messages) + "\\n", encoding="utf-8")
server = WebServer(WebSettings(workspace=workspace, dist_dir=Path(sys.argv[3])), provider=object())
server.start()
print(json.dumps({"port": server.port, "sessionId": session_id}), flush=True)
try:
    sys.stdin.readline()
finally:
    server.shutdown()
`
const fixture = spawn(process.env.PYTHON_PATH || "python", ["-u", "-c", fixtureCode, workspace, join(temporary, "messages.json"), resolve(root, "web/dist")],
    {cwd: root, env: {...process.env, PYTHONPATH: resolve(root, "src")}, windowsHide: true, stdio: ["pipe", "pipe", "pipe"]})
let output = ""
let errors = ""
let launchError
fixture.stdout.on("data", chunk => {output += chunk})
fixture.stderr.on("data", chunk => {errors += chunk})
fixture.on("error", error => {launchError = error})
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds))
async function waitUntil(check, label) {
    for (let attempt = 0; attempt < 120; attempt++) {
        if (launchError) throw launchError
        if (fixture.exitCode !== null) throw new Error(`Fixture exited: ${errors}`)
        const value = await check()
        if (value) return value
        await delay(100)
    }
    throw new Error(`Timed out: ${label}\n${errors}`)
}
let browser
let socket
let sequence = 0
const pending = new Map()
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
try {
    await waitUntil(() => output.includes("\n"), "fixture server startup")
    const {port, sessionId} = JSON.parse(output.split("\n")[0])
    const base = `http://127.0.0.1:${port}`
    const profile = join(temporary, "chrome")
    browser = spawn(process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",
        ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"],
        {windowsHide: true, stdio: "ignore"})
    browser.on("error", error => {launchError = error})
    const debugPort = await waitUntil(async () => {
        try {return (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]} catch {return null}
    }, "Chrome startup")
    const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json`)).json()
    socket = new WebSocket(targets.find(target => target.type === "page").webSocketDebuggerUrl)
    await new Promise((resolve, reject) => {socket.onopen = resolve; socket.onerror = reject})
    socket.onmessage = event => {
        const message = JSON.parse(event.data)
        const request = pending.get(message.id)
        if (!request) return
        clearTimeout(request.timer)
        pending.delete(message.id)
        if (message.error) request.reject(new Error(JSON.stringify(message.error)))
        else request.resolve(message.result)
    }
    await send("Page.enable")
    await send("Browser.setDownloadBehavior", {behavior: "allow", downloadPath: downloads})
    await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false})
    await send("Page.addScriptToEvaluateOnNewDocument", {source: `localStorage.setItem('vh-app-view','agent'); sessionStorage.setItem('vector-open-session', ${JSON.stringify(sessionId)});`})
    await send("Page.navigate", {url: base})
    await waitUntil(() => evaluate("document.querySelector('.transcript .md img')?.naturalWidth === 1200"), "inline SVG rendering")
    await waitUntil(() => evaluate("document.querySelector('.transcript img[alt=\"PNG 图片\"]')?.naturalWidth === 1"), "inline PNG rendering")
    const thumbnail = await evaluate(`(() => {
        const image = document.querySelector('.transcript .md img');
        const rect = image.getBoundingClientRect();
        return {width: rect.width, height: rect.height, ratio: image.naturalWidth / image.naturalHeight};
    })()`)
    assert.ok(thumbnail.width <= 360 && thumbnail.height <= 280, `large chat image stays compact: ${JSON.stringify(thumbnail)}`)
    assert.ok(Math.abs(thumbnail.width / thumbnail.height - thumbnail.ratio) < 0.01, "thumbnail preserves aspect ratio")
    assert.equal(await evaluate("document.querySelector('.transcript img[alt=\"PNG 图片\"]').getBoundingClientRect().width"), 1, "small images are not upscaled")
    const chatScreenshot = await send("Page.captureScreenshot", {format: "png"})
    await writeFile(join(temporary, "image-thumbnail.png"), Buffer.from(chatScreenshot.data, "base64"))
    const before = await evaluate("location.href")
    await evaluate("[...document.querySelectorAll('.transcript a')].find(link => link.textContent === '下载 SVG 图片').click()")
    await waitUntil(() => evaluate("document.querySelector('.preview-image')?.naturalWidth === 1200"), "chat link preview")
    assert.ok(await evaluate("document.querySelector('.preview-image').getBoundingClientRect().height > 280"), "preview is not constrained to thumbnail size")
    assert.equal(await evaluate("location.href"), before)
    await evaluate("[...document.querySelectorAll('.file-preview .dir-actions button')].find(button => button.textContent.trim() === '下载').click()")
    await waitUntil(async () => {
        try {return await readFile(join(downloads, imageName), "utf8") === svg} catch {return false}
    }, "original SVG download")
    assert.equal(await evaluate("location.href"), before)
    await evaluate("document.querySelector('.file-preview button[title=关闭]').click()")
    await evaluate("[...document.querySelectorAll('.dir-list .is-file button')].find(button => button.textContent === '小猫 #1.svg').click()")
    await waitUntil(() => evaluate("document.querySelector('.preview-image')?.naturalWidth === 1200"), "directory preview")
    const screenshot = await send("Page.captureScreenshot", {format: "png"})
    await writeFile(join(temporary, "image-preview.png"), Buffer.from(screenshot.data, "base64"))
    await evaluate("document.querySelector('.file-preview button[title=关闭]').click()")
    await evaluate("[...document.querySelectorAll('.transcript a')].find(link => link.textContent === '笔记').click()")
    await waitUntil(() => evaluate("document.querySelector('.preview-markdown img')?.naturalWidth === 1200"), "relative SVG in Markdown preview")
    const svgUrl = `${base}/api/file/bytes?path=${encodeURIComponent(join(workspace, imageName))}&inline=1`
    await send("Page.navigate", {url: svgUrl})
    await waitUntil(() => evaluate("document.documentElement.localName === 'svg'"), "direct SVG response")
    await delay(300)
    assert.equal(await evaluate("document.documentElement.getAttribute('data-script-ran')"), null, "SVG scripts must not execute even when opened directly")
    console.log("PASS: real API + browser SVG/PNG chat display, link and directory previews, exact original download, nested Markdown images, SVG script isolation")
    console.log(`Screenshot: ${join(temporary, "image-preview.png")}`)
} finally {
    if (socket?.readyState === WebSocket.OPEN) {
        await send("Browser.close").catch(() => {})
        socket.close()
    }
    browser?.kill()
    fixture.stdin.end("\n")
    const killTimer = setTimeout(() => fixture.kill(), 5000)
    killTimer.unref()
    fixture.once("exit", () => clearTimeout(killTimer))
}
