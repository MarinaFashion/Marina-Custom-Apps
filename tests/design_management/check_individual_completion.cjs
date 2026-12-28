const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const src = fs.readFileSync(path.join(__dirname, '../..', "marina_custom_apps/marina_design_management/page/design_followup_grid/design_followup_grid.js"), "utf8");
const popup = src.slice(src.indexOf("function reviewStep("), src.indexOf("function bulkPageRows("));
let dialog;
const calls = [];
const frappe = {
    datetime: {get_today: () => "2026-12-11"},
    ui: {Dialog: class {
        constructor(config) { dialog = this; this.config = config; this.values = {}; }
        show() {}
        hide() {}
        get_value(key) { return this.values[key]; }
        set_value(key, value) { this.values[key] = value; }
    }},
    msgprint() {},
    call: async () => ({message: {requires_confirmation: false}}),
};
const review = new Function("frappe", "__", "dirtyGuard", "actionLabel", "endpoint", "reload",
    popup + "return reviewStep;")(frappe, x => x, fn => fn(), () => "Complete",
    async (method, args) => calls.push(args), () => {});
review({name:"D"}, {execution:"X", evidence_types:{Completed:"Report"}}, "Completed");
const option = dialog.config.fields.find(f => f.fieldname === "no_evidence_required");
const file = dialog.config.fields.find(f => f.fieldname === "evidence_document");
assert.equal(option.default, 0);
assert.equal(option.hidden, 0);
assert.equal(file.mandatory_depends_on, file.depends_on);
const visible = new Function("doc", "return " + file.depends_on.slice(5));
dialog.values = {no_evidence_required:0, evidence_document:"OLD"};
assert(visible(dialog.values));
dialog.values.no_evidence_required = 1;
option.onchange();
assert.equal(dialog.values.evidence_document, "");
assert(!visible(dialog.values));
dialog.config.primary_action(dialog.values);
assert.equal(calls[0].no_evidence_required, 1);
dialog.values.no_evidence_required = 0;
option.onchange();
assert(visible(dialog.values));
dialog.config.primary_action(dialog.values);
assert.equal(calls.length, 1);
dialog.values.evidence_document = "VALID";
dialog.config.primary_action(dialog.values);
setImmediate(() => {
    assert.equal(calls[1].evidence_document, "VALID");
    assert.equal(calls[1].no_evidence_required, 0);
    console.log("Popup default, toggle, missing document and both submission paths passed");
});
