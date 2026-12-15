import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Unresolved } from "@/components/Absence";
import { ChangeGroups } from "@/components/Changes";
import { Card, PageHeader, Pill, Spinner, Switch } from "@/components/Primitives";
import {
  ApiError,
  getAskAnswer,
  getAskIndex,
  getChanges,
  type AskAnswer,
  type AskIndex,
  type AskQuestion,
} from "@/lib/api";
import { sessionDay } from "@/lib/dates";
import { portfolioName, withoutRefs } from "@/lib/plain";
import { useAsync } from "@/lib/useAsync";
import "./AskView.css";

/**
 * Ask: why the paper book did what it did, from its own record.
 *
 * Every sentence of an answer carries the row it was read from, and what the
 * record cannot say is listed under its own heading rather than filled in.
 * The questions are the ones the record can answer -- each thing the book
 * did, and any stock it watches on any recorded close -- not free text: a
 * free-text box invites questions only invention could answer
 * (src/tradeit/api/ask_route.py records why a language model was not used).
 *
 * The selection lives in the address (`?session=…&instrument=…`), so an
 * answer can be linked to from another screen.
 */
export function AskView() {
  const [params] = useSearchParams();
  const portfolio = params.get("portfolio");
  const { data, error, loading } = useAsync(() => getAskIndex(portfolio), [portfolio]);
  if (loading) return <Spinner />;
  if (error) {
    return (
      <>
        <PageHeader title="Ask" />
        <Unresolved
          what="Ask"
          reason={
            error instanceof ApiError && error.status === 501
              ? "No paper book is attached. Ask answers from what the nightly run recorded; start the dashboard with --paper."
              : error.message
          }
        />
      </>
    );
  }
  if (!data) return null;
  return <Ask index={data} />;
}

const KIND_LABEL: Record<AskQuestion["kind"], string> = {
  bought: "Bought",
  sold: "Sold",
  shorted: "Sold short",
  covered: "Covered",
  refused: "Refused",
};

// Moved to lib so Today writes dates the same way; re-exported for callers here.
export { sessionDay };

