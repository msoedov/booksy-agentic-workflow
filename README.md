# Booksy agentic workflow

Booksy has 20 books. Each month, 5 books stay and 15 books go back to their owners.
Two agents do this work. The decision agent selects the 5 books that stay.
The email agent writes an email to the owner of each book that goes back.
The workflow writes the emails to `out/emails/`. It does not send them.

## Run

To install and run the workflow, do these steps:

1. Install the dependencies:
   ```sh
   uv sync
   ```
2. Set one API key:
   ```sh
   export OPENAI_API_KEY=...          # or OPENROUTER_API_KEY=...
   ```
3. Run the workflow:
   ```sh
   uv run python -m booksy.main data.csv out
   ```

To run the workflow without a key or a network connection, use the fake model:

```sh
BOOKSY_FAKE=1 uv run python -m booksy.main data.csv out
```

To do the tests, use these commands:

```sh
uv run pytest                              # unit and integration tests, no network
BOOKSY_LIVE=1 uv run pytest tests/system   # one real run
```

### Jev gate

If you set `OPENROUTER_API_KEY`, the workflow sends each email to Jev first.
Jev is the OpenRouter decisions endpoint (`~typesafe/jev-latest`).
Jev gives the probability that the email breaks the house rules.
If the probability is less than 0.6, the email passes and the critic does not run.
If the probability is 0.6 or more, or if Jev fails, the critic model runs.
The critic gives the reasons for the rewrite.
To stop Jev, set `BOOKSY_JEV=0`.
On the sample data, all 15 emails passed the gate (p 0.10 to 0.41). The total cost was $0.0004.

### Models

The decision agent uses `gpt-5.5`. The email agent and the critic use `gpt-5.4-mini`.
To change the models, set `BOOKSY_MODEL` and `BOOKSY_FAST_MODEL`.
With an OpenRouter key, the workflow uses the same models through `https://openrouter.ai/api/v1`.

## Output

- `out/decisions.json`: For each book, this file gives the decision (keep or drop), the rank and the component scores.
  It also gives the reason from the agent, the reason for each change to the scorer pick, the data issues and the status of each email.
- `out/emails/<owner>-<book>.md`: Each file gives `To`, `Subject`, `Status` (`ready` or `needs_review`) and the body.
- `out/run_log.jsonl`: This file gives the input and the output of each model call.

## Design

```
data.csv -> load + validate -> scorer -> decision agent -> validator -> decisions.json
                                                                  -> email agent -> critic -> rewrite once -> emails/
```

### Code calculates the score. The model makes the decision and writes the text.

A model is not necessary to rank 20 rows. But the patron comments contain data that the columns do not contain,
for example "pages falling out".
The scorer (`booksy/score.py`) calculates a weighted sum of four values:

| Value | Weight |
|---|---|
| Recent demand | 0.4 |
| Smoothed rating | 0.3 |
| Condition | 0.2 |
| Lifetime borrows | 0.1 |

A maximum of 2 books from one genre family can stay.

The decision agent gets each book with its scores and its comments. The agent must keep 5 books from the top 8.
The agent can replace a maximum of 2 books in the scorer pick. The agent must give the reason for each change.

For each book that goes back, the code finds the factors that put the book below the books that stay (`behind_keepers`).
The reason that the owner reads must name these factors, or physical damage from the comment.
The reason must not be the opinion of a patron about the content, for example "overrated" or "slow".

### Each model output is validated

`validate_keep` does these checks on the decision:

- The number of books
- Duplicate books
- All books are in the shortlist
- The limit of changes to the scorer pick
- The genre limit

If the output is not valid, the workflow sends the errors to the model and tries one more time.
If the second output is not valid, the workflow uses the scorer pick. Then the reasons are general reasons,
not the reasons from the rejected output.

The code does these checks on each email:

- Each number in the email must be in the facts for that book.
- The email can mention wear or damage only for books in Poor or Fair condition.
  The `WEAR` check finds words such as "worn", "damaged", "scuffed", "torn", "foxing" and "loose binding".

The critic model does these checks on each email:

- The email does not blame the owner.
- The words are not cold.
- The email does not make claims that the facts do not support.
- The email gives the reason and the next step.
- The email does not repeat the criticism of a patron.

If an email fails, the workflow rewrites it one time with the critique. If it fails again, its status is `needs_review`.
Jev runs before the critic as a low-cost probability gate. This is the same cascade as in Q5.

### No agent framework, no SDK

This is on purpose. The workflow is not a long chain and does not use an agent framework (LangChain, LangGraph, CrewAI)
or a provider SDK. The two agents are plain Python functions. Each one makes a JSON call over HTTP with `httpx`,
then a validator checks the output. The code does the retry and the fallback.

The reasons:

- Less abstraction. Each prompt, request and check is in this repository. You can read one run from start to end
  in `out/run_log.jsonl`. No framework layer hides the calls or the state.
- Lower maintenance cost. A framework changes its API frequently. Two functions and one HTTP call do not.
- Fewer dependencies. The only runtime dependency is `httpx`.
- The task is small. The workflow has one decision, 15 emails and one rewrite loop.
  A graph runtime, memory or tool routing adds code and gives no value here.

We wrote only the parts that we need: JSON mode, a retry on 429 and 5xx, and token and cost logging.
The workflow has approximately 500 lines of code.
`FakeLLM` gives scripted responses. Thus you can test the full workflow without a network, including the retry and the fallback.
If the workflow grows to include the Q2 agents (owner replies, long-running state, human review),
a framework with checkpoints, for example LangGraph, can be worth its cost.

### Data problems in the sample

- Row 3 has no title, no year and no ISBN. The scorer does not rank this row.
  The email agent writes its email, but the status is `needs_review`.
