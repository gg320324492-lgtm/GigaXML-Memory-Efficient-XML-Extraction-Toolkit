## Summary

What changes, and which problem or audit finding does it resolve?

## Verification

- [ ] `pytest -q -m "not performance"` (or the targeted suites, with the reason)
- [ ] `ruff check .` and `ruff format --check .`
- [ ] `python tools/check_comments.py` and `python tools/check_i18n_keys.py` when relevant
- [ ] `python tools/ci_selfcheck.py shape`, `tracked`, and `deps` when workflows or tools change
- [ ] Web: `cd web/static && ./node_modules/.bin/tsc --noEmit && npm test && npm run build` when the frontend changes
- [ ] Documentation and tests updated; no scratch or generated files committed

## Notes

Anything reviewers should know about compatibility, performance, or follow-up work.
