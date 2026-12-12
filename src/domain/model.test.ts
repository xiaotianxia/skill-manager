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
    // 来源不明 = 来源未知这一类要处理的 skill 数（缺 version 的 risky + 无来源登记的 thin），与问题分布、向导一致
    expect(model.stats).toMatchObject({ total: 4, roots: 2, risky: 1, unknownSource: 1, clean: 2, flagged: 2, ok: 2 });
  });

  it("findings is the sum of the kind counts shown in the UI", () => {
    expect(model.stats.findings).toBe(model.kinds.reduce((n, k) => n + k.count, 0));
  });


  it("missing-version and unknown-source are only hints: no plan, not counted", () => {
    expect(Object.keys(model.plans).sort()).toEqual(["sec", "weak"]);
    expect(model.stats.unknownSource).toBe(1);
    expect(model.plans.sec?.writable).toBe(false);
  });

  it("carries ignored entries through", () => {
    const m = buildModel({ ...scan, ignored: [{ key: "k", rule: "vague-description", skill_ids: ["b:thin"], skills: ["thin"], reason: "r", at: 1 }] });
    expect(m.ignored).toEqual([{ key: "k", rule: "vague-description", kind: "weak", skillIds: ["b:thin"], skills: ["thin"], reason: "r", at: 1 }]);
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

describe("buildModel priority", () => {
  const mk = (n: number, risky: number): ScanResult => {
    const skills = Array.from({ length: n }, (_, i) => ({
      id: `s:${i}`,
      // 故意让前两个同名：去重要按 id，不能按名字
      name: i < 2 ? "dup" : `skill-${i}`,
      path: `/r/${i}`,
      source: "s",
      description: "a description that is long enough",
      version: "1.0.0",
      file_count: 1,
    }));
    const issues: ScanResult["issues"] = [];
    for (let i = 0; i < risky; i++) {
      issues.push({ rule: "security-risk", severity: "critical", message: "curl | sh", skills: [skills[i].name], skill_ids: [skills[i].id] });
    }
    for (let i = risky; i < n; i++) {
      issues.push({ rule: "vague-description", severity: "info", message: "too short", skills: [skills[i].name], skill_ids: [skills[i].id] });
    }
    return { total: n, issue_count: issues.length, skills, issues };
  };

  it("安全风险全部列出，数量与 stats.risky 一致，同名 skill 不会被合并", () => {
    const m = buildModel(mk(30, 6));
    const sec = m.priority.filter((p) => p.kind === "sec");
    expect(sec).toHaveLength(6);
    expect(sec.length).toBe(m.stats.risky);
    expect(new Set(m.priority.map((p) => p.id)).size).toBe(m.priority.length);
    expect(sec.filter((p) => p.skillName === "dup")).toHaveLength(2);
  });

  it("安全风险不够 4 条时用其他类型补齐，补齐后不再多加", () => {
    const m = buildModel(mk(30, 2));
    expect(m.priority).toHaveLength(4);
    expect(m.priority.filter((p) => p.kind === "sec")).toHaveLength(2);
  });

  it("安全风险很多时有上限 40", () => {
    const m = buildModel(mk(80, 60));
    expect(m.priority).toHaveLength(40);
  });
});
