# Published guidance on single-agent vs multi-agent architectures and shared context (labs and framework makers, as of Dec 2026)

## Anthropic: workflows vs agents, the multi-agent research system, Claude Code subagents, context engineering

### Takeaway
Anthropic says to start with the simplest design and add agents only when the task can be split into parallel, read-heavy parts. Its multi-agent research system shows a large quality gain at roughly 15x chat token cost. In every Anthropic design, subagents work in isolated context windows and return a condensed result (or a reference to stored output) to one lead agent, which owns the plan, the synthesis and the user-facing thread.

### Cited Findings
**"Building effective agents" (Dec 19, 2024)**
- Distinguishes workflows ("systems where LLMs and tools are orchestrated through predefined code paths") from agents (LLMs that "dynamically direct their own processes and tool usage"). [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- Core advice: "finding the simplest solution possible, and only increasing complexity when needed"; agentic systems "often trade latency and cost for better task performance." [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- Patterns: prompt chaining (fixed subtasks, programmatic "gates" between steps); routing (classify, then send to a specialised path); parallelization, split into sectioning (independent subtasks) and voting (same task run several times); orchestrator-workers (a central LLM breaks the task down when subtasks "can't be predicted" in advance); evaluator-optimizer (generate-then-critique loop, used when there are "clear evaluation criteria"); autonomous agents for open-ended problems, with warnings about higher cost and compounding errors. [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- Framework caution: abstraction layers can hide prompts and responses and make debugging harder. Start with LLM APIs directly. [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)

**"How we built our multi-agent research system" (Jun 13, 2025)**
- Orchestrator-worker pattern: a lead agent plans, then spawns subagents that search in parallel, each with its own context window. The lead starts "3-5 subagents in parallel rather than serially," and each subagent uses "3+ tools in parallel"; research time fell "by up to 90%" on complex queries. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Token cost: agents use about 4x the tokens of chat, and multi-agent systems about 15x. On BrowseComp, token usage alone explains 80% of performance variance, and three factors together explain 95%. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Gain: an Opus 4 lead with Sonnet 4 subagents beat single-agent Opus 4 by 90.2% on an internal research eval. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- When it helps: "heavy parallelization, information that exceeds single context windows," and breadth-first queries. When it hurts: "most coding tasks involve fewer truly parallelizable tasks than research," and domains that need "all agents to share the same context" are a poor fit. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- How results return: subagents store work in external systems and pass "lightweight references back to the coordinator," which avoids a "game of telephone" through the lead. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Context survival: the lead saves its plan to Memory so it survives context truncation. Completed phases are summarised and key information is stored externally, and the lead can spawn fresh subagents with clean contexts. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Synchronous limit: the lead waits for each batch of subagents, so "the lead agent can't steer subagents, subagents can't coordinate," and one slow subagent blocks the system. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Delegation brief: "Each subagent needs an objective, an output format, guidance on the tools and sources to use, and clear task boundaries." Vague briefs caused duplicated work. [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)

**"Effective context engineering for AI agents" (Sep 29, 2025)**
- Defines context engineering as "the set of strategies for curating and maintaining the optimal set of tokens" at inference. Describes "context rot" (recall drops as context grows) and a finite "attention budget." [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Just-in-time retrieval: keep lightweight identifiers ("file paths, stored queries, web links, etc.") and load data with tools when it's needed. [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Compaction: summarise the conversation near the context limit and restart from the summary. In Claude Code the model "preserves architectural decisions, unresolved bugs, and implementation details." Tool-result clearing is "one of the safest lightest touch forms of compaction." [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Structured note-taking: persistent notes outside the window (a "NOTES.md file," to-do lists, the Pokémon agent's progress tallies), plus a memory tool in public beta. [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Sub-agent architectures: sub-agents "handle focused tasks with clean context windows" and each returns "a condensed, distilled summary of its work (often 1,000-2,000 tokens)," giving "a clear separation of concerns." [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- When to use which: compaction for "extensive back-and-forth" conversations; note-taking for "iterative development with clear milestones"; multi-agent where "parallel exploration pays dividends." [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)

**Claude Code subagents (current docs, read Dec 2026)**
- Each subagent runs in its own context window with its own system prompt, tool allowlist and permissions. "the subagent does that work in its own context and returns only the summary." [Claude Code docs](https://code.claude.com/docs/en/sub-agents)
- What a subagent sees: it "starts fresh" and doesn't see the parent conversation. It gets its system prompt, the delegation message, CLAUDE.md files, a git status snapshot and any preloaded skills. Only its final summary returns to the main conversation. [Claude Code docs](https://code.claude.com/docs/en/sub-agents)
- Background subagents run concurrently and surface their permission prompts in the main session. Each invocation is a new instance, and earlier work can be resumed with full history via `SendMessage`. Subagents can nest up to three layers by default, with at least 20 running concurrently. The docs also mention a "fork mode." [Claude Code docs](https://code.claude.com/docs/en/sub-agents)
- Guidance: use subagents for verbose, self-contained work or for tool restrictions. Stay in the main conversation for "iterative back-and-forth, shared context across phases, or quick targeted changes." [Claude Code docs](https://code.claude.com/docs/en/sub-agents)

### Inferences
- Across all four sources the coherent thread is the lead/main agent's context, and subagents are context-isolated workers. Shared state lives outside the window (memory, files, artifacts) and is passed by reference rather than copied through the lead.
- The 15x multiplier and the "token usage explains 80% of variance" finding together suggest multi-agent helps mostly by buying more total context and reasoning in parallel. That only pays off when the task is valuable and splits into independent parts.

### Gaps
- Anthropic hasn't published a token-cost or quality comparison for subagents in coding (Claude Code) like the one it published for research.
- The "fork mode" in the Claude Code docs (whether a forked subagent inherits the parent's full context) wasn't read in detail, because the docs page was truncated. Check before relying on it.
- I found no Anthropic primary source on "agent teams" or peer-to-peer messaging between subagents.

## Cognition: "Don't Build Multi-Agents" and the 2026 follow-up

### Takeaway
In 2025 Cognition argued for one single-threaded agent with continuous context, because parallel agents make conflicting implicit decisions. By April 2026 it ran multi-agent systems in production, but only a narrow kind: writes stay single-threaded, and extra agents add intelligence (review, advice, map-reduce under a manager), not parallel writes.

### Cited Findings
- "Don't Build Multi-Agents," Walden Yan, Jun 12, 2025. Principle 1: "Share context, and share full agent traces, not just individual messages." Principle 2: "Actions carry implicit decisions, and conflicting decisions carry bad results." [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- Flappy Bird example: one subagent built a Super Mario-style background, another built a bird that "doesn't look like a game asset," and the final agent was left combining two miscommunications. [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- Recommended default: a single-threaded linear agent, where "the context is continuous." Very long tasks can still overflow the window. For those, a separate model can "compress a history of actions & conversation into key details, events, and decisions," which is "hard to get right." [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- On Claude Code: it "never does work in parallel with the subtask agent," and subagents mostly answer well-defined questions, a "purposefully simple approach." [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- Outlook (2025): "in 2025, running multiple agents in collaboration only results in fragile systems." [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- "Multi-Agents: What's Actually Working," Walden Yan, Apr 22, 2026. Multi-agent works when "writes stay single-threaded and the additional agents contribute intelligence rather than actions." [Cognition](https://cognition.com/blog/multi-agents-working)
- Clean-context reviewer: "we found this technique to work best when the coding and review agents do not share any context beforehand." Devin Review finds about 2 bugs per PR, roughly 58% of them severe. [Cognition](https://cognition.com/blog/multi-agents-working)
- "Smart friend": a smaller primary model calls a stronger model as a tool and shares "a fork of the full context of the primary model with the smart model," which they call an 80/20 solution. It failed when the primary was too weak ("SWE 1.5 was not good enough at being the primary model"). [Cognition](https://cognition.com/blog/multi-agents-working)
- Manager and child Devins: a manager "can break a larger task into pieces, spawn child Devins," coordinated through an internal MCP. The manager "splits work, children execute, the manager synthesizes and reports back." [Cognition](https://cognition.com/blog/multi-agents-working)
- Failure modes still open: managers over-instruct; "Agents assume they share state with their children when they don't"; children don't message the manager by default; unstructured swarms are "mostly a distraction." [Cognition](https://cognition.com/blog/multi-agents-working)

### Inferences
- The 2026 position lines up with Anthropic's: many readers or advisors, one writer, and synthesis by a single manager that owns the user-facing report.
- Two different context policies are endorsed for different jobs: a full-context fork when the helper must reason on the primary's behalf (smart friend), and a zero-shared-context start when independence is the point (reviewer).

### Gaps
- Cognition hasn't published the internals of its context-compression model or its compaction format.
- Token cost of the manager/child setup isn't reported.

## OpenAI: Agents SDK handoffs vs agents-as-tools, and "A practical guide to building agents"

### Takeaway
OpenAI says to maximise one agent first, and to split only when instructions get too conditional or tools overlap. In the manager pattern (agents as tools) one agent keeps the user-facing conversation. In the decentralised pattern (handoffs) the conversation itself moves to the specialist, which by default sees the whole prior history, with filters available to trim it.

### Cited Findings
- Practical guide (PDF metadata dated Apr 7, 2025): "Our general recommendation is to maximize a single agent's capabilities first... often a single agent with tools is sufficient." Split "when your agents fail to follow complicated instructions or consistently select incorrect tools." [OpenAI guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- Splitting triggers: complex logic (many if-then-else branches) and tool overload. "The issue isn't solely the number of tools, but their similarity or overlap. Some implementations successfully manage more than 15 well-defined, distinct tools while others struggle with fewer than 10 overlapping tools." [OpenAI guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- Manager pattern: a central manager orchestrates specialists through tool calls; "Instead of losing context or control, the manager intelligently delegates... synthesizing the results into a cohesive interaction," and it is "ideal for workflows where you only want one agent to control workflow execution." [OpenAI guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- Decentralised pattern: "Handoffs are a one way transfer"; on a handoff the SDK starts the new agent "while also transferring the latest conversation state." It's suited to triage, "when you don't need a single agent maintaining central control or synthesis." The specialist can be given a handoff back. [OpenAI guide](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf)
- SDK handoffs: "the new agent takes over the conversation, and gets to see the entire previous conversation history." [Agents SDK: Handoffs](https://openai.github.io/openai-agents-python/handoffs/)
- `input_filter` receives `HandoffInputData` and returns a modified version. The built-in `handoff_filters.remove_all_tools` strips tool-call items. `nest_handoff_history` summarises earlier history into assistant summary segments; it is "an opt-in beta and is disabled by default." `on_handoff` runs when the handoff fires and can take typed `input_type` data. `RECOMMENDED_PROMPT_PREFIX` adds handoff guidance to instructions. [Agents SDK: Handoffs](https://openai.github.io/openai-agents-python/handoffs/)
- Agents as tools vs handoffs: use `Agent.as_tool()` when "a specialist should help with a bounded subtask but should not take over the user-facing conversation." Use handoffs when "the specialist [should] own the remainder of the current turn." The two can be combined. Orchestrating with code (structured-output routing, chaining, `asyncio.gather`) is "more deterministic and predictable, in terms of speed, cost and performance." [Agents SDK: Multi-agent](https://openai.github.io/openai-agents-python/multi_agent/)

### Inferences
- With handoffs there is one shared transcript and the "speaker" changes. Coherence comes free, but every specialist pays for the full history unless a filter trims it.
- Agents-as-tools keeps one owner of the thread; the specialist's output comes back as a tool result for the manager to fold into its reply.

### Gaps
- The multi-agent page doesn't say exactly what history an `as_tool()` agent receives; the Tools guide holds that detail and wasn't read. My understanding is that it gets only the generated tool input, but that is unverified here.
- OpenAI has published no benchmark comparing manager vs handoff patterns.

## Manus: context engineering and Wide Research

### Takeaway
Manus's core advice is about keeping one agent's context cheap and stable: a KV-cache-friendly append-only prefix, masked rather than removed tools, the file system as external memory, recited plans, and errors left in. For multi-item work it fans out to fully isolated parallel sub-agents that never talk to each other and report only to a main controller.

### Cited Findings
- "Context Engineering for AI Agents: Lessons from Building Manus," Yichao "Peak" Ji, Jul 18, 2025: "the KV-cache hit rate is the single most important metric for a production-stage AI agent." "Keep your prompt prefix stable"; "Make your context append-only"; avoid timestamps at the start of the system prompt. [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Cost: cached input is "0.30 USD/MTok, while uncached ones cost 3 USD/MTok" (Claude Sonnet example), and the average input-to-output ratio in Manus is "around 100:1." [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Tool management: "Rather than removing tools, it masks the token logits during decoding," using consistent prefixes (`browser_`, `shell_`). [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- File system as context: "unlimited in size, persistent by nature"; "Our compression strategies are always designed to be restorable" (drop page content, keep the URL). [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Recitation: "By constantly rewriting the todo list, Manus is reciting its objectives into the end of the context." [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Errors: "leave the wrong turns in the context." Diversity: "don't few-shot yourself into a rut." [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- The context-engineering post doesn't discuss multi-agent designs. [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- "Wide Research: Beyond the Context Window" (dated Wednesday, Oct 29; year not shown on the page, likely 2025): claims that "by the eighth or ninth item in a multi-subject research task, the AI starts fabricating." Its fix is "n parallel sub-agents to process n items simultaneously," each a full Manus instance with its own VM and "A fresh, empty context window." [Manus](https://manus.im/blog/manus-wide-research-solve-context-problem)
- Coordination: "the sub-agents do not communicate with each other, all coordination flows through the main controller," which collects results and synthesises one report. Not recommended for "small tasks (fewer than 10 items)" or "deeply sequential tasks." [Manus](https://manus.im/blog/manus-wide-research-solve-context-problem)
- Vendor claims on quality ("no quality cliff") come without published data. [Manus](https://manus.im/blog/manus-wide-research-solve-context-problem)

### Inferences
- Adding parallel agents breaks the single stable prefix that Manus optimises for. Fan-out pays only when per-item context isolation is worth more than cache reuse.
- In Manus's design the user-facing thread is the main controller's. Sub-agents are invisible workers whose outputs are merged.

### Gaps
- No Manus primary source on how sub-agent outputs are formatted or sized when they return, or on token cost per Wide Research run.
- The 8-9 item fabrication threshold is anecdotal, with no methodology given.

## LangChain / LangGraph: supervisor vs swarm, benchmark, reconciling Anthropic and Cognition

### Takeaway
LangChain's benchmark found that a single agent degrades once it carries unrelated tools and instructions, while swarm (handoff) slightly beats supervisor because the supervisor loses fidelity "translating" sub-agent output. Harrison Chase reconciles Anthropic and Cognition on one axis: parallel reads are fine, parallel writes are dangerous, and context engineering decides the outcome either way.

### Cited Findings
- "Benchmarking Multi-Agent Architectures," Jun 10, 2025: a modified τ-bench retail set (first 100 examples, gpt-4o) plus six "distractor" domains, each with 19 tools and a wiki. It compares a single agent, swarm (handoffs, where the active agent replies to the user directly) and supervisor ("Only the supervisor agent can respond to the user"). [LangChain](https://www.langchain.com/blog/benchmarking-multi-agent-architectures)
- Results: the single agent drops sharply with two or more distractor domains, and its token use grows with domain count. Swarm and supervisor stay roughly flat on tokens. Swarm slightly outperforms supervisor, and supervisor uses more tokens than swarm. [LangChain](https://www.langchain.com/blog/benchmarking-multi-agent-architectures)
- Supervisor fixes: strip handoff messages from sub-agent state, add a `forward_message` tool so the supervisor can pass a sub-agent's answer to the user verbatim, and tune tool naming. They attribute the original gap to "translation" errors (a game of telephone) and report a "nearly 50% increase" for the improved supervisor. [LangChain](https://www.langchain.com/blog/benchmarking-multi-agent-architectures)
- "How and when to build multi-agent systems," Harrison Chase, Jun 16, 2025: the two posts agree more than their titles suggest. Read-heavy systems parallelise easily, and conflicting writes do much more damage than conflicting reads. Anthropic's system has many research agents, but one agent writes the report. [LangChain](https://www.langchain.com/blog/how-and-when-to-build-multi-agent-systems)
- Chase: multi-agent works mainly by spending more tokens, so task value must justify the cost. Domains that need shared context or have many inter-agent dependencies (most coding) are poor fits today. He also calls for durable execution (resume from failure rather than restart) and observability. [LangChain](https://www.langchain.com/blog/how-and-when-to-build-multi-agent-systems)

### Inferences
- The supervisor result is direct evidence of context loss when results are paraphrased through an intermediary. Forwarding verbatim, or passing references (Anthropic's approach), is the published mitigation.
- Swarm keeps one shared message history, so coherence is natural, but the user sees whichever agent is active. Supervisor gives one voice at the cost of translation loss.

### Gaps
- The benchmark is one task family on one model (gpt-4o, retail), so it doesn't generalise to writing-heavy or long-horizon tasks.
- The LangGraph docs pages on shared message state vs private scratchpads (hierarchical teams) weren't fetched in this pass.

## Google ADK: sub-agents, AgentTool, shared session state

### Takeaway
ADK gives two delegation semantics. A sub-agent transfer hands the user conversation to the target. AgentTool keeps the caller in charge and returns the callee's answer as a tool result. Shared data between agents goes through `session.state`, which agents write via event `state_delta` (for example with `output_key`) and read through `{key}` templating. In ADK 2.0, task and single-turn agents see only events from their own branch.

### Cited Findings
- AgentTool vs sub-agent: with AgentTool, Agent B's answer is "passed back to Agent A, which then summarizes the answer and generates a response to the user." With a sub-agent, "the responsibility of answering the user is completely transferred to Agent B." `skip_summarization` bypasses the caller's LLM re-summarisation, which is recommended when the output is already well formatted. `propagate_grounding_metadata=True` forwards citations to the parent's session state. [ADK: Function tools](https://adk.dev/tools-custom/function-tools/)
- ADK 2.0 collaboration (Python and Go v2.0.0): a coordinator delegates to sub-agents. A task-mode agent "executes until it calls `finish_task`"; chat mode needs "explicit `transfer_to_agent` calls to hand back control." Isolation: "each agent only sees events from its own branch when building context for AI model calls." For parallel runs, "the parent agent receives the collected results." Task-mode agents "must be leaf agents." [ADK: Collaboration](https://adk.dev/workflows/collaboration/)
- Workflow types in ADK 2.0: graph-based, dynamic (code), collaborative (coordinator) and template (Sequential/Loop/Parallel), plus experimental agent routing. [ADK: Workflows](https://adk.dev/workflows/)
- Session state is "the agent's dedicated scratchpad for that specific interaction," while `session.events` holds the full history. Prefixes: none (session), `user:`, `app:`, and `temp:` (invocation-only, discarded afterwards). [ADK: State](https://adk.dev/sessions/state/)
- `output_key` saves an agent's final response into state via `state_delta`. Updates should go through `EventActions.state_delta` and `append_event()`; modifying state directly bypasses event tracking and isn't thread-safe. `{key}` in instructions injects state values. Sub-agents called through Sequential or Parallel agents share the invocation ID "and, therefore, the same `temp:` state." [ADK: State](https://adk.dev/sessions/state/)

### Inferences
- ADK separates the narrative history (events) from structured hand-off data (state keys). A pipeline passes results between agents by named state keys rather than by re-reading each other's transcripts, which is a concrete way to keep one session coherent without sharing full context.

### Gaps
- The older ADK multi-agent page now redirects, and the current docs I read don't say what history a `transfer_to_agent` target sees by default (the `include_contents` setting) or whether AgentTool forwards state and artifact changes to the parent. Verify against the ADK source.
- Google has published no token-cost or reliability data for its patterns.

## Cross-cutting: keeping one coherent conversation and how background or sub agents report back

### Takeaway
Every source that keeps a single coherent user-facing thread does it by naming one owner (a lead, manager, supervisor or coordinator) and treating other agents as isolated workers whose results come back as one bounded artefact: a summary, a tool result, a reference to stored output, or a state key. The alternative, used by OpenAI handoffs and LangGraph swarm, is a single shared transcript in which the active agent changes. That gives full context to whoever is speaking, at a higher token cost and with no central synthesis.

### Cited Findings
- Summary return: Claude Code returns "only the summary" to the main thread [Claude Code docs](https://code.claude.com/docs/en/sub-agents); Anthropic's sub-agents return summaries of "often 1,000-2,000 tokens" [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents).
- Reference return: subagents write to external storage and pass "lightweight references back to the coordinator." [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Tool-result return with the caller keeping the thread: OpenAI `as_tool()` [Agents SDK](https://openai.github.io/openai-agents-python/multi_agent/); ADK AgentTool [ADK](https://adk.dev/tools-custom/function-tools/).
- Verbatim forwarding to cut translation loss: LangGraph `forward_message` [LangChain](https://www.langchain.com/blog/benchmarking-multi-agent-architectures); ADK `skip_summarization` [ADK](https://adk.dev/tools-custom/function-tools/).
- Shared transcript with a changing speaker: OpenAI handoffs give the target "the entire previous conversation history," with optional filters or a nested summary [Agents SDK](https://openai.github.io/openai-agents-python/handoffs/); LangGraph swarm [LangChain](https://www.langchain.com/blog/benchmarking-multi-agent-architectures).
- Structured shared state alongside the transcript: ADK `session.state`, `output_key`, `temp:` [ADK](https://adk.dev/sessions/state/); Manus files and todo.md [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus); Anthropic memory and plan persistence [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system).
- Single writer: Cognition's "writes stay single-threaded" [Cognition](https://cognition.com/blog/multi-agents-working); Chase's reads-vs-writes framing [LangChain](https://www.langchain.com/blog/how-and-when-to-build-multi-agent-systems).
- Background reporting: Claude Code background subagents run concurrently and surface permission prompts in the main session [Claude Code docs](https://code.claude.com/docs/en/sub-agents). Anthropic's research lead is synchronous and "can't steer subagents" [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system). Cognition notes child-to-manager messages don't happen by default [Cognition](https://cognition.com/blog/multi-agents-working).

### Inferences
- For a product where several specialised agents act on the same unit of work, the published consensus points to one owning agent and one persisted history per unit. Workers get a written brief (objective, output format, tools, boundaries) and return either a bounded summary or a pointer into shared storage, and only the owner writes to the user-facing thread. Where a helper must reason as the owner would, Cognition's evidence favours forking the owner's full context. Where independence matters (review), it favours a clean context.
- Token cost scales with how much history each agent sees: shared-transcript handoffs pay the most, isolated workers the least. Context loss runs the other way, which is why sources pair isolation with verbatim forwarding or references.

### Gaps
- No source published a controlled comparison of summary-return vs reference-return vs full-history sharing on the same task.
- Little primary guidance exists on asynchronous background agents posting progress into a live user thread mid-task. Anthropic names it as a limitation, and Cognition names the lack of child-to-manager messaging as an open problem.
