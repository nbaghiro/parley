# Recruiting and sales-outreach agent architectures (as of 1 Dec 2026)

Citation format: each finding ends with its source in parentheses. "Primary" means the vendor's own engineering post or docs; "secondary" means a summary, press piece or competitor blog.

## 1. LinkedIn Hiring Assistant: architecture, unit of work, memory, progress reporting and approval

### Takeaway
LinkedIn has documented the most detail of any product here. It uses a plan-and-execute agent with one supervisor per recruiter. The supervisor owns its own identity and mailbox and routes work to seven capability sub-agents (intake, sourcing, evaluation, outreach, screening, learning, cognitive memory), most of them modelled as tools rather than separate agents. The recruiter works in two modes: an interactive chat to align on requirements, then asynchronous background sourcing whose results are pushed to a dashboard. Approval is required at named decision points: qualifications before evaluation, learned changes, and advancing candidates.

### Cited Findings
**Primary posts found (three engineering posts and one platform post):**
- Oct 29, 2024, "Under the hood: the tech behind the first agent from LinkedIn, Hiring Assistant", by Aarathi Vidyasagar. It describes an "agent orchestration layer" that "uses the reasoning abilities of LLMs to organize and act through interactions with recruiters and support from tools that enable things like search and messaging". It calls the work "iterative, asynchronous and collaborative" and does not name sub-agents. ([LinkedIn Eng, primary](https://www.linkedin.com/blog/engineering/generative-ai/the-tech-behind-the-first-agent-from-linkedin-hiring-assistant))
- The same 2024 post introduces **"experiential memory"**: the agent learns from its interactions with each recruiter. For example, if a recruiter says they prefer candidates with leadership skills, the agent "will seek to understand the decisions via conversation with the recruiter" and incorporates that "into all future sourcing tasks". ([LinkedIn Eng, primary](https://www.linkedin.com/blog/engineering/generative-ai/the-tech-behind-the-first-agent-from-linkedin-hiring-assistant))
- 2024 controls: recruiters can "start, stop, confirm or edit actions at every step of the sourcing process". The agent keeps "a complete audit log of its work", and "actions are audited, and reported in the same manner as human users". ([LinkedIn Eng, primary](https://www.linkedin.com/blog/engineering/generative-ai/the-tech-behind-the-first-agent-from-linkedin-hiring-assistant))
- **Oct 21, 2025, "Building the agentic future of recruiting: how we engineered LinkedIn's Hiring Assistant"**, by Xiaoyang Gu with Xie Lu and Daniel Hewlett. This is the key architecture post. ([LinkedIn Eng, primary](https://www.linkedin.com/blog/engineering/ai/how-we-engineered-linkedins-hiring-assistant))
  - **Plan-and-execute.** A planner produces a task-specific plan, and an executor runs it step by step with a ReAct-style loop for tool use. The post says ReAct alone was not enough for an enterprise agent, citing instruction-following reliability, hallucinations, and the trade-off between reasoning and latency.
  - **Supervisor agent**, the "central nervous system". It interprets user input, routes tasks, prioritises work, monitors environment changes and manages human-in-the-loop tasks. All user and agent interactions flow through it, and it "presents tasks that require human approval or oversight".
  - **Sub-agents:** Intake (gathers and refines requirements, generates qualifications); Sourcing (generates and runs queries against Recruiter Search and Recommended Matches, then refines them); Evaluation (scores candidates against qualifications, with evidence and reasoning); Candidate Outreach (sends messages and follow-ups, answers candidate questions); Candidate Screening (prepares questions, transcribes and summarises calls); Learning (analyses recruiter actions and proposes qualification changes); Cognitive Memory (persistent, context-aware memory).
  - "We model these sub-agents as tools rather than creating separate agent identities and mailboxes." Separately, there are "headless tools" that mirror the recruiter's own tools: Recruiter Search, project management, and candidate and job management.
  - **One agent instance per recruiter**, "each tied to its own recruiter". Each instance "has its own identity and mailbox", and its lifecycle runs on asynchronous message passing.
  - **Memory** is "scoped to the recruiter's environment and is never used for training LLMs". The post does not split memory into per-project and per-recruiter scopes.
  - **Two modes.** Interactive: "Converse with a trusted teammate" to clarify requirements and align before large-scale execution. Asynchronous: "source while you sleep", with pipelines refreshed daily and new applicants evaluated continuously.
  - **Progress reporting.** Updates go out over a session-level real-time publish/subscribe channel. "Long-running LLM tasks are streamed incrementally", so recruiters see the reasoning and a preview of results. The dashboard updates continuously with in-progress tasks, and notifications can either be derived from task state or persisted as entities. A client SDK talks to a GraphQL API that returns "decorated view models".
  - **Approvals.** Recruiters review qualifications before evaluation begins and "make the final decisions on advancing candidates". Learning-agent suggestions are "applied only after their review and approval". Recruiters can take over or guide screening at any time.
  - **Learning signals.** The learning agent combines explicit feedback with implicit actions such as adding a candidate to a pipeline or sending an InMail. When a recruiter engages with a candidate, "we treat that as a strong positive signal". It can learn from a recruiter's past activity before their first interaction with the agent.
  - **Models.** Custom fine-tuned evaluation LLMs, with speculative decoding to cut latency.
- **Sep 10, 2025, "The LinkedIn Generative AI Application Tech Stack: Extending to Build AI Agents"** (LinkedIn Engineering, republished on LinkedIn News). ([LinkedIn News, primary](https://news.linkedin.com/2025/linkedin-s-ai-stack--expanding-to-build-tomorrow-s-agents))
  - An agent is "a facade over multiple such agentic applications". An orchestrator manages task flow, dependencies, inter-agent communication and human-in-the-loop steps.
  - Agents are defined as gRPC service schemas and registered in a **skill registry**: "a central service that tracks available agents, their metadata, and how to invoke them". LinkedIn is moving that registry towards MCP and A2A.
  - **The messaging platform is "the core of all agent interactions"**. It provides FIFO delivery, message history, parallelism through threads and persistent retries. An agent lifecycle service adapts messaging to gRPC. A newer sync mode bypasses the queue for interactive responsiveness, with eventual consistency.
  - Memory types: **experiential memory**, which "allows agents to remember facts, preferences, and any other things they have learned", and **conversation memory**, a siloed store.
  - Human-in-the-loop: agents ask for clarification, collect feedback or request approval at key decision points.
  - Observability: LangSmith before production, OpenTelemetry spans in production.
  - The same post says Hiring Assistant would be available globally in English by the end of September 2025.
- Other LinkedIn engineering posts, found via an index site and not fetched: one on semantic search for Hiring Assistant over more than 1B profiles (around June 2026), and one on adapting the assistant for international markets. ([engineering.fyi index, secondary](https://www.engineering.fyi/company/linkedin))
- Talks: "Lessons learned building LinkedIn's first agent: Hiring Assistant", QCon London, Apr 2025, by Karthik Ramgopal and Daniel Hewlett. ([QCon](https://qconlondon.com/presentation/apr2025/lessons-learned-building-linkedins-first-agent-hiring-assistant); [InfoQ](https://infoq.com/presentations/LinkedIn-agent-hiring-assistant))
- Framework conflict: ComputerWeekly reports that Hiring Assistant is built on LangGraph. ([ComputerWeekly](https://www.computerweekly.com/news/366638878/LinkedIn-touts-agentic-AI-to-slash-recruitment-time)) The 2025 engineering post does not mention LangGraph. The platform post names only LangSmith. ([LinkedIn Eng](https://www.linkedin.com/blog/engineering/ai/how-we-engineered-linkedins-hiring-assistant))
- Sub-agent counts in secondary summaries vary (four, six or seven). ByteByteGo's Dec 16, 2025 summary lists the same seven as the primary post. ([ByteByteGo, secondary](https://blog.bytebytego.com/p/how-linkedin-built-an-ai-powered))

### Inferences
- The unit of work in practice is the Recruiter "project" (one role). The 2025 post mentions "project management" headless tools and working "with every project". The agent instance and its memory, though, are per recruiter, not per project. So the architecture is one long-lived agent per recruiter that operates across that recruiter's projects, and chat is the place where a project is set up.
- LinkedIn treats "agent as a mailbox owner" (asynchronous messages, FIFO order, retries) as the core primitive. Sub-agents are mostly function-like tools under one supervisor, not peers. This is a useful model for avoiding the cost of coordinating many agents with each other.
- Approval gates sit at decisions that change the search target (qualifications, learned preferences) and at candidate advancement. They are not placed on every action.

### Gaps
- I found no primary statement on whether Hiring Assistant's outreach messages need per-message approval before sending. LinkedIn help pages did not come up in search. Separately, AI-drafted InMails in Recruiter are reviewed and edited by the user before sending, per a Social Media Today report that calls the product "Hiring Pro" (naming unclear). ([Social Media Today](https://www.socialmediatoday.com/news/linkedin-adds-ai-powered-job-outreach/820548/))
- The exact UI layout (project page, pipeline columns, approvals inbox) is not described in the engineering posts.
- The internals of experiential memory (storage, retrieval, schema) are not disclosed.

## 2. Other recruiting agents (Juicebox, Gem, SeekOut, hireEZ, Findem, Paraform, Moonhub, Metaview, Mercor, Tezi, Alex/Apriora, others)

### Takeaway
Outside LinkedIn, almost no recruiting vendor publishes its architecture. What is documented is the product shape. The most common pattern is **one agent per role or project, with a chat for setup, a daily batch of leads to approve or reject, feedback-driven learning, and a manual or automatic approval toggle** (Juicebox documents this best). Gem uses a review queue plus approval before sequences send. Most other claims are marketing.

### Cited Findings
**Juicebox (PeopleGPT and Juicebox Agents)**
- "Every Agent lives inside a project, alongside any manual searches for the role you're hiring for." An agent can be calibrated from a new project, a JD, a LinkedIn profile, an ATS job or an existing search. ([Juicebox docs, primary, around Aug 2026](https://docs.juicebox.ai/juicebox-agents))
- Setup includes a context-research step over connected tools (Google Drive, Notion, Granola, Metaview, ATS) plus the "Knowledge Vault". The agent maps the market, tests search variants and estimates a "qualified leads" range. Settings: daily volume, outreach choice, approval type. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- **Manual vs Automatic.** Manual means "you review and approve each lead before outreach or shortlisting happens". Automatic means the agent approves matching leads and carries out the selected outreach or shortlist action. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- **Surface.** Each day's batch appears in a panel beside the chat, showing leads awaiting approval, shortlisted profiles and when the next batch arrives. A daily message announces a new batch. An Insights report breaks leads down by location, title, skills and years of experience. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- **Learning.** The agent generates "learnings" from each reviewed batch and applies them to future batches. Rejections require a reason. Bulk approve, reject or skip covers up to 500 leads. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- **Lifecycle states.** Calibrating, sourcing, paused, "Action Needed" (for example when the pool is exhausted) and closed. An agent auto-pauses after four days without activity. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- **Outreach.** Sequences are built in chat or reused, and they send from the user's connected Gmail or Outlook. The agent "contacts candidates only from a sequence that has been created and reviewed by you". ([Juicebox docs via search snippet](https://docs.juicebox.ai/juicebox-agents))
- **Launch press, May 20, 2026.** Recruiters can run several agents at once, one per role, priced at $200/month per "agent slot" and reassignable. The CEO describes it as "a chat-based interface that makes suggestions for you". Recruiters "must approve any responses drafted after a candidate engages". Efficiency figures (5x efficiency, 50% less sourcing time) are company-reported. ([SiliconANGLE](https://siliconangle.com/2026/05/20/exclusive-juicebox-autonomous-recruiting-agents-help-source-candidates-proactively/))
- Conflict: the Juicebox homepage, as quoted by a third party, says agents "handle outreach and follow-ups automatically". The docs and press describe approval gates. ([search summary of Juicebox pages](https://juicebox.ai/llms.txt))

**Gem**
- The Gem AI Sourcing Agent "works overnight" across more than 800M profiles and flags candidates you've already engaged. Gem's FAQ says AI drafts messages and suggests sequences, "but a recruiter reviews and approves before anything goes out". ([Gem product page, primary](https://www.gem.com/product/ai-sourcing); [Gem AI agents](https://www.gem.com/ai-recruiting-agents))
- Review flow: "Start Reviews" on a search, then mark each candidate Yes, No or Maybe. Candidates enter the Gem CRM only if marked Yes, added to a Sequence or added to a Project. ([Gem Help Center, primary](https://help.gem.com/external/getting-started-with-ai-sourcing))
- Changelog: in Mar 2026 the agent began returning strong candidates immediately, with a cleaner review experience. In Feb 2026 the median time to first candidates was under 10 seconds. Daily email digests belong to AI Application Review (inbound), not sourcing. ([Gem What's New, primary](https://help.gem.com/whats-new))
- A third-party review says that after approval, sequence steps set to Automatic send on their own. So approval gates the first touch, and later follow-ups may be automatic. ([culturro review, secondary](https://culturro.com/hr-software/ai-sourcing-screening/gem/))

**SeekOut, hireEZ, Findem, Moonhub, Mercor, Tezi, Alex/Apriora, Eightfold, Avature, Phenom (mostly secondary, vendor or competitor blogs)**
- SeekOut reportedly has six specialised agents plus "SeekOut Assist", shipped between late 2025 and mid-2026. hireEZ has an "EZ Agent" that discovers and ranks candidates across more than 45 platforms. Eightfold previewed an "AI Recruiting Teammate" in Nov 2026 that coordinates with interview agents. Avature describes specialised agents coordinated by a copilot. Phenom has 30+ agents without a single orchestrator, per one review. ([search summary of HeroHunt and other roundups](https://www.herohunt.ai/blog/best-autonomous-ai-recruiters-2026-ranked-guide/); [Recruiterflow](https://recruiterflow.com/blog/agentic-ai-orchestration-recruiting-platforms/))
- HeroHunt's 2026 guide is published by a competitor. It describes these products as follows. hireEZ: one EZ Agent covering sourcing, screening, outreach and scheduling. Findem: "Copilot for Sourcing" that turns job posts into criteria. Tezi Max: a single autonomous full-funnel agent, generally available Mar 2025, monitored via Slack, where users "intervene when needed". Alex (formerly Apriora): an AI interviewer, $17M Series A Sep 2025. Moonhub: Qualify, Engage and Monitor capabilities with human handoff. Mercor: AI interview marketplace, with Enterprise AI in Mar 2026. ([HeroHunt, secondary/competitor](https://www.herohunt.ai/blog/ai-agents-for-recruiting-2026-guide/))
- One guide notes that "most AI recruiting agents operate in isolation", with agent-to-agent coordination still the next step. ([search summary, HeroHunt](https://www.herohunt.ai/blog/ai-agents-for-recruiting-2026-guide/))

### Inferences
- Juicebox's shape (project = one role = one agent seat, with chat on the left, a batch review panel on the right, a daily cadence, and a manual or automatic toggle) is the closest documented match to a "conversation per role plus approvals" UX. It treats the agent as a long-running per-role worker with explicit lifecycle states.
- The common autonomy ladder is: approve each lead, then auto-approve leads that match criteria, then auto-send follow-ups. Reply drafts stay gated longest.

### Gaps
- I found no architecture documentation (single vs multi-agent, orchestration, memory) for Paraform, Moonhub, Findem, hireEZ, SeekOut, Metaview, Mercor, Tezi or Alex. Paraform did not appear in searches. The SeekOut "six agents" claim is unverified against SeekOut's own pages.
- Juicebox's reply-handling internals are not documented beyond "approve drafted responses".

## 3. Sales-outreach agents (11x Alice, Artisan Ava, Clay, Apollo, Unify, Regie.ai)

### Takeaway
11x is the only sales vendor with a documented architecture. After trying a ReAct agent and then a fixed workflow graph, it rebuilt Alice in 2025 as a **hierarchical LangGraph supervisor with four sub-agents**: researcher, positioning-report generator, LinkedIn writer and email writer. The user surface also moved to chat-first. Artisan exposes per-stage approval gates, escalation rules and Slack delivery. Clay splits its agents by scope: Claygent for per-row research in tables, Sculptor as an in-table builder, and a global Agent (alpha) for cross-workspace work such as campaigns.

### Cited Findings
- **11x Alice rebuild** (talk by the Alice tech lead and PM, 2025). There were three iterations. (1) ReAct: one node with 10 to 20 tools, which looped into recursion limits ("the agent equivalent of a stack overflow") and produced mediocre output. (2) Workflow: a 15-node LangGraph across five campaign stages with node interrupts for user input. Output improved, but "the frontend campaign creation experience became tightly coupled to the agent's graph structure", and users couldn't easily go back to earlier steps. (3) Hierarchical multi-agent: a supervisor talks to the user and routes to four sub-agents (researcher, positioning report generator, LinkedIn message writer, email writer), which hand back when done. Audience creation stays separate. They call it "the best of both worlds". Stack: LangGraph, LangSmith. ([ZenML LLMOps summary of the talk, secondary](https://www.zenml.io/llmops-database/rebuilding-an-ai-sdr-agent-with-multi-agent-architecture-for-enterprise-sales-automation); talk video youtube.com/watch?v=fegwPmaAPQk)
- The Alice 1.0 UI was a five-step wizard (audience, offer, sequence, messaging tweaks, launch). Alice 2.0 is chat-first: users talk to Alice "as they would a human team member". Inbound reply handling with question answering and meeting booking was listed as a target capability, with no internals given. ([ZenML summary](https://www.zenml.io/llmops-database/rebuilding-an-ai-sdr-agent-with-multi-agent-architecture-for-enterprise-sales-automation))
- **Artisan Ava 2.0** (May 26, 2026): "runs outbound end to end, from lead research to booked meetings, with approval gates wherever you want them". ([Artisan blog, primary](https://artisan.co/blog/artisan-launches-ava-2-0-first-autonomous-ai-bdr))
  - Marketing pages describe an AI research agent that checks each lead against qualification criteria. Hard disqualifiers are filtered out before enrolment, and anything unverifiable is asked of the lead before booking. "Approval gates are available at every stage of Ava's workflow, and escalation rules decide when a human gets pulled in." "Most teams start in approval mode, then expand her autonomy." Users set banned phrases and can take over any conversation. Replies, booked meetings and campaign events are pushed to Slack. Ava does not place calls; instead there is a native dialer for reps. ([Artisan AI sales agent page, primary/marketing](https://www.artisan.co/ai-sales-agent))
- **Clay.** Claygent is a research agent that runs per row in tables and workflows, originally built on GPT-4 for web extraction, with a reasoning trace for each decision. Claygent Builder and Sculptor (a conversational builder) generate the prompt, variables, output format and test cases. Edits carry through to every table where the agent is deployed. A newer global "Agent" (alpha) handles work across Clay, such as building workflows or drafting campaigns in Sequencer. ([Clay Claygent page](https://www.clay.com/claygent?build=website); [Clay University global agent](https://university.clay.com/fr/docs/global-agent); [Claygent Builder docs](https://university.clay.com/fr/docs/claygent-builder); [OpenAI case study](https://openai.com/index/clay/))

### Inferences
- 11x and LinkedIn independently arrived at the same structure: one user-facing supervisor plus narrow specialist sub-agents. 11x's specific lesson was that a fixed workflow graph couples the UI to the graph and blocks non-linear editing. A chat supervisor fixes that.
- Separating research from writing is common: 11x has a researcher and positioning step before separate channel writers, Artisan has a research agent before writing, and Clay pairs per-row research with campaign drafting. Reply handling is the least documented area across vendors.

### Gaps
- I found no documented architecture for Apollo AI agents, Unify or Regie.ai in this pass. Searches did not surface them.
- Artisan's internal agent decomposition is not public. Its llms-full.txt was not fetched.
- 11x's reply agent and approval controls were not covered in the talk.

## 4. The user's main surface across products

### Takeaway
The dominant surface is a **mix**: a chat thread to set up and steer each role or campaign, next to a structured panel (review queue or pipeline) for approvals and results, with async notifications (in-app dashboard, daily message, Slack or email). Nobody documents a standalone cross-role approvals inbox as the primary surface. Approvals sit inside each role's view or go out to Slack.

### Cited Findings
- LinkedIn: interactive chat for alignment, then an asynchronous mode with a continuously updating dashboard of in-progress tasks, streamed reasoning and notifications. The supervisor presents approval tasks. ([LinkedIn Eng](https://www.linkedin.com/blog/engineering/ai/how-we-engineered-linkedins-hiring-assistant))
- Juicebox: a project per role, with chat and a sourcing panel (awaiting approval, shortlisted, next batch) side by side, plus a daily batch message. ([Juicebox docs](https://docs.juicebox.ai/juicebox-agents))
- Gem: a review queue (Yes, No, Maybe) per search, feeding Projects and Sequences. ([Gem Help](https://help.gem.com/external/getting-started-with-ai-sourcing))
- 11x Alice 2.0: a chat-first conversation replaced a five-step wizard. ([ZenML summary](https://www.zenml.io/llmops-database/rebuilding-an-ai-sdr-agent-with-multi-agent-architecture-for-enterprise-sales-automation))
- Artisan: campaigns with approval gates, plus Slack as the channel for replies and meetings. Tezi reportedly uses Slack for monitoring. ([Artisan](https://www.artisan.co/ai-sales-agent); [HeroHunt, secondary](https://www.herohunt.ai/blog/ai-agents-for-recruiting-2026-guide/))

### Inferences
- A product with one conversation per role (or project) plus a structured review panel and an aggregated notification feed would follow the documented leaders (LinkedIn, Juicebox). A cross-role approvals inbox would be a differentiator, since none of these sources document one.

### Gaps
- I found no screenshots or primary UI documentation for Hiring Assistant's project page, so the dashboard description above comes from engineering prose only.
