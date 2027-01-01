import { expect, test } from "vitest";
import { Form } from "./form";

test("form exists", () => {
  expect(typeof Form).toBe("function");
});
