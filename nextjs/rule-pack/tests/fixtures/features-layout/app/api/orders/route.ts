import { loadTotal } from "@/features/orders/server";

export async function GET() {
  return Response.json({ total: await loadTotal() });
}
