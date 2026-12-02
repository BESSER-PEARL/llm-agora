# Contributing

Bug reports, feature proposals, code, tests, and documentation are welcome. Read the [project governance](GOVERNANCE.md) and [code of conduct](CODE_OF_CONDUCT.md) before contributing.

## Report an issue

Check the repository's existing issues for a matching report. For a bug, describe what you expected, what happened, and the steps to reproduce it. Include the operating system, browser, and Python or Node.js version when relevant. If the offline demo reproduces the issue, name the scenario. For a feature request, describe the use case and expected behavior. Remove API keys and private data from logs, screenshots, and example files before sharing them.

## Develop locally

Use the [local setup instructions](README.md#run-locally) to install the Python and frontend dependencies. Run `npm run dev` to start the API and website together. The [offline demo](README.md#try-the-offline-demo) is useful for checking the interface and decision behavior with synthetic responses and the packaged governance engine.

| Area | Location |
| --- | --- |
| React and TypeScript interface | [src](src/) |
| Python client and run logic | [confident_answers](confident_answers/) |
| FastAPI adapter and backend tests | [services/orchestrator](services/orchestrator/) |
| Public Python API tests | [tests](tests/) |
| Offline scenarios and expected outcomes | [fixtures/demo](fixtures/demo/) |

## Submit a pull request

1. Create a focused branch from `main` in your clone or fork.
2. Update the relevant tests and documentation when behavior changes. For changes to governance decisions, exercise the affected rule with the packaged engine.
3. Run the checks relevant to your change. The [verification section](README.md#verify) lists the full set.
4. Open a pull request against `main`. Describe the change and its motivation, link any related issue, and list the checks you ran. Include screenshots for visual changes when they help reviewers.

Adapted from the [BESSER contribution guide](https://github.com/BESSER-PEARL/BESSER/blob/master/CONTRIBUTING.md).
