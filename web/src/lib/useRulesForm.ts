/* The recruiter's rules as a form (`user.rules`, plan 4.2), shared by Ground rules (approval,
   limits, quiet hours, hand-off rules) and Settings (the footer and the morning summary). Each
   screen sends PUT /api/settings only the fields it owns that changed, and the API keeps the
   rest as stored, so a save on one, even in a tab opened before the other saved, never undoes
   the other's. */

import { useEffect, useRef, useState } from "react";

import { getSettings, saveSettings, type RulesChange } from "@/lib/api/endpoints";
import { ApiError, describeError } from "@/lib/api/http";
import { cardStore } from "@/lib/cards";
import {
    cleanRules,
    rulesErrorsFrom,
    validateRules,
    type Rules,
    type RulesErrors,
} from "@/lib/rules";
import { useMe, useSession } from "@/lib/session";

type SaveResult = { tone: "good" | "bad"; text: string } | null;

export interface RulesNotes {
    saved: string;
    invalid: string;
    failed: string;
}

export interface RulesFormOptions {
    /** The fields of `user.rules` this screen edits and saves. */
    owns: readonly (keyof Rules)[];
    /** The checks this screen shows; a problem in a field another screen owns is left for that
        screen (and for the API, which checks everything again). */
    checks: readonly (keyof RulesErrors)[];
    notes: RulesNotes;
}

function same(a: Rules, b: Rules, key: keyof Rules): boolean {
    return JSON.stringify(a[key]) === JSON.stringify(b[key]);
}

/** This screen's fields that differ from what was last read or saved, ready to send. */
function changes(form: Rules, baseline: Rules, owns: readonly (keyof Rules)[]): RulesChange {
    const cleaned = cleanRules(form);
    const before = cleanRules(baseline);
    const change: RulesChange = {};
    for (const key of owns) {
        if (!same(cleaned, before, key)) Object.assign(change, { [key]: cleaned[key] });
    }
    return change;
}

export function useRulesForm({ owns, checks, notes }: RulesFormOptions) {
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

    const dirty = Object.keys(changes(form, baseline, owns)).length > 0;

    function update(change: (rules: Rules) => Rules) {
        edited.current = true;
        setForm((current) => change(current));
        setResult(null);
    }

    async function save(): Promise<boolean> {
        const all = validateRules(cleanRules(form));
        const found: RulesErrors = Object.fromEntries(
            checks.flatMap((f) => (all[f] ? [[f, all[f]]] : [])),
        );
        setErrors(found);
        if (Object.keys(found).length > 0) {
            setResult({ tone: "bad", text: notes.invalid });
            return false;
        }
        setSaving(true);
        setResult(null);
        try {
            const saved = await saveSettings(changes(form, baseline, owns));
            setBaseline(saved);
            setForm(saved);
            setLimitText(String(saved.daily_limit));
            setRules(saved);
            // Plan cards show the rules a search follows, and most follow these defaults.
            cardStore.refresh((key) => key.startsWith("plan:"));
            setResult({ tone: "good", text: notes.saved });
            return true;
        } catch (error) {
            // A value the API refused is also shown under its field, when it's one this screen shows.
            if (error instanceof ApiError && error.status === 422) {
                const refused = rulesErrorsFrom(error.detail);
                setErrors(
                    Object.fromEntries(
                        checks.flatMap((f) => (refused[f] ? [[f, refused[f]]] : [])),
                    ),
                );
            }
            setResult({
                tone: "bad",
                text: describeError(error, notes.failed),
            });
            return false;
        } finally {
            setSaving(false);
        }
    }

    return { form, errors, saving, result, dirty, limitText, setLimitText, update, save };
}
