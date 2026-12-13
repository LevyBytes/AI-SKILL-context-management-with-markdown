# Codex compaction prompt setting

Codex reads two settings meant to change the summary it writes when it compacts a session: `compact_prompt` and `experimental_compact_prompt_file`. With the OpenAI provider neither has any effect, and Codex gives no warning, so a project leaves both unset. Recovery after a compaction comes instead from a SessionStart hook with source `compact`, which delivers fields from the project's records, as [hooks](hooks.md) describes. [`check_hooks.py`](../../scripts/context_management/check_hooks.py) reports either setting in the project's `.codex/config.toml` as one to remove.

## What the settings are meant to do

Codex's configuration reference [1] lists two keys:

- `compact_prompt`: "Inline override for the history compaction prompt."
- `experimental_compact_prompt_file`: "Load the compaction prompt override from a file (experimental)."

Both replace the prompt Codex uses when it writes a compaction summary itself.

## Why they have no effect

1. **Codex compacts in two ways.** Its analytics counter `task.compact` records the "Number of compactions per type (remote or local), including manual and auto" [2].
2. **Only local compaction reads the prompt.** Codex issue 34428 [3], opened 2026-07-20 and still open on 2026-11-30, reports:
   - `config.compact_prompt` "is read only in the local-compaction branch";
   - the OpenAI provider built into Codex "is routed through compact_remote or compact_remote_v2, neither of which consumes config.compact_prompt";
   - "experimental_compact_prompt_file has the same problem because it resolves into the same config field."

   The issue includes a marker test that shows it. Two commenters confirmed it, one on Codex 0.146.1 signed in with ChatGPT and one in the source of 0.150.1. The second found "The remote compaction paths still do not apply config.compact_prompt, although local compaction does."
3. **A project's own logs show which kind ran.** In a Codex session log under `~/.codex/sessions/`, a remote compaction's entry has an empty summary field, and its replacement history ends in one item with encrypted content. Read the logs for their structure only. An entry of any other shape needs a closer look before it is counted either way.
4. **A remote summary cannot be inspected.** The summary exists only as an encrypted item, so nothing on the machine can show what it kept or whether it followed any prompt.

## What a remote compaction keeps

In the logs this was checked against, the replacement history kept the owner's messages word for word, beside a few developer messages, and replaced the agent's messages and tool results with the encrypted item. So the owner's words survive a compaction and the agent's working state does not. Issue 34428 also reports a harm from this: an instruction meant to be followed once, kept as the last user message, steered the session again right after compaction [3].

## Why leave them unset

- They do nothing with the OpenAI provider, and Codex does not warn about it.
- They are marked experimental [1].
- A prompt file that seems to work invites records to claim that Codex followed it, which nothing on the machine can confirm.

## What replaces them

Codex's hooks documentation [4] says this holds after Codex compacts a root session, even when automatic compaction happens in the middle of a turn:

> SessionStart hooks that match source: "compact" run before the next model request

The project's hook script answers that event with blocks built from the records:

- the owner's rules in force;
- the task in progress, with its scope and next action;
- the runtime universal rules.

No model writes those blocks. The agent's checkpoint is still its own record before a compaction or a handoff, as [context management](../context-management.md) describes.

## When to look again

Run the marker test from issue 34428 [3] if either of these happens:

- the issue is closed as fixed;
- the project moves to a provider that compacts locally.

The test:

1. Set `compact_prompt` to a prompt that tells the summary to begin with a unique word.
2. Run `/compact`.
3. Ask Codex for the word.

Codex names the word only if it used the prompt.

## Sources

1. [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference).
2. [Codex advanced configuration](https://learn.chatgpt.com/docs/config-file/config-advanced).
3. [openai/codex issue 34428](https://github.com/openai/codex/issues/34428), "compact_prompt is loaded but ignored for OpenAI remote compaction".
4. [Codex hooks](https://learn.chatgpt.com/docs/hooks).

## Related studies

These studies informed this feature's development:

- Jiayi Chen, Lizhe Chen, Yujia Chen, Shihan Dou, Ming Zhang, Chendi Ge, Shiguang Ni, Tao Gui, Qi Zhang, Xuanjing Huang, and Maxm Pan. 2026. CompAct-Bench: A Benchmark for Working-Context Compaction in Long-Horizon Agent Tasks. *arXiv preprint* arXiv:2611.25673. [https://arxiv.org/abs/2611.25673](https://arxiv.org/abs/2611.25673). Tasks that had always succeeded averaged 56.7% after compaction, and what a handoff must keep is what the files cannot show: decisions, rejected options, open next steps and constraints word for word, with tentative findings marked. Summaries were cut to 10% of the history. This is why the state is kept in the records and sent by the hooks, not left to a compaction prompt.
