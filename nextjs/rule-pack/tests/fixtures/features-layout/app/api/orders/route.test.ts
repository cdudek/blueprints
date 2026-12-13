import { expect, test } from "vitest";
import { GET } from "./route";

test("route is a function", () => {
  expect(typeof GET).toBe("function");
});
