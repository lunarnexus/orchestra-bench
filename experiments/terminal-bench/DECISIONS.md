# Terminal-Bench integration decisions

## Approved scope

- Use Terminal-Bench 2.0 with Harbor as the prospective benchmark foundation. Harbor replaces the legacy Terminal-Bench harness, not the Terminal-Bench benchmark.
- Exclude SWE-bench from this effort.
- Work on the `terminal-bench` branch of orchestra-bench.
- Test integration before deciding on a rewrite, deleting legacy code, or cleaning up the project.
- Keep the existing implementation untouched as a reference during testing.
- Create this isolated test area and record decisions and research here. This authorization does not include installing dependencies, running paid model evaluations, or deleting files.

## Integration requirements

- Run Orchestra inside a single benchmark task environment. Orchestra controls the parent/subagent workflow; Harbor supplies the benchmark environment and verification.
- Preserve the complete native Pi session for debugging, plus Orchestra run artifacts and available subagent sessions.
- Support exercising Orchestra `/slash` commands to test its features.
- Pi RPC is optional, not a requirement. Select the launch method from test evidence.
- Test asynchronous return delivery and parent continuation, not merely concurrent subagent execution.
- Defer timeout tuning until basic integration works.

## Evaluation intent

Orchestra's primary value target is preserving expensive parent-session context by delegating bounded work to specialized, often cheaper/local subagents. Parallel execution is one mechanism, not the definition or sole measure of Orchestra.

Assess complete delegated workflows and task outcomes. Retain parent context/compaction measurements, parent and subagent usage/cost, role/model configurations, and diagnostic artifacts where available. Keep upstream benchmark rewards separate from Orchestra-specific measurements.

## Test model configuration

- Set testing to `vllm/LOADED` with the correct local endpoint and API configuration.
- Use OpenAI only when explicitly selected by the user.
- This is configuration guidance, not a requirement for special enforcement code.
- Historical commands remain unchanged as execution evidence; prospective commands use `vllm/LOADED`.

## Not yet decided

- Whether to extend Harbor's built-in Pi integration or implement a custom installed agent.
- Pi launch/interaction method.
- Which old implementation components to port.
- Whether to retire the old engine after the replacement is validated.
- Dependency versions, installation method, and evaluation budgets.
