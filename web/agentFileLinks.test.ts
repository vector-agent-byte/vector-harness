import assert from "node:assert/strict"
import {readFileSync} from "node:fs"
import {test} from "node:test"
import {resolveArtifactPath} from "./src/features/artifacts/paths.ts"

test("files produced by the agent resolve against the workspace root", () => {
    assert.equal(resolveArtifactPath("sample.md", "D:\\CODE_WORKSPACE\\demo"), "D:/CODE_WORKSPACE/demo/sample.md")
    assert.equal(resolveArtifactPath("hello-notes.md#intro", "/home/user/workspace"), "/home/user/workspace/hello-notes.md")
    assert.equal(resolveArtifactPath("auto-research/abc/rounds/01-baseline/code/train.py", "D:/workspace"),
        "D:/workspace/auto-research/abc/rounds/01-baseline/code/train.py")
    assert.equal(resolveArtifactPath("D:\\workspace\\report.md", "D:/workspace"), "D:/workspace/report.md")
    assert.throws(() => resolveArtifactPath("../outside.md", "D:/workspace"))
    assert.throws(() => resolveArtifactPath("D:/elsewhere/key.txt", "D:/workspace"))
})

test("assistant markdown opens produced files through the preview instead of navigating", () => {
    const markdown = readFileSync(new URL("./src/components.tsx", import.meta.url), "utf8")
    assert.match(markdown, /isLocalArtifactLink/)
    assert.match(markdown, /event\.preventDefault\(\)/)
    assert.match(markdown, /onOpenFile\?\./)

    const conversation = readFileSync(new URL("./src/features/agent/AgentConversation.tsx", import.meta.url), "utf8")
    assert.match(conversation, /onOpenFile=\{onOpenFile\}/)

    const workspace = readFileSync(new URL("./src/features/agent/AgentWorkspace.tsx", import.meta.url), "utf8")
    assert.match(workspace, /openPreviewLink/)

    const files = readFileSync(new URL("./src/features/agent/useAgentFiles.ts", import.meta.url), "utf8")
    assert.match(files, /resolveArtifactPath\(href, workdirRef\.current, sourcePath\)/)
})
