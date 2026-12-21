import { cn } from "@/lib/utils";
import "./field.css";

export function Select({ label, className, children, ...props }) {
  return (
    <label className="labelled-field">
      <span className="muted-text">{label}</span>
      <select className={cn("field", className)} {...props}>
        {children}
      </select>
    </label>
  );
}

export function Input({ className, ...props }) {
  return <input className={cn("field field-input", className)} {...props} />;
}

export function Textarea({ className, ...props }) {
  return <textarea className={cn("field field-textarea", className)} {...props} />;
}
