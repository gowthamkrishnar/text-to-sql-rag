import { cn } from "@/lib/utils";

// A box for errors, refusals and empty states
export function Message({ tone = "neutral", title, children }) {
  const tones = {
    neutral: "bg-muted",
    bad: "bg-bad-soft text-bad",
    warn: "bg-warn-soft text-warn",
    good: "bg-good-soft text-good",
  };
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={cn("rounded-lg px-4 py-3", tones[tone])}>
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className={cn("text-sm", title && "mt-1", tone !== "neutral" && "text-foreground")}>{children}</div>}
    </div>
  );
}
