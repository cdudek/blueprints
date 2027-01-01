import { loadTotal } from "@/features/orders/server";
import { Button } from "@/ui/button";

export default async function Page() {
  const total = await loadTotal();
  return (
    <main>
      <a href="#content">skip</a>
      <p id="content">{total}</p>
      <Button tone="accent">Buy</Button>
    </main>
  );
}
