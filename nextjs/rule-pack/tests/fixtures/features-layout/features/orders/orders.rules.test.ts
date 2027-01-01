import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "vitest";
import { isOrder, totalOf } from "./orders.rules";

test("totals", () => {
  expect(totalOf([{ id: "a", total: 5 }])).toBe(1);
  expect(isOrder({ id: "a" }, true)).toBe(true);
});

test("fixture setup reads a temp file, not a source file", () => {
  const dir = mkdtempSync(join(tmpdir(), "orders-"));
  writeFileSync(join(dir, "out.json"), "{}");
  expect(readFileSync(join(dir, "out.json"), "utf8")).toBe("{}");
});
