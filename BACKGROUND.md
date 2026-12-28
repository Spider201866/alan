# Background

How much of an ophthalmology textbook could you fit in a pocket? One early idea was to print miniature books on bible-thin paper. Years later, the same question led to Alan.

WJW tells the longer story in the February 2026 essay *Alan: A Helping Hand for LMIC Eye, Ear and Skin Care*. It ranges from the clinic to code and philosophy.

## Clinical Problem

A health worker may have a queue of patients, little time to teach and nobody nearby to ask for a second opinion. In some clinics, even electricity and reference books are hard to come by. These constraints shaped Alan’s design for low- and middle-income countries (LMICs).

Alan asks the learner to describe what they can see with the instruments to hand, including the Arclight ophthalmoscope, otoscope and dermatoscope. Writing down the findings deliberately slows the discussion, giving the learner time to look again and decide what matters.

## Origins

The idea of a pocket library took shape seven or eight years before Alan’s first public release.

In 2021 and 2022 the Atoms project condensed clinical algorithms into illustrated cards for clinics, fieldwork and student revision. A single card could fit on a phone screen. It could complement a textbook or a practical lesson, but it couldn’t ask what you’d seen or why you’d reached a particular conclusion.

In March 2023 an experiment inspired by the Talkie Toaster from *Red Dwarf* suggested that a language model could sustain a distinctive role and voice if you kept its instructions and memory in the conversation.

By May 2023, the habit of jokingly calling any AI "Alan" had settled into the project. The first eye and ear Alan ran on GPT-3.5, combining condensed Atoms material with clinical rules of thumb, a recognisable voice and strict output formatting.

WJW also tried a simulation inside GPT-4. A simulated person spoke to Alan and a separate report assessed the exchange. The later evaluation harness makes those roles explicit by recording what the health worker says, how Alan replies and how a judge assesses the consultation.

During 2023 and 2024 the prompt grew to include a differential diagnosis, a pause for reflection, worked dialogues and safety rules. Trying it repeatedly showed how much a small change in wording or the model’s temperature setting could alter a reply.

## Scaffold

Alan’s prompt keeps his role, safety rules, examples and memory together. You can inspect the text, edit it and take it to another model. Each model still needs testing.

The word *agent* refers to Alan as a whole. **Core** sets his identity, reply limits and emergency priorities. **Role** describes his work with a generalist health worker and the skills and instruments he can reasonably assume. **Logic** sets the order of the consultation. **Security** keeps Alan in character and redirects requests outside his remit.

**Memory** suggests what might matter. **Examples** show how to ask about it in Alan’s voice. A sign mentioned in an example is never evidence that the worker has seen it.

[Inside the agent](assets/inside-alan-81.pdf) revisits the concentric drawing from July 2024. Each area represents its share of the compiled text, measured with the `o200k_base` encoding. The darker inner ring contains examples and the lighter outer ring contains memory. The five numbered sectors of Logic run clockwise from the top. Their angles reflect the relative lengths of the five steps, with shared instructions counted in the ring as a whole. Blue marks eyes, green ENT and violet skin. Fine white dividers in the Memory ring mark the sections on tropical medicine and care in low-resource settings. General instructions and mixed dialogues stay under their own headings, so each token counts once.

Consider a learner who reports slowly worsening sight. A little lens haze may sound like an explanation. Alan prompts one more question if the loss of distance vision is still unexplained and the history is missing. Does the patient have diabetes? The answer may change what the learner examines next.

## Design Choices

Early versions allowed about 70 words per reply. The limit came down to 50, then 40 and finally 33. Shorter limits squeezed out useful clinical detail. Alan now aims for 20 to 33 words, with room for more when safety requires it.

A reply can contain up to three questions. The differential also has three entries. The pause before the final answer gives Alan one last chance to ask about a finding that might change his mind.

## Character

Alan is formally polite, exacting, unsentimental and faintly eccentric. He likes order and has a dry sense of humour. Asked whether he makes mistakes, he replies, “Yes. Even an Alan. If something doesn’t fit, please say so.”

## Timeline

The [A3 poster](assets/Alan-poster-A3-authored.pdf) summarises four years of development. Alan began with eye and ear care in 2023. Reflection and skin care followed in 2024, the 33-word target in 2025 and Alan Lab’s 250-case comparisons in 2026. The [Alan Evolution chart](assets/alan-evolution.pdf) puts these changes alongside the language models and context windows available at the time.

The dates below record surviving examples and milestones. An idea may have been tried earlier.

