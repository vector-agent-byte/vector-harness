import assert from "node:assert/strict"
import {mkdir, writeFile} from "node:fs/promises"
import {join} from "node:path"

export async function researchArtifactsSmoke({navigate, click, waitFor, evaluate}, {workspace, taskId}) {
    const root = join(workspace, "deep-research", taskId)
    await mkdir(join(root, "notes"), {recursive: true})
    await mkdir(join(root, "reports"), {recursive: true})
    await writeFile(join(root, "notes", "01-plan.md"), "# 研究笔记\n\n证据整理完成。\n", "utf8")
    await writeFile(join(root, "reports", "report.md"), "# 最终报告\n\n结论稳定。\n", "utf8")

    await navigate("深度研究")
    await click(".research-history-item", "Browser research smoke")
    await click("#research-artifacts-tab")
    await waitFor("document.querySelector('#research-artifacts-panel')?.hidden === false")
    await click("#research-artifacts-panel .artifact-button", "刷新")
    await waitFor("Array.from(document.querySelectorAll('#research-artifacts-panel .artifact-name')).some(node => node.textContent === 'notes')")
    const names = await evaluate("Array.from(document.querySelectorAll('#research-artifacts-panel .artifact-name')).map(node => node.textContent)")
    assert.ok(names.includes("notes") && names.includes("reports"), `Artifact tree: ${JSON.stringify(names)}`)

    await click("#research-artifacts-panel .artifact-toggle", "01-plan.md")
    await waitFor("document.querySelector('#research-artifacts-panel .artifact-markdown')?.textContent.includes('证据整理完成')")
    const links = await evaluate(`(() => {
        const panel = document.querySelector('#research-artifacts-panel');
        return {
            file: Array.from(panel.querySelectorAll('.artifact-row')).find(row => row.textContent.includes('report.md')).querySelector('a.artifact-download').getAttribute('href'),
            directory: Array.from(panel.querySelectorAll('.artifact-row')).find(row => row.textContent.includes('notes') && !row.textContent.includes('01-plan')).querySelector('a.artifact-download').getAttribute('href'),
            all: panel.querySelector('a.artifact-button.is-primary').getAttribute('href'),
        };
    })()`)
    assert.match(links.file, /^\/api\/file\/bytes\?path=/)
    assert.match(links.directory, new RegExp(`^/api/deepresearch/tasks/${taskId}/artifacts/zip\\?path=`))
    assert.equal(links.all, `/api/deepresearch/tasks/${taskId}/artifacts/zip`)
    await evaluate("document.querySelector('#research-process-tab').click()")
    await waitFor("document.querySelector('#research-process-panel')?.hidden === false")
    console.log("PASS research artifacts: per-task tree, file preview and download links")
}

export async function modelingArtifactsSmoke({click, waitFor, evaluate}, {workspace, taskId}) {
    const root = join(workspace, "auto-research", taskId)
    await mkdir(join(root, "rounds", "01-baseline", "code"), {recursive: true})
    await writeFile(join(root, "rounds", "01-baseline", "code", "train.py"), "print('baseline')\n", "utf8")
    await writeFile(join(root, "rounds", "01-baseline", "metrics.json"), '{"score": 0.89}\n', "utf8")

    await click(".model-tabs button", "任务产物")
    await waitFor("Array.from(document.querySelectorAll('.artifact-name')).some(node => node.textContent === 'rounds')")
    await click(".artifact-toggle", "train.py")
    await waitFor("document.querySelector('.artifact-code')?.textContent.includes(\"print('baseline')\")")
    const links = await evaluate(`(() => {
        const rows = Array.from(document.querySelectorAll('.artifact-row'));
        return {
            file: rows.find(row => row.textContent.includes('metrics.json')).querySelector('a.artifact-download').getAttribute('href'),
            directory: rows.find(row => row.textContent.includes('rounds')).querySelector('a.artifact-download').getAttribute('href'),
        };
    })()`)
    assert.match(links.file, /^\/api\/file\/bytes\?path=/)
    assert.match(links.directory, new RegExp(`^/api/autoresearch/tasks/${taskId}/artifacts/zip\\?path=`))
    await click(".model-tabs button", "实验详情")
    console.log("PASS modeling artifacts: per-round code and metrics tree with preview and download links")
}
