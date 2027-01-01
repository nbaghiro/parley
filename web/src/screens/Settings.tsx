/* Settings: the Gmail Parley sends from, the email footer, when the morning summary is written,
   the theme, the account, and deleting it. What Parley may do on its own (approval, limits,
   quiet hours, hand-off rules, never contact) lives on Ground rules. Both save their own fields
   of the rules through PUT /api/settings (lib/useRulesForm.ts). */

import { useId } from "react";

import { useMe, useSession } from "@/lib/session";
import { useRulesForm } from "@/lib/useRulesForm";
import { Button } from "@/ui/Button";
import { Card } from "@/ui/Card";
import { Field, FormNote } from "@/ui/Field";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";
import { ThemeSwitch } from "@/ui/ThemeSwitch";
import { TopBar } from "@/ui/TopBar";
import { cx } from "@/ui/cx";

import { DeleteAccount } from "./DeleteAccount";
import { GmailConnection } from "./GmailConnection";
import { Section, Sentence, inlineInput } from "./RulesParts";

export function Settings() {
    const me = useMe();
    const { signOut } = useSession();
    const rules = useRulesForm({
        owns: ["footer", "brief_at"],
        checks: ["footer_name", "brief_at"],
        notes: {
            saved: "Your settings are saved.",
            invalid: "Some settings need a fix before they can be saved.",
            failed: "Your settings couldn't be saved. Try again.",
        },
    });
    const { form, errors, update } = rules;
    const briefId = useId();

    const saveButton = (
        <Button
            variant="primary"
            size="sm"
            onClick={() => {
                rules.save().catch(() => undefined);
            }}
            busy={rules.saving}
            disabled={!rules.dirty}
        >
            {rules.saving ? "Saving" : "Save changes"}
        </Button>
    );

    return (
        <>
            <TopBar parts={["Settings"]} />
            <div className="flex-1 overflow-auto">
                <div className="mx-auto max-w-[720px] px-6 pt-5 pb-28 max-md:px-4">
                    <h1 className="mt-3 mb-2 font-prose text-[34px] leading-[1.15] font-medium tracking-[-0.015em]">
                        Settings
                    </h1>
                    <p className="m-0 mb-2 max-w-[60ch] text-[15px] text-mute">
                        Your Gmail, your email footer and your account. What Parley may do on its
                        own (what you approve, limits, hand-off rules and who it never contacts) is
                        on{" "}
                        <Link
                            to="/rules"
                            className="font-medium text-ink underline underline-offset-[3px]"
                        >
                            Ground rules
                        </Link>
                        .
                    </p>

                    <Section title="Email" sub="Where approved emails send from">
                        <GmailConnection />
                    </Section>

                    <Section
                        title="Email footer"
                        sub="Added to every email, with an unsubscribe link"
                    >
                        <Card className="mt-0">
                            <div className="flex flex-col gap-4 p-4">
                                <Field
                                    label="Name"
                                    value={form.footer.name}
                                    error={errors.footer_name}
                                    autoComplete="name"
                                    onChange={(e) => {
                                        update((r) => ({
                                            ...r,
                                            footer: { ...r.footer, name: e.target.value },
                                        }));
                                    }}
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
                                    onChange={(e) => {
                                        update((r) => ({
                                            ...r,
                                            footer: { ...r.footer, address: e.target.value },
                                        }));
                                    }}
                                />
                            </div>
                        </Card>
                    </Section>

                    <Section title="Morning summary" id="morning-summary">
                        <Card className="mt-0">
                            <Sentence error={errors.brief_at}>
                                <label htmlFor={briefId}>Write my summary of the day at</label>
                                <input
                                    id={briefId}
                                    inputMode="numeric"
                                    placeholder="00:00"
                                    maxLength={5}
                                    value={form.brief_at}
                                    aria-invalid={errors.brief_at ? true : undefined}
                                    onChange={(e) => {
                                        update((r) => ({ ...r, brief_at: e.target.value }));
                                    }}
                                    className={cx(inlineInput, "w-[5.4ch]")}
                                />
                                <span>in my time zone.</span>
                            </Sentence>
                        </Card>
                        <p className="m-0 mt-2.5 text-[12.5px] text-mute">
                            It opens Today, with what needs you underneath.
                        </p>
                    </Section>

                    <Section title="Appearance">
                        <div className="flex items-center gap-3">
                            <ThemeSwitch />
                            <span className="text-[12.5px] text-faint">
                                System follows your device's setting.
                            </span>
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
                                This is the address you sign in with.{" "}
                                <Link
                                    to={`/reset-password?${new URLSearchParams({ email: me.user.email, next: "/settings" }).toString()}`}
                                    className="font-medium text-ink underline underline-offset-[3px]"
                                >
                                    Change your password
                                </Link>{" "}
                                with a code sent to it.
                            </p>
                            <div className="flex justify-end border-t border-line px-4 py-2.5">
                                <Button
                                    size="sm"
                                    onClick={() => {
                                        signOut().catch(() => undefined);
                                    }}
                                >
                                    <Icon name="logout" size={14} /> Sign out
                                </Button>
                            </div>
                        </Card>
                    </Section>

                    <Section title="Delete account">
                        <DeleteAccount />
                    </Section>

                    <div className="mt-8 flex items-center justify-end gap-3 max-md:flex-wrap">
                        {rules.result ? (
                            <FormNote tone={rules.result.tone}>{rules.result.text}</FormNote>
                        ) : null}
                        {rules.dirty ? (
                            <span className="text-[12.5px] text-faint">
                                You have unsaved changes.
                            </span>
                        ) : null}
                        {saveButton}
                    </div>
                </div>
            </div>
        </>
    );
}
