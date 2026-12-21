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
| `src/components/ui/` | Button, card, badge, form fields and message box, each with its own CSS file |
| `src/index.css` | Colours, reset and the few classes that several pages share |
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

Plain CSS, no framework. There is one global file, and a CSS file next to each component that needs one. The component imports it:

```jsx
import "./button.css";
<button className="button button-primary button-md">Ask</button>
```

```css
.button { display: inline-flex; gap: 0.5rem; border-radius: 0.375rem; }   /* every button */
.button-primary { background: var(--primary); }                          /* only this look */
```

**Class names** start with the name of the part: `.card`, `.card-header`, `.card-title`. Search for a class name to find both its rule and where it is used.
CSS is global: a class works on every page, whichever file it is written in. Different first words keep the files from disturbing each other.

**Read the files in this order**

| File | What you learn |
|---|---|
| `src/index.css` | Variables for colours, dark mode, reset, shared classes |
| `src/components/ui/button.css` | One base class plus variants and sizes, `:hover`, `:disabled` |
| `src/components/ui/card.css` | Flexbox: title on the left, buttons on the right |
| `src/App.css` | The top bar, and how it changes on a phone |
| `src/components/clinical/RoleSwitcher.css` | Grid, and styling by an attribute: `[aria-checked="true"]` |
| `src/components/clinical/PipelineTrace.css` | `position: absolute` inside `position: relative`, and a class per status |
| `src/pages/ClinicalPage.css` | One column on a phone, two on a wide screen |

**Colours** are variables, such as `var(--card)`, at the top of `src/index.css`: once for light and once for dark. The theme button only adds or removes the class
`dark` on `<html>`.

**Phone first.** The normal rules are for a phone. `@media (min-width: 64rem)` adds rules for wide screens. The three widths used are 40rem (640 px), 48rem (768 px)
and 64rem (1024 px).

**Units.** `1rem` is 16 px unless the reader chose a larger text size, so `0.5rem` is 8 px.

**Order matters.** When two rules are equally specific, the later one wins. That is why `main.jsx` imports `index.css` first, and each component imports its own CSS last.

## Try it

```bash
cd frontend && npm install && npm run dev
```

Small exercises: change `--primary` in `index.css` and see what changes everywhere; change a sentence in `AboutPage.jsx`; add an example question in `ClinicalPage.jsx`; show the number of tokens in the footer of the page (`result.usage.total_tokens`).

```bash
cd frontend && npm test
```
