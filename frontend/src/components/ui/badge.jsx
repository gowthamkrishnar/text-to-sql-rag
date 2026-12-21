import { cn } from "@/lib/utils";
import "./badge.css";

// tone: neutral, good, warn or bad
export function Badge({ tone = "neutral", className, ...props }) {
  return <span className={cn("badge", `badge-${tone}`, className)} {...props} />;
}
