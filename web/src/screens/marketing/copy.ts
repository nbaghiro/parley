/* Copy and styles the public pages share. */

import type { IconName } from "@/ui/Icon";

export const HEADLINE = "Tell Parley who you're hiring. Approve what it sends.";
export const LEDE = "Parley finds and scores candidates, then drafts email and LinkedIn outreach.";
export const AUDIENCE = "For recruiters and hiring managers";

export const CHAPTERS = [
  {
    label: "01 · Plan",
    title: "Start with the role",
    body: "Describe who you're hiring in the chat, or paste or attach a job description. Parley replies with a plan you can edit before anything runs.",
  },
  {
    label: "02 · Review",
    title: "See who clears your bar",
    body: "Each candidate comes with a fit score and the reasons behind it. You approve the people worth contacting.",
  },
  {
    label: "03 · Approve",
    title: "Approve every message",
    body: "Emails go out from your Gmail and messages from your LinkedIn only after you approve them, and replies come back into the same conversation.",
  },
];

export const CONTROLS: { title: string; body: string; icon: IconName }[] = [
  {
    title: "Approval",
    body: "Nothing sends until you approve it. You can loosen this per search once you trust the drafts.",
    icon: "check",
  },
  {
    title: "Your accounts",
    body: "Emails go out from your own Gmail and messages from your own LinkedIn, within daily limits and outside quiet hours you set.",
    icon: "mail",
  },
  {
    title: "Where people came from",
    body: "Every candidate shows its source, and anyone who opts out is never contacted again.",
    icon: "layers",
  },
  {
    title: "Hand-offs",
    body: "When a candidate asks about pay or wants to talk to a person, Parley stops and hands the thread to you.",
    icon: "handoff",
  },
];

/* What Parley works with today, from the product as built. */
export const SOURCES = [
  "Gmail",
  "People Data Labs",
  "Apollo",
  "LinkedIn Recruiter exports",
  "Sales Navigator exports",
  "LinkedIn profile PDFs",
];

export const PRIMARY =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-[10px] border border-pri bg-pri px-[18px] text-[15px] font-medium text-pri-ink hover:opacity-[.88]";
export const SECONDARY =
  "inline-flex min-h-11 items-center justify-center rounded-[10px] border border-line2 bg-card px-[18px] text-[15px] font-medium text-ink hover:border-faint";
