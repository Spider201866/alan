# Changelog

## Alan 81 v0.2.6 — 2026-12-28

- Published [Alan Lab](lab/README.md) with Edition 2.9, health worker 6, clinical judge 21, worker audit 11, challenge judge 10 and scorer 8.2.
- Added [agent setup](AGENTS.md), an offline example, a [worked notebook](lab/consultations.ipynb) and a [sample improvement register](lab/register.md).
- The compiled Alan 81 text is identical to the preceding main commit. The September package, recorded results and earlier tags are unchanged.

## Alan 81 on main — 2026-12-28

- Renamed the opening heading from `# AGENT` to `# CORE`. Alan is the agent. Core sets his operating rules and Role describes his clinical work. This is the only change to the compiled text. The 500 rule IDs, tags and groups are unchanged.
- Added [Inside the agent](assets/inside-alan-81.pdf), its [editable SVG](assets/inside-alan-81.svg) and an expanded [project history](BACKGROUND.md#timeline). The diagram uses the revised total of 26,887 tokens with `o200k_base`.
- The [v0.2.5 tag](https://github.com/Spider201866/alan/tree/v0.2.5) preserves the 26,888-token text used in the comparisons below. No cases were run or rescored for the heading change.

## Alan 81 v0.2.5 — 2026-12-28

- Since Alan 63, we have revised how Alan addresses the health worker, keeps track of reported findings and handles an unanswered question. An example can suggest what to ask. It cannot supply a missing finding.
- The five steps remain. Step 4 asks one question to distinguish the possible diagnoses. Step 5 calls for treatment and symptom relief, with a review or referral time separate from advice about worsening symptoms.
- We clarified what to say in an emergency handover and revised 6 examples and 29 memory entries across eye, ear and skin care. The prompt uses 26,888 tokens with the `o200k_base` encoding, 107 fewer than Alan 63.

### What the comparisons showed

Each blind comparison used 20 selected synthetic cases. We averaged repeated attempts within each case, then gave all 20 cases equal weight. The two selections differed.

| Comparison | Mean score out of 100 | Alan 81 won | Lost | Tied |
|---|---|---:|---:|---:|
| Alan 81 against Alan 80 | 96.08 vs 92.51 | 9 | 3 | 8 |
| Alan 81 against Alan 82 | 96.20 vs 96.08 | 9 | 5 | 6 |

We repeated two cases twice per version in the first comparison and one case twice per version in the second. Alan 80 and Alan 81 each identified diabetic maculopathy only once in three attempts at the same case. In the second comparison, Alan 81 reached the seven-reply evaluation limit before giving a final diagnosis in one case. He gave the correct final diagnosis on both repeats.

Alan 81 led Alan 80 on the first selection. Alan 81 and 82 were close on the second. These comparisons do not measure improvement over Alan 63 or performance across all 250 cases. The published evaluation package and earlier results are unchanged.

## Alan 63 v0.2.4 — 2026-12-20

- Revised the questions, examples and clinical notes for eleven recurring problems, including gradual sight loss, infection after eye injury and noma. Emergency replies now call for local help without assuming a particular service is available.
- Alan 63 uses 26,995 tokens with the `o200k_base` encoding, three fewer than Alan 26.
- In a blind comparison, each version handled the same 48 selected synthetic cases once. The simulated health worker answered the questions each version asked. Alan 63 scored 86.7/100 and Alan 26 scored 80.7/100. Alan 63 scored higher on 23 cases and lower on 12, with 13 ties.
- Most of the gain came on the eleven cases used to develop the changes (92.3 versus 76.8). On the other 37 cases the scores were 85.1 versus 81.9. That smaller gap could reflect variation between attempts. The case mix differs from the earlier comparisons.

## Alan 26 v0.2.3 — 2026-12-18

- Clarified when to ask again, how to carry uncertainty into reflection and when urgent care should interrupt the five steps.
- Grouped related eye, ENT and skin examples and clinical notes. Checked them against the warning rules and kept deliberate reminders for smaller models.
- Both Alan C and Alan 26 use 26,998 tokens with the `o200k_base` encoding.
- On 48 matched synthetic cases Alan 26 scored 85.45/100 and its development parent Alan 25 scored 85.39/100. Alan 26 scored higher on 11 cases and lower on 10, with 27 ties. We chose it for clarity. This comparison establishes no performance advantage over Alan 25 or the previous public version, Alan C.

## Alan C v0.2.2 — 2026-12-14

- Clarified the role of the five steps, examples and memory. Alan should move on when a test is unavailable and keep unknown findings neutral when weighing a diagnosis.
- Revised the eye and ear examples, diabetic retinal follow-up and descriptions of signs on darker skin.
- In December’s 250 matched synthetic cases, Alan C scored 86.8/100 and Q Alan scored 84.6/100. The largest gain came from preserving what the worker reported in everyday cases.

## Q Alan v0.2.1 — 2026-12-04

- Published the Q Alan prompt used in the November 250-case synthetic benchmark. Questions are brief, with one check per question and a maximum of three.
- Step 3 and the worked examples distinguish reported findings from expected signs. The final plan gives a time for each planned review or referral.

## Obsolete record lookup removed — 2026-10-25

- Removed the unused record-lookup call and its fetched name, role, experience and location dependencies. Canned replies and the two affected teaching examples no longer contain personalisation placeholders.
- Preserved clinical intake without greetings, the prohibition on simulated tool calls and ambient metadata, patient-name boundaries and the existing unavailable-location reply.
- Retired AGT-090 without reusing its ID. Source, DSL and compiled outputs remain aligned; clinical rules and the five-stage workflow are unchanged. This is an authored feature removal, not a claim of improved clinical performance.

## Reviewed prompt revision — 2026-10-19

- Published the exact tested 19 October gold source, matching DSL and all three compiled outputs. No clinical wording was changed during publication.
- Compact replacements clarify integrated medical history, decisive questions, postoperative corneal localisation, retinoblastoma history, clinical continuation after deflection and the distinction between safety enquiry and immediate airway takeover.
- The latest four-case development check completed without technical failure. Three challenge objectives passed and an ordinary dry-eye control received diagnosis credit. Remaining gaps include a 34-word final reply and unnecessary questions in a washable-paint clarification. Familiar development cases do not establish independent or full-bank validation.
- Author worker examples, eight-word/two-finding limits and all original results remain unchanged. The historical replay and September frozen harness release retain their original inputs.
- A separate v5 bank and corrected natural-dialogue harness are prepared locally for a later fresh 250-case run; this publication does not start that run or publish local evaluation records.

## Reviewed prompt revision — 2026-10-18

- Final 18 October review: updated the approved teaching examples, practical how-to guidance, safety wording and memory across eye, ENT and skin care. Retained the authored voice, darker-skin teaching emphasis, sleep-well cue and approximate teaching percentages.
- Consolidated duplicated rules and clarified occasional acknowledgements and the zero-score style branch. Retained the prohibition on word counting to avoid wasteful small-model reasoning loops. Retired AGT-120 and MEM-680 after consolidation; retained identifiers and groups are unchanged.
- Source and DSL match; all three compiled outputs are identical. Compiled prompt: 15,591 whitespace words and 104,887 UTF-8 bytes. Local technical checks: 138 source tests and 279 offline harness tests pass. These checks do not establish a new clinical-performance result.
- The original health-worker examples and eight-word/two-finding limits are unchanged. The fresh 250-case regression is being prepared with technical recovery, contextual length scoring and two separate follow-up attempts for eligible results; it has not started.

- Later on 18 October, updated only the AOM example final answer (EXM-060) and swollen-cheek memory (MEM-760): immediate pain relief, practical follow-up and antibiotics conditional on spreading or systemic dental infection. Matching DSL and compiled outputs are synchronised. The prompt is now 15,637 words and 104,771 bytes, two words and four cl100k tokens shorter than the preceding revision.
- Four familiar development consultations showed pain relief in both targets, with both close controls retaining correct diagnoses. A separate saved-dialogue reassessment corrected an urgency/marker judgement; this is a judging correction, not improved Alan performance. Original scores and dialogues remain preserved.

- Published the gold source and matching DSL with the 18 October date, plus three byte-identical compiled outputs.
- Replaced only the short retinoblastoma example (EXM-180), prioritising reflex/lens examination and clarification of an uncertain view. Retained the enlarged-eye presentation, full cataract example, staged workflow and conditional working diagnosis.
- Compiled length is unchanged at 15,639 words and 104,777 bytes; cl100k token count falls from 27,913 to 27,911.
- Three development consultations credited the retinoblastoma, cataract and photographic-artefact diagnoses. The photographic control retained a minor over-referral deduction. Disclosure and reference clarifications were tested alongside the prompt edit, so this does not isolate its effect or establish broad improvement. Original results are retained.
- Author-edited worker examples and eight-word/two-finding limits are unchanged. No new run was started for publication. The frozen harness release and historical replay remain unchanged.

## Reviewed prompt revision — 2026-10-16

- Published the dated gold source, matching DSL and three byte-identical compiled outputs. Stable rule IDs and safety-controller ownership are preserved.
- Incorporated the approved corneal-localisation, supplied-fact, concise-output and care-priority refinements. The latest replacement gives medication schedules, timed review/referral and deterioration advice priority over explanation. It adds no words or tokens.
- Retained age-pairing and question rules. The latest one-line replacement leaves all Alan examples, authored worker examples and eight-word/two-finding limits unchanged.
- Focused development trials and passing controls check familiar cases. Results are mixed: improved length compliance does not establish better care in every case. These are regression checks, not independent clinical validation or a new 250-case performance claim.
- A separate saved hearing dialogue was reassessed by the unchanged clinical judge after a conditional reference clarification. Its original judgement and dialogue are retained; this is an assessment correction, not improved Alan performance.
- The fresh 250-case package is prepared with technical recovery and two separate follow-up attempts for eligible results. It has not started. The September replay and frozen release remain unchanged.

## Reviewed prompt revision — 2026-10-14

- Published the tested gold source, matching DSL and all three compiled outputs with the 14 October source date. No clinical wording was changed during publication.
- Five compact replacements clarify question priority, lens-versus-retina evidence, ocular albinism cues and progression after urgent care. Alan is 12 words shorter; compiled token count is unchanged.
- A local 12-case development trial covered seven previously flagged cases and five passing controls. All 12 received diagnosis credit under the recorded judge policy, with no serious unsafe advice flagged. These familiar cases do not provide independent validation or isolate prompt changes from assessment changes.
- Preserved the case bank, authored health-worker examples, eight-word/two-finding limits and all original results. The historical replay and frozen September harness release are unchanged.
- A fresh 250-case run of this revision has not started.

## Reviewed prompt revision — 2026-10-13

- Published the approved gold source, matching DSL and all three compiled outputs with the 13 October source date. No additional clinical wording changes were made during publication.
- Incorporated the reviewed cue-priority, final-diagnosis, ranking and concise referral changes, including the approved short retinoblastoma teaching example.
- Targeted trials and nearby controls informed development. Revised cases and scoring policies remain separate from claims of prompt performance. Original results are preserved.
- Corrected stale README synchronisation wording and the background timeline. The September replay and frozen harness release remain unchanged.
- The next fresh 250-case run has not started.

## Reviewed prompt revision — 2026-10-12

- Published the reviewed gold prompt, matching DSL and all three compiled outputs. Stable DSL IDs are preserved.
- Clarified clinical cue priority, differential ranking, reflection and the final single-diagnosis form. Retained occasional acknowledgement examples and concise challenge handling.
- These are replacements within v0.2.0, not a longer prompt or a new full-bank performance claim.
- Targeted development trials and nearby controls are recorded separately. The revised ROP case is a case-bank correction, not evidence of an Alan performance gain.
- The historical September replay and frozen evaluation release are unchanged. The next full-bank run has not started.

## Source synchronisation - 2026-09-20

- Mirrored the current gold source into the DSL, preserving all 503 rule IDs, TAGs and GROUPs.
- Rebuilt all three compiled outputs and updated the source header date.
- Incorporated existing source refinements, including waiting for the reply before Step 5 and asking the worker for examination observations.
- Exact parity, lint and compiler checks pass; all 138 local tests pass.
- No new clinical model evaluation was run. Earlier evaluation results apply to their recorded frozen prompt versions.

## v0.2.0 - 2026-09-08

- Updated the source date and synchronised the full source, DSL and compiled prompts.
- Incorporated tested emergency routing, mandatory openers, unanswered-check handling and concise final diagnosis/plan wording.
- Updated the practical reference link to arclightproject.app.
- Health-worker experiments and evaluation recordings are separate from this Alan prompt release.

- Completed the August section-by-section Alan prompt refinement while preserving the five-stage scaffold, authored examples, LMIC memory and established persona.
- Promoted the frozen Alan prompt used in the September evaluation runs; all compiled outputs reproduce that tested text exactly.
- Tightened scope routing, evidence retention, question selection, safety transitions, stage separation, challenge recovery and post-Step-5 continuation.
- Reassigned 11 central safety-controller rules to the DSL `RED` group so the safety ablation is meaningful.
- Normalised prompt, DSL, compiler, test and generated-output files to UTF-8 LF and made both compilers write LF explicitly.
- Refreshed the validation report, evaluation baseline and living handover; 503 DSL rules and all 112 local tests pass.
- Added quick-start, safety, contribution and citation documentation together with GitHub Actions validation.
- Expanded the background with Alan's pre-LLM origins, the Atoms project, early development, architecture and design choices.
- Clarified throughout the public documentation that Alan is a portable teaching and learning scaffold above the language model engine, not a diagnostic product.
- Added cautions covering model dependence, local testing, privacy and information governance.
- Simplified the public repository guide and added the correctly spelt `Alan_dsl_compiled.txt` alias while retaining the historic output name.

## v0.1.0 - 2026-06-23

- Prepared Alan for first public GitHub release.
- Published the canonical prompt source, DSL source and compiled prompt outputs.
- Added public README, background notes, licence summary and overview image.
- Retained the established compiler workflow and validation report.
