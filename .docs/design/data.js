/* Shared sample data for every agent-first direction. All names, companies and figures are invented.
   Each direction page loads this with <script src="data.js"></script> and reads window.SW. */
window.SW = (() => {
    const org = { name: "Acme Talent", workspace: "Northwind Bank", user: { name: "Avery Chen", first: "Avery", role: "Senior recruiter", initials: "AC" } };

    const agents = [
        { id: "main", name: "Planner", role: "Designs each search and reviews it daily", verb: "planning" },
        { id: "sourcing", name: "Sourcer", role: "Finds and scores people against the rubric", verb: "sourcing" },
        { id: "outreach", name: "Writer", role: "Drafts messages and handles replies", verb: "writing" },
    ];

    const searches = [
        { id: "s1", role: "Senior Backend Engineer, Payments", team: "Payments Platform", location: "Toronto or remote (Canada)", status: "active", autonomy: "assisted", opened: "Nov 12", target: 40,
          funnel: { sourced: 412, qualified: 138, contacted: 64, replied: 19, interested: 9, handedOff: 4 }, replyRate: 29.7, trend: [3, 5, 4, 8, 7, 11, 9, 12, 14, 12, 16, 19], needs: 7 },
        { id: "s2", role: "Staff Data Engineer", team: "Risk Analytics", location: "New York, hybrid", status: "active", autonomy: "full", opened: "Nov 3", target: 30,
          funnel: { sourced: 287, qualified: 91, contacted: 52, replied: 11, interested: 5, handedOff: 2 }, replyRate: 21.2, trend: [2, 3, 3, 4, 6, 5, 7, 6, 8, 9, 10, 11], needs: 2 },
        { id: "s3", role: "Engineering Manager, Fraud", team: "Fraud Detection", location: "Toronto", status: "active", autonomy: "manual", opened: "Nov 19", target: 20,
          funnel: { sourced: 96, qualified: 31, contacted: 8, replied: 3, interested: 2, handedOff: 0 }, replyRate: 37.5, trend: [0, 0, 1, 1, 2, 2, 3, 3], needs: 12 },
        { id: "s4", role: "Product Designer, Mobile", team: "Retail Banking App", location: "Remote (US)", status: "paused", autonomy: "assisted", opened: "Oct 28", target: 25,
          funnel: { sourced: 198, qualified: 64, contacted: 41, replied: 9, interested: 3, handedOff: 2 }, replyRate: 22.0, trend: [4, 5, 3, 4, 2, 2, 1, 0], needs: 0 },
    ];

    // Candidates for s1 (the hero search). score = fit 0-100; reach = how reachable (email verified, LinkedIn seat, etc.)
    const candidates = [
        { id: "c1", name: "Priya Raman", initials: "PR", hue: 12, title: "Senior Software Engineer", company: "Stripe", years: 9, location: "Toronto", score: 94, reach: "Email verified", stage: "proposed",
          why: "Built idempotent ledger services at Stripe for 4 years; led the move from batch to real-time settlement. Go and Postgres match the stack.",
          evidence: [["Payments domain", "4 yrs on Stripe Treasury ledger", 1], ["Go, Postgres, Kafka", "Listed across last two roles", 1], ["Seniority", "Senior, 9 yrs, tech lead on 3-person team", 1], ["Location", "Toronto", 1], ["Regulated industry", "FINTRAC-regulated fintech, no bank experience", 0.5]] },
        { id: "c2", name: "Marcus Oyelaran", initials: "MO", hue: 200, title: "Staff Engineer", company: "Wealthsimple", years: 11, location: "Toronto", score: 91, reach: "Email + LinkedIn", stage: "proposed",
          why: "Owns the trading settlement pipeline at Wealthsimple; worked under OSFI audit requirements. Slightly senior for the level.",
          evidence: [["Payments domain", "Settlement and reconciliation", 1], ["Regulated industry", "OSFI-regulated, SOC 2 owner", 1], ["Go, Postgres", "Go primary, Postgres", 1], ["Seniority", "Staff, may expect a higher band", 0.5], ["Location", "Toronto", 1]] },
        { id: "c3", name: "Elena Sokolova", initials: "ES", hue: 280, title: "Backend Engineer II", company: "Shopify", years: 6, location: "Ottawa", score: 87, reach: "LinkedIn only", stage: "proposed",
          why: "Shopify Payments checkout team; strong on fraud signals and retries. Ruby-heavy, some Go.",
          evidence: [["Payments domain", "Shopify Payments checkout", 1], ["Go, Postgres", "Ruby primary, Go on two services", 0.5], ["Seniority", "6 yrs, mid-to-senior", 0.5], ["Location", "Ottawa, open to remote", 1]] },
        { id: "c4", name: "Daniel Kwon", initials: "DK", hue: 150, title: "Senior Engineer", company: "RBC", years: 8, location: "Toronto", score: 85, reach: "Email verified", stage: "contacted",
          why: "Core banking integrations at RBC; knows Interac and wire rails. Java background, open to Go.",
          evidence: [["Regulated industry", "8 yrs at a Big Five bank", 1], ["Payments rails", "Interac e-Transfer, wires", 1], ["Go, Postgres", "Java and Oracle", 0], ["Seniority", "Senior", 1]] },
        { id: "c5", name: "Fatima Haddad", initials: "FH", hue: 330, title: "Software Engineer, Payments", company: "Square", years: 7, location: "Remote, Canada", score: 83, reach: "Email + LinkedIn", stage: "replied",
          why: "Square card-present payments; built the offline payment queue. Remote in Canada.",
          evidence: [["Payments domain", "Card-present and offline queue", 1], ["Go, Postgres", "Go and MySQL", 0.5], ["Seniority", "7 yrs", 1], ["Location", "Remote, Canada", 1]] },
        { id: "c6", name: "Tom Lindqvist", initials: "TL", hue: 40, title: "Senior Backend Engineer", company: "Koho", years: 8, location: "Toronto", score: 81, reach: "Email verified", stage: "interested",
          why: "Built the card issuing backend at Koho on Go and Postgres. Startup pace, wants more scale.",
          evidence: [["Payments domain", "Card issuing", 1], ["Go, Postgres", "Exact match", 1], ["Seniority", "Senior", 1], ["Regulated industry", "Fintech, not a bank", 0.5]] },
        { id: "c7", name: "Grace Mbeki", initials: "GM", hue: 100, title: "Platform Engineer", company: "TD Bank", years: 5, location: "Toronto", score: 76, reach: "LinkedIn only", stage: "proposed",
          why: "Platform work at TD with some payments exposure. Earlier in career than the rubric asks for.",
          evidence: [["Regulated industry", "TD Bank", 1], ["Payments domain", "Adjacent, platform team", 0.5], ["Seniority", "5 yrs", 0.5]] },
        { id: "c8", name: "Arjun Mehta", initials: "AM", hue: 230, title: "Senior Engineer", company: "Plaid", years: 10, location: "Vancouver", score: 74, reach: "Email verified", stage: "handedOff",
          why: "Bank connectivity at Plaid. Strong on integrations, less on ledgers. Vancouver, open to relocating.",
          evidence: [["Payments domain", "Bank connectivity, ACH", 0.5], ["Go, Postgres", "Python and Postgres", 0.5], ["Seniority", "Senior, 10 yrs", 1], ["Location", "Vancouver, relocation ok", 0.5]] },
    ];

    const criteria = {
        mustHave: ["5+ years backend engineering", "Payments, ledger or settlement systems", "Go or a JVM language in production"],
        niceToHave: ["Postgres at scale", "Experience in a regulated industry", "Event streaming (Kafka)"],
        titles: ["Senior Software Engineer", "Senior Backend Engineer", "Staff Engineer", "Payments Engineer"],
        companies: ["Stripe", "Square", "Wealthsimple", "Shopify", "Koho", "Plaid", "Big Five banks"],
        exclude: ["Current Northwind employees", "Contacted in the last 90 days", "Agencies and contractors"],
        locations: ["Toronto", "Remote within Canada"],
    };

    const rubric = [
        { label: "Payments domain", weight: 30 },
        { label: "Language and stack", weight: 20 },
        { label: "Seniority", weight: 20 },
        { label: "Regulated industry", weight: 15 },
        { label: "Location fit", weight: 15 },
    ];

    const sequence = [
        { day: 0, channel: "email", label: "Intro email", note: "Personal opener tied to their payments work" },
        { day: 3, channel: "linkedin", label: "LinkedIn connect", note: "Short note, only if a seat is connected" },
        { day: 6, channel: "email", label: "Follow-up", note: "One concrete detail about the team" },
        { day: 12, channel: "email", label: "Last note", note: "Close the loop politely" },
    ];

    // Agent activity log (most recent first). kind: source | rank | draft | send | reply | plan | guard | handoff
    const activity = [
        { t: "9:42", agent: "outreach", kind: "reply", text: "Fatima Haddad replied: interested, asked about on-call. Drafted an answer for you.", search: "s1" },
        { t: "9:15", agent: "outreach", kind: "send", text: "Sent 14 follow-ups for Senior Backend Engineer. 2 held for quiet hours in Vancouver.", search: "s1" },
        { t: "8:30", agent: "main", kind: "plan", text: "Reply rate on the intro email is 31%, the follow-up 12%. Suggest shortening the follow-up and leading with the team's scale.", search: "s1" },
        { t: "7:58", agent: "sourcing", kind: "rank", text: "Scored 38 new people. 12 cleared the 80 fit threshold and are waiting for your approval.", search: "s1" },
        { t: "7:40", agent: "sourcing", kind: "source", text: "Searched People Data Labs with 4 query variants (exact title, adjacent titles, skills, competitor companies). 61 results, 23 duplicates merged.", search: "s1" },
        { t: "7:02", agent: "main", kind: "guard", text: "Paused LinkedIn sends on Riley's seat after a warning. Email continues.", search: "s2" },
        { t: "Yest.", agent: "outreach", kind: "handoff", text: "Handed Arjun Mehta to you with a summary. He's free Thursday afternoon.", search: "s1" },
        { t: "Yest.", agent: "sourcing", kind: "source", text: "Pipeline for Staff Data Engineer dropped below 30 qualified. Started a refill.", search: "s2" },
    ];

    // Drafts waiting for approval
    const drafts = [
        { id: "d1", to: "c1", channel: "email", step: "Intro email", subject: "Ledger work at Northwind",
          body: "Hi Priya,\n\nYour work moving Stripe Treasury's ledger from batch to real-time settlement is close to what our Payments Platform team is starting next quarter. We're rebuilding settlement for 11 million retail accounts on Go and Postgres.\n\nWould you be open to a 20-minute call next week? I can share the team's roadmap and the level we're hiring for.\n\nAvery" },
        { id: "d2", to: "c2", channel: "email", step: "Intro email", subject: "Settlement engineering at Northwind",
          body: "Hi Marcus,\n\nYou've owned settlement at Wealthsimple under OSFI audit, which is rare. Northwind's Payments Platform team is hiring a senior engineer to lead our move to real-time settlement.\n\nIf you're open to hearing about it, I'd be glad to send details or set up a short call.\n\nAvery" },
        { id: "d3", to: "c3", channel: "linkedin", step: "LinkedIn connect", subject: "",
          body: "Hi Elena, I recruit for Northwind's Payments Platform team. Your checkout work at Shopify Payments stood out. Open to connecting?" },
    ];

    // The hero conversation (Fatima, c5)
    const thread = [
        { from: "agent", channel: "email", at: "Nov 21, 10:04", text: "Hi Fatima,\n\nThe offline payment queue you built at Square is the kind of problem our Payments Platform team works on every day. We're hiring a senior engineer to help move settlement to real time.\n\nWould a short call next week work?\n\nAvery" },
        { from: "agent", channel: "linkedin", at: "Nov 24, 9:12", text: "Hi Fatima, following up on my email from last week about Northwind's payments team. Happy to share more here if easier." },
        { from: "them", channel: "email", at: "Nov 26, 9:38", text: "Hi Avery,\n\nThanks for reaching out. I'm interested in hearing more. Before a call, can you tell me what on-call looks like for the team? I'm coming off a rough rotation and that's a big factor for me.\n\nFatima" },
    ];
    const suggestedReply = "Hi Fatima,\n\nThanks for asking directly. The team runs a one-week rotation every six weeks, with a secondary on-call so nobody is alone. Pages in the last quarter averaged two per week, mostly during business hours.\n\nIf that works for you, I have Tuesday at 2pm or Wednesday at 11am for a 20-minute call.\n\nAvery";
    const threadSummary = "Interested. Asked about on-call before agreeing to a call. Remote in Canada, 7 years in payments at Square.";

    const policy = {
        autonomy: [
            { id: "manual", label: "Approve everything", desc: "You approve who to contact and every message before it sends." },
            { id: "assisted", label: "Approve people, review messages in batches", desc: "Messages from approved templates send on schedule. Replies and anything new wait for you." },
            { id: "full", label: "Run on its own", desc: "Agents source, contact and reply within your limits. You get a daily summary and handoffs." },
        ],
        limits: [
            { label: "Emails per seat per day", value: 80, max: 150 },
            { label: "LinkedIn actions per seat per day", value: 40, max: 100 },
            { label: "Minimum fit score to contact", value: 80, max: 100 },
            { label: "Follow-ups per person", value: 3, max: 5 },
        ],
        quietHours: "8pm to 8am in the recipient's time zone, and weekends",
        handoffRules: ["Any reply mentioning salary or compensation", "Any question the agent can't answer from the role brief", "A candidate asks to speak to a person", "Two replies in a row without a clear next step"],
        suppress: ["Current Northwind employees (org-wide list, 18,204 people)", "Opted out (412)", "Contacted by another workspace in the last 90 days"],
        seats: [
            { name: "Avery Chen", email: "avery.chen@northwind.example", gmail: "ok", linkedin: "ok", usedToday: 31 },
            { name: "Riley Park", email: "riley.park@northwind.example", gmail: "ok", linkedin: "warning", usedToday: 12 },
            { name: "Sam Ortiz", email: "sam.ortiz@northwind.example", gmail: "ok", linkedin: "none", usedToday: 0 },
        ],
    };

    const jd = "Senior Backend Engineer, Payments\nNorthwind Bank · Payments Platform · Toronto or remote in Canada\n\nWe're rebuilding settlement for 11 million retail accounts. You'll design and run the services that move money between Northwind, card networks and Interac, in Go on Postgres and Kafka.\n\nYou have 5+ years building backend systems, have worked on payments, ledgers or settlement, and are comfortable in a regulated environment. Experience with event streaming and Postgres at scale is a plus.";

    const audit = [
        { t: "Nov 26, 9:15", who: "Writer agent", what: "Sent follow-up to 14 people", why: "Approved template, day 6 step, within limits" },
        { t: "Nov 26, 8:30", who: "Planner agent", what: "Suggested a follow-up change", why: "Follow-up reply rate 12% vs intro 31%" },
        { t: "Nov 26, 7:58", who: "Sourcer agent", what: "Scored 38 people", why: "Rubric v3, criteria set by Avery on Nov 12" },
        { t: "Nov 25, 16:20", who: "Avery Chen", what: "Raised minimum fit to 80", why: "Manual edit, pinned" },
        { t: "Nov 25, 11:02", who: "Writer agent", what: "Handed off Arjun Mehta", why: "Asked to talk to a person" },
    ];

    const totals = { needsYou: 21, repliesToday: 6, sentToday: 47, newPeople: 38, handoffs: 4, hoursSaved: 31 };

    return { org, agents, searches, candidates, criteria, rubric, sequence, activity, drafts, thread, suggestedReply, threadSummary, policy, jd, audit, totals,
        cand: (id) => candidates.find((c) => c.id === id) };
})();

