// The baseline ratchet's output and its two write modes, shared by arch, slop and repo.
// Usage in a check: --init writes today's violations (first adoption only), --shrink lowers
// baseline counts to what the code has now. Neither can raise a count.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { normalize, ratchet, shrink } from "./baseline-lib.mjs";
import { BASELINE, readBaselineFile, readJson, writeBaselineSection } from "./project.mjs";

/**
 * @param section "arch" | "slop" | "repo"
 * @param findings [{rule, file, line?, message, key}] measured now
 * @param hard rules that are never baselined
 * @param isNewRule (ruleId) => true when the merge base has no such rule file: its debt may enter the baseline
 * @param extra {patch} extra baseline fields to write with --init and --shrink (arch_score)
 * @returns true when the check failed
 */
export function ratchetReport({ section, findings, hard = new Set(), extra = {}, isNewRule = () => false }) {
  const mode = process.argv.includes("--init")
    ? "init"
    : process.argv.includes("--shrink")
      ? "shrink"
      : "check";
  const current = {};
  for (const f of findings) if (!hard.has(f.rule)) current[f.key] = (current[f.key] ?? 0) + 1;
  const file = readBaselineFile();
  const baseline = normalize(file[section]);

  if (mode === "init") {
    if (file[section] !== undefined) {
      console.error(
        `FAIL ARCH-12: ${BASELINE} already has "${section}". Fix: --init writes a first baseline only; use --shrink to lower it.`,
      );
      return true;
    }
    writeBaselineSection({ [section]: current, ...(extra.init ?? {}) });
    console.log(`${section} baseline written: ${Object.values(current).reduce((a, b) => a + b, 0)} finding(s) in ${Object.keys(current).length} line(s)`);
    return false;
  }
  if (mode === "shrink") {
    writeBaselineSection({ [section]: shrink({ current, baseline }), ...(extra.shrink ?? {}) });
    console.log(`${section} baseline lowered to the code`);
    return false;
  }

  const baseTree = process.env.CI_LOCAL_BASE_TREE;
  const baseFile = baseTree && existsSync(join(baseTree, BASELINE)) ? readJson(join(baseTree, BASELINE)) : null;
  const base = baseFile && baseFile[section] !== undefined ? normalize(baseFile[section]) : null;
  const { fresh, grown, slack } = ratchet({ current, baseline, base, isNewRule: (key) => isNewRule(key.split("|")[0]) });

  let failed = false;
  const freshKeys = new Set(fresh.map((x) => x.key));
  for (const f of findings) {
    if (!hard.has(f.rule) && !freshKeys.has(f.key)) continue;
    failed = true;
    const where = f.line ? `${f.file}:${f.line}` : f.file;
    const allowed = freshKeys.has(f.key) ? baseline[f.key] ?? 0 : 0;
    const note = allowed ? ` (the baseline allows ${allowed} of this line, the code has ${current[f.key]})` : "";
    console.error(`FAIL ${f.rule} ${where}${f.target ? ` -> ${f.target}` : ""}: ${f.message}${note}`);
  }
  for (const g of grown) {
    failed = true;
    console.error(
      `FAIL ARCH-12 baseline grew: "${g.key}" allows ${g.allowed}, the merge base allowed ${g.base}. Fix: remove the line and fix the finding; a baseline only shrinks.`,
    );
  }
  for (const s of slack) {
    failed = true;
    console.error(
      `FAIL ARCH-12 baseline is looser than the code: "${s.key}" allows ${s.allowed}, the code has ${s.count}. Fix: node ${process.argv[1]} --shrink (a paid-off debt must leave the baseline, or it can come back).`,
    );
  }
  return failed;
}

export const readText = (p) => (existsSync(p) ? readFileSync(p, "utf8") : null);
