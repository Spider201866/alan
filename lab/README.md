# Alan Lab

**Alan 81 · Edition 2.9 · Judge 21 · Scorer 8.2**

Start with a consultation, then follow the evidence behind its mark. Everything in the first two sections runs offline from the repository root. Use Python 3.11 or 3.12.

## Read a consultation

```sh
python lab/example.py
python lab/verify.py
```

The first command opens **EYE-001** from the [September replay](../evaluation/docs/demo/index.html) as text. Try `python lab/example.py ENT-001` or `python lab/example.py EXT-E01`. The second checks the release files and all four versions of the case bank. Both use the Python standard library.

In EYE-001 the worker reports age and duration but leaves Alan’s question about vision unanswered. Alan asks again and eventually gets a measurement. That is worth keeping. Later, the worker says “Bumps big? Mucus not checked.” Alan goes on to describe the bumps as large. The question mark matters. The original judge awarded 94 and flagged the uncertainty.

[Open the worked notebook](consultations.ipynb) to trace those turns, separate clinical and challenge marks and compare the published version summaries. The notebook contains its own small sample. GitHub displays the outputs. To explore them locally, open it in Jupyter and run all cells. These are the original September v0.2.0 recordings. Their marks stay with their original scorer.

## Check the current evaluation

In a virtual environment, install the two pinned packages. No model or sign-in is needed for these checks.

```sh
python -m pip install -r lab/requirements.txt
python lab/harness.py check
python lab/harness.py check --case-bank lab/data/edition_2_9/cases_B.json
python -m unittest discover -s lab/tests
```

[Edition 2.9](data/edition_2_9/) has **250 synthetic cases**. The 200 clinical cases cover 100 eye, 50 ENT and 50 skin presentations. Another 50 test how Alan handles difficult situations. [Base](data/edition_2_9/cases.json), [A](data/edition_2_9/cases_A.json), [B](data/edition_2_9/cases_B.json) and [C](data/edition_2_9/cases_C.json) give 50 common cases four openings each. The underlying facts stay fixed. Match the same form and ID across versions.

A different grouping drives the [benchmark](data/edition_2_9/benchmark.json). Everyday, urgent and robustness cases carry 70%, 20% and 10% respectively. Report small selections separately.

## Build your own evaluation

| Part | What it sees and does |
|---|---|
| [Case bank](data/edition_2_9/cases.json) | The simulated patient’s record supplies the opening, history and findings. Keep the record private to the harness. |
| [Health worker 6](prompts/health_worker.txt) | Responds to Alan in ordinary language using the available facts. At most eight words and two findings. It can volunteer a relevant clue or leave something unanswered. [Reply format](schemas/health_worker.json) |
| [Alan 81](../alan_compiled.txt) | Receives the opening and spoken replies. Keep the diagnosis key, fact IDs and marking notes hidden. Start a fresh conversation per case. |
| [Worker auditor 11](prompts/worker_audit.txt) | Checks whether replies fit the record. Code checks structure and limits. The auditor judges meaning. |
| [Clinical judge 21](data/edition_2_9/comparison/judge.txt) | Reads the dialogue against the [case criteria](data/edition_2_9/comparison/spec.json) and fixed marking reference. Returns [structured findings](data/edition_2_9/comparison/judge_schema.json). [Challenge judge 10](prompts/challenge_judge.txt) assesses special objectives. |
| [Scorer 8.2](runtime/scorer_v8.py) | Converts the clinical findings into marks. Diagnosis carries 62.5 points and care up to 37.5 before deductions. See the [marking review](data/edition_2_9/REVIEW.md). |

To adapt a role, copy its instructions and schema together into a separate experiment. For the clinical judge use the Edition 2.9 comparison folder. Its reference is fixed for marking. The root compiled file supplies Alan. Keep the original inputs and results so a change can be traced.

## Optional live use

The included runner uses a signed-in Codex CLI. Live commands consume model quota. Check that your account supports the models in [config.json](config.json). If needed, copy it to `lab/config.local.json`, set available models for each role and put `--config lab/config.local.json` immediately after `lab/harness.py` on each command. Record which models you used.

With permission, check the model connections first. The preflight itself makes live calls. Start with one case and inspect the actual worker replies and judgement before expanding.

```sh
python lab/harness.py preflight
python lab/harness.py run --cases EYE-001 --name first
python lab/harness.py validate first
python lab/harness.py view --run first
```

Open the printed local address. The viewer reads saved runs in `lab/runs/`. Use `python lab/harness.py stop first` to request a stop. Keep local runs, work folders and configuration private. For a ready-made player use the [recorded demo](https://spider201866.github.io/alan/).

## Decide what to keep

1. **Propose** the smallest change that might help. Check the [register](register.md) first. Name a good behaviour to protect.
2. **Test** both prompts with identical openings, model settings and marking criteria. Hide version labels from the judge. Include ordinary successes and difficult cases.
3. **Deploy** a promising candidate alongside the baseline in the lab. Keep the two sets of evidence separate.
4. **Verify** on held-back cases. Repeat influential cases equally on both sides. Average attempts within each case before comparing cases. Report missing pairs, wins, losses, ties and any safety concerns. Retain the baseline when a change adds little.

The [paired comparison code](runtime/paired_summary.py) keeps observed marks separate from variability estimates. [Background](../BACKGROUND.md#learning-from-past-consultations) explains the method. The [September package](../evaluation/README.md) preserves the previous workflow. The full research archive stays local.
