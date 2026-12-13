import clsx from "clsx";
import type { ReactNode } from "react";

type Props = { children: ReactNode; tone?: "plain" | "accent" };

export function Button({ children, tone = "plain" }: Props) {
  return (
    <button type="button" className={clsx("px-4", tone === "accent" && "bg-[#0af]")} style={{ color: "#333" }}>
      {children}
    </button>
  );
}
