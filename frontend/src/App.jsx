import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import AboutPage from "@/pages/AboutPage";
import ClassicPage from "@/pages/ClassicPage";
import ClinicalPage from "@/pages/ClinicalPage";
import EvaluationPage from "@/pages/EvaluationPage";
import HistoryPage from "@/pages/HistoryPage";
import SchemaPage from "@/pages/SchemaPage";

// The address ends in #clinical, #evaluation ... ; that word picks the page. No router library needed.
const PAGES = {
  clinical: { label: "Clinical", page: ClinicalPage },
  evaluation: { label: "Evaluation", page: EvaluationPage },
  schema: { label: "Tables", page: SchemaPage },
  classic: { label: "University demo", page: ClassicPage },
  history: { label: "History", page: HistoryPage },
  about: { label: "How it works", page: AboutPage },
};

function currentPage() {
  const name = window.location.hash.replace("#", "").split("?")[0];
  return PAGES[name] ? name : "clinical";
}

export default function App() {
  const [name, setName] = useState(currentPage());
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));

  // Runs once: listen for clicks on links like <a href="#schema">
  useEffect(() => {
    const onChange = () => setName(currentPage());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  function toggleTheme() {
    document.documentElement.classList.toggle("dark", !dark);
    localStorage.setItem("theme", dark ? "light" : "dark");
    setDark(!dark);
  }

  const Page = PAGES[name].page;
  return (
    <div className="min-h-screen">
      <header className="border-b bg-card">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-1 px-4 py-2 sm:px-6">
          <a href="#clinical" className="flex items-center gap-2 font-semibold">
            <img src="/icon.svg" alt="" className="size-7" />
            Clinical Text-to-SQL
          </a>
          <nav aria-label="Main" className="order-last -mx-2 flex w-full flex-wrap md:order-none md:w-auto md:flex-1">
            {Object.entries(PAGES).map(([key, { label }]) => (
              <a
                key={key}
                href={`#${key}`}
                aria-current={key === name ? "page" : undefined}
                className={cn(
                  "rounded-md px-3 py-2 text-sm",
                  key === name ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </a>
            ))}
          </nav>
          <Button variant="ghost" size="icon" className="ml-auto" onClick={toggleTheme} aria-label={dark ? "Light mode" : "Dark mode"}>
            {dark ? <Sun /> : <Moon />}
          </Button>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        <Page />
      </main>
    </div>
  );
}
