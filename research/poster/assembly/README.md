# FTEC5660 poster · A0 assembly proof

The one-page, 841 × 1189 mm portrait proof places the current section assets at 100% of their standalone print scale. The usable width is 793 mm within 24 mm side margins. The author byline follows the names in the team’s *PCG Project Planning Revised v2*, Question 1. The masthead uses the established Forest palette and Public Sans. It places the former headline findings at their existing point of use in Section II.B rather than repeating superseded figures at the top.

| Region | Top from sheet edge | Height | Source |
| --- | ---: | ---: | --- |
| Masthead | 18 mm | 95 mm | [Editable masthead](masthead.html) |
| I · Build | 121 mm | 305 mm | [Product showcase and editorial-lanes architecture](../sections/build/README.md) |
| II.A · Evaluation methodology | 433 mm | 239 mm | [Frozen methodology proof](../sections/evaluate-methodology/README.md) |
| II.B · Experimental results | 676 mm | 260 mm | [Rendered three-chart edition](../sections/evaluate-results/README.md) |
| II.C · Towards autonomous benchmark construction | 939 mm | 45 mm | [Authoring loop and preliminary qualification](../sections/automation-allocation/README.md) |
| III · Automate | 991 mm | 192 mm | [Refined RSI, paired outcomes and integrated vision](../sections/rsi-hierarchy/README.md) |

The modules occupy 1,136 mm and the intervening gaps use 29 mm. Act II occupies 544 mm of module height, about 47% of the usable sheet. Build occupies about 26% and Automate about 16%. The used vertical interval is 18–1,183 mm. See the [editable placement grid](layout.json).

## Composition review

- The large product capture and architecture establish what PCG does and why documentary proof matters. The eye then follows the three chart comparisons and the benchmark-wide documentary gains into the authoring and RSI loops.
- Act II has the highest reading load. Much of the II.B text measures 15–17 pt in the assembled PDF, with some labels around 14 pt. Check the scatter point identifiers, measurement notes and small graph labels in the Build capture at 100% print scale. The chart band keeps its full 185 mm height. Vector text remains selectable in the assembled PDF.
- Ground-truth role names appear both in the II.A diagram and in its icon key. The Section II.A tracker already records this polish item. The v4 matched roster is introduced in methodology and repeated as scope in the results band. Some replay is necessary for stand-alone diagrams. The assembled version could shorten the second explanation while keeping the v4, v5, U8 and RSI populations distinct.
- Build repeats the value of verifiable Evidence in the product prose and the screenshot context. Its workflow strip repeats several of the handoffs in the larger architecture figure. The II.B chart commentary and documentary-gains note can make room for a separate interpretation band while retaining the measured deltas, bounds and comparators.

## Proposed Key Learnings allocation

Insert a full-width **793 × 120 mm** band after II.C, before Act III. This is **10.3%** of the 793 × 1,165 mm usable area. It sits where readers can synthesize the methodology and experimental findings before seeing how the research process is automated. The current proof uses the space budget below as its baseline. The proposed shorter modules need a separate print-fit check.

| Region | Current height | Learning-band option | Potential saving |
| --- | ---: | ---: | --- |
| Masthead | 95 | 70 | **25 mm** by moving the byline beside the course line and closing up the title stack |
| I · Build | 305 | 266 | **39 mm** by moving the four practitioner workflow labels into the showcase as a single line, trimming repeated context, and tightening the graph crop’s outer framing |
| II.A · Methodology | 239 | 216 | **23 mm** by removing duplicate reviewer labels, consolidating captions and tightening the bands. Keep the loop, independent qualification, proof equation and v4 population |
| II.B · Results | 260 | 246 | **14 mm** from the gains strip and repeated interpretation. Keep all three chart allocations, the metric bounds and the separate U8 limitations |
| II.C · Authoring | 45 | 35 | **10 mm** by folding the introductory sentence into the qualification caption and tightening the horizontal layout around the existing loop and counts |
| III · Automate | 192 | 192 | The RSI architecture, two trial outcomes and future-state panel retain their full allocation |
| Assembly gaps | 29 | 20 | **9 mm** by tightening subsection seams, with the act breaks visually distinct |
| Key Learnings | — | 120 | Full-width interpretation band |
| **Total usable height** | **1,165** | **1,165** | **120 mm reassigned** |

A 15% band would require about 175 mm. Start with 120 mm and check that the Build crop and II.A insets are still readable before seeking the additional space. Learning copy belongs to a separate review.

## Reproduce the proof

Run from the repository root. Use Chrome/Playwright for the new cover and latest section sources and Python with `pypdf` for vector assembly. The three repository PDFs referenced in `layout.json` are the exact I, II.A and II.B inputs.

```sh
proof_dir="$(mktemp -d /tmp/pcg-poster-assembly.XXXXXX)"
node research/poster/assembly/render-masthead.cjs "$proof_dir/masthead.pdf"
node research/poster/sections/automation-allocation/render.cjs "$proof_dir"
node research/poster/sections/rsi-hierarchy/render.cjs "$proof_dir"
python3 research/poster/assembly/assemble.py --proofs "$proof_dir" --output "$proof_dir/pcg-a0-assembled-proof.pdf"
pdftoppm -singlefile -r 150 -png "$proof_dir/pcg-a0-assembled-proof.pdf" "$proof_dir/pcg-a0-assembled-proof"
```

The assembly checks each input’s page size and one durable content label. The output was visually inspected as a complete sheet and checked as a single exact A0 page. A physical test print remains part of final review.
