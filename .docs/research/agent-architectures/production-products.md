# How production AI agent products structure agents and keep per-conversation history

Researched 2026-12-01. Sources are mostly vendor blogs, docs and changelogs; vendor claims are marked as such. Secondary summaries (ZenML, LangChain customer stories, search-result digests) are flagged.

## Q1. Product by product: one agent or many, routing/delegation, and what history each agent sees

### Takeaway
Customer-facing products (Sierra, Decagon, Fin, Agentforce) run one customer-visible agent per conversation, built as a pipeline of several models plus supervisor/validator models, with per-message selection of a procedure or topic against the full conversation history. Coding agents mostly run one agent per task or session; where they delegate (Devin managers, Claude Code subagents, Replit), the children get a fresh, narrow context and return a summary to the parent, and Cognition argues writes should stay single-threaded.

### Cited Findings

**Sierra (customer-facing)**
- Agents use "15+ frontier, open-weight, and proprietary models, depending on the job to be done"; agents are composed "from cleanly separated capabilities" (retrieval, classification, tools, policies, tone) rather than "monolithic agents." Post dated 2025-12-03, by Thiaga Rajan. — [Sierra, Constellation of models](https://sierra.ai/blog/constellation-of-models)
- Stated reason: "Utilizing one model for everything forces unnatural trade-offs — speed vs. accuracy vs. tone"; modularity also lets them swap models and fail over when a provider degrades. — [Sierra, Constellation of models](https://sierra.ai/blog/constellation-of-models)
- Every production agent is overseen by several supervisory agents ("Jiminy Crickets"), each with a defined role, its own models and adjustable autonomy, evaluated separately. An input-filtering supervisor screens user messages (jailbreaks, context poisoning); an output supervisor audits each action and response. "For high-risk topics, supervisors can switch from observe to intercept." Post dated 2025-10-02. — [Sierra, Enterprise-grade agents](https://sierra.ai/blog/enterprise-grade-agents)
- Rationale: LLMs are non-deterministic, so the goal shifts "from 'perfect adherence' to bounded error rates"; detection is layered as fast high-recall checks plus slower high-precision reasoning; latency (especially voice) constrains interventions. — [Sierra, Enterprise-grade agents](https://sierra.ai/blog/enterprise-grade-agents)
- Secondary (talk summary, not Sierra directly): Journeys is a no-code layer said to compile down to Agent SDK code; roughly 10-15 model invocations per conversation turn. — [ZenML LLMOps database](https://www.zenml.io/llmops-database/building-production-scale-voice-and-multi-modal-customer-experience-agents)
- Memory: Sierra marketing describes personalisation "based on real-time context from conversation history"; a third-party security review says its Agent Data Platform keeps durable cross-session state combining conversation history with enterprise records. — [sierra.ai](https://www.sierra.ai); [Adversa review](https://airq.adversa.ai/agent/sierra) (third party)

**Decagon (customer-facing)**
- AOPs (Agent Operating Procedures) are "step-by-step set of natural language instructions backed by code"; CX teams write them, engineers add guardrails, integrations and logic; key validation for sensitive actions (refunds, identity verification) runs in code. Post 2025-04-08, Bihan Jiang. — [Decagon, Why we built AOP](https://decagon.ai/blog/why-we-built-aop)
- Rationale: decision trees "are inherently linear and static" and break on unpredictable phrasing. — [Decagon, Why we built AOP](https://decagon.ai/blog/why-we-built-aop)
- Per-message pipeline: the agent "extracts the intent, referencing the full conversation history," selects an AOP, falls back to RAG if none matches, and "this process repeats with each new message, allowing the AI agent to adapt if the customer changes topics mid-conversation." — [Decagon, Agent architecture](https://decagon.ai/modules/agent-architecture)
- A supervisor model checks each reply before it reaches the customer (topic fit, intent alignment, grounding) and can revise it or trigger escalation; a bad-actor model evaluates intent at conversation start. — [Decagon, Agent architecture](https://decagon.ai/modules/agent-architecture); [Decagon, Layered guardrails](https://decagon.ai/resources/designing-layered-guardrails-for-reliable-ai-agents)
- AOPs are built from nodes combining tools, metadata and instructions that act as checkpoints for execution and observability; Git-based versioning for technical teams. — [Decagon, From SOPs to AOPs](https://decagon.ai/blog/from-sops-to-agent-operating-procedures)

**Intercom Fin (customer-facing)**
- Fin AI Engine is a three-phase pipeline: (1) refine query (safety/relevance screening, rewrite, check whether a workflow or custom answer should fire), (2) generate via custom RAG with a proprietary retrieval/reranking model and the Fin Apex generative model, (3) validate (confidence, grounding); if checks fail, Fin escalates. — [Intercom, The Fin AI Engine](https://www.intercom.com/help/en/articles/9929230-the-fin-ai-engine)
- OpenAI's case study describes this as a modular sub-agent architecture (retrieval, reranking, multi-stage validation). — [OpenAI, Intercom case study](https://openai.com/index/intercom)
- Procedures are built from Steps, Tools and Guidance; handoff step options include handing to a teammate for a human decision after which Fin resumes, converting to a ticket, or passing to a workflow (search-result digest of Intercom help docs). — [Intercom, Building Fin Procedures](https://intercom.com/help/en/articles/13449439-building-fin-procedures)
- After handoff, "Fin exits the Procedure but may still be available to the customer for general questions." AI and humans share the same conversation, with a structured handoff note added to it. — [Intercom Learning Center, AI-human collaboration](https://www.intercom.com/learning-center/ai-human-collaboration-procedures-handoffs)

**Salesforce Agentforce (customer-facing and internal)**
- Atlas uses "State" as short- and long-term memory, "Flow" as the framework for next steps, graph-based workflows, and "cooperative agent swarms" coordinated by a "concierge orchestrator." Design choices: declarative (YAML) agent definitions, async event-driven pub/sub, strongly typed module interfaces. Post dated Dec 10 (year likely 2024). — [Salesforce Engineering, Inside Atlas](https://engineering.salesforce.com/inside-the-brain-of-agentforce-revealing-the-atlas-reasoning-engine/)
- Each request is matched against the agent's topics; topics define which actions are valid and which policies apply; Atlas runs a reason-act-observe cycle, visible in Agent Builder (search-result digest). — [Trailhead, Atlas Reasoning Engine](https://trailhead.salesforce.com/content/learn/modules/reasoning-in-artificial-intelligence/discover-the-atlas-reasoning-engine)
- Multi-Agent Orchestration (GA) gives "a single orchestrator as the entry point across every agent"; Atlas reviews each agent's description, instructions and actions to pick a specialist; Agent Script lets builders hard-code routing for mission-critical paths; A2A to third-party agents was described as pilot; session tracing records which agent handled each turn. — [Salesforce, Multi-agent orchestration](https://www.salesforce.com/blog/multi-agent-orchestration/)

**Devin / Cognition (coding)**
- "Don't Build Multi-Agents" (Walden Yan, 2025-06-12): principles "Share context, and share full agent traces, not just individual messages" and "Actions carry implicit decisions, and conflicting decisions carry bad results"; default is "a single-threaded linear agent," with a separate model to "compress a history of actions & conversation into key details, events, and decisions" for long tasks. — [Cognition](https://cognition.com/blog/dont-build-multi-agents)
- Managed Devins (2026-03-19, available to all users): the main session "acts as a coordinator," splits work, tracks progress, resolves conflicts and assembles output; each child is a full Devin in its own VM with "a clean slate, a narrow focus"; coordinator can send "instructions, context, or corrections" mid-task, sleep or terminate children, schedule messages to itself, and read children's full trajectories. Each child has its own session link the user can open and message directly. — [Cognition, Devin can now manage Devins](https://cognition.com/blog/devin-can-now-manage-devins)
- Docs digest: children that finish or need input notify the coordinator, which wakes without polling. — [Devin docs, Advanced capabilities](https://docs.devin.ai/work-with-devin/advanced-capabilities)
- "Multi-Agents: What's Actually Working" (2026-04-22): works when "writes stay single-threaded and the additional agents contribute intelligence rather than actions." Working patterns: clean-context reviewer (Devin Review, best when coder and reviewer "do not share any context beforehand"); "smart friend" stronger model given a fork of the primary's full context; manager/child Devins coordinated through an internal MCP, shape "map-reduce-and-manage." Admitted failure mode: "Agents assume they share state with their children when they don't"; child-to-manager messaging needed dedicated work. Parallel writer swarms still do not work well. — [Cognition](https://cognition.com/blog/multi-agents-working)

**Claude Code (coding)**
- Subagents run "in its own context window with a custom system prompt, specific tool access, and your permission rules"; a subagent "doesn't see your conversation history"; it gets a delegation message, CLAUDE.md, git status, and its own prompt. Forks are the exception and inherit the parent conversation. Only the final report returns, not the transcript. Nesting allowed to three levels by default. — [Claude Code docs, Subagents](https://code.claude.com/docs/en/sub-agents)
- Cognition's 2025 description: Claude Code subagents do not write code in parallel with the main agent and mostly answer questions, keeping investigative work out of the main history. — [Cognition](https://cognition.com/blog/dont-build-multi-agents)

**GitHub Copilot coding agent**
- "Copilot can only work on one branch at a time and can open one pull request per task." Sessions start from Copilot home, panels in issues/PRs, the Agents tab, or automations on schedules/events; custom agents and skills supply task instructions. — [GitHub Docs, About coding agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)

**OpenAI Codex (cloud)**
- Launch (May 2025): each task runs "independently in a separate, isolated environment preloaded with your codebase"; work verifiable via "citations, terminal logs and test results"; results can become a GitHub PR. — [OpenAI, Introducing Codex](https://openai.com/index/introducing-codex/)
- Current docs: each task has its own workspace and keeps running while your machine sleeps; follow-ups go in "the same chat"; then "commit or open a pull request when you're ready"; multiple tasks share one environment with separate state. — [Codex cloud docs](https://learn.chatgpt.com/docs/cloud)

**Cursor background / cloud agents**
- Slack integration (changelog 1.1): mention @Cursor in a thread, the agent reads the whole thread and opens PRs. — [Cursor changelog 1.1](https://cursor.com/changelog/1-1)
- 2026-08-19: agents subscribe to event sources (threads, PRs) and wake on events; cloud agents auto-subscribe to their own PRs and drive them to completion (fix CI, address bot comments); "@cursor check back in an hour." — [Cursor changelog 08-19-26](https://cursor.com/changelog/08-19-26)
- 2026-10-19: cloud agents open PRs ready for review rather than drafts; "Fix with agent" on a PR page follows up the agent that opened it. — [Cursor cloud agents release notes](https://cursor.com/docs/release-notes/cloud-agents)

**Notion AI agents**
- Notion 3.0 (2025-09-18): personal Agent gets a page of instructions that "acts like a memory bank"; pulls context from workspace and connected tools within user permissions; up to 20 minutes of autonomous multi-step work. — [Notion, Introducing Notion 3.0](https://www.notion.com/blog/introducing-notion-3-0)
- Custom Agents (public beta 2026-02-24, out of beta 2026-05-04 per digest): team-shared, run on schedules or triggers (page comments, database adds, Slack, Mail, Calendar). — [Notion, Introducing Custom Agents](https://www.notion.com/blog/introducing-custom-agents); [Notion releases 3.3](https://www.notion.com/releases/2026-02-24)

**Replit Agent**
- Moved from a single ReAct agent to a multi-agent design (manager, editor, verifier), each "constrained to perform the smallest possible task" (LangChain customer story, promotional). — [LangChain, Replit](https://www.langchain.com/blog/customers-replit)
- Later added a sub-agent orchestrator that improved memory compression (from ~35 to 45-50 memories per compression) (secondary summary). — [ZenML](https://www.zenml.io/llmops-database/autonomous-coding-agent-evolution-from-short-burst-to-extended-runtime-operations)
- Each agent runs as its own Temporal Workflow. — [Temporal case study](https://temporal.io/resources/case-studies/replit-uses-temporal-to-power-replit-agent-reliably-at-scale)
- Agent 4 reportedly coordinates multiple agents in parallel (third-party blog). — [Tessl](https://tessl.io/blog/replits-agent-4-coordinates-multiple-ai-agents-to-build-apps-in-parallel/)

**Lindy**
- Only human-in-the-loop docs were found (see Q3).

### Inferences
- Across customer-facing products the pattern is "one voice, many models": a single conversational agent the customer talks to, with routing done as per-turn selection of a procedure/topic over the full transcript, and specialised models (classifiers, retrievers, supervisors, validators) running beside it rather than as separate conversational agents. Agentforce is the outlier with an explicit orchestrator-to-specialist-agent model.
- In coding products, delegated agents get a clean, narrow context and return a summary; the main thread does not carry the child's full trace. Cognition explicitly treats lost shared state between manager and child as the main open problem.
- Sierra's and Decagon's rationale converges: reliability is a systems problem, handled by separating policy enforcement (code, supervisors) from conversational generation.

### Gaps
- No primary Sierra source for Journeys/Agent SDK internals or how conversation memory is stored per agent; only secondary summaries.
- No primary detail on Fin's routing internals beyond the three-phase engine; whether Fin and a human can both answer in the same conversation after handoff is only partly described.
- No primary Agentforce 2026 release notes or Agent Script docs were fetched.
- Lindy memory and agent-to-agent design: no documentation found.
- Replit's manager/editor/verifier roles come from LangChain marketing and talk summaries, not a Replit technical write-up.
- Cursor's own background-agent docs page redirected off-domain during fetch (to an unrelated host), so it was not used; Cursor details come only from changelogs.

## Q2. Is there one thread/timeline per unit of work, and how do background progress and results land in it?

### Takeaway
Yes, almost universally: customer products keep one conversation that AI and humans share; coding products keep one session/task (and usually one PR) per unit of work, with logs attached to it. Background results arrive as notifications or events into that same thread (Claude Code completion notifications, Devin child-to-coordinator wake-ups, Cursor subscriptions, Copilot PR timeline), while child agents' detailed work stays in their own linked sessions.

### Cited Findings
- Fin: on escalation Fin adds "a structured note to the conversation"; the human receives "a conversation that already contains" the issue, collected data, lookups and escalation reason, so they don't repeat questions. — [Intercom Learning Center](https://www.intercom.com/learning-center/ai-human-collaboration-procedures-handoffs)
- Fin escalations include a structured summary and AI and human agents share the same conversation thread and context (Fin.ai guide, search digest). — [Fin Procedures guide](https://fin.ai/learn/fin-procedures-guide)
- Intercom Procedures updates added internal notes for handoffs and tracking of when procedures trigger, resolve or hand off. — [Intercom blog, Procedures and Simulations updates](https://intercom.com/blog/procedures-simulations-updates)
- Sierra: Agent Traces show the step-by-step decision path per conversation; monitors let CX teams observe performance. — [Sierra, Confidence in every conversation](https://sierra.ai/uk/blog/confidence-in-every-conversation)
- Agentforce: session tracing captures each multi-agent interaction turn by turn, showing which agent handled a turn and where it routed. — [Salesforce, Multi-agent orchestration](https://www.salesforce.com/blog/multi-agent-orchestration/)
- Devin: each child has its own session link to "inspect its work or message it directly"; the coordinator assembles results and reports back; the coordinator wakes on child notifications without polling. — [Cognition, Manage Devins](https://cognition.com/blog/devin-can-now-manage-devins); [Devin docs](https://docs.devin.ai/work-with-devin/advanced-capabilities)
- Claude Code: a background subagent's results "reach Claude as a completion notification in a later turn," "marked as an automated event rather than a message from you"; only the top-level subagent's summary returns. — [Claude Code docs, Subagents](https://code.claude.com/docs/en/sub-agents)
- Copilot: in the PR timeline, the "Copilot started work" event links to **View session** logs; `gh agent-task view --log` also shows them; sessions can be stopped from the log viewer. — [GitHub Docs, Using coding agent logs](https://docs.github.com/en/copilot/using-github-copilot/coding-agent/using-the-copilot-coding-agent-logs); [GitHub Docs, Track sessions](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/track-copilot-sessions)
- Copilot: "On GitHub, session logs show the work and tools used"; shared sessions and PRs let teammates follow along. — [GitHub Docs, About coding agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- Codex: follow-ups in "the same chat" as the task; work verified through citations of terminal logs and tests. — [Codex cloud docs](https://learn.chatgpt.com/docs/cloud); [OpenAI, Introducing Codex](https://openai.com/index/introducing-codex/)
- Cursor: agents subscribe to a thread or PR and wake on events; PR follow-ups route to the agent that opened the PR; Slack-started agents work inside the originating thread. — [Cursor changelog 08-19-26](https://cursor.com/changelog/08-19-26); [Cursor cloud agents release notes](https://cursor.com/docs/release-notes/cloud-agents); [Cursor changelog 1.1](https://cursor.com/changelog/1-1)
- Notion: activity logs show what an Agent did and when; every run is logged so changes are visible and reversible (search digest of Notion release notes). — [Notion Custom Agents help](https://www.notion.com/en-gb/help/custom-agent)

### Inferences
- The durable unit is the conversation (support) or the task/PR (coding). Multi-agent internals are hidden behind it: the user sees one thread, with links out to child sessions or traces for detail.
- Background completion is modelled as an event posted into the parent thread (notification, PR timeline event, Slack reply), distinct from user messages. Claude Code makes the distinction explicit in the transcript.
- Cursor's PR subscription and Devin's self-scheduled check-ins show a trend toward agents that sleep and re-enter the same thread on external events rather than polling.

### Gaps
- No vendor describes in detail how child-agent progress is rendered inline in the parent's timeline (Devin's article does not describe a timeline view).
- Codex docs fetched did not describe how progress/logs are displayed during a cloud task.

## Q3. How are human approval and escalation surfaced?

### Takeaway
Support products surface escalation as a handoff inside the same conversation (structured note, routing to a specific team, optional AI resume), triggered by procedure steps, policy rules or supervisor/validator failure. Coding products gate at the PR (draft or review-ready PR, workflow runs need human approval, agent cannot merge) and at tool permissions; Claude Code raises a background subagent's permission prompt in the main session, labelled with the subagent's name.

### Cited Findings
- Fin escalates automatically when a conversation isn't progressing, loops, or the customer asks for a human (Intercom help digest). — [Intercom Learning Center](https://www.intercom.com/learning-center/ai-human-collaboration-procedures-handoffs)
- Fin guidance: define triggers as Condition steps (explicit request, policy exception needing manager approval, repeated failed attempts); route to the right team, not "a generic queue"; tell the customer what happens next before transfer. — [Intercom Learning Center](https://www.intercom.com/learning-center/ai-human-collaboration-procedures-handoffs)
- Fin procedure step "hand to teammate" lets a human decide and Fin resume afterwards (help-doc digest). — [Intercom, Building Fin Procedures](https://intercom.com/help/en/articles/13449439-building-fin-procedures)
- Fin validation failures escalate to a human. — [Intercom, The Fin AI Engine](https://www.intercom.com/help/en/articles/9929230-the-fin-ai-engine)
- Decagon: customers define escalation rules (legal, emotionally sensitive, high-stakes account actions) evaluated during reasoning; the supervisor can trigger escalation; Diagnostic Tools report escalations per guardrail and AOP. — [Decagon, Agent architecture](https://decagon.ai/modules/agent-architecture); [Decagon, Diagnostic tools](https://decagon.ai/blog/diagnostic-tools)
- Sierra: supervisors can escalate or end the conversation when a fix would change meaning or add too much latency. — [Sierra, Enterprise-grade agents](https://sierra.ai/blog/enterprise-grade-agents)
- Claude Code: "When a background subagent reaches a tool call that needs permission, Claude Code surfaces the prompt in your main session and names the subagent that is asking"; denying one call does not stop the subagent; "A message from an agent doesn't count as your approval." — [Claude Code docs, Subagents](https://code.claude.com/docs/en/sub-agents)
- Copilot: Actions workflows on agent PRs do not run until someone with write access clicks "Approve and run workflows"; Copilot cannot approve or merge its own PRs; docs differ on whether the requesting developer's approval counts toward required reviews. — [GitHub Docs, Reviewing a PR created by Copilot](https://docs.github.com/en/copilot/how-tos/agents/copilot-coding-agent/reviewing-a-pull-request-created-by-copilot); [Microsoft Learn module](https://learn.microsoft.com/en-us/training/modules/github-copilot-code-agent/3-assign-track-troubleshoot-copilot-code-agent-tasks)
- Copilot: repository rules can block Copilot from creating/updating PRs; without write access the session is read-only. — [GitHub Docs, About coding agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent)
- Codex: results are committed in the task environment; the user chooses to open a PR. — [OpenAI, Introducing Codex](https://openai.com/index/introducing-codex/)
- Cursor: cloud agents now open review-ready PRs (not drafts) unless asked (2026-10-19). — [Cursor cloud agents release notes](https://cursor.com/docs/release-notes/cloud-agents)
- Replit: "As a last resort, the verifier agent can invoke a tool to ask the user for input." — [LangChain, Replit](https://www.langchain.com/blog/customers-replit)
- Lindy: "Ask for Confirmation" toggle on an action pauses the agent until the user approves in the app or by email; condition-based alerts when out of scope; draft mode saves emails to drafts; docs suggest approval for money, contracts, scheduling. — [Lindy docs, Human in the loop](https://docs.lindy.ai/testing/human-in-the-loop)
- Devin: the user can message any child session directly; no explicit approval step described in the managed-Devins post. — [Cognition, Manage Devins](https://cognition.com/blog/devin-can-now-manage-devins)

### Inferences
- Two distinct approval shapes recur: (a) an escalation that changes who owns the conversation (support), carried by a structured note in the thread; (b) a pause on a specific action awaiting a yes/no (coding tools, Lindy), surfaced where the user already is (main session, PR merge box, email).
- Claude Code's rule that agent messages cannot count as approval, and Copilot's rule that the agent cannot approve its own PR, are the same principle: approvals come only from a human channel.

### Gaps
- No found documentation on Notion agent action approvals; Notion relies on permissions and reversible activity logs.
- Sierra handoff mechanics to human agents (what context is passed) are not described in the fetched primary sources.
- Agentforce human-escalation surface was not covered in the sources fetched.
