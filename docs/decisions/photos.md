### Reading colours from the photos

**Decision (Fill the gaps from the photo, once, offline):** Only 22 of the 100 listings state the car's colour
and 35 its body type, so a search for white cars missed most of them. A vision model now reads both from the
photo when the dealer left them out. What the dealer wrote always wins, and a fact from a photo is marked as
such in the catalog.

| | Stated by the dealer | Added from the photo | Right among those added | Known now |
|---|---|---|---|---|
| Colour | 22 | 68 | 65 of 68 | 90 |
| Body type | 35 | 58 | 49 of 50 that were labelled | 93 |

For customers, a search for white cars now finds 27 of the 29 instead of 6. Over white, black, gray, silver,
blue, and red, the searches find 80 of 91 cars instead of 19, and show 3 cars of another colour.

### Why it is done this way

1. **Once, ahead of time:** The 9B model reads the photos on a GPU, and the answers are stored in `photos.json`.
   Reading them during a chat would need a vision model next to the chat model on a CPU, for an answer that
   never changes.
2. **Fixed lists:** The model may only pick from 13 colours and 8 body types. Photos carry dealers' banners with
   phone numbers and offers, and text in a picture could try to steer the model just as text in a listing can. A
   fixed list leaves no room for either to reach a customer.
3. **Only clear outside views:** Anything else is left empty. One listing shows only the red seats; the model
   called the car red while also saying that no car was in view.

### A mistake it found

Two listings say "Red / black interior" and "White/Black Interior". The answer key used for the search tests had
recorded those as the colour of the car, which the photos show to be white and blue. The key is corrected.

### Limits

The labels come from a second language model that looked at each photo without seeing the first one's answer. No
person has checked them, and gray against silver or dark blue against black is often a matter of opinion, so
some photos accept two names. Photo search ("one that looks like this") was not built; with 100 cars, colour and
body type already narrow the list enough.

Raw numbers are in `experiments/results/photos-gpu-9b.json`, and the labels in `experiments/photos/labels.json`.
