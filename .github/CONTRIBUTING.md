# Contributing

Bug reports, ideas and small fixes are welcome.

## Before you share anything

Never put your own `settings.json`, `private-words.txt`, findings, project names or secrets in an issue or a pull request. Use made-up names such as `myapp` and `Contoso`, as in `examples/`.

## Suggest a change

1. For anything larger than a small fix, open an issue first so we can agree on it.
2. Fork the repository and make the change in a new branch.
3. Run the checks:

   ```
   python -I -m py_compile gh_copy.py test_gh_copy.py
   python -I test_gh_copy.py
   ```

4. Add a test for what you changed.
5. Open a pull request that says what changed, why, and how you tested it.

## Keep it simple

- Plain words and short steps.
- Python standard library only, for version 3.10 and newer.
- Never weaken a safety rule (the checks, review before commit, private-only uploads) to make a run pass.
