import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";
import AboutPage from "@/pages/AboutPage";
import ClassicPage from "@/pages/ClassicPage";
import ClinicalPage from "@/pages/ClinicalPage";
import EvaluationPage from "@/pages/EvaluationPage";
import HistoryPage from "@/pages/HistoryPage";
import SchemaPage from "@/pages/SchemaPage";
import "./App.css";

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
    <div className="app">
      <header className="top-bar">
        <div className="top-bar-content">
          <a href="#clinical" className="brand">
            <img src="/icon.svg" alt="" />
            Clinical Text-to-SQL
          </a>
          <nav aria-label="Main" className="main-nav">
            {Object.entries(PAGES).map(([key, { label }]) => (
              <a key={key} href={`#${key}`} aria-current={key === name ? "page" : undefined}>
                {label}
              </a>
            ))}
          </nav>
          <Button variant="ghost" size="icon" className="theme-button" onClick={toggleTheme} aria-label={dark ? "Light mode" : "Dark mode"}>
            {dark ? <Sun /> : <Moon />}
          </Button>
        </div>
      </header>
      <main className="page">
        <Page />
      </main>
    </div>
  );
}
