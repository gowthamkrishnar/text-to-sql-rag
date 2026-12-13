import { Card } from "@/components/ui/card";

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
    <div className="max-w-3xl space-y-8">
      <div>
        <h1 className="text-2xl font-semibold">How it works</h1>
        <p className="mt-2 text-muted-foreground">
          A question in plain English becomes SQL. The language model only writes the query; whether it may run, and what may be shown, is
          decided by ordinary code.
        </p>
      </div>
      <ol className="space-y-4">
        {STEPS.map(([name, text], i) => (
          <li key={name} className="flex gap-4">
            <span className="grid size-8 shrink-0 place-items-center rounded-full bg-accent font-medium text-accent-foreground">{i + 1}</span>
            <div>
              <h2 className="font-semibold">{name}</h2>
              <p className="text-muted-foreground">{text}</p>
            </div>
          </li>
        ))}
      </ol>
      <section>
        <h2 className="mb-3 text-lg font-semibold">What each role sees</h2>
        <Card>
          <dl className="divide-y">
            {ROLES.map(([name, text]) => (
              <div key={name} className="gap-4 px-4 py-3 sm:grid sm:grid-cols-[10rem_1fr]">
                <dt className="font-medium">{name}</dt>
                <dd className="text-muted-foreground">{text}</dd>
              </div>
            ))}
          </dl>
        </Card>
      </section>
      <p className="text-sm text-muted-foreground">
        Data: Synthea (synthetic patients) and the EHRSQL 2024 database (de-identified MIMIC-IV demo). A student project by Gowthamkrishna R
        and Aakash R, VIT Chennai. Not for clinical use.
      </p>
    </div>
  );
}
