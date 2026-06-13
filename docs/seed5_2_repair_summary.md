# Seed 5.2 Repair Summary

Generated: 2026-06-08T03:44:19.412626+00:00

## Result

Repair passed. The previous `codex_exec_returncode_2` was caused by an unsupported `--ask-for-approval never` option in the installed `codex-cli 0.130.0`. The parser invocation now uses `codex exec --sandbox read-only --skip-git-repo-check --ephemeral --output-schema ... --output-last-message ... -`.

## Evidence

- Root-cause probe: `/home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_2_codex_exec_repair_probe.json`
- Direct live parser QA: `/home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_2_repair_live_parser_qa.json`
- API live parser QA: `/home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_2_repair_api_live_parser_qa.json`
- API full responses: `/home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_2_repair_api_live_parser_responses.json`
- Secret scan: `/home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_2_repair_secret_scan.json`

## QA Summary

- `/api/llm/parse`: 4/4 commands returned HTTP 200 and `status=parsed`.
- Parser mode: 4/4 `codex_oauth_cli_v1`.
- Observation Contract validation: 4/4 valid.
- Vehicle commands: none emitted.
- Secret scan: 28 JSON artifacts checked, all clear.
- Regression tests: 156 unittest tests passed.

Seed 5.3 was not started.
