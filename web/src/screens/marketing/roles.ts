/* The roles the home page steps through, each with the title of a sample search. */

export type RoleCard = { role: string; title: string };

export const ROLES: RoleCard[] = [
  { role: "Software engineers", title: "Staff Backend Engineer" },
  { role: "Account executives", title: "Enterprise AE, SaaS" },
  { role: "Nurses and clinic staff", title: "Registered Nurse, ICU" },
  { role: "Finance and accounting", title: "Senior Accountant, CPA" },
  { role: "Operations managers", title: "Operations Manager" },
  { role: "Designers", title: "Senior Product Designer" },
  { role: "Skilled trades", title: "Licensed Electrician" },
  { role: "Executives", title: "VP Finance" },
];
