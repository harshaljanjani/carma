### Price estimates

**Decision (Measured, then left out of the assistant):** A price model trained on US listings is accurate in the US
and misleading in Dubai, so the assistant gives no opinion on prices. It shows the price a listing states, or says
there is none.

### Estimating US prices

Three ways to estimate an asking price were compared on 125,408 cars from sellers that were not in the training data.
Splitting by seller matters, since one dealer prices many similar cars the same way.

| Method | Typical error | Within 10% | Within 20% | Time to train and score |
|--------|---------------|------------|------------|-------------------------|
| Median of similar cars | 7.4% | 61% | 83% | 0.4 s |
| Linear regression | 8.3% | 58% | 85% | 9 s |
| Gradient-boosted trees (LightGBM) | 5.1% | 76% | 92% | 33 s |

On a sample of 400 of these cars, asking the 9B language model for a price gave a typical error of 39%, against 5.2%
for the trees. Language models are the wrong tool for this.

**Ranges (Conformal calibration).** A single number hides how unsure the model is, so it also gives a range meant to
contain the price 80% of the time. On unseen sellers it did so 79.6% of the time, up from 77.2% before calibration.
The average hides weak spots: 77% for rare models and 73% above $150,000.

### Why it is not in the app

Fourteen of the app's cars state a cash price. The US model, converted at the fixed exchange rate, was checked
against them.

Its typical error was 74%, and only 4 of the 14 estimates came within 20%. It put a Volkswagen Beetle advertised for
AED 32,000 at AED 105,318. Even for the ten whose model exists in the US data, the typical error was 34%.

The markets differ in import costs, specifications, and which cars are common, and some models sold in Dubai do not
exist in the US data. Fourteen cars are too few to learn a correction from. A wrong "this is overpriced" would cost a
customer or a dealer real money, so nothing is said. Dubai listings with a few thousand stated prices would change
this decision.

Raw numbers: `experiments/results/price.json` and `price-llm-gpu-9b.json`.
