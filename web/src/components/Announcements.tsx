import { useState } from "react";
import { Link } from "react-router-dom";
import { Card } from "@/components/Primitives";
import {
  getAnnouncements,
  type Announcement,
  type BookAnnouncements,
  type StockAnnouncements,
} from "@/lib/api";
import { marketTime, plainDay } from "@/lib/dates";
import { useAsync } from "@/lib/useAsync";
import "./Announcements.css";

/**
 * **What a company has told the SEC: the kind of event, when it was public,
 * and the company's own document.**
 *
 * On Today it answers "did anything happen to what I hold?", and on a stock's
 * page "what has this company been saying?". Both read what the nightly job
 * recorded; neither asks the SEC anything, so opening a page sends nothing.
 *
 * The words name the *kind* of event, because that is all the filing's item
 * number says (src/tradeit/api/announcements_route.py), and the document is
 * one tap away. Nothing is coloured or called good or bad.
 *
 * **"Nothing" is said only when somebody looked.** A stock the SEC did not
 * answer for is named, on its own line, beside whatever was found.
 */

/** How many show before the rest fold away. */
const FIRST = 4;

/** `says` joined as one line: the lead, then the rest in lower case. */
const rest = (says: string[]) =>
  says
    .slice(1)
    .map((s) => s.charAt(0).toLowerCase() + s.slice(1))
    .join("; ");

function Item({
  item,
  reference,
  beside,
}: {
  item: Announcement;
  reference?: string;
  beside: string;
}) {
  const also = rest(item.says);
  const when = marketTime(item.public_at, item.time_estimated ? "day" : undefined, beside);
  return (
    <li className="news__item">
      <p className="news__says">
        {reference && (
          <>
            <Link className="news__ticker" to={`/securities/${item.instrument_id}`}>
              {reference}
            </Link>{" "}
          </>
        )}
        {item.says[0]}
        {item.amends && " (correcting an earlier report)"}
      </p>
      {also && <p className="news__also">Also: {also}.</p>}
      <p className="news__when">
        <time dateTime={item.public_at}>{when}</time>{" "}
        <a
          href={item.url}
          target="_blank"
          rel="noreferrer"
          aria-label={`Read ${reference ? `${reference}'s` : "the"} report of ${when} at sec.gov`}
        >
          Read it at sec.gov
        </a>
      </p>
    </li>
  );
}

function Items({
  items,
  checkedAt,
}: {
  items: (Announcement & { reference?: string })[];
  checkedAt: string | null;
}) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, FIRST);
  const hidden = items.length - shown.length;
  return (
    <>
      <ul className="news__items">
        {shown.map((i) => (
          <Item
            key={`${i.instrument_id}-${i.url}`}
            item={i}
            beside={checkedAt ?? items[0]!.public_at}
            {...(i.reference ? { reference: i.reference } : {})}
          />
        ))}
      </ul>
      {hidden > 0 && (
        <button type="button" className="news__more" onClick={() => setAll(true)}>
          Show {hidden} more
        </button>
      )}
    </>
  );
}

const list = (names: string[]) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/** Today: the past week, for the stocks one portfolio holds or is about to buy. */
export function BookNews({ news }: { news: BookAnnouncements | undefined }) {
  // Nothing is held or waiting, so there is no company to have news about.
  if (!news || (news.available && news.stocks === 0)) return null;
  return (
    <Card title="Company news">
      <div className="news">
        {!news.available ? (
          <p className="news__quiet">{news.note}</p>
        ) : (
          <>
            {news.items.length > 0 ? (
              <Items items={news.items} checkedAt={news.checked_at} />
            ) : (
              news.answered > 0 && (
                <p className="news__quiet">
                  {news.answered === 1
                    ? "The stock it holds or is about to buy has"
                    : `None of the ${news.answered} stocks it holds or is about to buy has`}{" "}
                  {news.answered === 1 ? "not reported" : "reported"} a major event to the SEC in
                  the past {news.days} days.
                </p>
              )
            )}
            {news.unchecked.length > 0 && (
              <p className="news__quiet">
                Not known for {list(news.unchecked)}: the SEC has not answered about{" "}
                {news.unchecked.length === 1 ? "it" : "them"} in the past two days.
              </p>
            )}
            <p className="news__note">
              {news.checked_at && `The past ${news.days} days, checked ${marketTime(news.checked_at)}. `}
              {news.note}
            </p>
          </>
        )}
      </div>
    </Card>
  );
}

/** A stock's own page: everything recorded for it. */
export function StockNews({ securityId }: { securityId: string }) {
  const { data, error } = useAsync(() => getAnnouncements(securityId), [securityId]);
  if (!data && !error) return null;
  return (
    <Card title="Company news">
      <div className="news">
        {data ? (
          <Recorded news={data} />
        ) : (
          <p className="news__quiet">Company news could not be read: {error?.message}</p>
        )}
      </div>
    </Card>
  );
}

function Recorded({ news }: { news: StockAnnouncements }) {
  if (!news.available) return <p className="news__quiet">{news.note}</p>;
  if (!news.watched) {
    return (
      <p className="news__quiet">
        Not followed. TradeIt reads company news for the {news.watched_stocks} stocks it watches,
        and this is not one of them.
      </p>
    );
  }
  const since = news.covers_from ? ` since ${plainDay(news.covers_from)}` : "";
  return (
    <>
      {news.items.length > 0 ? (
        <Items items={news.items} checkedAt={news.checked_at} />
      ) : (
        <p className="news__quiet">
          {news.covers_from
            ? `It has reported no major event to the SEC${since}.`
            : "Not known yet: the SEC has not answered about this company."}
        </p>
      )}
      <p className="news__note">
        {news.answered
          ? `Everything it has reported to the SEC as a major event${since}, checked ${marketTime(news.checked_at)}. `
          : "The SEC has not answered about this company in the past two days, so anything newer is missing. "}
        {news.note}
      </p>
    </>
  );
}