function Ask({ index }: { index: AskIndex }) {
  const [params, setParams] = useSearchParams();
  const questions = index.questions ?? [];
  const sessions = index.sessions ?? [];

  // Asked by the reader, as opposed to opened on: only then is the answer
  // brought into view. The question list and the form can sit a screen below
  // the answer, and an answer that changed out of sight looks like no answer.
  const answerRef = useRef<HTMLDivElement>(null);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (asked === 0) return;
    const box = answerRef.current;
    // Under the sticky header counts as out of sight.
    const header = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0;
    if (box && box.getBoundingClientRect().top < header) {
      box.scrollIntoView?.({ block: "start", behavior: "smooth" });
    }
  }, [asked]);


  // One portfolio at a time, each answering from its own record. Changing it
  // drops the question: another portfolio may never have met that stock.
  const portfolio = params.get("portfolio");
  const choices = index.portfolios ?? [];
  const asking = choices.length > 1 && index.portfolio && (
    <Switch
      label="Portfolio"
      value={index.portfolio}
      options={choices.map((c) => [c.name, (c.title ?? portfolioName(c.name)).replace(/ portfolio$/, "")])}
      onPick={(name) => setParams(name === choices[0]?.name ? {} : { portfolio: name })}
    />
  );

  if (!index.portfolio || sessions.length === 0) {
    return (
      <>
        <PageHeader title="Ask" subtitle={SUBTITLE} />
        {asking}
        <Unresolved
          what="An answer"
          reason={
            index.note
              ? `${index.note[0]!.toUpperCase()}${index.note.slice(1)}.`
              : "The paper book has no recorded session yet, so there is nothing to explain. The first appears after the nightly run that records it."
          }
        />
      </>
    );
  }

  // The address decides; with none, the newest thing the book did.
  // `?changes=<session>` asks what changed at that close instead.
  const changesAt = params.get("changes");
  const changeQuestions = index.changes ?? [];
  const chosenSession = params.get("session") ?? questions[0]?.session ?? sessions[0]!;
  const chosenInstrument = changesAt
    ? null
    : params.has("session")
      ? params.get("instrument")
      : questions[0]
        ? String(questions[0].instrument_id)
        : null;

  const choose = (session: string, instrument: number | null) => {
    const next = new URLSearchParams({ ...(portfolio ? { portfolio } : {}), session });
    if (instrument !== null) next.set("instrument", String(instrument));
    setParams(next);
    setAsked((n) => n + 1);
  };
  const chooseChanges = (session: string) => {
    setParams(new URLSearchParams({ ...(portfolio ? { portfolio } : {}), changes: session }));
    setAsked((n) => n + 1);
  };

  return (
    <>
      <PageHeader title="Ask" subtitle={SUBTITLE} />
      {asking}
      <p className="ask__caveat">{withoutRefs(index.caveat)}</p>
      <div className="ask__layout">
        <div className="ask__answer" ref={answerRef}>
          {changesAt ? (
            <ChangesAnswer session={changesAt} portfolio={portfolio} />
          ) : (
            <Answer
              portfolio={portfolio}
              session={chosenSession}
              instrument={chosenInstrument === null ? null : Number(chosenInstrument)}
            />
          )}
        </div>
        <div className="ask__side">
          {changeQuestions.length > 0 && (
            <Card title="What changed">
              <ul className="ask__questions">
                {changeQuestions.map((q) => {
                  const current = q.session === changesAt;
                  return (
                    <li key={`changed:${q.session}`}>
                      <button
                        type="button"
                        className={`ask__question${current ? " is-current" : ""}`}
                        aria-pressed={current}
                        onClick={() => chooseChanges(q.session)}
                      >
                        <span className="ask__question-text">{q.text}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </Card>
          )}
          <Card title="What it did">
            {questions.length === 0 ? (
              <p className="ask__dim">
                Nothing in the last {Math.min(sessions.length, 10)} recorded sessions: no buy, sale
                or refusal.
              </p>
            ) : (
              <ul className="ask__questions">
                {questions.map((q) => {
                  const current =
                    !changesAt &&
                    q.session === chosenSession &&
                    String(q.instrument_id) === chosenInstrument;
                  return (
                    <li key={`${q.kind}:${q.session}:${q.instrument_id}`}>
                      <button
                        type="button"
                        className={`ask__question${current ? " is-current" : ""}`}
                        aria-pressed={current}
                        onClick={() => choose(q.session, q.instrument_id)}
                      >
                        <span className="ask__question-text">{q.text}</span>
                        <span className="ask__question-meta">
                          <Pill tone="neutral">{KIND_LABEL[q.kind]}</Pill>
                          {sessionDay(q.session)}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>
          <AnyStock index={index} session={chosenSession} onAsk={choose} />
        </div>
      </div>
    </>
  );
}

const SUBTITLE =
  "Pick a day and a stock to see why the portfolio bought, sold or passed on it. Every sentence links to the record it came from.";

function AnyStock({
  index,
  session,
  onAsk,
}: {
  index: AskIndex;
  session: string;
  onAsk: (session: string, instrument: number | null) => void;
}) {
  const stocks = index.stocks ?? [];
  const drawn = index.stocks_are === "drawn";
  const sessions = index.sessions ?? [];
  const [ticker, setTicker] = useState("");
  const [day, setDay] = useState(sessions.includes(session) ? session : sessions[0]!);
  const [problem, setProblem] = useState<string | null>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const wanted = ticker.trim().toUpperCase();
    if (!wanted) {
      setProblem(null);
      onAsk(day, null);
      return;
    }
    const match = stocks.filter((s) => (s.ticker ?? `#${s.instrument_id}`).toUpperCase() === wanted);
    if (match.length !== 1) {
      setProblem(
        match.length === 0
          ? drawn
            ? `This portfolio has never drawn ${wanted}. It has drawn ${stocks.length} stocks so far.`
            : `${wanted} is not among the ${stocks.length} stocks the book watches.`
          : `${wanted} names more than one stock here; pick it by its number.`,
      );
      return;
    }
    setProblem(null);
    onAsk(day, match[0]!.instrument_id);
  };

  return (
    <Card title={drawn ? "Ask about any stock it has drawn" : "Ask about any stock it watches"}>
      <form className="ask__form" onSubmit={submit}>
        <label className="ask__field">
          <span>Stock</span>
          <input
            list="ask-stocks"
            value={ticker}
            onChange={(e) => setTicker(e.target.value)}
            placeholder="Ticker, or leave empty for the whole day"
            autoComplete="off"
            spellCheck={false}
          />
          <datalist id="ask-stocks">
            {stocks.map((s) => (
              <option key={s.instrument_id} value={s.ticker ?? `#${s.instrument_id}`} />
            ))}
          </datalist>
        </label>
        <label className="ask__field">
          <span>At the close of</span>
          <select value={day} onChange={(e) => setDay(e.target.value)}>
            {sessions.map((d) => (
              <option key={d} value={d}>
                {sessionDay(d)}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="ask__go">
          Ask
        </button>
        {problem && (
          <p className="ask__problem" role="alert">
            {problem}
          </p>
        )}
      </form>
    </Card>
  );
}

function Answer({
  portfolio,
  session,
  instrument,
}: {
  portfolio: string | null;
  session: string;
  instrument: number | null;
}) {
  const { data, error, loading } = useAsync(
    () => getAskAnswer(session, instrument, portfolio),
    [session, instrument, portfolio],
  );
  if (loading) return <Spinner label="Reading the record" />;
  if (error) return <Unresolved what="This answer" reason={error.message} />;
  if (!data) return null;
  return <AnswerCard answer={data} />;
}

/** What changed at one close, with the rows behind every line. */
function ChangesAnswer({ session, portfolio }: { session: string; portfolio: string | null }) {
  const { data, error, loading } = useAsync(
    () => getChanges(session, portfolio),
    [session, portfolio],
  );
  if (loading) return <Spinner label="Reading the record" />;
  if (error) return <Unresolved what="This answer" reason={error.message} />;
  if (!data) return null;
  return (
    <section className="ask__card" aria-live="polite" aria-label="Answer">
      <h2 className="ask__title">
        What changed at the {sessionDay(session)} close
        {data.previous_session ? `, against ${sessionDay(data.previous_session)}` : ""}?
      </h2>
      {data.available ? (
        <ChangeGroups changes={data} sources unknownTone="warning" />
      ) : (
        <Unresolved
          what="A comparison"
          reason={`${(data.note ?? "not recorded")[0]!.toUpperCase()}${(data.note ?? "not recorded").slice(1)}.`}
        />
      )}
    </section>
  );
}

function AnswerCard({ answer }: { answer: AskAnswer }) {
  return (
    <section className="ask__card" aria-live="polite" aria-label="Answer">
      <h2 className="ask__title">{answer.question ?? "No question"}</h2>
      {answer.answer.length > 0 && (
        <ol className="ask__sentences">
          {answer.answer.map((s, i) => (
            <li key={i}>
              <p>{s.text}</p>
              <p className="ask__source">From {s.source}</p>
            </li>
          ))}
        </ol>
      )}
      {answer.unknown.length > 0 && (
        <div className="absence absence--warning ask__unknown" role="note">
          <div className="absence__title">What the record does not say</div>
          <ul>
            {answer.unknown.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
