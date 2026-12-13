"use client";

import type { Order } from "@/features/orders/public";
import { Button } from "@/ui/button";
import { refresh } from "./actions";

export function Form({ order }: { order: Order }) {
  return <Button tone="accent">{order.id}{String(refresh)}</Button>;
}
