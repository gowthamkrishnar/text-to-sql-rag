import { cn } from "@/lib/utils";
import "./button.css";

// variant: primary, outline or ghost. size: md, sm or icon. Each one is a class in button.css.
export function Button({ variant = "outline", size = "md", className, ...props }) {
  return <button type="button" className={cn("button", `button-${variant}`, `button-${size}`, className)} {...props} />;
}
