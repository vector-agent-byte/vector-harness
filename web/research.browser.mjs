import assert from "node:assert/strict"
import {writeFile} from "node:fs/promises"
import {tmpdir} from "node:os"
import {join} from "node:path"

export async function researchActivitySmoke({navigate, click, fill, get, waitUntil, waitFor, evaluate, send, reload, delay, apiFailures}) {
  await navigate("深度研究")
  await click(".research-new-task")
  await fill(".research-topic-input", "Browser activity smoke")
  await click(".research-form button[type='submit']")
  const task = await waitUntil(async () => (await get("/api/deepresearch/tasks")).tasks.find(task => task.topic === "Browser activity smoke"), "activity task")
  const path = `/api/deepresearch/tasks/${task.id}`
  await waitUntil(async () => (await get(path)).runtime?.units.some(unit => unit.active_tools.some(tool => tool.tool_call_id === "browser-shell-1")), "child long tool starts")
  const before = await get(path)
  assert.equal(before.task.report, "", "planning text alongside delegation is not a final report")
  await waitFor("document.querySelector('#research-report-tab')?.disabled === true")
  assert.equal(await evaluate("!!document.querySelector('.research-report-ready')"), false)
  assert.equal(await evaluate("document.querySelector('#research-report-tab').textContent.includes('研究中')"), true)
  await waitFor("document.querySelector('.research-activity')?.textContent.includes('shell')")
  await waitFor("document.querySelector('.research-task-instruction')?.open === true")
  assert.equal(await evaluate("document.querySelector('.research-tool-history, .research-queries-toggle, .research-detail-queries, .research-detail-desc')"), null)
  await click(".research-task-instruction summary")
  assert.equal(await evaluate("document.querySelector('.research-task-instruction').open"), false)
  await click(".research-task-instruction summary")
  assert.equal(await evaluate("document.querySelector('.research-task-instruction').open"), true)
  await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 600, deviceScaleFactor: 1, mobile: false})
  await click(".research-heading-log", "阶段记录")
  await waitFor("document.querySelector('.research-live-log')?.textContent.includes('exit_code=1')")
  assert.equal(await evaluate("document.querySelector('.research-log-close') === document.activeElement"), true)
  const screenshot = await send("Page.captureScreenshot", {format: "png"})
  const screenshotPath = join(tmpdir(), "vector-research-activity.png")
  await writeFile(screenshotPath, Buffer.from(screenshot.data, "base64"))
  console.log(`Research screenshot: ${screenshotPath}`)
  await evaluate("document.querySelector('.research-log-body').scrollTop = 0")
  await waitFor("document.querySelector('.research-log-controls button').getAttribute('aria-pressed') === 'false'")
  await delay(3200)
  assert.equal(await evaluate("document.querySelector('.research-log-body').scrollTop < 20"), true)
  await evaluate(`(() => { const select = document.querySelector('.research-log-controls select'); select.value = 'errors'; select.dispatchEvent(new Event('change', {bubbles:true})); })()`)
  await waitFor("document.querySelectorAll('.research-live-log .research-log-entry').length === 1")
  await send("Emulation.setDeviceMetricsOverride", {width: 430, height: 932, deviceScaleFactor: 1, mobile: false})
  assert.equal(await evaluate("document.querySelector('.research-live-log').getBoundingClientRect().width <= 430"), true)
  await send("Input.dispatchKeyEvent", {type: "keyDown", key: "Escape", code: "Escape"})
  await waitFor("!document.querySelector('.research-live-log')")
  assert.equal(await evaluate("document.activeElement.textContent.includes('阶段记录')"), true)
  await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false})
  await send("Page.addScriptToEvaluateOnNewDocument", {source: `(() => {
    const originalFetch = window.fetch;
    window.fetch = (...args) => {
      if (window.rejectStopOnce && String(args[0]).endsWith('/stop')) {
        window.rejectStopOnce = false;
        return Promise.resolve(Response.json({stopped:false}));
      }
      if (window.holdResearchDetailOnce && String(args[0]).includes('/api/deepresearch/tasks/') && !args[1]?.method) {
        window.holdResearchDetailOnce = false;
        return originalFetch(...args).then(response => new Promise(resolve => {window.releaseResearchDetail = () => resolve(response)}));
      }
      return originalFetch(...args);
    };
  })()`})
  await reload()
  await navigate("深度研究")
  await click(".research-history-item", "Browser activity smoke")
  await waitFor("document.querySelector('.research-activity')?.textContent.includes('shell')")
  assert.equal((await get(path)).messages.length, before.messages.length)
  await evaluate("window.realDateNow = Date.now; Date.now = () => window.realDateNow() + 95000")
  await waitFor("document.querySelector('.research-activity.is-quiet') !== null")
  assert.equal((await get(path)).task.status, "running")
  await evaluate("Date.now = window.realDateNow")
  const failuresBefore = apiFailures.length
  await send("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1})
  await waitFor("document.querySelector('.research-activity')?.textContent.includes('连接异常')")
  await send("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1})
  await waitFor("document.querySelector('.research-activity') && !document.querySelector('.research-activity').textContent.includes('连接异常')")
  apiFailures.splice(failuresBefore)
  await evaluate("window.rejectStopOnce = true")
  await click(".research-heading-actions button", "停止研究")
  await waitFor("document.querySelector('.research-error')?.textContent.includes('未被接受')")
  await waitFor("Array.from(document.querySelectorAll('.research-heading-actions button')).some(button => button.textContent === '停止研究' && !button.disabled)")
  await evaluate("window.holdResearchDetailOnce = true")
  await click(".research-activity button", "刷新状态")
  await waitFor("typeof window.releaseResearchDetail === 'function'")
  await click(".research-heading-actions button", "停止研究")
  await waitUntil(async () => (await get(path)).task.status === "stopped", "stopped server task")
  await waitFor("Array.from(document.querySelectorAll('.research-heading-actions button')).some(button => button.textContent === '继续研究' && !button.disabled)")
  const stopped = await get(path)
  assert.equal(stopped.runtime.worker_active, false)
  assert.equal(stopped.runtime.units.every(unit => unit.active_tools.length === 0), true)
  await click(".research-heading-actions button", "继续研究")
  await waitUntil(async () => (await get(path)).task.status === "completed", "continuation completes")
  await waitFor("document.querySelector('.research-app')?.textContent.includes('Browser activity resumed')")
  const resumed = await get(path)
  await evaluate("window.releaseResearchDetail()")
  await delay(500)
  assert.equal(await evaluate("document.querySelector('.research-status-label')?.textContent"), "研究完成")
  assert.notEqual(resumed.runtime.run_id, stopped.runtime.run_id)
  assert.equal((await get("/api/deepresearch/tasks")).tasks.filter(item => item.id === task.id).length, 1)
  console.log("PASS research activity: child tools, stable parent count, filtering, follow, keyboard, narrow drawer, reload, silence, offline recovery, stop rejection/retry, continuation and stale response isolation")
}
