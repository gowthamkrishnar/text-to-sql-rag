import { cn } from "@/lib/utils";
import "./card.css";

export function Card({ className, ...props }) {
  return <section className={cn("card", className)} {...props} />;
}

// title on the left, anything else (children) on the right
export function CardHeader({ title, note, children }) {
  return (
    <div className="card-header">
      <div className="card-header-text">
        <h2 className="card-title">{title}</h2>
        {note && <p className="card-note">{note}</p>}
      </div>
      {children}
    </div>
  );
}
