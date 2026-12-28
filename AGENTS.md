# Set up Alan

Start at the repository root. Use Python 3.11 or 3.12. A clone works offline.

- For Alan 81, read `alan_compiled.txt` in full as UTF-8. Load it into the target model’s system or instruction slot. Start a fresh conversation for each synthetic case. Send the worker’s opening as the first user message. Retain that case’s turns only.
- For an example, run `python lab/example.py`. This reads the three public September recordings with their original marks.
- To check the current edition, run `python lab/verify.py`. For the complete offline setup see [Alan Lab](lab/README.md). Use `lab/config.json`, the four Edition 2.9 forms and their matching marking profile. Keep hidden facts and marking criteria out of Alan’s context.
- Use the offline path by default. Ask before spending model quota unless a live run has already been authorised. Respect stop controls. Keep runs and credentials out of Git.
- Keep `evaluation/` frozen. Save comparisons separately. For prompt development follow [CONTRIBUTING](CONTRIBUTING.md) and run `python validate.py` and `python -m unittest tests.test_compilers`.

Use British English in prose. Follow the [safety guidance](SAFETY.md).
