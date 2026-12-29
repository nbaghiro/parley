/* The recruiter's rules as a form (`user.rules`, plan 4.2), shared by Ground rules (approval,
   limits, quiet hours, hand-off rules) and Settings (the footer and the morning summary). Each
   screen edits its own fields and saves the whole object through PUT /api/settings, so a save
   on one never undoes the other's. */

import { useEffect, useRef, useState } from "react";

import { getSettings, saveSettings } from "@/lib/api/endpoints";
import { ApiError, describeError } from "@/lib/api/http";
import {
    cleanRules,
    rulesEqual,
    rulesErrorsFrom,
    validateRules,
    type Rules,
    type RulesErrors,
} from "@/lib/rules";
import { useMe, useSession } from "@/lib/session";

type SaveResult = { tone: "good" | "bad"; text: string } | null;

const SAVED_NOTE = "Your rules are saved. They apply from the next action.";

/** `fields` are the checks this screen shows; a problem in a field another screen owns is left
    for that screen (and for the API, which checks everything again). */
export function useRulesForm(fields: readonly (keyof RulesErrors)[]) {
    const me = useMe();
    const { setRules } = useSession();
    const [baseline, setBaseline] = useState<Rules>(me.rules);
    const [form, setForm] = useState<Rules>(me.rules);
    const [limitText, setLimitText] = useState(String(me.rules.daily_limit));
    // The limit as the page opened with it, so the refresh only replaces a field nobody touched.
    const [openingLimit] = useState(limitText);
    const [errors, setErrors] = useState<RulesErrors>({});
    const [saving, setSaving] = useState(false);
    const [result, setResult] = useState<SaveResult>(null);
    // Set by the first edit, so the refresh below never replaces what the recruiter has typed, even
    // an edit that reads the same once cleaned (a duplicate hand-off rule, say).
    const edited = useRef(false);

    // /api/me already carried the rules; read /api/settings once in case they changed elsewhere.
    useEffect(() => {
        let live = true;
        getSettings()
            .then((fresh) => {
                if (!live) return;
                setBaseline(fresh);
                if (!edited.current) setForm(fresh);
                setLimitText((current) =>
                    current === openingLimit ? String(fresh.daily_limit) : current,
                );
            })
            .catch(() => {
                // Keep the rules from /api/me; saving will surface a real problem.
            });
        return () => {
            live = false;
        };
    }, [openingLimit]);

    const dirty = !rulesEqual(form, baseline);

    function update(change: (rules: Rules) => Rules) {
        edited.current = true;
        setForm((current) => change(current));
        setResult(null);
    }

    async function save(): Promise<boolean> {
        const cleaned = cleanRules(form);
        const all = validateRules(cleaned);
        const found: RulesErrors = Object.fromEntries(
            fields.flatMap((f) => (all[f] ? [[f, all[f]]] : [])),
        );
        setErrors(found);
        if (Object.keys(found).length > 0) {
            setResult({ tone: "bad", text: "Some rules need a fix before they can be saved." });
            return false;
        }
        setSaving(true);
        setResult(null);
        try {
            const saved = await saveSettings(cleaned);
            setBaseline(saved);
            setForm(saved);
            setLimitText(String(saved.daily_limit));
            setRules(saved);
            setResult({ tone: "good", text: SAVED_NOTE });
            return true;
        } catch (error) {
            // A value the API refused is also shown under its field, when it's one this screen shows.
            if (error instanceof ApiError && error.status === 422) {
                const refused = rulesErrorsFrom(error.detail);
                setErrors(
                    Object.fromEntries(
                        fields.flatMap((f) => (refused[f] ? [[f, refused[f]]] : [])),
                    ),
                );
            }
            setResult({
                tone: "bad",
                text: describeError(error, "Your rules couldn't be saved. Try again."),
            });
            return false;
        } finally {
            setSaving(false);
        }
    }

    return { form, errors, saving, result, dirty, limitText, setLimitText, update, save };
}
