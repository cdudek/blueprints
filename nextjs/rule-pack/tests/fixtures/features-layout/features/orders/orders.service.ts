import "server-only";
import { totalOf } from "./orders.rules";

export async function loadTotal(): Promise<number> {
  return totalOf([]);
}
