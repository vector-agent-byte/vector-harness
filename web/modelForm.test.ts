import assert from "node:assert/strict"
import {after, before, test} from "node:test"
import {readFileSync} from "node:fs"
import {createElement} from "react"
import type {ComponentType} from "react"
import {renderToStaticMarkup} from "react-dom/server"
import {createServer} from "vite"
import type {ViteDevServer} from "vite"

let server: ViteDevServer
let Page: ComponentType
before(async () => {
  server = await createServer({server: {middlewareMode: true, ws: false, hmr: false}, appType: "custom"})
  Page = (await server.ssrLoadModule("/src/features/autoresearch/AutoresearchPage.tsx")).default
})
after(async () => { await server?.close() })

test("initial form renders loading and a disabled submit without business field values", () => {
  const html = renderToStaticMarkup(createElement(Page))
  const form = html.match(/<form[^>]*class="model-config-card"[^>]*>([\s\S]*?)<\/form>/)?.[1]
  assert.ok(form)
  assert.match(form, /正在加载配置/)
  assert.match(form, /type="submit"[^>]*disabled/)
  assert.doesNotMatch(form, /<(input|select|textarea)\b/)
})

test("production config and page contain no duplicate business defaults or templates", () => {
  const config = readFileSync(new URL("./src/features/autoresearch/config.ts", import.meta.url), "utf8")
  const page = readFileSync(new URL("./src/features/autoresearch/AutoresearchPage.tsx", import.meta.url), "utf8")
  assert.doesNotMatch(config, /defaultModelConfig/)
  assert.doesNotMatch(page, /const templates\s*=|task:\s*"二分类"|metric:\s*"RMSE"/)
})

test("template cards preserve the server presentation detail instead of synthesizing a business label", () => {
  const page = readFileSync(new URL("./src/features/autoresearch/AutoresearchPage.tsx", import.meta.url), "utf8")
  assert.match(page, /<small>\{template\.detail\}<\/small>/)
})