/* Minimal Lucide-style stroke icons (24px grid). SW_ICON(name, size) returns an inline SVG string that inherits currentColor. */
window.SW_ICONS = {
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    linkedin: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 10v7M8 7v.01M12 17v-4a2 2 0 0 1 4 0v4M12 10v7"/>',
    send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4 20-7z"/>',
    sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/><path d="M19 16l.7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7L19 16z"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    users: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0"/><path d="M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>',
    inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6L5.5 5z"/>',
    home: '<path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/>',
    target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3z"/>',
    pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    play: '<path d="M6 4l14 8-14 8z"/>',
    edit: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="m13 7 4 4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8z"/>',
    chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
    file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-6-6z"/><path d="M14 3v6h6"/>',
    upload: '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.6 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.6-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    arrowRight: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    arrowUp: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    chevronRight: '<path d="m9 6 6 6-6 6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    message: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
    briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
    mapPin: '<path d="M12 21s7-6.1 7-11a7 7 0 0 0-14 0c0 4.9 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    alert: '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17v.01"/>',
    filter: '<path d="M3 5h18l-7 8v6l-4 2v-8L3 5z"/>',
    command: '<path d="M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V6z"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5z"/><path d="m3 13 9 5 9-5"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
    handoff: '<path d="M7 11V7a5 5 0 0 1 10 0v4"/><path d="M4 11h16l-1.5 9h-13L4 11z"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    zap: '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8z"/>',
    moreH: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
};
window.SW_ICON = (name, size = 16, sw = 1.75) =>
    `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${window.SW_ICONS[name] || ""}</svg>`;

/* Shared screen list. Every direction implements every id. */
window.SW_SCREENS = [
    ["home", "Today"],
    ["brief", "New search"],
    ["search", "Live search"],
    ["review", "Review queue"],
    ["conversation", "Conversation"],
    ["candidate", "Candidate"],
    ["control", "Guardrails"],
    ["marketing", "Landing page"],
    ["brand", "Brand sheet"],
];
