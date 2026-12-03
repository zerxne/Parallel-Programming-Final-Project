# PowerPoint deck (with speaker notes)

`dist/Presentation.pptx` is generated from the same results as the PDF report:

```bash
python3 scripts/analyze_results.py results/raw/full.csv   # if results changed
python3 presentation/pptx/export_data.py                  # -> deck_data.json
npm install --prefix /some/dir pptxgenjs@3                # once
NODE_PATH=/some/dir/node_modules node presentation/pptx/build_pptx.js \
    <pptx skill>/scripts/apply_theme.js dist/Presentation.pptx
```

- 17 slides: 15 shown in the 10-minute talk, 2 hidden backup slides
  (independent-pairs ceiling, RQ3 matrix shape) to bring up during Q&A.
- The slides follow the course's required components in order: title,
  motivation, problem statement, changes since proposal, proposed solution,
  how parallelization is done (with the reason for each design decision),
  platform, speedup / scalability / efficiency / load balancing (evaluation
  summary slide), comparison against the sequential baseline, challenges,
  related work, contributions of each member, conclusion.
- Speaker notes hold a Chinese practice script with a time estimate per slide
  (about 8.2 minutes of speech in total). **The course halves the oral score of a group
  that reads from a script: use the notes to rehearse, not on stage.**
- Charts and tables are native PowerPoint objects and can be edited.
- Contributions on the last slide follow the proposal's tentative split;
  update them (and the matching note) to what each member actually did.
- Q&A answers: `docs/QA_PREP.md`.
