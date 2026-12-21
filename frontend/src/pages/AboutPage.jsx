import { Card } from "@/components/ui/card";
import "./AboutPage.css";

const STEPS = [
  ["Authorize", "The server looks up the role of the signed-in user. Nothing in the question can change it."],
  ["Retrieve", "Table descriptions are compared with the question. Tables the role may not read are never searched."],
  ["Generate", "Gemini, or a model on this computer, writes one SELECT query, or says that the data cannot answer."],
  ["Validate", "The SQL is parsed. Every table, column and function is checked; for researchers, every group size too."],
  ["Execute", "Row filters are added, then PostgreSQL runs the query as a login that can only read clinical tables."],
  ["Mask and answer", "Protected values are replaced, groups under 10 patients removed, and the request is written to the audit log."],
];

const ROLES = [
  ["Clinician", "All clinical data of patients on their own care team. Government ID numbers are masked."],
  ["Care coordinator", "Contact details, visits and medicines. No diagnoses, labs or reasons for a visit."],
  ["Researcher", "Counts, sums and averages over at least 10 patients. No identifiers; only the year of birth."],
  ["Admin", "Everything. Every query of every role is logged."],
];

export default function AboutPage() {
  return (
    <div className="about-page">
      <div>
        <h1 className="page-title">How it works</h1>
        <p className="page-intro">
          A question in plain English becomes SQL. The language model only writes the query; whether it may run, and what may be shown, is
          decided by ordinary code.
        </p>
      </div>
      <ol>
        {STEPS.map(([name, text], i) => (
          <li key={name} className="about-step">
            <span className="about-number">{i + 1}</span>
            <div>
              <h2 className="about-step-name">{name}</h2>
              <p className="muted-text">{text}</p>
            </div>
          </li>
        ))}
      </ol>
      <section>
        <h2 className="about-subtitle">What each role sees</h2>
        <Card>
          <dl className="divided-list">
            {ROLES.map(([name, text]) => (
              <div key={name} className="about-role">
                <dt>{name}</dt>
                <dd className="muted-text">{text}</dd>
              </div>
            ))}
          </dl>
        </Card>
      </section>
      <p className="small-text muted-text">
        Data: Synthea (synthetic patients) and the EHRSQL 2024 database (de-identified MIMIC-IV demo). A student project by Gowthamkrishna R
        and Aakash R, VIT Chennai. Not for clinical use.
      </p>
    </div>
  );
}
