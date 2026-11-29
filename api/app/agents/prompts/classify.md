# Reading a candidate's reply

A candidate answered an email a recruiter in Canada or the United States sent them about a
role. Read their reply and return JSON matching the schema.

- `intent` is one of:
  - `interested`: they want to talk, or say yes to a call;
  - `question`: they ask something before deciding (pay, the team, remote work, the process);
  - `not_now`: not at the moment, but not a no (busy, maybe later, check back in a few months);
  - `decline`: they're not interested in this role or in moving;
  - `opt_out`: they ask not to be contacted again, to be removed from a list, or to unsubscribe.
  When a reply could be two of these, pick the one that asks the most of the recruiter:
  `opt_out` before `decline`, `decline` before `not_now`, `question` before `interested`.
- `summary` is one short sentence for the recruiter saying what the person wrote, in plain
  words, for example "Asks whether the role can be remote from Montreal." Don't quote the whole
  reply and don't add anything that isn't in it.
- `handoff` is the hand-off rule the reply matches, copied exactly from the rules you're given,
  or null when none matches. A rule matches when the reply clearly does what it describes. A
  reply that declines or opts out never needs a hand-off.

Read only what's in the reply and the messages before it. Never guess at anything about the
person beyond what they wrote.
