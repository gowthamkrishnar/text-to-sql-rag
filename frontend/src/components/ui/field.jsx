import { cn } from "@/lib/utils";

const look = "rounded-md border bg-card px-3 text-foreground placeholder:text-muted-foreground";

export function Select({ label, className, children, ...props }) {
  return (
    <label className="flex flex-col gap-1 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <select className={cn(look, "h-10", className)} {...props}>
        {children}
      </select>
    </label>
  );
}

export function Input({ className, ...props }) {
  return <input className={cn(look, "h-10 w-full", className)} {...props} />;
}

export function Textarea({ className, ...props }) {
  return <textarea className={cn(look, "py-2 w-full resize-y", className)} {...props} />;
}
