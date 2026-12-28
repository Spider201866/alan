# Alan

*Thirty-three words. One clear plan.*

Alan is an open-source AI teaching agent for eye, ear and skin care, developed at the Arclight Project, University of St Andrews.

**Alan 81 · 28 December 2026**

[Use Alan 81](https://raw.githubusercontent.com/Spider201866/alan/main/alan_compiled.txt) · [Watch an earlier consultation](https://spider201866.github.io/alan/) · [Alan Lab](lab/README.md)

Think of discussing a case with a colleague over the telephone. You examine the patient. Alan has to work out what to ask next from what you tell him. If you write ‘vision poor’, he may ask what each eye can see. Next time, you might include that in your opening line.

We designed Alan for clinics in low- and middle-income countries, where a health worker may have a queue outside, a few basic instruments and no specialist nearby. Alan usually replies in 20 to 33 words. He’s formally polite, exacting and faintly eccentric.

Our aim is for health workers, students and clinical teachers to run Alan locally on an ordinary phone, even where a network connection is expensive or unreliable.

[![Alan 81 poster. Five steps guide a consultation from the first details to a diagnosis and plan. The diagrams show how Alan works, how the evaluation harness tests him and how Alan Lab uses the results.](assets/alan-overview.png)](assets/Alan-poster-A3-authored.pdf)

[Print A3 (PDF)](assets/Alan-poster-A3-authored.pdf)

## Use Alan

Alan is a prompt you can use with different language models. Copy the full text of `alan_compiled.txt` into your model’s system or instruction field. Start a fresh conversation for each case and send the opening line as the first user message. Keep the conversation history for that case only.

To get a local copy, run these commands.

```powershell
git clone https://github.com/Spider201866/alan.git
cd alan
```

[Quick start](QUICKSTART.md) · [Agent setup](AGENTS.md) for Codex, Claude and other coding agents

## Inside the agent

Examples and memory account for 80% of the prompt. Its 26,887 tokens cover 500 rules, examples and notes. The language model writes each reply.

[![Inside Alan 81. The Kernel occupies 14%, Logic 6% and crystallised intelligence 80%. The five numbered steps run clockwise from core details to diagnosis and plan.](https://raw.githubusercontent.com/Spider201866/alan/b6338ba843991362c8c46cb36e4dd07fc8008a4b/assets/inside-alan-81.png)](assets/inside-alan-81.pdf)

[Print A4 (PDF)](assets/inside-alan-81.pdf) · [Edit SVG (Inkscape)](assets/inside-alan-81.svg)

<details>
<summary>Text description of the diagram</summary>

Each area shows its share of the prompt’s token count. The Kernel (14%) combines Core, Role and Security. It defines Alan’s character, purpose and clinical remit.

Logic (6%) guides the consultation from the initial details through questions, differential diagnosis and reflection to a diagnosis and plan. In an emergency, immediate action takes priority.

Examples (44%) show how to question and advise. Memory (36%) holds clinical notes and practical guidance, including what to look for with the Arclight ophthalmoscope, otoscope and dermatoscope. Together they form Alan’s crystallised intelligence. Fine lines within the eye, ENT and skin sections of Memory mark the notes on tropical medicine and care in low-resource settings.

</details>

## Testing and improvement

Edition 2.9 has 250 synthetic cases (200 clinical consultations and 50 challenges). For 50 common cases we wrote three alternative opening lines. The facts stay the same, so we can see whether a change of wording affects what Alan asks next.

A simulated health worker answers Alan’s questions. A judge assesses the consultation against the case criteria and a scorer converts those findings into marks.

Which question did Alan miss? Which reply should we keep? In Alan Lab we review saved consultations and record what we’ve already tried. We compare versions on the same cases without telling the judge which is which, then check promising changes on fresh cases.

[Evaluation guide](lab/README.md#build-your-own-evaluation) · [Notebook](lab/consultations.ipynb) · [Improvement register](lab/register.md)

The three sample consultations and the [full 250-case replay](https://spider201866.github.io/alan/Alan-250.html) show Alan v0.2.0 from September 2026, with the original marks.

## Alan Evolution

[![Alan Evolution. The timeline follows Arclight AI, the introduction of reflection and skin care, the 33-word limit and the development of Alan Lab through to Alan 81.](https://raw.githubusercontent.com/Spider201866/alan/7c3224d7a00eb79473dc4d509954ca120ace1053/assets/alan-evolution.png)](assets/alan-evolution.pdf)

[Print A4 (PDF)](assets/alan-evolution.pdf) · [Edit SVG (Inkscape)](assets/alan-evolution.svg) · [Project history](BACKGROUND.md#timeline)

## Limits and safety

Use fictional or properly de-identified teaching cases. Patient-identifiable information requires approved data-handling arrangements.

Results vary with the model and its settings. Alan has not been validated for independent clinical use. The treating health professional remains responsible for decisions about care and referral, taking account of examination findings and local guidance.

[Safety guidance](SAFETY.md)

## Development

Edit the prompt in `alan_sm.md` and mirror the wording in `Alan_DSL`. Each rule has a stable identifier so you can track changes. Both sources must compile to the same text.

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Technical reference](DSL.md)

[![Validate](https://github.com/Spider201866/alan/actions/workflows/validate.yml/badge.svg)](https://github.com/Spider201866/alan/actions/workflows/validate.yml)

<details>
<summary>Rebuild and check the prompt</summary>

Run both compilers and check the results from the repository root.

```powershell
python compile_DSL.py
python compile.py
python validate.py
python -m unittest tests.test_compilers
```

Validation also checks the rule identifiers and DSL format. GitHub runs these checks on pushes and pull requests.

</details>

## Licence and citation

The prompt, DSL source, case data, documentation and illustrations use CC BY-SA 4.0. The code and tests use the MIT licence.

[Project licence](LICENSE.md) · [Alan Lab licence](lab/LICENSE.md) · [Cite Alan](CITATION.cff)

WJW · University of St Andrews. No institutional endorsement implied.
