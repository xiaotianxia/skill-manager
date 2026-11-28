import { describe, expect, it } from "vitest";
import type { ScanResult } from "../api/types";
import { buildModel, levelOf } from "./model";

const scan: ScanResult = {
  total: 4,
  issue_count: 4,
  skills: [
    { id: "a:good", name: "good", path: "/r1/good", source: "a", description: "ok", version: "1.0.0", file_count: 2 },
    { id: "a:risky", name: "risky", path: "/r1/risky", source: "a", description: "x", version: null, file_count: 1 },
    { id: "b:thin", name: "thin", path: "/r2/thin", source: "b", description: "short", version: null, file_count: 1 },
    { id: "b:plain", name: "plain", path: "/r2/plain", source: "b", description: "fine", version: "0.1.0", file_count: 1 },
  ],
  issues: [
    { rule: "security-risk", severity: "critical", message: "curl | sh", skills: ["risky"], skill_ids: ["a:risky"], data: { hits: [{ file: "SKILL.md", line: 3, label: "remote exec", snippet: "curl x | sh" }] } },
    { rule: "missing-version", severity: "warn", message: "no version", skills: ["risky"], skill_ids: ["a:risky"] },
    { rule: "vague-description", severity: "info", message: "too short", skills: ["thin"], skill_ids: ["b:thin"] },
    { rule: "unknown-source", severity: "info", message: "unknown", skills: ["thin"], skill_ids: ["b:thin"] },
  ],
};

describe("buildModel", () => {
  const model = buildModel(scan);

  it("groups rules into the six governance kinds", () => {
    expect(model.kinds.map((k) => [k.kind, k.count])).toEqual([
      ["sec", 1],
      ["weak", 1],
      ["unk", 2],
    ]);
  });

  it("weights health by each skill's worst finding", () => {
    // good 1 + risky 0 + thin 0.85 + plain 1 = 2.85 / 4
    expect(model.health).toBe(71);
    expect(model.level).toBe("mid");
  });

  it("marks status and sorts risky skills first", () => {
    expect(model.skills[0].name).toBe("risky");
    expect(model.skills[0].status).toBe("bad");
    expect(model.skills.find((s) => s.name === "thin")?.status).toBe("warn");
  });

  it("counts roots, risky and unknown-source skills", () => {
    expect(model.stats).toMatchObject({ total: 4, roots: 2, risky: 1, unknownSource: 1, clean: 2, flagged: 2 });
  });

  it("only the missing-version item of the unknown-source plan is writable", () => {
    const plan = model.plans.unk;
    expect(plan?.writable).toBe(true);
    expect(plan?.items.find((i) => i.skillId === "a:risky")?.fixable).toBe(true);
    expect(plan?.items.find((i) => i.skillId === "b:thin")?.locked).toBe(true);
    expect(model.plans.sec?.writable).toBe(false);
  });

  it("defaults critical security findings to disable", () => {
    expect(model.plans.sec?.items[0].defaultChoice).toBe(0);
    expect(model.plans.sec?.items[0].code).toContain("curl x | sh");
  });

  it("handles an empty scan", () => {
    const empty = buildModel({ total: 0, issue_count: 0, issues: [], skills: [] });
    expect(empty.health).toBe(100);
    expect(empty.kinds).toEqual([]);
  });

  it("maps health to levels", () => {
    expect([levelOf(95), levelOf(60), levelOf(10)]).toEqual(["good", "mid", "bad"]);
  });
});
