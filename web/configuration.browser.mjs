import assert from "node:assert/strict"
import {readFile, writeFile} from "node:fs/promises"
import {tmpdir} from "node:os"
import {join} from "node:path"

export async function configurationSmoke({click, fill, get, waitFor, evaluate, send, reload}) {
  const interception = await send("Page.addScriptToEvaluateOnNewDocument", {source: `(() => {
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      if (String(input) === '/api/configuration' && window.failConfigLoad) {
        return Promise.resolve(new Response(JSON.stringify({message: '测试读取失败，请重试'}), {status: 500}));
      }
      if (String(input) === '/api/configuration' && window.holdConfigSave) {
        return new Promise(resolve => { window.releaseConfigSave = () => resolve(new Response(JSON.stringify({message: '测试保存失败，请重试'}), {status: 500})); });
      }
      if (String(input) === '/api/configuration' && window.delayConfigLoad) {
        return new Promise(resolve => setTimeout(() => resolve(originalFetch(input, init)), 600));
      }
      return originalFetch(input, init);
    };
  })()`})
  await reload()
  await evaluate("window.failConfigLoad = true")
  await click(".activity-configuration")
  await waitFor("document.querySelector('.configuration-error')?.textContent.includes('测试读取失败')")
  await evaluate("window.failConfigLoad = false")
  await click(".configuration-error button", "重新加载")
  await waitFor("document.querySelector('#config-model')?.value === 'browser-model'")
  assert.equal(await evaluate("document.querySelector('#config-api-key').type"), "password")
  await click(".configuration-secret button", "显示")
  assert.equal(await evaluate("document.querySelector('#config-api-key').type"), "text")
  await click(".configuration-secret button", "隐藏")

  await fill("#config-model", "unsaved-model")
  await evaluate("window.originalConfigConfirm = window.confirm; window.confirm = () => false")
  await click(".activity-logo")
  assert.equal(await evaluate("!!document.querySelector('.configuration-page')"), true)
  await evaluate("window.confirm = window.originalConfigConfirm")
  await click(".configuration-actions button", "撤销修改")
  assert.equal(await evaluate("document.querySelector('#config-model').value"), "browser-model")
  await fill("#config-api-key", "")
  await fill("#config-model", "")
  await click(".configuration-save")
  await waitFor("document.querySelector('#config-model')?.getAttribute('aria-invalid') === 'true'")
  assert.equal(await evaluate("document.activeElement?.id"), "config-api-key")
  await fill("#config-api-key", "browser-updated-key")
  await waitFor("document.querySelector('#config-api-key')?.getAttribute('aria-invalid') === 'false'")
  assert.equal(await evaluate("document.activeElement?.id"), "config-api-key", "Correcting one invalid field must not steal focus to another field")

  const initial = await get("/api/configuration")
  const workdir = join(initial.workdir, "data")
  await fill("#config-api-key", "browser-updated-key")
  await fill("#config-base_url", "https://updated.example/v1")
  await fill("#config-model", "browser-updated-model")
  assert.equal(await evaluate("!!document.querySelector('#config-workdir')"), false, "Runtime fields live on their own tab")
  await click(".configuration-tab", "备用模型")
  await waitFor("!!document.querySelector('#config-fallback_model')")
  assert.equal(await evaluate("document.querySelector('#config-fallback-api-key').type"), "password")
  await fill("#config-fallback-api-key", "browser-fallback-key")
  await fill("#config-fallback_base_url", "https://fallback.example/v1")
  await fill("#config-fallback_model", "browser-fallback-model")
  await click(".configuration-tab", "运行设置")
  await fill("#config-workdir", workdir)
  await click("#config-log")
  assert.equal(await evaluate("document.querySelector('#config-visibility-agent').checked"), true)
  await click("#config-visibility-deepresearch")
  await click(".configuration-tab", "模型连接")
  await evaluate("window.holdConfigSave = true")
  await click(".configuration-save")
  await waitFor("document.querySelector('.configuration-save')?.disabled === true")
  assert.equal(await evaluate("document.querySelector('.configuration-card').disabled"), true)
  await click(".activity-logo")
  assert.equal(await evaluate("!!document.querySelector('.configuration-page')"), true)
  await evaluate("window.releaseConfigSave()")
  await waitFor("document.querySelector('.configuration-error')?.textContent.includes('测试保存失败')")
  assert.equal(await evaluate("document.querySelector('#config-model').value"), "browser-updated-model")
  assert.equal((await get("/api/configuration")).model, "browser-model")
  await evaluate("window.holdConfigSave = false")
  await click(".configuration-save")
  await waitFor("document.querySelector('.configuration-success')?.textContent.includes('已保存并生效')")
  const saved = await get("/api/configuration")
  assert.equal(saved.api_key, "browser-updated-key")
  assert.equal(saved.model, "browser-updated-model")
  assert.equal(saved.base_url, "https://updated.example/v1")
  assert.equal(saved.workdir, workdir)
  assert.equal(saved.log_llm_messages, true)
  assert.equal(saved.fallback_api_key, "browser-fallback-key")
  assert.equal(saved.fallback_base_url, "https://fallback.example/v1")
  assert.equal(saved.fallback_model, "browser-fallback-model")
  assert.equal(saved.visibility_agent, true)
  assert.equal(saved.visibility_deepresearch, false)
  assert.equal((await get("/api/sessions")).model, saved.model)
  const text = await readFile(saved.config_path, "utf8")
  assert.ok(text.includes("# Browser fixture configuration"))
  assert.ok(text.includes("[custom]") && text.includes("keep = true"))
  assert.ok(text.includes("[fallback]") && text.includes("browser-fallback-model"))
  assert.ok(text.includes("[visibility]") && text.includes("deepresearch = false"))
  assert.equal(await evaluate("JSON.stringify({...localStorage, ...sessionStorage}).includes('browser-updated-key')"), false)
  const flashCheck = await send("Page.addScriptToEvaluateOnNewDocument", {source: `(() => {
    window.__hiddenEntryShown = false;
    window.delayConfigLoad = true;
    const check = () => {
      if (document.querySelector('.activity-item[aria-label="深度研究"]')) window.__hiddenEntryShown = true;
    };
    new MutationObserver(check).observe(document, {subtree: true, childList: true});
    let frames = 0;
    const loop = () => { check(); if (++frames < 240) requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  })()`})
  await reload()
  await waitFor("document.querySelector('#config-model')?.value === 'browser-updated-model'")
  await new Promise(resolve => setTimeout(resolve, 700))
  assert.equal(await evaluate("window.__hiddenEntryShown"), false, "Hidden entry must never flash while visibility loads")
  await send("Page.removeScriptToEvaluateOnNewDocument", {identifier: flashCheck.identifier})
  await click(".configuration-tab", "运行设置")
  await click("#config-visibility-deepresearch")
  await waitFor("document.querySelector('.configuration-actions > span')?.textContent.includes('有未保存的修改')")
  await click(".configuration-save")
  await waitFor("document.querySelector('.configuration-success')?.textContent.includes('已保存并生效')")
  assert.equal((await get("/api/configuration")).visibility_deepresearch, true)
  await click(".activity-logo")
  await waitFor(`document.body.innerText.includes(${JSON.stringify(workdir)})`)
  await click(".activity-configuration")
  await waitFor("document.querySelector('#config-model')?.value === 'browser-updated-model'")
  await send("Page.removeScriptToEvaluateOnNewDocument", {identifier: interception.identifier})
  await reload()
  await waitFor("document.querySelector('#config-model')?.value === 'browser-updated-model'")
  assert.equal(await evaluate("document.querySelector('#config-api-key').type"), "password")
  await click(".configuration-tab", "备用模型")
  await waitFor("document.querySelector('#config-fallback_model')?.value === 'browser-fallback-model'")
  assert.equal(await evaluate("document.querySelector('#config-fallback-api-key').type"), "password")
  for (const width of [390, 900, 1440]) {
    await send("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: false})
    assert.equal(await evaluate("document.querySelector('.configuration-page').scrollWidth <= document.querySelector('.configuration-page').clientWidth"), true)
    assert.equal(await evaluate("document.querySelector('.activity-configuration').getBoundingClientRect().bottom <= innerHeight"), true)
  }
  for (const [index, [label, ready]] of [
    ["技能管理", "document.querySelector('.tool-page h1')?.textContent === '技能管理'"],
    ["文件管理", "!!document.querySelector('.agent-dock-files')"],
    ["交互终端", "document.querySelector('.agent-terminal-status')?.textContent === '已连接'"],
  ].entries()) {
    await click('.activity-tool[aria-label="工具"]')
    await waitFor("!!document.querySelector('.activity-tools-menu')")
    await click(".activity-tools-menu-item", label)
    await waitFor(ready)
    assert.equal(await evaluate("!!document.querySelector('.activity-tools-menu')"), false, "Tool menu must close after picking an entry")
    assert.equal(await evaluate("document.querySelector('.activity-tool[aria-label=\"工具\"]').classList.contains('is-active')"), true)
    const shot = await send("Page.captureScreenshot", {format: "png"})
    const shotPath = join(tmpdir(), `vector-tool-${index}.png`)
    await writeFile(shotPath, Buffer.from(shot.data, "base64"))
    console.log(`PASS tool entry: ${label}; ${shotPath}`)
  }
  await click('.activity-tool[aria-label="工具"]')
  await waitFor("!!document.querySelector('.activity-tools-menu')")
  await evaluate("document.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
  await waitFor("!document.querySelector('.activity-tools-menu')")
  await click(".activity-configuration")
  await waitFor("document.querySelector('#config-model')?.value === 'browser-updated-model'")
  await click(".configuration-tab", "个性化")
  await waitFor("!!document.querySelector('#config-brand-name')")
  assert.equal(await evaluate("document.querySelector('#config-brand-name').value"), "Vector Harness")
  await fill("#config-brand-name", "  ")
  await click(".configuration-save")
  await waitFor("document.querySelector('#config-brand-name')?.getAttribute('aria-invalid') === 'true'")
  assert.equal(await evaluate("document.querySelector('.configuration-tab.is-active').textContent"), "个性化")
  await fill("#config-brand-name", "North Star")
  await fill("#config-home-title", "今天，\n先把一件事做完。")
  await fill("#config-home-intro", "把想法交给工作区。\n让任务自己往前走。")
  await waitFor("document.querySelector('#config-brand-name')?.getAttribute('aria-invalid') === 'false'")
  await click(".configuration-save")
  await waitFor("document.querySelector('.configuration-success')?.textContent.includes('已保存并生效')")
  const personalized = await get("/api/configuration")
  assert.equal(personalized.brand_name, "North Star")
  assert.equal(personalized.home_title, "今天，\n先把一件事做完。")
  assert.equal(await evaluate("document.title"), "North Star")
  await click(".activity-logo")
  await waitFor("document.querySelector('.home-topbar strong')?.textContent === 'North Star'")
  assert.equal(await evaluate("document.querySelector('#home-title').innerText"), "今天，\n先把一件事做完。")
  assert.equal(await evaluate("document.querySelector('.home-intro').innerText"), "把想法交给工作区。\n让任务自己往前走。")
  const homeShot = await send("Page.captureScreenshot", {format: "png"})
  const homeShotPath = join(tmpdir(), "vector-home-personalized.png")
  await writeFile(homeShotPath, Buffer.from(homeShot.data, "base64"))
  console.log(`PASS personalization: brand, hero, document.title; ${homeShotPath}`)
  await click(".activity-configuration")
  await waitFor("document.querySelector('#config-model')?.value === 'browser-updated-model'")
  await click(".configuration-tab", "个性化")
  await waitFor("document.querySelector('#config-brand-name')?.value === 'North Star'")
  const screenshot = await send("Page.captureScreenshot", {format: "png"})
  const screenshotPath = join(tmpdir(), "vector-configuration.png")
  await writeFile(screenshotPath, Buffer.from(screenshot.data, "base64"))
  console.log(`PASS configuration: visual form, validation, retry, save, live model/workdir, persistence, responsive layout; ${screenshotPath}`)
}