- Nobody borrowed Circe, and it has no rating. Thus it gets the mean rating, not zero.
- In the book trade, "Fine" is better than "Very good". "Excellent" is not a trade grade. The scorer uses it as the best grade.
- The Silent Patient has 10 lifetime borrows, but no borrows last month. Thus the lifetime weight is low.
- In 14 of 20 rows, lifetime borrows are equal to the borrows of last month.
  Thus the lifetime column mostly repeats the demand. `data_issues` shows this problem.
- The email must not tell the owner of a Fine or Very good book about wear. The code check enforces this rule.
- The email must not tell an owner that a patron found the book "overrated". Jev or the critic checks this rule.
  No code check enforces it.

### Result on the sample

The scorer keeps The Seven Husbands of Evelyn Hugo because of its demand.
The agent replaces it with The Housemaid. The reason is that the last patron wrote that the pages of The Seven Husbands of Evelyn Hugo are falling out.

## Monthly cost

The workflow runs one time each month. Each run records the tokens and the cost in USD for each call.
These values are in `decisions.json`, under `cost`.
The prices are from openrouter.ai/api/v1/models (Dec 2026). The prices are for 1M tokens:

| Model | Input | Output |
|---|---|---|
| gpt-5.5 | $5 | $30 |
| gpt-5.4-mini | $0.75 | $4.50 |

Jev gives its own cost.

These values are the mean of 3 live runs on the sample data:

| Step | Calls | Tokens in / out | USD for each run |
|---|---|---|---|
| Decision (gpt-5.5) | 1 | 2,712 / 1,116 | 0.0470 |
| Emails (gpt-5.4-mini) | 15 | 4,420 / 1,877 | 0.0118 |
| Jev gate | 15 | not given | 0.0004 |
| Critic | 0 | all emails passed the gate | 0 |
| **Total** | | | **0.059** |

| Scenario | Cost for each month |
|---|---|
| Normal month, 20 books | $0.06 |
| Worst case: the decision runs two times, and each email is rewritten and critiqued two times | approximately $0.14 |
| Decision on gpt-5.4-mini, not gpt-5.5 | approximately $0.02 |
| One library of 200 books (cost increases linearly with books) | approximately $0.60 |
| 1,000 libraries of 20 books | approximately $59 |
| OpenAI key only (no Jev, the critic runs on each email), measured | $0.08 |

The decision call is 80% of the cost. Almost all of this cost is output tokens: the reasons for 19 books and the reasoning.
At this scale, cost is not the limit. The limit is the quality of the decision.
Try a lower-cost decision model only if the golden set from Q3 shows no regression.
The critic did not run in the measured runs. Thus the worst-case critic cost is an estimate: approximately $0.0007 for each call.
Offline tests and `BOOKSY_FAKE=1` runs have no cost.

## Q2. Agents to add

1. Owner reply agent: This agent reads the replies from owners. It manages returns, or it puts the book forward for next month.
2. Acquisition agent: This agent selects the 15 new books. The new books fill the gaps in genres and demand.
3. Data quality agent: This agent gets missing titles and ISBNs from Open Library. It flags rows that are not correct.
4. Condition agent: This agent changes patron comments into repair or retire tasks. It runs before the decision.
5. Newsletter agent: This agent tells patrons which books stay and which books arrive.

## Q3. How to find decisions that are bad in a systematic way

- Before each run: Invariants stop the run if they fail.
  The invariants are: 5 books stay, all are from the shortlist, the genre limit is correct,
  and no owner has a book dropped for 3 months in sequence without a review.
- During each run: Record how frequently the agent changes the scorer pick, and in which direction.
  An increase in this rate is the first signal. Changes that always give preference to one genre are also a signal.
- In the next month: Compare the decisions with the results.
  The books that stay must have more borrows than the new books. Their ratings must stay the same.
  Record the number of books that stay but are in the bottom half of demand.
  Record owner complaints and patron requests for dropped titles.
  Send an alert after 2 bad months in sequence.
- Keep a golden set of months that a person labelled. Include edge cases, for example equal scores and missing data.
  Run the golden set after each change to the prompt or the model. If the results are worse, stop the deploy.
  Add each confirmed error to the golden set as a new case.

## Q4. How to match the style of each support agent

Keep the content separate from the style.
The facts come from the knowledge base and the account data.
The style comes from a style card for each agent.
A model writes the style card from approximately 200 of the best-rated replies of that agent.
The card gives greetings, sentence length, humour, how the agent says no, and the sign-off. A person edits the card.

Add 5 past replies from that agent as examples. Use the replies that are most similar and have CSAT 4 or more.
Put the card and the examples into one generation call with a cached prefix.
If no agent owns the ticket, use a house card. Make the house card from the best-rated replies of the team.

To evaluate, do a blind test. The agents select which of two replies they wrote.
A classifier that identifies the author is an automatic replacement for this test.
Fine-tune only when prompting cannot give better results. Each new or departed agent makes retraining necessary.

## Q5. How to flag replies that sound like a "corporate robot"

Use a cascade of three steps:

1. Phrase rules (less than 1 ms).
2. A small embedding classifier (approximately 10 ms).
3. An LLM judge, only for the replies in the middle band of uncertainty.

If a draft is flagged, rewrite it one time with the critique from the judge.
If the draft is flagged again, send it to a person.

Get the labels from these sources:

- Bot replies that caused "cold" complaints, low CSAT or an escalation.
- Human replies with CSAT 5, as the opposite labels.
- 500 borderline cases that a person labelled on 4 points:
  the reply acknowledges the person, answers the question, gives a next step, and sounds like the team.

Set the threshold for recall on known complaints at a fixed flag rate.
Each week, record the complaints for each 1,000 replies, the flag rate and the hand-off rate.
Train the classifier again each month.
