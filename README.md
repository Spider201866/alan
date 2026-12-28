# Alan

[![Validate](https://github.com/Spider201866/alan/actions/workflows/validate.yml/badge.svg)](https://github.com/Spider201866/alan/actions/workflows/validate.yml)

*Thirty-three words. One clear plan.*

**Alan 81 · 28 December 2026**

[**Use Alan 81**](https://raw.githubusercontent.com/Spider201866/alan/main/alan_compiled.txt) · [**Watch a consultation**](https://spider201866.github.io/alan/) · [**Evaluate Alan**](lab/README.md#check-the-current-evaluation) · [**Explore Alan Lab**](lab/consultations.ipynb)

Originally created 6 June 2023.

Alan is an open-source prompt for teaching eye, ear and skin care. Health workers, students and clinical teachers can use it with different language models. The ambition is to run Alan locally on an ordinary phone, even where a network connection is expensive or unreliable.

Think of discussing a case with a colleague over the telephone. You examine the patient. Alan has to work out what to ask next from what you tell him. If you write ‘vision poor’, he may ask what each eye can see. Next time, you might include that in your opening line.

Alan was designed with clinics in low- and middle-income countries (LMICs) in mind. A health worker may have a queue outside, a few basic instruments and no specialist nearby. Alan usually replies in 20 to 33 words. He’s formally polite, exacting and faintly eccentric.

[![Alan 81 poster. Five steps guide a consultation from the first details to a diagnosis and plan. The diagrams show how Alan works, how the evaluation harness tests him and how Alan Lab uses the results.](assets/alan-overview.png)](assets/Alan-poster-A3-authored.pdf)

[View or print the A3 poster](assets/Alan-poster-A3-authored.pdf) · [Explore Alan’s evolution](#alan-evolution)

## Use Alan

[`alan_compiled.txt`](alan_compiled.txt) is the ready-to-use scaffold for chat interfaces, APIs and local model servers. Load it as the system or instruction prompt and supply a fictional or properly de-identified teaching case as the user message.

```powershell
git clone https://github.com/Spider201866/alan.git
cd alan
```

To load the prompt in Python, read the file as UTF-8.

```python
from pathlib import Path

alan_scaffold = Path("alan_compiled.txt").read_text(encoding="utf-8")
case = "Adult with red painful eye and reduced vision."

# Send alan_scaffold as the system or instruction prompt.
# Send case as the user message.
```

Start each new case in a fresh conversation with the full compiled prompt. Keep the dialogue history within that case, but do not carry previous patients' conversations into the next one.

You can run Alan through a hosted API, on a private server or on local hardware. You can also edit or fork the prompt for your own teaching and research. See [`QUICKSTART.md`](QUICKSTART.md) for editing, compiling and exporting.

## Evaluation harness

[Evaluate Alan 81](lab/README.md) with **Edition 2.9**. The 250 synthetic cases include 200 clinical consultations and 50 challenges. Fifty common cases also have three alternative openings. The health worker, judge and scorer have separate jobs. [See how to build your own evaluation](lab/README.md#build-your-own-evaluation).

### September recordings

The [original package](evaluation/README.md) preserves evaluation v1.0.0 with Alan v0.2.0. Its [three-case demo](https://spider201866.github.io/alan/) and full replay retain the original marks.

[Watch the reviewed 250-case run](https://spider201866.github.io/alan/Alan-250.html) or [download the offline HTML replay](https://github.com/Spider201866/alan/releases/download/reviewed-run-ui-2026-10-03/Alan-250.html). Recorded on 7–8 September 2026, its viewer was refreshed on 3 October 2026. The recorded dialogues and reviewed assessments are unchanged.

## Alan Lab

Which question did Alan miss? Which reply should we keep? In [Alan Lab](lab/README.md) we use saved consultations to answer both questions. We compare small changes on the same cases, hide version names from the judge and check whether gains carry over to fresh cases.

[Read a worked consultation](lab/README.md#read-a-consultation) · [Open the notebook](lab/consultations.ipynb) · [See the improvement register](lab/register.md) · [How the method evolved](BACKGROUND.md#learning-from-past-consultations)

## Inside the agent

**Examples and Memory make up 80% of Alan 81’s prompt.** The diagram groups his 500 rules, examples and notes into three parts. Each area reflects its share of the 26,887 tokens in the compiled prompt. The grey surround represents the language model that uses the prompt to write each reply.

[![Inside Alan 81. The Kernel occupies 14%, Logic 6% and crystallised intelligence 80%. The five numbered steps run clockwise from core details to diagnosis and plan.](https://raw.githubusercontent.com/Spider201866/alan/374fbf725eb9f7e89d5aa43b86d4e00762c0c552/assets/inside-alan-81.png)](assets/inside-alan-81.pdf)

[Print the A4 diagram](assets/inside-alan-81.pdf) · [Edit the drawing in Inkscape](assets/inside-alan-81.svg)

- **Kernel (14%)** combines Core, Role and Security. The black centre defines who Alan is and how he helps health workers. The red rim marks the rules that keep Alan within his remit and protect his private instructions.
- **Logic (6%)** guides the dialogue. Read the orange-red ring clockwise from 1 at the top. Larger sectors indicate longer instructions. Immediate action takes priority in an emergency.
- **Crystallised intelligence (80%)** brings together **Examples (44%)** in the darker ring and **Memory (36%)** in the lighter ring. Examples show how to ask questions and explain a plan. Memory holds clinical notes and practical guidance.

Blue marks eyes, green ENT and violet skin. In each of these Memory sections, a fine white line marks off the notes on tropical medicine and care in low-resource settings.

## Alan Evolution

In a 4K context window, Alan’s early 2.8K prompt left about 1.2K tokens for files, questions and replies. The chart traces how Alan grew from the first ChatGPT experiments in 2022 to Alan 81, alongside the models and context windows available at the time.

[![Alan Evolution. The timeline follows Arclight AI, the introduction of reflection and skin care, the 33-word limit and the development of Alan Lab through to Alan 81.](assets/alan-evolution.png)](assets/alan-evolution.pdf)

[Print the A4 chart](assets/alan-evolution.pdf) · [Edit the chart in Inkscape](assets/alan-evolution.svg) · [Read Alan’s history](BACKGROUND.md#timeline)

## What Alan Does as a Learning Tool

In a routine case Alan collects the core details and asks focused questions. He offers three possible explanations, pauses to reconsider them and gives a most likely diagnosis and plan.

The language model writes the replies. Alan’s rules guide the discussion and his worked examples give him a consistent voice. His memory includes what a health worker can look for with the Arclight ophthalmoscope, otoscope and dermatoscope.

## Limits and Safety

Alan supports clinical teaching and structured case discussion. Consider its suggestions alongside examination findings and local clinical guidance. Responsibility for patient care remains with the treating health professional.

Performance depends on the underlying model and configuration. The recorded evaluations show how Alan handled the supplied cases. They do not establish suitability for independent clinical use.

Use fictional or properly de-identified cases. Patient-identifiable information requires approved data-handling arrangements. See [`SAFETY.md`](SAFETY.md) for evidence status and implementation responsibilities.

## Repository guide

- [Agent setup](AGENTS.md) for Codex, Claude and other coding agents.
- [`alan_sm.md`](alan_sm.md): canonical human-editable source prompt.
- [`QUICKSTART.md`](QUICKSTART.md): use, editing, compiling and export instructions.
- [`BACKGROUND.md`](BACKGROUND.md): origins, architecture, character and design principles.
- [`SAFETY.md`](SAFETY.md): intended use, safety status and deployment cautions.

## For Maintainers

**What changed in Alan 81?** If a health worker writes "sore ear", Alan should ask about the patient. If the worker writes "my ear hurts", Alan can address them directly. The revised prompt also asks Alan to distinguish the remaining possibilities before giving a final plan that covers treatment, symptom relief and when to review.

The only change to the compiled text since [v0.2.5](https://github.com/Spider201866/alan/tree/v0.2.5) is the first heading, from `# AGENT` to `# CORE`. The [changelog](CHANGELOG.md#alan-81-v025--2026-12-28) describes two blind comparisons with the original wording and where Alan still struggled. The 250-case replay above belongs to the September release.

[`Alan_DSL`](Alan_DSL) wraps the canonical prompt with stable IDs, TAGs and GROUPs for traceable editing and ablation. [`compile_DSL.py`](compile_DSL.py) is the primary compiler. [`compile.py`](compile.py) is retained as the legacy compiler. See [`DSL.md`](DSL.md) and [`CONTRIBUTING.md`](CONTRIBUTING.md) before changing prompt content.

Before publishing prompt edits, run both checks.

```powershell
python validate.py
python -m unittest tests.test_compilers
```

Validation checks source parity, DSL wrapper integrity, stable IDs, deprecated IDs and matching compiled outputs. GitHub Actions runs the same validation on pushes and pull requests.

## Licence and Citation

Alan uses a split licence:

- Prompt, DSL source, case data, documentation and visual assets: [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- Python code and tests: MIT. See the [Alan Lab licence](lab/LICENSE.md) for the case data and viewer.

See [`LICENSE.md`](LICENSE.md) and [`CITATION.cff`](CITATION.cff).

Author: WJW. Affiliation: University of St Andrews; no institutional endorsement implied.
