"use server";

import { loadTotal } from "@/features/orders/server";

export async function refresh(): Promise<number> {
  return loadTotal();
}
