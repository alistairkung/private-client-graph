# RSI coding execution recovery

The three rounds in the first study to reach intervention dispatch stopped before
an application edit. OpenCode emitted a typed file read, returned its result
to the model, and hit the trusted relay limit before dispatching the next
request. No candidate reached independent admission or paired Evaluation.

## Retained request measurements

The sizes below use the old relay's ASCII JSON serialization. System content
occupied 9,614 bytes and the tool schemas occupied 12,488 bytes in every
production request. The first three intervention prompts used 1,353, 2,026
and 1,323 bytes including coding instructions and acceptance criteria. The
coding provider ran with thinking disabled and the retained requests contained
zero reasoning bytes.

| Round | First body | First reported input / output tokens | Added file result | Second body | Second body plus framing |
| --- | ---: | ---: | ---: | ---: | ---: |
| R1 | 23,712 B | 5,543 / 68 | 7,311 B | 31,415 B | 35,511 B |
| R2 | 24,385 B | 5,660 / 121 | 7,497 B | 32,585 B | 36,681 B |
| R3 | 23,682 B | 5,523 / 106 | 8,374 B | 32,680 B | 36,776 B |

The denied requests have no provider token receipt. Each exceeded the
32,768 ASCII-byte allowance after adding 4,096 bytes of framing. At the
first-request byte-to-token ratios, their input would have been approximately
7,300–7,600 tokens, before differences in source tokenization. OpenCode's old
advertised limit was 32,768 context tokens and 4,096 output tokens. It could
send the continuation well before reaching its compaction threshold. Each
actual first call settled at US$0.05947392 against the grant. The denied calls
were stopped before reservation or dispatch.

The first standalone pilot also hit the old boundary on its fifth request.
The second and third standalone pilots used a 96,000-byte relay bound and
OpenCode's explicit 14,336-token input window with compaction. The third
completed 21 coding exchanges and sent requests as large as 54,944 bytes
before framing. Its typed coding, independent admission and paired exact
Evaluation are historical feasibility evidence. The production intervention
prompts and first source reads were larger than the early turns of those
pilots.

## Opt-in coding authority

The `compacting-v1` profile uses the pinned OpenCode 1.19.6 configuration with
24,576 context tokens, 14,336 input tokens, 8,192 output tokens and a 3,072-token
compaction reserve. OpenCode may compact and prune its own context. The
trusted relay caps ASCII JSON plus framing at 96,000 bytes and checks reported
input against the 96,000-token reservation. The byte gate and billed token
bound serve different purposes. Every request, including a compaction request,
uses one of at most 24 paid coding slots. A request over the gate is denied
before transport and records guidance to use smaller file ranges or compact
earlier. If delivery is uncertain, the reservation stands and the relay stops
that invocation. A session that produces no edit fails the coding stage.

Existing calls keep the old coding profile unless the owner binds the new
profile in the grant. Model, network, filesystem, credential, sealed workspace,
trusted tests, graph execution and semantic judging controls keep their
existing dispatch and replay boundaries. The relay uses the coding profile
from the same implementation grant used for capacity, settlement and receipts.

## Authorize one retained contrast

A recovery grant binds one closed, untested round and its failed implementation
receipt. The donor must have a settled independent baseline, sealed
termination, no promotions or treatment dispatches, and an unused one-time
transfer of its remaining authority. Use a fresh baseline-only candidate
checkout and the original roster. The prior implementation failure and the
donor journals remain immutable.

The runner imports the exact round and checks its scientific digest and Git
lineage before the first reasoning turn. The Coordinator can resolve the
existing round through implementation and trusted admission, then use the
original canonical paired Evaluation. It can close an implementation or
admission failure as untested. A new hypothesis or change to the original
success criteria requires a different owner commitment. After a canonical
result, interpretation and provisional promotion still use the usual policies.

The proposed first recovery binds R2, which committed a +0.01
Evidence-adjusted F1 effect against the baseline. Its exact file scope comes
from its own intervention specification. R1 and R3 remain untested and need
separate review of how their committed thresholds map to paired deltas before
authorization. Fixed-roster results still require an independent cohort for a
generalization finding.

The private recovery bundle contains the read-only preflight and exact
historical envelope replay. Neither requires an inference credential or
creates spending authority. The production launcher requires a separate
approval for the frozen digest. Historical full study replay uses each
study's reviewed execution revision.
