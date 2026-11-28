/* Settings (M1, keys in M3, Gmail and the block list in M4): the recruiter's rules from plan
   4.2, their Gmail, who Parley never contacts, their People Data Labs and Apollo keys, the theme
   and the account. The layout follows
   the Ground rules screen in d2-parley-focus.html: short sections of sentences with the values
   inline, so each rule reads the way Parley applies it. */

import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { getSettings, saveSettings } from "@/lib/api/endpoints";
import { describeError } from "@/lib/api/http";
import {
  DAILY_LIMIT_MAX,
  TIME_ZONES,
  cleanRules,
  quietHoursLength,
  rulesEqual,
  validateRules,
  type Approval,
  type Rules,
  type RulesErrors,
} from "@/lib/rules";
import { useMe, useSession } from "@/lib/session";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Field, FormNote } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { ThemeSwitch } from "@/ui/ThemeSwitch";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

import { BlockList } from "./BlockList";
import { GmailConnection } from "./GmailConnection";
import { ProviderKeys } from "./ProviderKeys";

const APPROVAL: { id: Approval; label: string; desc: string }[] = [
  {
    id: "every_message",
    label: "Every message",
    desc: "You approve each message before it sends, follow-ups included.",
  },
  {
    id: "intro_only",
    label: "Intros only",
    desc: "You approve the first message to each person. Their follow-ups send on schedule.",
  },
];

function Section({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <section className="mt-[34px]">
      <h2 className="m-0 mb-2.5 flex items-baseline gap-2.5 text-sm font-semibold">
        {title}
        {sub ? <small className="text-[12.5px] font-normal text-faint">{sub}</small> : null}
      </h2>
      {children}
    </section>
  );
}

function Sentence({ children, error }: { children: ReactNode; error?: string }) {
  return (
    <div className="border-t border-line px-4 py-[13px] first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-2 font-prose text-[16.5px] leading-[1.5]">{children}</div>
      {error ? <p className="m-0 mt-1.5 font-ui text-[12.5px] text-bad">{error}</p> : null}
    </div>
  );
}

const inlineInput =
  "border-0 border-b-[1.5px] border-dashed border-line2 bg-transparent px-0.5 text-center font-prose text-[16.5px] font-semibold text-ink outline-none focus:border-acc aria-[invalid=true]:border-bad";

