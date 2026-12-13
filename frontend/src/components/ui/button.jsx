import { cn } from "@/lib/utils";

// Small building blocks in the style of shadcn/ui: plain files we own, not a library.
const styles = {
  primary: "bg-primary text-primary-foreground hover:opacity-90",
  outline: "border bg-card hover:bg-muted",
  ghost: "hover:bg-muted text-muted-foreground hover:text-foreground",
};
const sizes = { md: "h-10 px-4", sm: "h-8 px-3 text-sm", icon: "size-9" };

export function Button({ variant = "outline", size = "md", className, ...props }) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors",
        "disabled:opacity-50 disabled:cursor-not-allowed [&_svg]:size-4",
        styles[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  );
}
