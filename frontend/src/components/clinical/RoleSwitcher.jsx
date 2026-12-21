import { ClipboardList, Microscope, ShieldCheck, Stethoscope } from "lucide-react";
import "./RoleSwitcher.css";

const ROLES = {
  clinician: { label: "Clinician", icon: Stethoscope, short: "Own patients only" },
  care_coordinator: { label: "Care coordinator", icon: ClipboardList, short: "Contacts, visits, medicines" },
  researcher: { label: "Researcher", icon: Microscope, short: "Groups of 10 or more" },
  admin: { label: "Admin", icon: ShieldCheck, short: "Everything, audited" },
};

// users: [{username, role, description, datasets}] from the backend. selected: username.
export function RoleSwitcher({ users, dataset, selected, onSelect }) {
  return (
    <div role="radiogroup" aria-label="Signed in as" className="role-switcher">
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
            className="role-button"
          >
            <Icon className="role-icon" aria-hidden="true" />
            <span className="role-text">
              <span className="role-name">{role.label}</span>
              <span className="small-text muted-text">{noAccess ? "No access to this dataset" : role.short}</span>
              <span className="role-user tiny-text muted-text">{user.username}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
