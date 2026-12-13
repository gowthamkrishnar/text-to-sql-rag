import { cn } from "@/lib/utils";

export function Card({ className, ...props }) {
  return <section className={cn("rounded-lg border bg-card min-w-0", className)} {...props} />;
}

// title on the left, anything else (children) on the right
export function CardHeader({ title, note, children }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3 border-b">
      <div className="min-w-0">
        <h2 className="font-semibold">{title}</h2>
        {note && <p className="text-sm text-muted-foreground">{note}</p>}
      </div>
      {children}
    </div>
  );
}
