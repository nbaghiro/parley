/* /invite: the request-an-invite form, one question at a time, while sign-up is invite-only.
   Enter moves on, Shift+Enter starts a new line in the longer answer, and the letter keys pick a
   choice. Answers go to POST /api/invites; only the work email and name are required. The hidden
   `website` field is a honeypot that people never see or fill. */

import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { api } from "@/lib/api/client";
import { describeError, unwrap } from "@/lib/api/http";
import { SUPPORT_EMAIL } from "@/lib/site";
import { SiteLayout } from "@/screens/marketing/SiteLayout";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

type Volume = "" | "1-2" | "3-10" | "11-25" | "25+";

type Answers = {
  email: string;
  name: string;
  company: string;
  hiring: string;
  volume: Volume;
};

type Step = {
  key: keyof Answers;
  question: string;
  hint?: string;
  required?: boolean;
};

const STEPS: Step[] = [
  {
    key: "email",
    question: "What's your work email?",
    hint: "We'll send your invite here.",
    required: true,
  },
  { key: "name", question: "And your name?", required: true },
  {
    key: "company",
    question: "Where do you work?",
    hint: "Your company or agency. Optional.",
  },
  {
    key: "hiring",
    question: "What roles are you hiring for?",
    hint: "A sentence is plenty. Optional, but it helps us set Parley up for you.",
  },
  {
    key: "volume",
    question: "How many people do you expect to hire in the next six months?",
  },
];

const VOLUMES: { value: Exclude<Volume, "">; label: string }[] = [
  { value: "1-2", label: "1 or 2" },
  { value: "3-10", label: "3 to 10" },
  { value: "11-25", label: "11 to 25" },
  { value: "25+", label: "More than 25" },
];

const EMPTY: Answers = {
  email: "",
  name: "",
  company: "",
  hiring: "",
  volume: "",
};

function problemWith(step: Step, answers: Answers): string | null {
  const value = answers[step.key].trim();
  if (step.required && !value)
    return step.key === "email" ? "Enter your work email." : "Enter your name.";
  if (step.key === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value))
    return "Enter a valid email address.";
  return null;
}

