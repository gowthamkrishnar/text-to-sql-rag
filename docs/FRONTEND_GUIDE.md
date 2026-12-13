# A beginner's tour of the dashboard

You need basic JavaScript: variables, functions, arrays and objects, `async` / `await`. Nothing else.

## Three names

* **React** is a library for building pages out of *components*. A component is a JavaScript function that returns what should be on the screen.
* **Vite** is the build tool. `npm run dev` shows the page while you edit, `npm run build` packs everything into a few files in `dist/`. The browser never sees Vite.
* **JSX** is the HTML-like text inside the functions. Vite translates it into normal JavaScript. Anything in `{ }` is JavaScript.

```jsx
function Greeting({ name }) {          // the input is called "props"
  return <p>Hello {name}</p>;
}
<Greeting name="Asha" />               // used like an HTML tag
```

## Two tools you need to read every file here

**`useState`: a value the screen depends on.** Changing it with its setter draws the component again.

```jsx
const [question, setQuestion] = useState("");        // start value ""
<input value={question} onChange={(event) => setQuestion(event.target.value)} />
```

**`useEffect`: do something because the component appeared or a value changed**, mostly loading data.

```jsx
useEffect(() => {
  getHistory().then((data) => setItems(data.history));
}, []);                 // [] = once, at the start.  [source] = again whenever source changes
```

## From empty page to dashboard

1. `index.html` has one empty `<div id="root">`.
2. `src/main.jsx` tells React to draw `<App />` into it.
3. `src/App.jsx` draws the top bar and one page. The word after `#` in the address picks it: `#evaluation` shows `EvaluationPage`. A listener on `hashchange` updates the state `name`, and React draws the other page.

## Folders

| Folder | What is in it |
|---|---|
| `src/pages/` | One file per page |
| `src/components/clinical/` | Panels of the clinical page |
| `src/components/shared/` | SQL block, results table, chart, export buttons: used on several pages |
| `src/components/classic/` | Benchmark box of the original demo |
| `src/components/ui/` | Button, card, badge, form fields, in the style of shadcn/ui |
| `src/lib/api.js` | **Every** call to the backend |
| `src/lib/utils.js` | `cn` (joins class names), number and time formatting |
| `src/tests/` | Tests with answers recorded from the real backend |

## The clinical page, panel by panel

`src/pages/ClinicalPage.jsx` owns the state and hands parts of it to the panels.

| On the screen | Component | What it gets |
|---|---|---|
| Four role buttons | `RoleSwitcher` | the list of users, the selected one, and the function `onSelect` |
| Question, dataset, model | inside `ClinicalPage` | |
| Answer, masked cells, hidden groups | `AnswerCard` → `ResultsTable` | `result` |
| Chart | `ResultChart` | columns and rows. `findChart` decides whether a chart makes sense |
| SQL | `SqlBlock` | `result.sql`, and below it the SQL that really ran |
| Pipeline | `PipelineTrace` | `result.trace` (steps visited) and `result.step_ms` (time per step) |
| Tables found | `RetrievedTables` | `result.table_scores`, `result.rerank_scores`, `result.tables_retrieved` |

**Why the state is in the page and not in the panels:** the answer is needed by five panels. The parent keeps it once and passes it down. React calls this *lifting state up*.

## What happens on a click on "Ask"

1. The form calls `ask(question)` in `ClinicalPage.jsx`.
2. `setLoading(true)`: the button shows "Working".
3. `askClinical()` in `lib/api.js` sends a `fetch` request: `POST http://localhost:8000/clinical/ask` with the question as JSON and the demo user in the header `X-Demo-User`.
4. FastAPI (`backend/app/api/clinical.py`) runs the pipeline and returns JSON.
5. `setResult(...)` stores it. React draws the panels again, now with data.

Switching the role calls the same function with another user, so the same question gives another answer.

**The browser decides nothing about permissions.** It only says which demo user is asking. Masked values and small groups never reach the browser, so "view source" does not show them.

## Styling

Tailwind CSS: short class names instead of a separate style sheet. `flex gap-3 rounded-lg border px-4` is a row with gaps, round corners, a border and padding. The colours (`bg-card`, `text-muted-foreground`) are variables at the top of `src/index.css`, once for light and once for dark. The theme button only adds or removes the class `dark` on `<html>`.

## Try it

```bash
cd frontend && npm install && npm run dev
```

Small exercises: change a sentence in `AboutPage.jsx`; add an example question in `ClinicalPage.jsx`; show the number of tokens in the footer of the page (`result.usage.total_tokens`).

```bash
cd frontend && npm test
```
