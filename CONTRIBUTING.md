# Contribute to ChatGPT Blog

Use a Python virtual environment. In the migration checkout, run `python -m pip install -r server/requirements.txt "pytest>=8,<10" "jsonschema==4.26.0"`. From an extracted source archive, run `python -m pip install ".[test]"`. Install Chromium with `python -m patchright install chromium` for browser tests. Run `python -m pytest server/tests -q` from the source root. Use public or synthetic data when reproducing a report.

Keep editorial workflow contracts in the relevant ChatGPT skill. When changing a connector, cover the request, failure modes, authorization boundary and provider response with fixtures. Check signed artifact ownership and replay behaviour for write paths. Build the source and skill packages using the [release guide](docs/CHATGPT-RELEASE.md).

Use the [support guide](docs/CHATGPT-SUPPORT.md) to choose the right issue form or private reporting channel.
