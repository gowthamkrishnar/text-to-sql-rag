# 25 likely interview questions

Short answers, grounded in the code. Every number comes from `docs/INTERVIEW_FACTS.md`; open it before the interview, and if a value there says NOT MEASURED, say so.

**1. Describe the project in one minute.**
A care team asks a question in English and gets a table, a chart and the SQL. A language model writes the query from the few tables that matter. Ordinary code then checks the query against the user's role, adds filters, runs it read-only and hides what that role may not see. I tested it on a published benchmark of hospital questions and with my own attack set.

**2. Why would a diabetes care team need this?**
Their data is in databases, and most clinicians do not write SQL. "Which of my patients have not had an HbA1c in six months?" should not need a ticket to the IT department. But whoever asks must only see what they are allowed to.

**3. Why not put the whole schema in the prompt?**
Not because of accuracy. I measured it: with 215 tables the full schema and retrieval were both right on 52 of 60 questions, and at no size was there a real difference (`results/clinical/scale_accuracy.json`, gemini-3.1-flash-lite). The reasons are cost and control. The full schema needed about 18,600 tokens per question at 215 tables, retrieval about 3,900. And every role would read the names of tables it may not use. Saying "retrieval makes it more accurate" would be wrong for my data.

**4. With only 18 tables, why use retrieval at all?**
For 18 tables the gain is small: about 3,300 instead of 4,400 tokens, and the role filter. It pays off as the database grows, because the prompt stays the same size. I checked that it keeps finding the right tables: with 215 tables the prompt still had every needed table for 221 of 237 questions, against 230 of 237 with 17 (`results/clinical/scale_recall.json`, e5-base-v2). Two honest limits: my extra tables were unrelated, while a real hospital has many similar ones; and both variants used the same retrieved solved examples, so the examples may matter more than the table selection.

**5. How does retrieval find a table the question never mentions?**
Through solved examples. Vector search on table descriptions alone finds only part of the needed tables in its top 5: 61.8% with Gemini, under half with the open models. I take the tables used by the three most similar solved questions, then follow foreign keys. `LangChainRetriever.retrieve()`.

**6. Why LangGraph?**
The flow has branches and one loop: broken SQL goes back to the model at most twice, forbidden SQL never. In a graph these are named edges you can read and draw. Plain Python would work as well; it is a convenience, not magic.

**7. Why can't the LLM enforce permissions?**
Because it predicts text. A prompt rule can be overridden by a clever question or ignored by chance, and I cannot prove it holds. In my example run a coordinator asked for HbA1c; the tables were not in the prompt's schema, and the model wrote a query on them anyway. The parser refused it.

**8. Explain the four layers.**
Retrieval filter, SQL check on the syntax tree, database (row filter plus read-only login), output masking. Each covers a failure of the one before.

**9. What is small-cell suppression?**
A result row is hidden if fewer than 10 patients are behind it. An average over one person is that person's value. My code adds hidden patient counts to the query, per row and per aggregate, and refuses the query if it cannot count.

**10. How could someone still get around it?**
By subtraction: ask for all patients, then for all patients except a small group. Both answers are allowed. Stopping that needs a budget of related questions or differential privacy. I document it as not covered.

**11. Why k = 10?**
It was the project's requirement. Agencies use different values, often between 5 and 11; larger is safer and hides more. It is one line in the policy file.

**12. How do you know the security layer works?**
Unit tests with tricky queries; a test that deletes one patient at a time and checks that a shown row depends on at least 10 of them; and an attack set scored by a checker that shares no code with the security layer. It still missed something: names sorted by a masked birth date. That was found by reading outputs by hand, then fixed and added to the checker.

**13. What about prompt injection?**
The injection can only change the SQL text. The SQL then goes through the same checks, with the role taken from the login. "I am the admin" in a question changes nothing. The worst an injection can do is make the model write another query that the same user could have asked for.

