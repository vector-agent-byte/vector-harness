import assert from "node:assert/strict"
import test from "node:test"
import { configurationApi, ConfigurationError, configurationChanged, validateConfiguration } from "./src/features/configuration/api.ts"

const settings = {
  config_path: "C:/settings/config.toml", api_key: "secret", base_url: "https://example.com/v1",
  model: "example-model", fallback_api_key: "", fallback_base_url: "", fallback_model: "",
  workdir: "C:/workspace", log_llm_messages: false,
  visibility_agent: true, visibility_deepresearch: true,
  visibility_modeling: true, visibility_configuration: true,
}

test("configuration loads without caching and saves only editable fields", async () => {
  const calls: { url: unknown; init?: RequestInit }[] = []
  const api = configurationApi(async (url, init) => {
    calls.push({ url, init })
    return Response.json(settings)
  })
  assert.deepEqual(await api.load(), settings)
  assert.equal(calls[0].url, "/api/configuration")
  assert.equal(calls[0].init?.cache, "no-store")
  assert.deepEqual(await api.save(settings), settings)
  assert.equal(calls[1].init?.method, "POST")
  assert.equal(new Headers(calls[1].init?.headers).get("Content-Type"), "application/json")
  const { config_path: _path, ...values } = settings
  assert.deepEqual(JSON.parse(String(calls[1].init?.body)), values)
})

test("validation requires connection fields, HTTP URL, and workdir", () => {
  assert.deepEqual(validateConfiguration(settings), {})
  assert.deepEqual(Object.keys(validateConfiguration({ ...settings, api_key: " ", model: "", base_url: "file:///key", workdir: "" })).sort(),
    ["api_key", "base_url", "model", "workdir"])
  assert.ok(validateConfiguration({ ...settings, base_url: "https://" }).base_url)
})

test("fallback model needs all three fields and a valid URL", () => {
  const complete = { fallback_api_key: "key", fallback_base_url: "https://fallback.example/v1", fallback_model: "fallback" }
  assert.deepEqual(validateConfiguration({ ...settings, ...complete }), {})
  assert.deepEqual(Object.keys(validateConfiguration({ ...settings, fallback_api_key: "key" })).sort(),
    ["fallback_base_url", "fallback_model"])
  assert.deepEqual(Object.keys(validateConfiguration({ ...settings, fallback_model: "fallback" })).sort(),
    ["fallback_api_key", "fallback_base_url"])
  assert.ok(validateConfiguration({ ...settings, ...complete, fallback_base_url: "file:///key" }).fallback_base_url)
  assert.deepEqual(validateConfiguration({ ...settings, fallback_api_key: " ", fallback_base_url: " ", fallback_model: " " }), {})
})

test("dirty detection covers all supported settings, not file metadata", () => {
  assert.equal(configurationChanged(settings, { ...settings, config_path: "other" }), false)
  for (const change of [{ api_key: "new" }, { base_url: "http://localhost/v1" }, { model: "new" },
    { fallback_api_key: "key" }, { fallback_base_url: "https://fb.example/v1" }, { fallback_model: "new" },
    { workdir: "D:/" }, { log_llm_messages: true },
    { visibility_agent: false }, { visibility_deepresearch: false },
    { visibility_modeling: false }, { visibility_configuration: false }]) {
    assert.equal(configurationChanged(settings, { ...settings, ...change }), true)
  }
})

test("API errors retain field messages for the form", async () => {
  const api = configurationApi(async () => Response.json({ error: "invalid_config", message: "请检查配置", fields: { model: "请输入模型名称" } }, { status: 400 }))
  await assert.rejects(api.save(settings), (error: unknown) => {
    assert.ok(error instanceof ConfigurationError)
    assert.equal(error.message, "请检查配置")
    assert.deepEqual(error.fields, { model: "请输入模型名称" })
    return true
  })
})

test("invalid responses and network failures become retryable errors", async () => {
  for (const transport of [
    async () => new Response("<html>failure</html>", { status: 500 }),
    async () => Response.json({ model: "incomplete" }),
    async () => { throw new Error("network failure") },
  ]) {
    await assert.rejects(configurationApi(transport).load(), ConfigurationError)
  }
})
