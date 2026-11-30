/* Demo data the explorer's frame and screens share. */

import type { SearchSummary } from "@/lib/api/endpoints";

export const DEMO_USER = { name: "Sam Patel", email: "sam@northwind.example" };

export const DEMO_SEARCHES: SearchSummary[] = [
  { id: "backend", title: "Senior Backend Engineer, Payments", status: "live", needs: 3 },
  { id: "designer", title: "Staff Product Designer", status: "live", needs: 1 },
  { id: "data", title: "Data Engineer", status: "paused", needs: 0 },
];

/** Everything waiting on the recruiter in the full-app playground, and which search it belongs to. */
export const WAITING: { item: string; search: string; label: string }[] = [
  { item: "backend:shortlist", search: "backend", label: "3 people to approve" },
  { item: "backend:draft", search: "backend", label: "Maya's intro to approve" },
  { item: "backend:handoff", search: "backend", label: "Hannah asked about pay" },
  { item: "designer:question", search: "designer", label: "Where to look for designers" },
  { item: "data:proposal", search: "data", label: "Lower the fit line to 75" },
];
