import { useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import { Unresolved } from "@/components/Absence";
import { PhoneNotifications } from "@/components/PhoneNotifications";
import { Empty, PageHeader, Spinner } from "@/components/Primitives";
import { ApiError, getSentNotifications, type SentNotification } from "@/lib/api";
import { marketTime } from "@/lib/dates";
import { useAsync } from "@/lib/useAsync";
import "./NotificationsView.css";

/**
 * Every nightly notification in full, newest first (ADR-0043).
 *
 * A phone shows a few lines of one and forgets it once tapped, so a tap lands
 * here on that one. The tapped one is moved to rather than shown alone: the
 * night before is usually the next question, and it is the one below.
 */
export function NotificationsView() {
  const { sentId } = useParams();
  const { data, error, loading } = useAsync(getSentNotifications, []);

  return (
    <>
      <PageHeader
        title="Notifications"
        subtitle="The summary sent to your phone after each trading day, in full."
      />
      {loading ? (
        <Spinner label="Reading the summaries" />
      ) : error || !data ? (
        <Unresolved
          what="Notifications"
          reason={
            error instanceof ApiError && error.status === 501
              ? "They are set up on the phone's copy of TradeIt, and this is another copy."
              : (error?.message ?? "Nothing came back.")
          }
        />
      ) : (
        <Sent items={data.items} total={data.total} wanted={sentId} />
      )}
      <PhoneNotifications />
    </>
  );
}

function Sent({
  items,
  total,
  wanted,
}: {
  items: SentNotification[];
  total: number;
  wanted: string | undefined;
}) {
  const target = useRef<HTMLElement>(null);
  const found = items.some((item) => item.id === wanted);
  useEffect(() => {
    // The newest is already at the top, under a heading worth keeping in view.
    if (found && items[0]?.id !== wanted) target.current?.scrollIntoView({ block: "start" });
  }, [found, items, wanted]);

  if (items.length === 0) {
    return <Empty>None sent yet. The first arrives after the next trading day.</Empty>;
  }
  return (
    <>
      {wanted && !found && (
        <p className="sent__missing">That one is no longer listed. These are the latest.</p>
      )}
      <div className="sent">
        {items.map((item) => (
          <article
            key={item.id}
            ref={item.id === wanted ? target : undefined}
            aria-labelledby={`sent-${item.id}`}
          >
            <h2 id={`sent-${item.id}`}>{item.title}</h2>
            <p className="sent__at">Sent {marketTime(item.at)}</p>
            {item.body.split("\n\n").map((block, n) => (
              <Block key={n} text={block} />
            ))}
          </article>
        ))}
      </div>
      {total > items.length && (
        <p className="sent__missing">
          The latest {items.length} of {total}.
        </p>
      )}
    </>
  );
}

/** A portfolio or the news: its first line says which, and leads. */
function Block({ text }: { text: string }) {
  const [first, ...rest] = text.split("\n");
  return (
    <div className="sent__block">
      <p className="sent__lead">{first}</p>
      {rest.map((line, n) => (
        <p key={n}>{line}</p>
      ))}
    </div>
  );
}
