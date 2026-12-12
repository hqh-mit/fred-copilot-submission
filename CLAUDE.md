@AGENTS.md

## Only for Claude

- Never use Opus for subagents. Research runs and builder agents use Haiku 5.5 (`model: "haiku"`) unless the person says otherwise (never Opus).
- Agents on the same provider: use the `Agent` tool. Use T3's `delegate_task` for another provider's model or a
  separate checkout (`isolation: "worktree"`).
- To start several agents at the same time, send all the `Agent` calls in one message.
- Council (Hung's `council` skill, on jarvis only): Fable runs as an `Agent` with `model: "fable"`; Neon and Luna run
  through `delegate_task`. A seat without quota is skipped, never replaced.