export function Invite() {
  const [answers, setAnswers] = useState<Answers>(EMPTY);
  const [at, setAt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const honeypot = useRef<HTMLInputElement>(null);
  const field = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const firstChoice = useRef<HTMLButtonElement>(null);
  const step = STEPS[at]!;
  const last = at === STEPS.length - 1;

  useEffect(() => {
    (field.current ?? firstChoice.current)?.focus({ preventScroll: true });
  }, [at]);

  const set = (key: keyof Answers, value: string) => {
    setAnswers((a) => ({ ...a, [key]: value }));
    setError(null);
  };

  const submit = async (final: Answers) => {
    setSending(true);
    setError(null);
    try {
      await unwrap(
        api.POST("/api/invites", {
          body: {
            email: final.email.trim(),
            name: final.name.trim(),
            company: final.company.trim(),
            hiring: final.hiring.trim(),
            volume: final.volume,
            website: honeypot.current?.value ?? "",
          },
        }),
      );
      setDone(true);
    } catch (e) {
      setError(
        describeError(
          e,
          `Your request couldn't be sent. Please try again, or email ${SUPPORT_EMAIL}.`,
        ),
      );
    } finally {
      setSending(false);
    }
  };

  const next = (final: Answers = answers) => {
    const problem = problemWith(step, final);
    if (problem) {
      setError(problem);
      return;
    }
    if (last) void submit(final);
    else setAt(at + 1);
  };

  const back = () => {
    setError(null);
    setAt(Math.max(0, at - 1));
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    next();
  };

  const onTextareaKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      next();
    }
  };

  const choose = (value: Volume) => {
    const final = { ...answers, volume: value };
    setAnswers(final);
    next(final);
  };

  const onChoiceKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = "abcd".indexOf(e.key.toLowerCase());
    if (i >= 0 && VOLUMES[i]) {
      e.preventDefault();
      choose(VOLUMES[i].value);
    }
  };

  const progress = done ? 1 : at / STEPS.length;
  const first = answers.name.trim().split(/\s+/)[0] ?? "";

  return (
    <SiteLayout title="Request an invite" path="/invite">
      <div className="mx-wrap">
        <div className="iv-grid">
          <section className="iv" aria-labelledby="iv-title">
            <header className="iv-head">
              <p className="iv-kicker">Request an invite</p>
              <h1 id="iv-title" className="iv-title">
                Parley is invite-only while it opens to its first recruiters.
              </h1>
              <p className="iv-lede">
                Five short questions. We read every request and email an invite
                to the address you give.
              </p>
            </header>

            <div className="iv-card">
              <div
                className="iv-progress"
                role="progressbar"
                aria-label="Progress"
                aria-valuemin={0}
                aria-valuemax={STEPS.length}
                aria-valuenow={done ? STEPS.length : at}
              >
                <i style={{ width: `${progress * 100}%` }} />
              </div>

              {done ? (
                <div className="iv-step iv-done" role="status">
                  <span className="iv-check" aria-hidden="true">
                    <Icon name="check" size={20} />
                  </span>
                  <h2 className="iv-q">
                    Thanks{first ? `, ${first}` : ""}. Your request is in.
                  </h2>
                  <p className="iv-hint">
                    We'll email {answers.email.trim()} when there's a place for
                    you. Questions in the meantime go to{" "}
                    <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>.
                  </p>
                  <div className="iv-actions">
                    <Link className="mx-btn line" to="/how-it-works">
                      See how Parley works
                    </Link>
                  </div>
                </div>
              ) : (
                <form
                  className="iv-step"
                  key={step.key}
                  onSubmit={onSubmit}
                  noValidate
                >
                  <label className="iv-q" htmlFor={`iv-${step.key}`}>
                    <span className="iv-num">
                      {at + 1}
                      <Icon name="arrowRight" size={13} />
                    </span>
                    {step.question}
                  </label>
                  {step.hint ? <p className="iv-hint">{step.hint}</p> : null}

                  {step.key === "volume" ? (
                    <div
                      className="iv-choices"
                      role="radiogroup"
                      aria-labelledby={`iv-${step.key}`}
                      onKeyDown={onChoiceKey}
                    >
                      {VOLUMES.map((v, i) => (
                        <button
                          key={v.value}
                          type="button"
                          role="radio"
                          aria-checked={answers.volume === v.value}
                          className="iv-choice"
                          disabled={sending}
                          ref={i === 0 ? firstChoice : undefined}
                          id={i === 0 ? `iv-${step.key}` : undefined}
                          onClick={() => choose(v.value)}
                        >
                          <kbd>{"ABCD"[i]}</kbd>
                          {v.label}
                        </button>
                      ))}
                    </div>
                  ) : step.key === "hiring" ? (
                    <textarea
                      id={`iv-${step.key}`}
                      ref={field}
                      className="iv-input iv-area"
                      rows={2}
                      maxLength={1000}
                      value={answers.hiring}
                      placeholder="For example, backend engineers and a product designer in Toronto"
                      onChange={(e) => set("hiring", e.target.value)}
                      onKeyDown={onTextareaKey}
                    />
                  ) : (
                    <input
                      id={`iv-${step.key}`}
                      ref={field}
                      className="iv-input"
                      type={step.key === "email" ? "email" : "text"}
                      autoComplete={
                        step.key === "email"
                          ? "email"
                          : step.key === "name"
                            ? "name"
                            : "organization"
                      }
                      maxLength={step.key === "name" ? 100 : 200}
                      value={answers[step.key]}
                      placeholder={
                        step.key === "email"
                          ? "you@company.com"
                          : "Type your answer"
                      }
                      aria-invalid={error ? true : undefined}
                      aria-describedby={error ? "iv-error" : undefined}
                      onChange={(e) => set(step.key, e.target.value)}
                    />
                  )}

                  {error ? (
                    <p id="iv-error" className="iv-error" role="alert">
                      {error}
                    </p>
                  ) : null}

                  <div className="iv-actions">
                    {step.key === "volume" ? (
                      <button
                        type="button"
                        className="mx-btn ghost"
                        disabled={sending}
                        onClick={() => choose("")}
                      >
                        {sending ? "Sending" : "Skip and send"}
                      </button>
                    ) : (
                      <>
                        <button type="submit" className="mx-btn dark">
                          OK
                          <Icon name="check" size={15} />
                        </button>
                        <span className="iv-enter">
                          press <b>Enter ↵</b>
                        </span>
                      </>
                    )}
                    {at > 0 ? (
                      <button
                        type="button"
                        className="iv-back"
                        onClick={back}
                        disabled={sending}
                      >
                        Back
                      </button>
                    ) : null}
                  </div>
                </form>
              )}

              <input
                ref={honeypot}
                className="iv-trap"
                type="text"
                name="website"
                tabIndex={-1}
                autoComplete="off"
                aria-hidden="true"
                defaultValue=""
              />
            </div>

            <p className="iv-foot">
              Already have an account? <Link to="/signin">Sign in</Link>
            </p>
          </section>
          <aside
            className="iv-side mx-band ridge t-signup"
            aria-label="What happens next"
          >
            <div className="iv-next">
              <h2>What happens next</h2>
              <ol>
                <li>We read your request.</li>
                <li>We email an invite to the address you gave.</li>
                <li>
                  You sign in, connect Gmail and describe your first role.
                </li>
              </ol>
            </div>
          </aside>
        </div>
      </div>
    </SiteLayout>
  );
}
