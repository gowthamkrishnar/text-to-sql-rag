import { cn } from "@/lib/utils";
import "./message.css";

// A box for errors, refusals and empty states. tone: neutral, warn or bad
export function Message({ tone = "neutral", title, children }) {
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={cn("message", `message-${tone}`)}>
      {title && <p className="message-title">{title}</p>}
      {children && <div className="message-text">{children}</div>}
    </div>
  );
}
