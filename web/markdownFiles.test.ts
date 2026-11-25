import assert from "node:assert/strict"
import {after, before, test} from "node:test"
import {createElement} from "react"
import type {ComponentType} from "react"
import {renderToStaticMarkup} from "react-dom/server"
import {createServer} from "vite"
import type {ViteDevServer} from "vite"

let server: ViteDevServer
let Markdown: ComponentType<{text: string; workdir?: string; sourcePath?: string}>
before(async () => {
    server = await createServer({server: {middlewareMode: true}, appType: "custom"})
    Markdown = (await server.ssrLoadModule("/src/components.tsx")).Markdown
})
after(async () => {await server?.close()})

test("generated SVG images and downloads use workspace file URLs instead of page routes", () => {
    const html = renderToStaticMarkup(createElement(Markdown, {workdir: "D:/workspace",
        text: "![小猫插画](kitten.svg)\n\n[下载 SVG 图片](kitten.svg)"}))
    assert.match(html, /<img[^>]*src="\/api\/file\/bytes\?path=D%3A%2Fworkspace%2Fkitten.svg&amp;inline=1"/)
    assert.match(html, /<a[^>]*href="\/api\/file\/bytes\?path=D%3A%2Fworkspace%2Fkitten.svg"[^>]*download=""/)
    assert.doesNotMatch(html, /(?:src|href)="kitten.svg"/)
})

test("markdown file previews resolve encoded image names relative to the document", () => {
    const html = renderToStaticMarkup(createElement(Markdown, {workdir: "D:/workspace", sourcePath: "D:/workspace/notes/report.md",
        text: "![图](../images/%E5%B0%8F%E7%8C%AB%20%231.svg)"}))
    assert.match(html, /path=D%3A%2Fworkspace%2Fimages%2F%E5%B0%8F%E7%8C%AB%20%231.svg&amp;inline=1/)
})

test("external images stay external and unsafe or unresolved local images never load as page URLs", () => {
    const external = renderToStaticMarkup(createElement(Markdown, {workdir: "D:/workspace", text: "![图](https://example.com/cat.png)"}))
    assert.match(external, /src="https:\/\/example.com\/cat.png"/)
    for (const workdir of [undefined, "D:/workspace"]) {
        const html = renderToStaticMarkup(createElement(Markdown, {workdir, text: "![图](../private.svg)\n\n![危险](javascript:alert)"}))
        assert.doesNotMatch(html, /src="(?:\.\.\/private.svg|javascript:|\/api\/file)/)
    }
})