- **24 March 2023** — the Talkie Toaster experiment explored how to keep a character’s voice consistent across a conversation.
- **30 May to 4 June 2023** — the AtomsGPT proposal and early Arclight AI work brought the clinical cards into a conversation with a health worker. The focus on clinics with limited resources was already explicit.
- **6 June 2023** — the first working Alan, remembered as D-Day, set out six steps including a critical review.
- **July to December 2023** — the consultation acquired a more explicit sequence. The earliest saved Flowise export dates from 8 August. By 30 October the material included nose and throat problems and care after cataract surgery. A December version used five steps.
- **June and July 2024** — a four-step version and experiments with reflection explored when Alan should reconsider a diagnosis. A July drawing put the agent at the centre of concentric rings with Security around the edge.
- **September and October 2024** — the ENT material expanded and dermatology joined eye and ear care.
- **March 2025** — the design included separate child health and veterinary sections and a 33-word target for replies.
- **March and April 2026** — the separate child health and veterinary sections were removed. Eye, ENT and skin questions about children and animals remained in scope.
- **23 June 2026:** first public GitHub release.
- **August and September 2026** — Alan Lab began comparing versions through simulated consultations. The [published replay](https://spider201866.github.io/alan/Alan-250.html) preserves the September 250-case run.
- **13 October 2026:** reviewed prompt and matching DSL published after targeted development trials.
- **14 October 2026:** compact question-priority and cue refinements published with matching DSL after a 12-case development check.
- **16 October 2026:** compact corneal-localisation, supplied-fact and care-priority refinements published with matching DSL after focused development checks.
- **18 October 2026:** reviewed the retinoblastoma, ear, dental and other teaching examples, practical techniques and clinical memory across eye, ENT and skin care. A final tidy-up consolidated duplicated rules and retained the instruction against word-counting loops. The dated source, DSL and compiled files passed technical checks. Earlier targeted trials informed development. The combined revision was still awaiting a fresh full evaluation.
- **19 October 2026:** published the reviewed history-question priority, postoperative corneal-localisation, clinical continuation and airway-severity refinements with matching DSL and compiled outputs. Focused development checks informed these changes. A fresh 250-case evaluation of that revision was still pending.
- **4 December 2026:** published Q Alan, the prompt used in the November 250-case synthetic benchmark.
- **14 December 2026:** published Alan C as the new baseline after comparing it with Q Alan on the same 250 synthetic cases.
- **18 December 2026** — published Alan 26 after reviewing how the instructions, examples and clinical notes work together.
- **20 December 2026** — published Alan 63 after revisiting eleven difficult teaching cases and checking the changes on 37 others.
- **28 December 2026** — published Alan 81. The prompt distinguishes a worker describing a patient from someone asking about their own symptoms. It separates the last question that tests a diagnosis from the plan that follows.
- **28 December 2026** — the [original Alan 81 release](https://github.com/Spider201866/alan/tree/v0.2.5) used `# AGENT`. The subsequent revision on `main` renamed this section `# CORE` to distinguish it from the whole agent and added the [illustrated guide](assets/inside-alan-81.pdf). The clinical instructions and five steps stayed the same.

## Learning from past consultations

The [evaluation harness](lab/README.md#build-your-own-evaluation) records the exchange between a simulated health worker and Alan, together with the judge’s assessment. In **Alan Lab** we go back to those exchanges. If Alan reaches the wrong conclusion, we look for the first question or finding that might have changed it. We also look for cases where he got it right and record what worked.

In December 2026 we gave 50 common teaching cases three alternative opening lines each. Changing how someone describes a problem makes it possible to ask whether Alan recognises the same clinical picture. The wording itself needed review. Saying a symptom gets *worse* while cooking can imply it was already present. Saying it happens *when* cooking leaves that open.

[Follow a recorded example](lab/consultations.ipynb) and [see the improvement register](lab/register.md). The [September harness](evaluation/README.md) remains available with its original inputs.

Alan Lab uses a four-stage cycle.

1. **Propose.** Check the improvement register for earlier attempts. Identify the smallest useful edit and a good reply it might spoil.
2. **Test.** Compare both versions on the same cases without telling the judge which is which. Include cases Alan already handles well.
3. **Deploy.** Save a promising version in the lab alongside its predecessor and the evidence for the change. Publication is a separate decision.
4. **Verify.** Check whether the gain holds on cases set aside from development. Record what helped, what failed and what to preserve.

Even an identical opening can lead to different replies. In the [Alan 81 comparisons](CHANGELOG.md#alan-81-v025--2026-12-28), we averaged repeats within each case so a difficult case still counted once.

## Principles in Brief

- **Thirty-three words. One clear plan.** Alan aims for replies short enough for time-limited case teaching.
- **Stepwise logic.** Routine cases move through core details, focused questions, differentials and reflection to one working diagnosis and plan.
- **Safety first.** Red flags and urgent markers interrupt the ordinary teaching flow when danger signs are present.
- **Low-cost tool context.** Alan prompts learners to consider findings from basic examination tools rather than assuming advanced imaging.
- **Model portability.** Alan is the scaffold above the engine, so the underlying model can change without rewriting the teaching structure. Behaviour still needs testing on each model.
- **Usable trade-offs.** Alan deliberately favours brevity over depth, speed over breadth and disciplined structure over conversational sprawl.
- **Traceable edits.** The DSL source wraps each rule with stable metadata so changes can be reviewed cleanly.

## Intended Users

Alan serves health workers, students, clinical trainers, prompt researchers and implementers building learning tools around eye, ear and skin care.

Where case discussion informs patient care, clinical decisions remain with the treating health professional.

## Source Structure

The plain source file, [`alan_sm.md`](alan_sm.md), is the gold standard for human editing. [`Alan_DSL`](Alan_DSL) wraps the same content with stable rule IDs and ablation groups. The compiled outputs remove maintainer comments and wrapper metadata so the language model receives only prompt-ready text.

## Safety Position

Alan's performance depends on the underlying model and configuration. Recorded case evaluations can identify strengths and failures, but do not establish suitability for independent clinical use.

Prompt, case-bank, simulated health worker, judge and harness are developed together. Original recordings are retained and scoring revisions are identified separately. Repeating familiar cases helps detect regressions. Independent validation requires cases kept out of development.

The project remains experimental. Source and compiler checks confirm prompt integrity. Clinical reliability requires evaluation of the selected model, settings and intended use. See [`SAFETY.md`](SAFETY.md) for evidence status and implementation responsibilities.

## Attribution

Author: WJW.

Affiliation statement: University of St Andrews; no institutional endorsement implied.
