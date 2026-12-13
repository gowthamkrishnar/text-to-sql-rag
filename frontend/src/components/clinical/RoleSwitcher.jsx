import { ClipboardList, Microscope, ShieldCheck, Stethoscope } from "lucide-react";
import { cn } from "@/lib/utils";

const ROLES = {
  clinician: { label: "Clinician", icon: Stethoscope, short: "Own patients only" },
  care_coordinator: { label: "Care coordinator", icon: ClipboardList, short: "Contacts, visits, medicines" },
  researcher: { label: "Researcher", icon: Microscope, short: "Groups of 10 or more" },
  admin: { label: "Admin", icon: ShieldCheck, short: "Everything, audited" },
};

// users: [{username, role, description, datasets}] from the backend. selected: username.
export function RoleSwitcher({ users, dataset, selected, onSelect }) {
  return (
    <div role="radiogroup" aria-label="Signed in as" className="grid grid-cols-2 gap-2 lg:grid-cols-4">
      {users.map((user) => {
        const role = ROLES[user.role] || { label: user.role, icon: ShieldCheck, short: "" };
        const Icon = role.icon;
        const active = user.username === selected;
        const noAccess = !user.datasets.includes(dataset);
        return (
          <button
            key={user.username}
            type="button"
            role="radio"
            aria-checked={active}
            title={user.description}
            onClick={() => onSelect(user.username)}
            className={cn(
              "flex items-start gap-3 rounded-lg border bg-card px-3 py-3 text-left",
              active ? "border-primary ring-1 ring-primary" : "hover:bg-muted",
            )}
          >
            <Icon className={cn("mt-0.5 size-5 shrink-0", active ? "text-primary" : "text-muted-foreground")} aria-hidden="true" />
            <span className="min-w-0">
              <span className="block font-medium">{role.label}</span>
              <span className="block text-sm text-muted-foreground">{noAccess ? "No access to this dataset" : role.short}</span>
              <span className="block truncate text-xs text-muted-foreground">{user.username}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
