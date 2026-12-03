import test from "node:test"
import assert from "node:assert/strict"
import {normalizeAppView, parseVisibility} from "./src/appViews.ts"

test("first visits and unknown saved views open the homepage", () => {
    for (const value of [null, undefined, "", "unknown", {}, 1]) {
        assert.equal(normalizeAppView(value), "home")
    }
})

test("restoring a workspace keeps the user's selected view", () => {
    for (const value of ["home", "agent", "deepresearch", "modeling", "configuration", "skills", "files", "terminal"] as const) {
        assert.equal(normalizeAppView(value), value)
    }
})

test("tool views stay reachable even when workspace entries are hidden", () => {
    const hidden = {agent: false, deepresearch: false, modeling: false, configuration: false}
    for (const value of ["skills", "files", "terminal"] as const) {
        assert.equal(normalizeAppView(value, hidden), value)
    }
    assert.equal(normalizeAppView("agent", hidden), "home")
    assert.equal(normalizeAppView("configuration", hidden), "home")
})

test("cached visibility must be a complete boolean snapshot", () => {
    const snapshot = {agent: false, deepresearch: true, modeling: true, configuration: false}
    assert.deepEqual(parseVisibility(snapshot), snapshot)
    for (const value of [null, undefined, "agent", 1, [], {}, {agent: false},
        {...snapshot, agent: "false"}, {...snapshot, configuration: 0}]) {
        assert.equal(parseVisibility(value), null)
    }
})