export function Settings() {
  const me = useMe();
  const { setRules, signOut } = useSession();
  const [baseline, setBaseline] = useState<Rules>(me.rules);
  const [form, setForm] = useState<Rules>(me.rules);
  const [limitText, setLimitText] = useState(String(me.rules.daily_limit));
  const [errors, setErrors] = useState<RulesErrors>({});
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
  const [newRule, setNewRule] = useState("");
  // Set by the first edit, so the refresh below never replaces what the recruiter has typed, even
  // an edit that reads the same once cleaned (a duplicate hand-off rule, say).
  const edited = useRef(false);
  const ids = { limit: useId(), from: useId(), to: useId(), tz: useId(), brief: useId(), add: useId() };

  // /api/me already carried the rules; read /api/settings once in case they changed elsewhere.
  useEffect(() => {
    let live = true;
    getSettings()
      .then((fresh) => {
        if (!live) return;
        setBaseline(fresh);
        if (!edited.current) setForm(fresh);
        setLimitText((current) => (current === String(me.rules.daily_limit) ? String(fresh.daily_limit) : current));
      })
      .catch(() => {
        // Keep the rules from /api/me; saving will surface a real problem.
      });
    return () => {
      live = false;
    };
    // Only on mount: later changes come from this form.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const dirty = !rulesEqual(form, baseline);

  function update(change: (rules: Rules) => Rules) {
    edited.current = true;
    setForm((current) => change(current));
    setResult(null);
  }

  async function save() {
    const cleaned = cleanRules(form);
    const found = validateRules(cleaned);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      setResult({ tone: "bad", text: "Some rules need a fix before they can be saved." });
      return;
    }
    setSaving(true);
    setResult(null);
    try {
      const saved = await saveSettings(cleaned);
      setBaseline(saved);
      setForm(saved);
      setLimitText(String(saved.daily_limit));
      setRules(saved);
      setResult({ tone: "good", text: "Your rules are saved. They apply from the next action." });
    } catch (error) {
      setResult({ tone: "bad", text: describeError(error, "Your rules couldn't be saved. Try again.") });
    } finally {
      setSaving(false);
    }
  }

  function addRule() {
    const text = newRule.trim();
    if (!text) return;
    update((r) => ({ ...r, handoff: [...r.handoff, text] }));
    setNewRule("");
  }

  const saveButton = (
    <Button variant="primary" size="sm" onClick={() => void save()} busy={saving} disabled={!dirty}>
      {saving ? "Saving" : "Save changes"}
    </Button>
  );
  const quietSpan =
    errors.quiet_from || errors.quiet_to ? null : quietHoursLength(form.quiet_hours.from, form.quiet_hours.to);

  return (
    <>
      <TopBar parts={["Settings"]} actions={saveButton} />
      <div className="flex-1 overflow-auto">
        <div className="mx-auto max-w-[720px] px-6 pt-5 pb-28 max-md:px-4">
          <h1 className="mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">Settings</h1>
          <p className="m-0 mb-2 max-w-[60ch] text-[15px] text-mute">
            These rules apply to every search you run. A change applies from the next action Parley takes.
          </p>

          {result ? (
            <div className="mt-4">
              <FormNote tone={result.tone}>{result.text}</FormNote>
            </div>
          ) : null}

          <Section title="Email" sub="Where approved emails send from">
            <GmailConnection />
          </Section>

          <Section title="What you approve">
            <div role="radiogroup" aria-label="What you approve" className="grid grid-cols-2 gap-2.5 max-md:grid-cols-1">
              {APPROVAL.map((option) => {
                const on = form.approval === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => update((r) => ({ ...r, approval: option.id }))}
                    className={cx(
                      "cursor-pointer rounded-xl border bg-card p-3.5 text-left text-[12.5px] leading-[1.45] text-mute",
                      on ? "border-pri shadow-[0_0_0_1px_var(--pri)]" : "border-line hover:border-line2",
                    )}
                  >
                    <b className="mb-1.5 flex items-center gap-2 text-[13.5px] font-semibold text-ink">
                      <span
                        aria-hidden="true"
                        className={cx(
                          "size-3.5 flex-none rounded-full border-line2",
                          on ? "border-4 border-pri" : "border-[1.5px]",
                        )}
                      />
                      {option.label}
                    </b>
                    {option.desc}
                  </button>
                );
              })}
            </div>
          </Section>

          <Section title="Limits" sub="Checked before every send">
            <Card className="mt-0">
              <Sentence error={errors.daily_limit}>
                <label htmlFor={ids.limit}>Send at most</label>
                <input
                  id={ids.limit}
                  inputMode="numeric"
                  value={limitText}
                  aria-invalid={errors.daily_limit ? true : undefined}
                  onChange={(e) => {
                    const text = e.target.value.replace(/[^\d]/g, "").slice(0, 3);
                    setLimitText(text);
                    update((r) => ({ ...r, daily_limit: text === "" ? 0 : Number(text) }));
                  }}
                  className={cx(inlineInput, "w-[3.4ch]")}
                />
                <span>emails a day.</span>
                <span className="ml-auto h-1 w-[72px] flex-none overflow-hidden rounded-sm bg-soft2" title={`of ${DAILY_LIMIT_MAX}`}>
                  <i
                    className="block h-full bg-acc"
                    style={{ width: `${Math.min(100, (form.daily_limit / DAILY_LIMIT_MAX) * 100)}%` }}
                  />
                </span>
              </Sentence>
              <Sentence error={errors.quiet_from ?? errors.quiet_to ?? errors.tz}>
                <label htmlFor={ids.from}>Don't send between</label>
                <input
                  id={ids.from}
                  inputMode="numeric"
                  placeholder="00:00"
                  maxLength={5}
                  value={form.quiet_hours.from}
                  aria-invalid={errors.quiet_from ? true : undefined}
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, from: e.target.value } }))}
                  className={cx(inlineInput, "w-[5.4ch]")}
                />
                <label htmlFor={ids.to}>and</label>
                <input
                  id={ids.to}
                  inputMode="numeric"
                  placeholder="00:00"
                  maxLength={5}
                  value={form.quiet_hours.to}
                  aria-invalid={errors.quiet_to ? true : undefined}
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, to: e.target.value } }))}
                  className={cx(inlineInput, "w-[5.4ch]")}
                />
                <label htmlFor={ids.tz} className="sr-only">
                  Time zone
                </label>
                <select
                  id={ids.tz}
                  value={form.quiet_hours.tz}
                  aria-invalid={errors.tz ? true : undefined}
                  onChange={(e) => update((r) => ({ ...r, quiet_hours: { ...r.quiet_hours, tz: e.target.value } }))}
                  className={cx(inlineInput, "text-left text-[15px]")}
                >
                  {TIME_ZONES.map((z) => (
                    <option key={z.id} value={z.id}>
                      {z.label}
                    </option>
                  ))}
                </select>
                <span>time.</span>
                {quietSpan ? <span className="ml-auto font-mono text-xs text-faint">{quietSpan}h quiet</span> : null}
              </Sentence>
            </Card>
            <p className="m-0 mt-2.5 text-[12.5px] text-mute">
              {quietSpan === 0
                ? "The same start and end mean no quiet hours, so emails send at any time of day."
                : "A message that comes due during quiet hours waits until they end."}
            </p>
          </Section>

          <Section title="Hand the conversation to me when the candidate">
            <Card className="mt-0">
              {form.handoff.length === 0 ? (
                <Sentence>
                  <span className="font-ui text-[13.5px] text-mute">
                    No hand-off rules. Parley drafts an answer to every reply for you to approve.
                  </span>
                </Sentence>
              ) : null}
              {form.handoff.map((rule, i) => (
                <Sentence key={i}>
                  <input
                    aria-label={`Hand-off rule ${i + 1}`}
                    value={rule}
                    onChange={(e) =>
                      update((r) => ({ ...r, handoff: r.handoff.map((h, k) => (k === i ? e.target.value : h)) }))
                    }
                    className="min-w-0 flex-1 border-0 bg-transparent font-prose text-[16.5px] text-ink outline-none"
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => update((r) => ({ ...r, handoff: r.handoff.filter((_, k) => k !== i) }))}
                  >
                    Remove
                  </Button>
                </Sentence>
              ))}
              <form
                className="flex items-center gap-2 border-t border-line px-4 py-2.5"
                onSubmit={(e) => {
                  e.preventDefault();
                  addRule();
                }}
              >
                <label htmlFor={ids.add} className="sr-only">
                  New hand-off rule
                </label>
                <input
                  id={ids.add}
                  value={newRule}
                  onChange={(e) => setNewRule(e.target.value)}
                  placeholder="asks about visa sponsorship"
                  className="min-w-0 flex-1 border-0 bg-transparent text-[14px] text-ink outline-none placeholder:text-faint"
                />
                <Button type="submit" size="sm" disabled={newRule.trim() === ""}>
                  <Icon name="plus" size={14} /> Add
                </Button>
              </form>
            </Card>
            {errors.handoff ? <p className="m-0 mt-1.5 text-[12.5px] text-bad">{errors.handoff}</p> : null}
          </Section>

          <Section title="Email footer" sub="Added to every email, with an unsubscribe link">
            <Card className="mt-0">
              <div className="flex flex-col gap-4 p-4">
                <Field
                  label="Name"
                  value={form.footer.name}
                  error={errors.footer_name}
                  autoComplete="name"
                  onChange={(e) => update((r) => ({ ...r, footer: { ...r.footer, name: e.target.value } }))}
                />
                <Field
                  label="Postal address"
                  value={form.footer.address}
                  placeholder="100 King St W, Toronto ON"
                  autoComplete="street-address"
                  hint={
                    form.footer.address.trim()
                      ? undefined
                      : "Add one before you send email. Commercial email in Canada and the US has to include a postal address."
                  }
                  onChange={(e) => update((r) => ({ ...r, footer: { ...r.footer, address: e.target.value } }))}
                />
              </div>
            </Card>
          </Section>

          <Section title="Morning summary">
            <Card className="mt-0">
              <Sentence error={errors.brief_at}>
                <label htmlFor={ids.brief}>Write my summary of the day at</label>
                <input
                  id={ids.brief}
                  inputMode="numeric"
                  placeholder="00:00"
                  maxLength={5}
                  value={form.brief_at}
                  aria-invalid={errors.brief_at ? true : undefined}
                  onChange={(e) => update((r) => ({ ...r, brief_at: e.target.value }))}
                  className={cx(inlineInput, "w-[5.4ch]")}
                />
                <span>in my time zone.</span>
              </Sentence>
            </Card>
          </Section>

          <Section title="Never contact" sub="Checked before every email and LinkedIn note">
            <BlockList />
          </Section>

          <Section title="People search" sub="Your own keys, saved as soon as you add them">
            <ProviderKeys />
          </Section>

          <Section title="Appearance">
            <div className="flex items-center gap-3">
              <ThemeSwitch />
              <span className="text-[12.5px] text-faint">System follows your device's setting.</span>
            </div>
          </Section>

          <Section title="Account">
            <Card className="mt-0">
              <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-[7px] p-4 text-[13px]">
                <dt className="text-mute">Name</dt>
                <dd className="m-0 truncate text-right">{me.user.name}</dd>
                <dt className="text-mute">Email</dt>
                <dd className="m-0 truncate text-right" data-testid="account-email">
                  {me.user.email}
                </dd>
              </dl>
              <p className="m-0 border-t border-line px-4 py-2.5 text-[12.5px] text-mute">
                This is the address you sign in with. You sign in with a one-time code or Google, so there's no
                password to change here.
              </p>
              <div className="flex justify-end border-t border-line px-4 py-2.5">
                <Button size="sm" onClick={() => void signOut()}>
                  <Icon name="logout" size={14} /> Sign out
                </Button>
              </div>
            </Card>
          </Section>

          <div className="mt-8 flex items-center justify-end gap-3">
            {dirty ? <span className="text-[12.5px] text-faint">You have unsaved changes.</span> : null}
            {saveButton}
          </div>
        </div>
      </div>
    </>
  );
}
