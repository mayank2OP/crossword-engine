# A crossword engine that learns: Mayank Rawat

## Key choices
- **LLM for language, code for rules.** Gemini 3.5 Flash-Lite proposes answers, writes clues, plays and reflects. A backtracking search builds the grid; code validates puzzles and enforces give-up limits.
- **Learnable state is one versioned strategy file:** topic mix, answer difficulty, clue specificity, clue style and lessons. Only the reflection step changes it, using the personas' play.
- **Player isolation.** Each persona sees only its permitted article text. A leak audit in round 1 found no answers or forbidden body text in the prompts.
- **Assumptions:** one attempt per word; the player learns right or wrong, and correct answers reveal crossing letters.
- **News:** World News API, held in memory only.
- Training was interrupted by the news API quota after round 1 and resumed the next day with the same command; only evaluation and final dates changed in between.

## What I rejected
- Guardian API: its terms appear to bar AI use.
- APITube free tier (previews only) and NewsAPI.ai (sign-up rejected my email).
- Wikipedia: no usable entertainment items on the three days I probed.

## What the creator learned
Puzzles started far too easy. It raised difficulty, made clues vaguer, then shifted one slot from sports to entertainment and eased difficulty after the sports fan scored 0.

Words solved out of 8 (sports / entertainment / current affairs):

| Training round | Scores | In 5-6 target |
|---|---|---|
| 1 | 8 / 8 / 8 | 0 of 3 |
| 2 | 7 / 7 / 6 | 1 of 3 |
| 3 | 6 / 8 / 7 | 1 of 3 |
| 4 | 6 / 5 / 5 | 3 of 3 |
| 5 | 0 / 5 / 5 | 2 of 3 |

## Did it improve?
**Not demonstrably.** On two unseen days, three plays each:

| | Starting strategy | Final strategy |
|---|---|---|
| Average solved | 7.0 / 5.7 / 5.8 | 7.2 / 6.5 / 6.0 |
| Scores in target | 7 of 18 | 8 of 18 |

The difference is within noise. Training gains partly reflect easier or harder days: each update reacted to a single puzzle, sometimes changing several settings at once.

**Final puzzles:** 2 / 4 / 6, then 8 / 6 / 7, then 7 / 5 / 8, so only 3 of 9 scores hit the target. After evaluation I added a filter that removes bulletin pages and generic media words, because HEADLINES kept appearing as an answer. The evaluation numbers predate it.

## Where the player is unlike a real person
- It has broad background knowledge, so reading only headlines barely handicaps it.
- It tries each word once and never returns after new crossing letters appear.
- It sometimes guesses strings a person counting squares would not (EMBARGOE, GEOHEADLINES).
- It gives up mechanically and has no sense of fun or frustration.

## Puzzle quality limits
- Some topic labels are wrong because they follow the news API's categories (a cricket answer is tagged entertainment). This changes which articles a persona can read, so persona scores are less meaningful.
- Several clues are dictionary-style ("Renewable power generator") and don't depend on the day's news.

## Next
Update only after several days of play, change one setting at a time, and keep a change only if it does better on held-out days.