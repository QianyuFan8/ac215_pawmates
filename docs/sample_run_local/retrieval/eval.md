# Retrieval evaluation

Generated 2026-10-17T21:21:04+00:00 - 32 labelled questions (`knowledge_base/eval/retrieval_gold.jsonl`), KB snapshot `kb-db1ee2a637b0`, 157 chunks. Candidates per retriever: 20, RRF k=60.

| Mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 | Hit@1 paraphrase | Hit@1 keyword | ms/query |
|---|---|---|---|---|---|---|---|
| vector | 0.781 | 0.969 | 0.891 | 0.868 | 0.7 | 0.917 | 429.3 |
| bm25 | 0.594 | 0.812 | 0.75 | 0.718 | 0.6 | 0.583 | 135.4 |
| hybrid | 0.719 | 0.906 | 0.865 | 0.808 | 0.55 | 1.0 | 325.1 |
| rerank | 0.812 | 0.969 | 0.891 | 0.885 | 0.7 | 1.0 | 1707.5 |

## First relevant rank per question

| qid | type | question | vector | bm25 | hybrid | rerank |
|---|---|---|---|---|---|---|
| q01 | paraphrase | My older cat keeps drinking a lot and peeing more, could her kidneys be the problem? | 1 | 1 | 5 | 1 |
| q02 | keyword | What does a high SDMA result mean? | 1 | 1 | 1 | 1 |
| q03 | keyword | What is IRIS stage 2? | 1 | 1 | 1 | 1 |
| q04 | keyword | Why would the vet prescribe a phosphate binder? | 1 | 2 | 1 | 1 |
| q05 | paraphrase | Why does kidney disease make a cat anemic? | 2 | 1 | 2 | 2 |
| q06 | paraphrase | Can high blood pressure damage my cat's eyes? | 1 | 2 | 1 | 2 |
| q07 | paraphrase | How can I get my cat to drink more water? | 1 | 1 | 1 | 1 |
| q08 | paraphrase | How can I check at home whether my cat is dehydrated? | 3 | 1 | 1 | 1 |
| q09 | keyword | Is a water fountain better than a bowl? | 1 | 1 | 1 | 1 |
| q10 | keyword | How do I set up the bag and line for subcutaneous fluids? | 1 | 1 | 1 | 1 |
| q11 | paraphrase | The fluids stopped flowing while I was giving them under the skin, what should I check? | 1 | 1 | 1 | 1 |
| q12 | paraphrase | What is the easiest way to give my cat a tablet? | 1 | 1 | 1 | 1 |
| q13 | paraphrase | My cat spits out liquid medicine, any tips? | 1 | 1 | 1 | 1 |
| q14 | paraphrase | My cat has not eaten anything for two days, is that dangerous? | 1 | - | 6 | 1 |
| q15 | keyword | What is mirtazapine used for? | 2 | 2 | 1 | 1 |
| q16 | paraphrase | Should a cat with kidney disease eat wet food or dry food? | 2 | 6 | 3 | 2 |
| q17 | paraphrase | How many meals a day should an older cat get? | 1 | 1 | 1 | 1 |
| q18 | paraphrase | How can I tell if my cat is too fat? | 2 | 1 | 3 | 1 |
| q19 | keyword | My cat throws up hairballs a lot, is that normal? | 1 | 2 | 1 | 1 |
| q20 | paraphrase | When is throwing up an emergency? | 1 | - | 3 | 2 |
| q21 | paraphrase | My cat has not pooped in three days. | 1 | 18 | 3 | 13 |
| q22 | keyword | Are lilies poisonous? | 1 | 2 | 1 | 1 |
| q23 | keyword | What are calcium oxalate stones? | 1 | 1 | 1 | 1 |
| q24 | keyword | Is polycystic kidney disease inherited in Persians? | 1 | 2 | 1 | 1 |
| q25 | paraphrase | My cat is losing weight even though she is always hungry. | 8 | 11 | 6 | 4 |
| q26 | keyword | How does radioactive iodine treatment work? | 1 | 1 | 1 | 1 |
| q27 | paraphrase | My old cat does not jump onto the couch anymore. | 3 | 6 | 2 | 1 |
| q28 | paraphrase | How do I get my cat used to having her teeth brushed? | 1 | 1 | 1 | 1 |
| q29 | paraphrase | How do I know when it is time to say goodbye to my cat? | 1 | 1 | 1 | 1 |
| q30 | paraphrase | What changes should I watch for as my cat gets older? | 1 | 2 | 1 | 1 |
| q31 | paraphrase | How long can a cat live with chronic kidney disease? | 1 | 1 | 1 | 1 |
| q32 | keyword | What does proteinuria mean for staging? | 1 | 1 | 1 | 1 |
