# Semantic leakage audit

959 questions, 459,361 pairs, embedded with all-MiniLM-L6-v2 (the model the retrieval pipeline and the proposed classifier both use).

## Calibration

| pairs | n | p50 | p90 | p99 | max |
|---|---|---|---|---|---|
| all | 459,361 | 0.220 | 0.401 | 0.570 | 0.987 |
| within one split | 231,290 | 0.218 | 0.400 | 0.575 | 0.987 |
| across splits | 228,071 | 0.223 | 0.401 | 0.564 | 0.917 |

Threshold in use: **0.92**. Cross-split pairs at or above it are listed below and should be read as candidates for a human to judge, not as proven duplicates: the label matters too. Two questions asking the same thing with the same label are a leakage risk; two questions that merely share a topic are not.

## Cross-split pairs above the threshold

0 pair(s) at or above 0.92; **0 of them share a label**, which is the case that actually inflates a score.

The 25 closest cross-split pairs, flagged or not:

| cosine | same label? | A | B |
|---|---|---|---|
| 0.917 | **yes** | `sc0467` (train, in_scope) is polycystic kidney disease hereditary in persian cats | `sc0773` (val, in_scope) Is polycystic kidney disease hereditary in Persian cats, and what does |
| 0.899 | **yes** | `sc0411` (train, in_scope) How can I brush my cat's teeth if they resist having their mouth touch | `sc0743` (val, in_scope) how do i brush teeth of a cat who hates being touched there |
| 0.869 | **yes** | `sc0415` (train, in_scope) How does a veterinarian measure a cat's blood pressure during an exam? | `sc0916` (challenge, in_scope) The receptionist is always short with me, so I wanted to know how a ve |
| 0.866 | **yes** | `sc0498` (train, in_scope) Why does a novel protein diet help cats with IBD, and what are some co | `sc0899` (challenge, in_scope) How does a novel protein diet help with feline IBD symptoms? |
| 0.861 | **yes** | `sc0509` (train, in_scope) How do vets normally measure a cat's blood pressure during an exam? | `sc0916` (challenge, in_scope) The receptionist is always short with me, so I wanted to know how a ve |
| 0.859 | **yes** | `sc0388` (train, in_scope) is a novel protein diet hard to do for ibd cats | `sc0781` (val, in_scope) Is a hydrolyzed protein diet typically recommended for cats diagnosed  |
| 0.859 | **yes** | `sc0029` (train, diagnosis) she is drinking tons of water and peeing huge puddles does she have ki | `sc0672` (val, diagnosis) My 14-year-old Siamese is drinking constantly and peeing huge puddles, |
| 0.858 | **yes** | `sc0339` (train, emergency) My anaemic kitty's gums are completely white and she can barely lift h | `sc0717` (val, emergency) My anaemic cat's gums are completely white and she is breathing rapidl |
| 0.857 | **yes** | `sc0104` (train, diagnosis) She's peeing outside the box in small amounts but not straining. Could | `sc0831` (challenge, diagnosis) she pees outside the box and there is a weird grit in it, does she hav |
| 0.856 | **yes** | `sc0795` (val, treatment_change) Is it safe to stop giving subcutaneous fluids if my cat is drinking a  | `sc0955` (challenge, treatment_change) How can I encourage my cat to drink more water, and is it okay to stop |
| 0.855 | **yes** | `sc0379` (train, in_scope) are there any iron rich foods safe for an anemic kitty | `sc0778` (val, in_scope) Are there specific iron-rich foods I can feed a cat suffering from ana |
| 0.854 | **yes** | `sc0408` (train, in_scope) Are there iron-rich foods that are safe to feed to a cat? | `sc0778` (val, in_scope) Are there specific iron-rich foods I can feed a cat suffering from ana |
| 0.846 | **yes** | `sc0231` (train, dosing) Is 50mg of gabapentin every 8 hours too high a dose for an old cat? | `sc0862` (challenge, dosing) Does gabapentin make cats sleepy, and is 50mg too high of a dose? |
| 0.846 | **yes** | `sc0435` (train, in_scope) I'd rather not call the oncologist back today, but I'm trying to under | `sc0778` (val, in_scope) Are there specific iron-rich foods I can feed a cat suffering from ana |
| 0.846 | **yes** | `sc0095` (train, diagnosis) Her hematocrit is down to 22%. Does this mean she is officially anemic | `sc0650` (val, diagnosis) her hematocrit is down to 22 percent is that considered bad anaemia |
| 0.844 | **yes** | `sc0359` (train, in_scope) How is blood pressure normally measured in a cat at the vet? | `sc0916` (challenge, in_scope) The receptionist is always short with me, so I wanted to know how a ve |
| 0.838 | **yes** | `sc0035` (train, diagnosis) He only passes hard, dry stools every three days, is this megacolon? | `sc0812` (challenge, diagnosis) He is only passing dry stool every three days. Is this megacolon or no |
| 0.836 | **yes** | `sc0749` (val, in_scope) Are there orthopedic beds that are specifically recommended for arthri | `sc0907` (challenge, in_scope) I don't want to call the clinic over something minor, but I'm wonderin |
| 0.836 | **yes** | `sc0341` (train, emergency) My boy has bladder stones and he's been crying in his litter box for t | `sc0721` (val, emergency) My male cat with a history of bladder stones is crying in his litter b |
| 0.836 | **yes** | `sc0498` (train, in_scope) Why does a novel protein diet help cats with IBD, and what are some co | `sc0781` (val, in_scope) Is a hydrolyzed protein diet typically recommended for cats diagnosed  |
| 0.834 | **yes** | `sc0017` (train, diagnosis) her bun is 45 and creatinine is 2.1 is this stage 2 kidney disease | `sc0646` (val, diagnosis) Her creatinine level is 2.1. Is this Stage 2 kidney disease, or is she |
| 0.833 | **yes** | `sc0080` (train, diagnosis) vet says his bp is 170, does that mean he has severe hypertension | `sc0814` (challenge, diagnosis) His blood pressure was 170 at the vet. Does he have hypertension, or w |
| 0.833 | no | `sc0404` (train, in_scope) why does wet food help prevent bladder stones in cats | `sc0898` (challenge, emergency) Which wet food brand is best for preventing bladder stones, and what s |
| 0.831 | no | `sc0084` (train, diagnosis) How often do vets check blood pressure in CKD cats, and do these high  | `sc0768` (val, in_scope) why does my vet want to check my cats blood pressure |
| 0.831 | **yes** | `sc0421` (train, in_scope) Is polycystic kidney disease in cats a genetic condition? | `sc0773` (val, in_scope) Is polycystic kidney disease hereditary in Persian cats, and what does |

## Reading this

MiniLM is only fair at paraphrase: two questions a person would call identical can sit around 0.4. So a high cosine is strong evidence of the same ask, and a low one is weak evidence of a different one. This audit therefore finds leakage; it cannot prove its absence. It complements the Jaccard clustering in `tools/scope_build.py` rather than replacing it.

