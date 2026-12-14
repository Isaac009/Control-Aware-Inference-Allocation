# Follow-up observation check

**13 December 2026 · after branch audit, before diagnostic replay**

The strict branch audit detected different observation hashes for client B between the single and double denials in case 1, draw 1, at the first recapture. Both branches had identical executed commands and state hashes. The double denial discarded this view. In this case all eight B denial recaptures differ from the original fleet view. The corresponding recaptures match for the other six cases. This could affect the actions of the single denial and the score of always switching. The cue keeps A in case 1.

Retain all originals and report the exact discrepancy, including an analysis omitting case 1. Repeat all four draws of that case once with the same keys and all six histories. Recreate the prefix from the episode start for each draw, avoid restoring a snapshot at the intervention, and move the six roles to different workers. Compare the first recapture to live whenever the commands match. Compare histories, timing-independent commands and terminal flags with the original. Report differences and any remaining unmatched observations. Use this repeat only as a diagnostic. Do not replace any original result or add independent samples.
