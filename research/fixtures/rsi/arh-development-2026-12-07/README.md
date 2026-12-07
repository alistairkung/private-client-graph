# ARH Cases for RSI development

This package contains the six distinct synthetic Benchmark v5 Cases admitted
by the prospective ARH study on 6–7 December 2026 (Hong Kong time). The roster
is for RSI development and diagnosis. It includes Cases whose independently
qualified references were usable even though the original construction
objective or study eligibility gate was unmet.

| Synthetic history | ARH cohort requested | Construction objective | Original ARH status | Formal Evidence targets |
| --- | --- | --- | --- | ---: |
| [Benton](cases/41b19bd95a4cf6ce436c16515ad2c819/sources.json) | Mechanism A | Completed | Enrolled | 14 |
| [Harrington](cases/37cff8cb7b08c00ccb46a4091b8cf4d2/sources.json) | Control B | Completed | Enrolled | 12 |
| [Vance](cases/66fae99e41590acc1375d3f5e3224405/sources.json) | Mechanism B | Incomplete | Ineligible | 11 |
| [Smith](cases/5b5ec21634d6ab24e313160acc343812/sources.json) | Control A | Incomplete | Ineligible | 11 |
| [Stafford](cases/d4ca72de2043aaae0057fe5fc8f24f66/sources.json) | Mechanism B | Incomplete | Ineligible | 9 |
| [Fairfax](cases/1732f3d14e4dce42dc98bc6d6147104e/sources.json) | Mechanism B | Completed | Eligibility unassessed at closure | 7 |

Fairfax subsequently failed the retained matching review. Its seven formal
Evidence targets and relationship mix do not match Control B under the frozen
criteria. The original round has two enrolled histories with 26 targets.
This development package has six histories with 64 targets in total.

## Use in development

- `manifest.json` identifies the ordered Case list, original execution revisions,
  admission and reference digests, and per-Case data files.
- `cases/<case_id>/sources.json` contains the exact ordered frozen Sources. Give
  only this file to a candidate performing extraction or graph construction.
- `cases/<case_id>/reference.json` contains the original qualified Benchmark v5
  `Reference`, including canonical relationships and formal Evidence alternatives.
  Keep it with the evaluator and exclude it from the candidate's inputs.

Use the same Cases and references for both sides of a development comparison.
Keep independent final Evaluation on its existing separate population.

This directory supplies sample data. Current live fixed-roster RSI requires a
native Benchmark v4 development snapshot. These Benchmark v5 Cases can be used
for development diagnostics and native v5 scoring. Selecting them for the live
RSI campaign runner requires a separately reviewed integration and exact grant.
Original Case replay continues to use the original revision and private journals.
