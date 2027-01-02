### Answering recall questions

**Decision (Keyword search within one car, quoted word for word):** "Any known problems with the jeep?" is
answered from the US safety agency's recall records. The app first settles which car is meant, then ranks only
that car's recalls by shared words, and shows up to three with a link to each. No language model is involved, so
no recall can be invented.

### How it was measured

Owners often write to the agency about a fault and name the recall they were sent. 600 such complaints became
questions; every sentence mentioning the recall, a dealer, a repair, or a diagnosis was removed, and the recall
named became the right answer. Settings were chosen on 201 of them; the table shows the other 399, about recalls
that do not appear in the first group.

| Ranking method | Right recall in top 3, all 13,833 recalls | Right recall in top 3, that car's recalls only |
|----------------|-------------------------------------------|-----------------------------------------------|
| Newest first | 0% | 61% |
| Shared words | 31% | 85% |
| BM25 (chosen) | 56% | 87% |
| Embeddings (Qwen3 0.6B) | 56% | 90% |
| BM25 with embeddings | 67% | 89% |
| The same, reordered by a reranker | 66% | 92% |

1. **Knowing the car:** This beats any search method. It lifts plain BM25 from 56% to 87%. The best setup adds
   about 4 points to that, which the test is too small to confirm, and needs two more models running next to the
   chat model.
2. **Saying no:** The model is worse at it. The 9B model was also asked to pick the matching recalls itself. Its
   first pick was right 69% of the time. With the right recall taken away, though, it admitted that none fitted
   in only 39% of cases. The app therefore never claims a match; it shows the closest records and lets the
   customer judge.

### What the answer does not claim

1. **That this car is affected:** Several Jeep Wrangler recalls cover right-hand-drive cars only. Each answer
   says that a recall covers certain cars, and that the VIN has to be checked with the dealer or the UAE
   ministry.
2. **That no recall means no problem:** 15 of the 100 cars are models that the US records do not know, and the
   app says so. Another 14 have no recall listed for their year.

### Limits

A complaint names one recall, though another may fit the fault just as well, so the true scores are probably
higher. The questions are written by US owners in English. Arabic questions are recognised, but get the most
urgent and recent recalls rather than the closest. Model names were matched to US names by hand in
`pipelines/recalls.py`, and a customer asking about a C-Class may see recalls for a version with another engine.

Raw numbers are in `experiments/results/retrieval.json` and `retrieval-pick-gpu-9b.json`.
