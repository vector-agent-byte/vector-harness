import assert from "node:assert/strict"
import {writeFile} from "node:fs/promises"
import {tmpdir} from "node:os"
import {join} from "node:path"

export async function researchReportSmoke({navigate, click, waitFor, evaluate, send, reload}, taskId) {
    const report = "# 研究结论与建议\n\n" + Array.from({length: 36}, (_, index) => `## ${index + 1}. 研究发现\n\n这是用于验证阅读布局的长报告。保留正文、来源和结论的层级，让最终成果更容易查看。\n\n- 证据与分析\n- 实践建议\n`).join("\n")
    const injection = await send("Page.addScriptToEvaluateOnNewDocument", {source: `
        window.reportOverride = ${JSON.stringify(report)};
        const reportFetch = window.fetch.bind(window);
        window.fetch = async (...args) => {
            const path = String(args[0]);
            const reportRequest = path.includes('/api/deepresearch/tasks') && (!args[1]?.method || args[1].method === 'GET');
            if (reportRequest && window.reportReadFailure) throw new Error('Report sync test');
            const response = await reportFetch(...args);
            if (!reportRequest || !response.ok) return response;
            const body = await response.clone().json();
            const override = task => task.id === ${JSON.stringify(taskId)} ? {...task, report: window.reportOverride,
                rounds: window.reportRounds ?? [],
                tasks: Array.from({length: 5}, (_, index) => ({id: 'report-layout-task-' + index, index,
                    title: window.longTaskTitles && index === 0 ? '数据分析、建模与产品形态的深入研究'.repeat(20) : '研究子任务 ' + (index + 1),
                    description: 'Evidence selection retention · 分析数据处理、建模与产品应用，保留证据和来源。'.repeat(4), status: 'completed'})),
                details: Object.fromEntries(Array.from({length: 5}, (_, index) => ['report-layout-task-' + index,
                    {queries: [], notePath: null, sources: [], summary: window.reportOverride}]))} : task;
            const overrideStatus = task => task.id === ${JSON.stringify(taskId)} && window.reportStatusOverride
                ? {...task, status: window.reportStatusOverride} : task;
            if (body.task) body.task = overrideStatus(override(body.task));
            if (body.tasks) body.tasks = body.tasks.map(overrideStatus);
            return Response.json(body, {status: response.status});
        };
    `})
    await reload()
    await navigate("深度研究")
    await click(".research-history-item", "Browser research smoke")
    await waitFor("document.querySelector('#research-report-tab')?.getAttribute('aria-selected') === 'true'")
    assert.equal(await evaluate("document.querySelector('#research-process-panel').hidden"), true)
    assert.equal(await evaluate("document.querySelector('.research-activity').getClientRects().length > 0"), true, "report reading keeps the run summary in the header")
    assert.equal(await evaluate("!!document.querySelector('details.research-report')"), false)
    await waitFor("document.querySelector('.research-report-reader')?.textContent.includes('36. 研究发现')")
    await click("#research-process-tab")
    await click(".research-task-card")
    const selected = await evaluate("document.querySelector('.research-task-card.is-selected')?.textContent")
    assert.ok(selected)
    await click(".research-report-ready button")
    await waitFor("document.querySelector('#research-report-tab').getAttribute('aria-selected') === 'true'")
    await evaluate("document.querySelector('.research-report-reader').scrollTop = 500")
    const scroll = await evaluate("document.querySelector('.research-report-reader').scrollTop")
    await click("#research-process-tab")
    assert.equal(await evaluate("document.querySelector('.research-task-card.is-selected')?.textContent"), selected)
    await click("#research-report-tab")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').scrollTop"), scroll)
    await evaluate("document.querySelector('#research-report-tab').focus()")
    await send("Input.dispatchKeyEvent", {type: "keyDown", key: "ArrowRight", code: "ArrowRight"})
    await waitFor("document.querySelector('#research-artifacts-tab').getAttribute('aria-selected') === 'true'")
    assert.equal(await evaluate("document.activeElement.id"), "research-artifacts-tab")
    await send("Input.dispatchKeyEvent", {type: "keyDown", key: "Home", code: "Home"})
    await waitFor("document.querySelector('#research-process-tab').getAttribute('aria-selected') === 'true'")
    assert.equal(await evaluate("document.activeElement.id"), "research-process-tab")
    await send("Input.dispatchKeyEvent", {type: "keyDown", key: "End", code: "End"})
    await waitFor("document.querySelector('#research-logs-tab').getAttribute('aria-selected') === 'true'")
    assert.equal(await evaluate("document.activeElement.id"), "research-logs-tab")
    assert.equal(await evaluate("document.querySelector('#research-logs-panel').hidden"), false)
    assert.equal(await evaluate("document.querySelector('#research-logs-panel').getAttribute('aria-labelledby')"), "research-logs-tab")
    assert.equal(await evaluate("document.querySelector('#research-report-panel').hidden"), true)
    await waitFor("document.querySelectorAll('#research-logs-panel .model-log-entry').length > 0")
    assert.equal(await evaluate("document.querySelector('#research-logs-panel .model-log-list').getAttribute('role')"), "log")
    assert.equal(await evaluate("document.querySelectorAll('#research-logs-panel .model-log-summary').length > 0"), true)
    await click("#research-report-tab")
    await waitFor("document.querySelector('#research-report-tab').getAttribute('aria-selected') === 'true'")

    await evaluate("window.reportReadFailure = true; window.dispatchEvent(new Event('focus'))")
    await waitFor("!!document.querySelector('.research-activity.is-offline')")
    assert.equal(await evaluate("document.querySelector('#research-report-tab').getAttribute('aria-selected')"), "true")
    await evaluate("window.reportReadFailure = false")
    await click(".research-summary-refresh")
    await waitFor("!document.querySelector('.research-activity.is-offline')")

    await evaluate("window.reportStatusOverride = 'running'; window.dispatchEvent(new Event('focus'))")
    await waitFor("document.querySelector('#research-report-tab').textContent.includes('更新中')")
    assert.equal(await evaluate("document.querySelector('#research-report-tab').disabled"), false, "a running follow-up keeps the report tab enabled")
    assert.equal(await evaluate("document.querySelector('#research-report-tab').getAttribute('aria-selected')"), "true")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').textContent.includes('36. 研究发现')"), true, "the earlier report stays readable while a follow-up runs")
    await click("#research-process-tab")
    await waitFor("!!document.querySelector('.research-report-ready')")
    assert.match(await evaluate("document.querySelector('.research-report-ready').textContent"), /正在更新研究报告/)
    await click(".research-report-ready button")
    await waitFor("document.querySelector('#research-report-tab').getAttribute('aria-selected') === 'true'")
    await evaluate("window.reportStatusOverride = 'completed'; window.dispatchEvent(new Event('focus'))")
    await waitFor("document.querySelector('#research-report-tab').textContent.includes('已生成')")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').textContent.includes('36. 研究发现')"), true)

    await evaluate("window.reportOverride = ''; window.dispatchEvent(new Event('focus'))")
    await waitFor("document.querySelector('#research-report-tab').disabled")
    assert.equal(await evaluate("document.querySelector('#research-process-tab').getAttribute('aria-selected')"), "true")
    await evaluate(`window.reportOverride = ${JSON.stringify(report)}; window.dispatchEvent(new Event('focus'))`)
    await waitFor("!!document.querySelector('.research-report-ready')")
    assert.equal(await evaluate("document.querySelector('#research-process-tab').getAttribute('aria-selected')"), "true", "new report must not hijack process")
    await click(".research-report-ready button")

    await evaluate(`window.reportRounds = [
        {index: 0, question: "", report: window.reportOverride, initial: true},
        {index: 1, question: "继续比较两个方案的落地成本", report: "# 第二轮报告\\n\\n比较结论与成本拆解", initial: false},
        {index: 2, question: "补充：给出实施路线图", report: "", initial: false}]; window.dispatchEvent(new Event('focus'))`)
    await waitFor("document.querySelectorAll('.research-report-version').length === 3")
    assert.equal(await evaluate("document.querySelector('.research-report-version.is-active')?.textContent"), "第 2 轮", "the latest report with content is selected by default")
    assert.equal(await evaluate("document.querySelector('.research-report-question')?.textContent.includes('继续比较两个方案的落地成本')"), true, "the question that produced this report stays visible")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').textContent.includes('比较结论与成本拆解')"), true)
    assert.equal(await evaluate("document.querySelectorAll('.research-report-version')[2].textContent.includes('未生成')"), true)
    await click(".research-report-version", "首轮报告")
    await waitFor("document.querySelector('.research-report-reader').textContent.includes('36. 研究发现')")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').textContent.includes('比较结论与成本拆解')"), false, "only the selected version is rendered")
    await click(".research-report-version", "第 3 轮")
    await waitFor("!!document.querySelector('.research-report-updating')")
    assert.equal(await evaluate("document.querySelector('.research-report-updating').textContent.includes('本轮研究没有生成报告')"), true)
    await click("#research-process-tab")
    await waitFor("document.querySelectorAll('.research-question-log li').length === 2")
    assert.equal(await evaluate("document.querySelector('.research-question-log').textContent.includes('补充：给出实施路线图')"), true, "follow-up questions stay listed after sending")
    await click(".research-question-report", "查看报告")
    await waitFor("document.querySelector('#research-report-tab').getAttribute('aria-selected') === 'true'")
    assert.equal(await evaluate("document.querySelector('.research-report-version.is-active')?.textContent"), "第 2 轮", "opening a question jumps to its report version")
    assert.equal(await evaluate("document.querySelector('.research-report-reader').textContent.includes('比较结论与成本拆解')"), true)
    await evaluate("window.reportRounds = null; window.dispatchEvent(new Event('focus'))")
    await waitFor("!document.querySelector('.research-report-version')")
    await waitFor("document.querySelector('.research-report-reader').textContent.includes('36. 研究发现')")

    for (const width of [1440, 900, 390]) {
        await send("Emulation.setDeviceMetricsOverride", {width, height: 1080, deviceScaleFactor: 1, mobile: false})
        if (width === 390) await click(".research-app .sidebar-collapse-button")
        const layout = await evaluate(`(() => {
            const reader = document.querySelector('.research-report-reader');
            const tabs = document.querySelector('.research-workspace-tabs');
            reader.scrollTop = reader.scrollHeight;
            return {height: reader.clientHeight, scroll: reader.scrollTop, overflow: document.documentElement.scrollWidth > innerWidth,
                overflowing: Array.from(document.querySelectorAll('.research-main *')).filter(element => element.getBoundingClientRect().right > innerWidth + 1).slice(0, 5).map(element => element.className),
                tabsVisible: tabs.getBoundingClientRect().bottom <= reader.getBoundingClientRect().top};
        })()`)
        assert.ok(layout.height > 300 && layout.scroll > 0 && layout.tabsVisible && !layout.overflow, `Report layout at ${width}px: ${JSON.stringify(layout)}`)
    }
    await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false})
    await click(".research-app .sidebar-collapse-button")
    await click("#research-process-tab")
    for (const width of [1440, 900, 390]) {
        await send("Emulation.setDeviceMetricsOverride", {width, height: width === 390 ? 844 : 1080, deviceScaleFactor: 1, mobile: false})
        if (width === 390) {
            await click(".research-app .sidebar-collapse-button")
            await evaluate("window.longTaskTitles = true; window.dispatchEvent(new Event('focus'))")
            await waitFor("Array.from(document.querySelectorAll('.research-task-card-title')).some(node => node.textContent.length > 100)")
        }
        const layout = await evaluate(`(() => {
            const detail = document.querySelector('.research-right');
            const summary = document.querySelector('.research-summary-body');
            const input = document.querySelector('.research-followup-input').getBoundingClientRect();
            const action = document.querySelector('.research-composer-actions').getBoundingClientRect();
            return {font: parseFloat(getComputedStyle(summary.querySelector('.md')).fontSize),
                maxHeight: getComputedStyle(summary).maxHeight, overflow: getComputedStyle(summary).overflowY,
                paddingBottom: parseFloat(getComputedStyle(detail).paddingBottom), height: detail.clientHeight,
                scrolls: detail.scrollHeight > detail.clientHeight, composer: action.top >= input.top && action.bottom <= input.bottom,
                pageOverflow: document.documentElement.scrollWidth > innerWidth,
                titleFont: parseFloat(getComputedStyle(document.querySelector('.research-heading-title')).fontSize),
                compact: document.querySelector('.research-activity').classList.contains('is-compact'),
                activityHeight: document.querySelector('.research-activity').clientHeight,
                pickerHeight: document.querySelector('.research-center').clientHeight};
        })()`)
        const workbench = await evaluate(`({heading: !!document.querySelector('.research-heading h1'),
            pickerWidth: document.querySelector('.research-center').getBoundingClientRect().width})`)
        assert.ok(workbench.heading, `Workspace heading at ${width}: ${JSON.stringify(workbench)}`)
        if (width === 1440) assert.ok(workbench.pickerWidth <= 480, `Task list bounded at 1440: ${JSON.stringify(workbench)}`)
        assert.ok(layout.font >= 15, `Readable body text at ${width}: ${JSON.stringify(layout)}`)
        if (width > 700) assert.ok(layout.titleFont >= 16, `Readable heading at ${width}: ${JSON.stringify(layout)}`)
        assert.ok(layout.maxHeight === 'none' && layout.overflow === 'visible' && layout.scrolls && layout.paddingBottom >= 48,
            `Single detail scroller with breathing room at ${width}: ${JSON.stringify(layout)}`)
        assert.ok(layout.composer && !layout.pageOverflow && layout.height > (width === 390 ? 120 : 180), `Workspace fits at ${width}: ${JSON.stringify(layout)}`)
        if (width <= 1100) assert.ok(layout.pickerHeight <= 180, `Bounded task picker at ${width}: ${JSON.stringify(layout)}`)
        assert.ok(layout.compact && layout.activityHeight < (width === 390 ? 160 : 100), `Compact ended activity at ${width}: ${JSON.stringify(layout)}`)
        if (width === 390) {
            const mobileScreenshot = await send("Page.captureScreenshot", {format: "png"})
            await writeFile(join(tmpdir(), "vector-research-workspace-mobile.png"), Buffer.from(mobileScreenshot.data, "base64"))
        }
    }
    await evaluate("window.longTaskTitles = false; window.dispatchEvent(new Event('focus'))")
    await waitFor("Array.from(document.querySelectorAll('.research-task-card-title')).every(node => node.textContent.length < 100)")
    await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false})
    await click(".research-app .sidebar-collapse-button")
    await evaluate("document.querySelector('.research-right').scrollTop = 0")
    const workspaceScreenshot = await send("Page.captureScreenshot", {format: "png"})
    await writeFile(join(tmpdir(), "vector-research-workspace.png"), Buffer.from(workspaceScreenshot.data, "base64"))
    await click("#research-report-tab")
    await evaluate("document.querySelector('.research-report-reader').scrollTop = 0")
    const screenshot = await send("Page.captureScreenshot", {format: "png"})
    await writeFile(join(tmpdir(), "vector-research-report.png"), Buffer.from(screenshot.data, "base64"))
    await send("Page.removeScriptToEvaluateOnNewDocument", {identifier: injection.identifier})
    await reload()
    await navigate("深度研究")
    await waitFor("document.querySelector('#research-report-tab')?.getAttribute('aria-selected') === 'true'")
    console.log("PASS research report: completed default, late arrival, no-report state, retained process/scroll, keyboard tabs, sync recovery and full-height responsive reading")
}
