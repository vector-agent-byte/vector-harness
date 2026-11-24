import assert from "node:assert/strict"
import {test} from "node:test"
import {isLocalArtifactLink, resolveArtifactPath} from "./src/features/deepresearch/artifacts.ts"

test("local deliverables are distinct from external URLs and page anchors", () => {
    for (const link of ["research/notes/a.md", "../evidence/log.json", "D:\\workspace\\notes.md", "file:///D:/workspace/notes.md"]) assert.equal(isLocalArtifactLink(link), true, link)
    for (const link of ["", "#sources", "https://example.com", "http://example.com", "//example.com/doc", "mailto:a@example.com", "javascript:alert(1)", "data:text/html,hello"]) assert.equal(isLocalArtifactLink(link), false, link)
})

test("root summaries resolve from workdir, not the browser URL", () => {
    assert.equal(resolveArtifactPath("research/notes/01-data-analysis.md", "D:\\workspace"), "D:/workspace/research/notes/01-data-analysis.md")
    assert.equal(resolveArtifactPath("research/%E7%AC%94%E8%AE%B0%20%231.md#section", "/home/workspace"), "/home/workspace/research/笔记 #1.md")
    assert.equal(resolveArtifactPath("file:///D:/workspace/notes.md", "D:/workspace"), "D:/workspace/notes.md")
})

test("links within a preview resolve relative to that document", () => {
    assert.equal(resolveArtifactPath("../evidence/log.md", "D:/workspace", "D:/workspace/research/notes/a.md"), "D:/workspace/research/evidence/log.md")
    assert.equal(resolveArtifactPath("research/notes/b.md", "D:/workspace", "D:/workspace/research/notes/a.md"), "D:/workspace/research/notes/b.md")
})

test("artifact previews reject paths outside the workspace and malformed links", () => {
    for (const link of ["../secret.txt", "%2e%2e/secret.txt", "D:/elsewhere/key.txt", "file:///D:/elsewhere/key.txt", "research/%00.md", "%zz", "https://example.com"]) {
        assert.throws(() => resolveArtifactPath(link, "D:/workspace"), undefined, link)
    }
    assert.throws(() => resolveArtifactPath("../../secret.txt", "/home/workspace", "/home/workspace/research/a.md"))
})
