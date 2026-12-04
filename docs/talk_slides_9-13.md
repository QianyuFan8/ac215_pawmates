# BetterPaws Milestone 2: Talk Script, Slides 9–13

Target length: about 5 minutes (~750 words at ~150 words per minute).

| Slide | Topic | Time |
|---|---|---|
| 9 | Ask | 1:00 |
| 10 | Retrieval experiments | 1:05 |
| 11 | Groups and Newsletter | 0:50 |
| 12 | Testing and debugging | 1:00 |
| 13 | Next steps | 0:50 |

---

## Slide 9 · Ask (≈ 1:00)

Now let's look at Ask, our question-answering feature.

Before any question comes in, we index the knowledge base once per run. The 23 vetted pages are split on their section headings into chunks of at most 900 characters, made of whole sentences, with up to 150 characters of overlap. That gives us 157 chunks, which we embed with MiniLM and store in ChromaDB.

Each question then goes through six steps. **First, a scope guard**: plain rules, before any model runs, catch questions about dosing, diagnosis, treatment changes and emergencies. **Second**, we run two retrievers on the same chunks: dense vector search and BM25 keyword search, top 20 each. **Third**, Reciprocal Rank Fusion merges the two lists. It uses ranks only, so we never have to make two different score scales comparable. **Fourth**, a cross-encoder reranks those 20 candidates. **Fifth, a sufficiency gate**: we keep at most four passages with a cosine score of at least 0.35. If none pass, we say there isn't enough information instead of guessing. **Finally**, Gemini writes the answer and cites a source number after every claim. If the model call fails, we fall back to an extractive answer.

## Slide 10 · Retrieval experiments (≈ 1:05)

So why is hybrid plus rerank our default? We tested four modes on 32 labelled questions.

Vector search alone is already strong, with a Hit@1 of 0.78. BM25 alone is weaker. The interesting row is hybrid fusion. It reaches a perfect 1.00 on questions that use clinical terms, but on everyday wording it drops from 0.70 to 0.55, because weak keyword matches push good dense matches down the list.

Adding the reranker recovers both. It's the best mode on every metric: Hit@1 of 0.81 and an MRR of 0.885. The cost is latency: about 1.2 seconds per query on the VM's CPU, roughly six times slower. For a caregiver asking a health question, we think that's a fair trade.

We read these numbers as a trend, not a precise result. With 32 questions, a single question is worth three points. We also know one miss: "hasn't pooped" doesn't match "constipation."

Separately, we tested the scope guard on 24 questions, 15 of which must be refused. It handled all of them correctly: accuracy, recall and precision were all 1.0.

## Slide 11 · Groups and Newsletter (≈ 0:50)

The community features use no model and no API key.

For **Groups**, we derive tags from the pet's profile. A CKD diagnosis gives kidney, renal diet and sub-Q fluids, and a pet over ten years old gets "senior." We compute the Jaccard overlap with each group's tags, within the same species only, and show the top three together with the tags that matched, so each recommendation explains itself. Users can also search, join, post, and report a post.

For the **Newsletter**, we turn the ZIP code into a town name, then search Google News RSS for the last 30 days. The radius sets the area: five miles is just the town, ten adds nearby towns, and 25 goes state-wide. The searches take turns, repeats are dropped, and we keep 30 items. Results are cached in Postgres for six hours, with a saved file as the offline fallback.

## Slide 12 · Testing and debugging (≈ 1:00)

For testing, we have 54 pytest unit tests across our five Python services, plus 9 frontend checks. None of them need a database or cloud access, because the stores, the LLM and the models are all stubbed. On every push, GitHub Actions compiles the code, runs a smoke test on our gold case, checks the data version, validates the compose config, and runs pytest for each service.

The table shows real bugs we hit. The build ran out of space on the default 10-gigabyte boot disk, so we resized it to 50. We got PERMISSION_DENIED because we used the project's name instead of its ID. Our organization doesn't allow API keys, so we switched to the VM's own identity. The report summary once showed only ids, because the ids came after the period and got dropped; we moved them inside the sentence. And the newsletter radius had no effect at all, because it was only part of the cache key. Now it actually sets the search area.

## Slide 13 · Next steps (≈ 0:50)

Finally, here's what we'll build next.

**First**, a Home page with the pet's profile and care team, support for several caregivers per pet, and optional photo evidence, which will need a vision-language model.

**Second**, a clearer report summary, especially in how conflicts and uncertainties are shown, and more synthetic cases beyond Mimi.

**Third**, deployment for real users: Cloud Run and Cloud SQL through GitHub Actions. The deploy workflow is already written, and we'll add multi-user roles.

To sum up: every line in a report traces back to a voice note, and every answer traces back to a source. Thank you, and we're happy to take questions.
