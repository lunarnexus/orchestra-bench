# Second genuine TB2 task: prove-plus-comm

- Source: terminal-bench 2.0 pinned commit `69671fbaac6d67a7ef0dfec016cc38a64ef7a77c`.
- Original image: `alexgshaw/prove-plus-comm:20251031`; original workdir `/workspace`.
- Task operational image/budgets/instruction/verifier unchanged. Manifest translated from version1.0 memory/storage strings to Harbor schema1.1 MB fields; this is not a byte-identical manifest.
- Model: `vllm/LOADED`, local VLLM_BASE_URL, API openai-completions.
- Trial: `results/tb2-prove-plus-comm-python/2026-10-11__03-47-11/prove-plus-comm__sGovmP5/`.
- Reward1.0; no exceptions; harness ok/exit0/settled.
- Verifier: all four proof-file/compiled-proof/content tests passed.
- Agent phase196.1 seconds; reported total342 seconds.
- No orch_dispatch calls: genuine task portability validation, not delegated benchmark workflow.
- Parent session, harness logs and Orchestra state retained.
- Ubuntu installer now uses isolated `/opt/orchestra-venv` plus `/usr/local/bin/orchestra` symlink; no system pip override.
- Remaining regression spotted during final check: installer hardcodes `python3.12-venv`, incompatible with first task's Debian image. Both genuine task passes were obtained on different installer revisions; final common installer compatibility must be checked before claiming portability.
