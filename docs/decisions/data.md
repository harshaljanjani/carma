### Data

**Decision (Two jobs, two pipelines):** Facts about the cars on sale are read from messy dealer text by a
language model and then checked against rules. Bulk data that is already in columns goes through plain SQL. A
model would add cost and errors to the second job, and rules make too many mistakes on the first.

### Reading dealer listings

The extractor was tuned on the 100 cars the app shows, so a fair test needs listings it had never seen. The repo
holds another 100 in `raw_dataset.csv`; 89 remain after removing one used by the app and repeated ads. They are
harder than most; electric range, top speed, and warranty limits are all written in km, instalments outnumber
prices, and "Black Edition" is not a colour.

| 89 unseen listings | Rules, shown correctly | Rules, found | Model, shown correctly | Model, found |
|--------------------|------------------------|--------------|------------------------|--------------|
| Colour | 24 of 39 | 24 of 30 | 26 of 31 | 26 of 30 |
| Mileage | 42 of 53 | 42 of 50 | 50 of 51 | 50 of 50 |
| Cash price | 15 of 15 | 15 of 26 | 24 of 24 | 24 of 26 |

The one invented mileage is a zero for a car that states none. Four of the five colour errors name a shade or
finish instead of the base colour, such as "light blue", and the fifth takes "Black Edition" for a colour. The
test led to one fix, so that "metallic blue" is no longer stored as "metallic"; the numbers above do not include
it.

The labels were written by a language model before the extractor ran, and no person has checked them yet. `uv
run streamlit run eval/label.py` opens a page for doing so.

### Loading 1.6 million US listings

`pipelines/listings.py` loads a public cars.com snapshot (CC BY 4.0) in about 3 seconds with DuckDB.

1. **Contract first:** The file's columns and types are checked before anything is written, so a changed source
   stops the load instead of filling the table with blanks.
2. **Nothing disappears silently:** Every row is kept, merged with another listing of the same car, or set aside
   with a reason. A test checks that the three add up to the rows that came in.

   | What happened to 1,614,161 rows | Rows |
   |---------------------------------|------|
   | Kept, one per car | 840,225 |
   | Merged, the same car listed again | 7,921 |
   | Set aside, not a used car | 759,913 |
   | Set aside, no price | 3,132 |
   | Set aside, no usable VIN | 2,185 |
   | Set aside; year, mileage, or price out of range | 785 |

3. **Safe to repeat:** Each file is remembered by its hash, so loading it twice changes nothing. A newer file
   updates a car and an older one does not.
4. **Less personal data:** Seller names, addresses, and VINs are never written to the clean table. A shortened
   hash replaces the car and the seller, which is enough to merge repeats and to keep one seller's cars on one
   side of a split. It is not full anonymity; someone who already has a VIN could hash it and look it up, so the
   table stays local.

### Limits

The snapshot covers a single day, so it cannot show how prices move or how a model ages. A scheduler was left
out; one file and one command do not need one.
