---
name: jev-brain
description: Pass one caller-selected desktop step to jev through the CLI or local stdio MCP.
---

# Computer use

Choose a single sub-goal and use an API when it covers the requested operation. Preview a desktop step with `jev-brain use --target LABEL --request GOAL`. The caller owns the decision.

The bundled adapter previews native controls. It returns `unverifiable input` with zero steps for a live mutation because its AX observations are independent. For user-authorized input with a trusted external executor, supply `--act --expect NATIVE_APP` and a specific control in TextEdit, Notes, Finder or Calendar. Browser execution is refused. For literal content, use `--text` with the single target `focused field`. Request a button press in a separate call. The user grants local permission with `jev-brain consent` in their own terminal. MCP exposes the same step as `use` and takes a boolean `act`.

Check the CLI exit status, then read stdout. When stdout is nonempty, parse it as JSON and read its outcome, even on a nonzero exit status: an executor-backed refusal exits 2 with a JSON result. When stdout is empty, read stderr: a local validation refusal, such as an empty target, exits 2 and explains itself there. The outcome `stopped` means the user stopped input at the abort corner. Do not retry or repair the runner after it. Over MCP, read the structured tool result. A timeout or interruption can follow partial input. On a missing target, focus mismatch, or ambiguous control, reassess the front window before requesting another step. Keep sensitive surfaces and private data out of requests. The audit records a call ID, time, app bundle when verified, argument length and outcome code.

For setup, use `jev-brain doctor` and the [README](https://github.com/talalkashar/jev-brain#install-the-macos-runner). The optional `health` and `decide` tools use the local mock server. Its closed-question answers are fixed.