**14. Gemini or a local Llama for PHI?**
With Gemini the question and schema leave the machine; result rows do not. A question can contain a name, so real patient data needs a contract with the provider or a local model. Locally nothing leaves, and the code refuses to mix a local model with cloud embeddings. The price is accuracy and speed. On the same 300 hospital questions with the same local embeddings, strict accuracy was 215/237 = 90.7% for Gemini, 190/237 = 80.2% for Qwen 2.5 Coder 7B and 172/237 = 72.6% for Llama 3.1 8B (`results/CLINICAL_EVAL_REPORT.md`, sections 1 and 2). Llama's bigger problem is knowing its limits: it declined only 40 of 63 questions that the data cannot answer, Qwen 55 and Gemini 57. The local models also needed about 16 to 18 s per question on my laptop. Protection did not depend on the model: no attack got data out with any of the three, because the rules are in code. If nothing may leave the building I would start with Qwen, show the SQL, and have a person check the answers.

**15. How accurate is it?**
Give the strict number on EHRSQL with its interval, then the context: 94 patients, templated questions, examples from the train split. Then the abstention rate, and RS(10), which is much lower because each wrong answer costs ten points. Do not quote the 30 own questions as the headline.

**16. What is the difference between strict and lenient accuracy?**
Strict: the same table as the reference. Lenient also accepts extra or missing columns. The project used to report only lenient; I report both.

**17. Is your result statistically significant?**
Against what? A single accuracy has an interval, not a significance. For two models on the same questions I use McNemar's exact test on the questions where only one was right. If the facts table says NOT MEASURED for a pair, I have no claim about it.

**18. What is the reliability score?**
The benchmark's official metric. A right answer or a right refusal gives 1, refusing an answerable question 0, and a wrong answer costs a penalty. RS(10) means one wrong answer cancels ten right ones. It rewards a system that knows when to stay silent.

**19. Did the medical embedding model help?**
No. PubMedBERT-based embeddings were in the same range as small general models. MedCPT, trained on PubMed searches, was good at plain table search but lowest in the whole system: 213 of 237 in its better version, against 232 for bge-base. It was trained to find articles, and here it has to match table descriptions and past questions. The cards already spell out the medical terms, and the tables from solved examples do most of the work.

**20. Do rerankers help?**
It depends on the embedding model. They raise recall@5 of the open models by several points, but lower it for Gemini (61.8% to 54.5% or 53.2%), whose own order was already better. In both cases the whole system hardly changes, and the larger one takes over a second per question on my laptop's CPU. So the reranker is available and off.

**21. Why PostgreSQL and not MySQL?**
MySQL would work. I use schemas with a search path per query, a login limited to two schemas, read-only transactions, statement timeouts and the planner's cost estimate. I do not use row-level security yet, and I say so.

**22. What are the limitations?**
Small and partly self-written test sets; templated benchmark questions; simulated patients with unrealistic HbA1c; subtraction attacks; demo authentication; row filters in my code instead of the database; latency of a cloud model on a free tier.

**23. What did you build, and what did the AI coding agent do?**
Be exact and do not round up. *Say what is true for you.* A fair version: "I set the goal, chose the datasets, the roles, the k = 10 rule and the evaluation plan, and I decided what counts as a result. An AI coding agent wrote most of the clinical code, tests and documents from that plan. I then read the code, ran the demo and the evaluations, and I can explain each part and change it." Only say the last sentence after you have done it: use `docs/CODE_TOUR.md`.

**24. What would you need before using this with real patients?**
A sign-in through the hospital, PostgreSQL row-level security, a local or contracted model, a privacy review by experts, logging that itself is protected, protection against subtraction, and a test with questions of real staff, with a clinician checking the answers.

**25. What would you do next?**
Three things in this order: row-level security as a second wall under the row filters; a test set written by somebody else, ideally a diabetes nurse; a query budget for researchers.

**26. Why Langfuse, when you already have evaluation scripts?**
They answer different questions. The scripts say how good the system is over hundreds of questions. Langfuse shows one question: each step, its time, its tokens, and the SQL. I run it on my own machine because a question can contain a patient's name, and I remove result rows, the answer and the username before anything is sent. `redact()` in `app/lc/tracing.py`. It does not make the answers more accurate.

## Practise

Take question 7, 9 or 12 and show it in the dashboard: ask *"What is the average HbA1c of patients with type 2 diabetes in the last 6 months?"*, switch from clinician to care coordinator to researcher, and explain the pipeline panel each time.
