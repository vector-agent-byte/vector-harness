import assert from "node:assert/strict"

export async function taskHistorySmoke({navigate, click, get, waitFor, evaluate, send, reload}) {
  const injection = await send("Page.addScriptToEvaluateOnNewDocument", {source: String.raw`
    window.historyDeleteRequests = [];
    const historyFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const path = String(args[0]);
      if (args[1]?.method === 'DELETE' && /\/api\/(deepresearch|autoresearch)\/tasks\//.test(path)) {
        window.historyDeleteRequests.push(path);
        if (window.failHistoryDelete) return new Response(JSON.stringify({message: 'History delete rejected'}), {status: 409, headers: {'Content-Type': 'application/json'}});
      }
      const response = await historyFetch(...args);
      if (window.historyRunningId && /\/api\/(deepresearch|autoresearch)\/tasks$/.test(path) && (!args[1]?.method || args[1].method === 'GET')) {
        const body = await response.clone().json();
        body.tasks = body.tasks.map(task => task.id === window.historyRunningId ? {...task, status: 'running'} : task);
        body.running_id = window.historyRunningId;
        return new Response(JSON.stringify(body), {status: 200, headers: {'Content-Type': 'application/json'}});
      }
      if (window.historyRunningId && /\/api\/(deepresearch|autoresearch)\/tasks\//.test(path) && (!args[1]?.method || args[1].method === 'GET') && response.ok) {
        const body = await response.clone().json();
        if (body.task?.id === window.historyRunningId) body.task.status = 'running';
        return new Response(JSON.stringify(body), {status: 200, headers: {'Content-Type': 'application/json'}});
      }
      return response;
    };
  `})
  await reload()
  for (const [kind, view, selector, activeClass, form] of [
    ["deepresearch", "深度研究", ".research-history-item", "is-open", ".research-form"],
    ["autoresearch", "自进化建模", ".model-history-item", "is-active", ".model-create-scroll"],
  ]) {
    const source = (await get(`/api/${kind}/tasks`)).tasks.find(task => task.status === "completed")
    assert.ok(source, `${kind} completed fixture`)
    const sourceName = kind === "deepresearch" ? source.topic : source.config.name
    const targetName = `Context menu ${kind}`
    const body = kind === "deepresearch" ? {topic: targetName, engine: "standard"} : {config: {...source.config, name: targetName}}
    const target = await evaluate(`fetch('/api/${kind}/tasks', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: ${JSON.stringify(JSON.stringify(body))}}).then(response => response.json())`)
    await navigate(view)
    await click(selector, sourceName)
    const targetExpression = `Array.from(document.querySelectorAll(${JSON.stringify(selector)})).find(element => element.textContent.includes(${JSON.stringify(targetName)}))`
    const activeExpression = `document.querySelector(${JSON.stringify(`${selector}.${activeClass}`)})?.textContent.includes(${JSON.stringify(sourceName)})`
    await waitFor(`!!(${targetExpression})`)
    const context = async (keyboard = false) => {
      await evaluate(`(() => {const target = ${targetExpression}; target.focus(); target.dispatchEvent(${keyboard
        ? "new KeyboardEvent('keydown', {key: 'F10', shiftKey: true, bubbles: true, cancelable: true})"
        : "new MouseEvent('contextmenu', {clientX: innerWidth - 2, clientY: innerHeight - 2, bubbles: true, cancelable: true})"});})()`)
      await waitFor("!!document.querySelector('.task-history-menu')")
    }
    await context()
    assert.equal(await evaluate(activeExpression), true, "right click must not select the target")
    assert.equal(await evaluate(`(() => {const rect = document.querySelector('.task-history-menu').getBoundingClientRect(); return rect.right <= innerWidth && rect.bottom <= innerHeight;})()`), true)
    await click(".task-history-menu button", "查看属性")
    await waitFor("document.querySelector('.task-history-dialog')?.open")
    assert.equal(await evaluate(`document.querySelector('.task-history-dialog').textContent.includes(${JSON.stringify(target.id)})`), true)
    assert.equal(await evaluate(`document.querySelector('.task-history-dialog').textContent.includes(${JSON.stringify(targetName)})`), true)
    await click(".task-history-dialog button", "关闭")
    assert.equal(await evaluate(`document.activeElement === (${targetExpression})`), true, "dialog returns focus to clicked instance")
    await context(true)
    await evaluate("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    await waitFor("!document.querySelector('.task-history-menu')")
    await context()
    await evaluate("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
    await waitFor("!document.querySelector('.task-history-menu')")
    await context()
    await click(".task-history-menu button", "删除")
    await click(".task-history-dialog button", "取消")
    assert.equal((await get(`/api/${kind}/tasks`)).tasks.some(task => task.id === target.id), true)
    assert.equal(await evaluate(activeExpression), true)
    await evaluate("window.failHistoryDelete = true")
    await context()
    await click(".task-history-menu button", "删除")
    await click(".task-history-dialog button", "确认删除")
    await waitFor("!!document.querySelector('.task-history-dialog [role=alert]')")
    assert.equal((await get(`/api/${kind}/tasks`)).tasks.some(task => task.id === target.id), true)
    assert.equal(await evaluate(activeExpression), true)
    await evaluate("window.failHistoryDelete = false")
    await click(".task-history-dialog button", "确认删除")
    await waitFor(`!(${targetExpression}) && !document.querySelector('.task-history-dialog')`)
    assert.equal(await evaluate(activeExpression), true, "deleting another instance must preserve current selection")
    assert.equal(await evaluate("document.body.innerText.includes('History delete rejected')"), false, "successful retry clears deletion error")
    assert.equal((await get(`/api/${kind}/tasks`)).tasks.some(task => task.id === target.id), false)

    await evaluate(`window.historyRunningId = ${JSON.stringify(source.id)}; window.dispatchEvent(new Event('focus'))`)
    await waitFor(`document.querySelector(${JSON.stringify(selector)}) && ${kind === "deepresearch" ? "Array.from(document.querySelectorAll('.research-history-item')).some(item => item.textContent.includes('进行中'))" : "!!document.querySelector('.model-status-dot.running')"}`)
    await evaluate(`document.querySelector(${JSON.stringify(`${selector}.${activeClass}`)}).dispatchEvent(new MouseEvent('contextmenu', {clientX: 200, clientY: 200, bubbles: true, cancelable: true}))`)
    await waitFor("!!document.querySelector('.task-history-menu')")
    assert.equal(await evaluate("Array.from(document.querySelectorAll('.task-history-menu button')).find(button => button.textContent === '删除').disabled"), true)
    await click(".task-history-menu button", "查看属性")
    await click(".task-history-dialog button", "关闭")
    await evaluate("window.historyRunningId = null; window.dispatchEvent(new Event('focus'))")
    await waitFor(kind === "deepresearch" ? "!document.querySelector('.research-history-status.running')" : "!document.querySelector('.model-status-dot.running')")
    await evaluate(`document.querySelector(${JSON.stringify(`${selector}.${activeClass}`)}).dispatchEvent(new MouseEvent('contextmenu', {clientX: 200, clientY: 200, bubbles: true, cancelable: true}))`)
    await click(".task-history-menu button", "删除")
    await click(".task-history-dialog button", "确认删除")
    await waitFor(`!document.querySelector(${JSON.stringify(`${selector}.${activeClass}`)}) && !document.querySelector('.task-history-dialog')`)
    assert.equal((await get(`/api/${kind}/tasks`)).tasks.some(task => task.id === source.id), false)
    await waitFor(`!!document.querySelector(${JSON.stringify(form)})`)
    await reload()
    await navigate(view)
    assert.equal(await evaluate(`Array.from(document.querySelectorAll(${JSON.stringify(selector)})).some(element => element.textContent.includes(${JSON.stringify(targetName)}))`), false)
    console.log(`PASS ${kind} history: target properties, keyboard, viewport clamping, cancel, failed delete, inactive/active deletion, busy guard and persistence`)
  }
  await send("Page.removeScriptToEvaluateOnNewDocument", {identifier: injection.identifier})
  await reload()
}
