# Contributing

Open an issue to discuss substantial changes. Explain the user workflow and expected result. Use synthetic PDFs for examples and test fixtures.

On Linux with Python 3.12, install and run the checks from the project root.

```sh
python3.12 installation/setup.py --with-model
.venv/bin/python -m pytest -q
.venv/bin/python installation/smoke.py
```

Provide the operating system, test commands, and results in your pull request. Check that exported PDFs remove the selected content and preserve adjacent text. Contributions of original work are made under the project's GNU AGPL v3.0-only license. Identify third-party material and include its upstream attribution.
