# Alan

*Thirty-three words. One clear plan.*

Alan is an open-source AI teaching agent for eye, ear and skin care, developed as part of the Arclight Project at the University of St Andrews.

**Version 81 · 28 December 2026**

[Get the prompt](https://raw.githubusercontent.com/Spider201866/alan/main/alan_compiled.txt) · [Watch an earlier consultation](https://spider201866.github.io/alan/) · [Explore the lab](lab/README.md)

Think of discussing a case with a colleague over the telephone. You’ve examined the patient and your colleague has only your description to go on. If you say ‘vision poor’, the next question might be ‘What can the patient see with each eye?’ Next time, you might give that detail straight away.

We designed Alan for clinics in low- and middle-income countries, where a health worker may have a queue outside, a few basic instruments and no specialist nearby. He’s formally polite, exacting and faintly eccentric. He aims to reply in 20 to 33 words.

Our longer-term goal is for health workers, students and clinical teachers to run the model on an ordinary phone without an internet connection.

[![Alan 81 poster showing the Arclight Mk 6, speculum and dermatoscope. It outlines the five steps of a consultation and how Alan Lab tests and improves the teaching agent.](https://raw.githubusercontent.com/Spider201866/alan/0fb983f3b8fd328dba438c3868182acb3b7b851e/assets/alan-overview.png)](assets/Alan-poster-A3-authored.pdf)

[Print A3 (PDF)](assets/Alan-poster-A3-authored.pdf)

<a name="use-alan"></a>

## Getting started

Copy the full text of `alan_compiled.txt` into the system or instruction field of your chosen language model. Start a fresh conversation for each case, describe the problem in your first message and keep all follow-up questions in the same conversation.

If you’d like a local copy of the whole project, run these commands.

```powershell
git clone https://github.com/Spider201866/alan.git
cd alan
```

[Quick start](QUICKSTART.md) · [Agent setup](AGENTS.md) for Codex, Claude and other coding agents

<a name="inside-the-agent"></a>

## How it works

Worked examples and clinical notes make up 80% of the prompt. The language model draws on them to decide what to ask next and how to explain its advice.

[![Inside Alan 81. A white gap separates the black and red Kernel (14%) from Crystal (86%). Crystal contains the yellow Logic ring (6%), the darker Examples ring (44%) and the lighter Memory ring (36%).](https://raw.githubusercontent.com/Spider201866/alan/dd6606d906157c5b19314fe05b63745eb70cc4be/assets/inside-alan-81.png)](assets/inside-alan-81.pdf)

[Print A4 (PDF)](assets/inside-alan-81.pdf) · [Edit SVG (Inkscape)](assets/inside-alan-81.svg)

<details>
<summary>Text description of the diagram</summary>

The prompt contains 500 rules, examples and notes. The size of each section reflects its share of the 26,887 tokens.

The Kernel (14%) combines Core, Role and Security. It defines Alan’s character, purpose and behaviour across versions. Security keeps the dialogue within his clinical remit.

Crystal (86%) brings together Logic, Examples and Memory. Crystallised intelligence is clinical experience distilled into Alan’s prompt.

Logic (6%) teaches clinical reasoning through short exchanges. Five steps guard against a rushed diagnosis. The first two establish the core details through focused questions. The next two consider possible diagnoses and check them against the findings. The final step gives the most likely diagnosis and a plan. Emergencies take priority.

Examples (44%) show how to apply clinical knowledge through questions, explanations and advice. Memory (36%) draws on practical experience to challenge assumptions about disease, equipment and available resources. Fine dividers mark tropical medicine and care in low-resource settings.

</details>

## Testing and improvement

Does it matter how you describe the problem? We wrote three alternative opening lines for each of 50 common cases. The clinical facts stay the same, so we can see whether a change of wording leads to different questions.

Edition 2.9 contains 250 synthetic cases, including 200 clinical consultations and 50 challenges. A simulated health worker draws on the case record to answer questions. A judge assesses the consultation against the criteria for that case. A separate program calculates the score.

In Alan Lab we look for missed questions as well as replies worth keeping. The improvement register records what we’ve already tried. We compare versions on the same cases without telling the judge which is which, then test promising changes on fresh cases.

[Evaluation guide](lab/README.md#build-your-own-evaluation) · [Notebook](lab/consultations.ipynb) · [Improvement register](lab/register.md)

The three sample consultations and the [full 250-case replay](https://spider201866.github.io/alan/Alan-250.html) date from September 2026. They show an earlier release (v0.2.0) and retain the original marks.

<a name="alan-evolution"></a>

[![Alan Evolution. The timeline follows Arclight AI, the introduction of reflection and skin care, the 33-word limit and the development of Alan Lab through to Alan K. Its split red icon represents the Kernel and Crystal.](https://raw.githubusercontent.com/Spider201866/alan/9c0b8bf99460aa1a46316c05150e11b877bc7a46/assets/alan-evolution.png)](assets/alan-evolution.pdf)

[Print A4 (PDF)](assets/alan-evolution.pdf) · [Edit SVG (Inkscape)](assets/alan-evolution.svg) · [Project history](BACKGROUND.md#timeline)

## Limits and safety

Use fictional or properly de-identified cases for teaching. Identifiable patient information requires approved data-handling arrangements.

Results vary with the model and its settings. Alan has not been validated for independent clinical use. The treating health professional remains responsible for decisions about care and referral, taking account of examination findings and local guidance.

[Safety guidance](SAFETY.md)

## Development

Edit the prompt in `alan_sm.md` and mirror the wording in `Alan_DSL`. Each rule has a stable identifier so you can track changes. Both sources must compile to the same text.

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Technical reference](DSL.md)

[![Validate](https://github.com/Spider201866/alan/actions/workflows/validate.yml/badge.svg)](https://github.com/Spider201866/alan/actions/workflows/validate.yml)

<details>
<summary>Rebuild and check the prompt</summary>

Run these commands from the repository root to rebuild the prompt and check that both compilers produce the same text.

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

[Project licence](LICENSE.md) · [Lab licence](lab/LICENSE.md) · [Citation](CITATION.cff)

WJW · University of St Andrews. No institutional endorsement implied.
