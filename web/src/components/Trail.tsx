import { formatFigure } from "@/components/Figure";
import type { OpportunityRow } from "@/lib/api";
import { sessionDay } from "@/lib/dates";
import { READING_WORD, trailText } from "@/lib/opportunities";
import "./Trail.css";

/**
 * The stock's recorded trail: a bar per close for how far its short average
 * sat from its long one, and a line saying what the trail shows. The bars are
 * scaled to the stock's own largest gap in the trail, so they show its path
 * to the line, not a size to compare across stocks; the label carries every
 * reading in words for anyone not reading the picture.
 */
export function Trail({ row, from }: { row: OpportunityRow; from: string }) {
  const text = trailText(row, from);
  const trail = row.trail;
  // A trail of nothing but closes the rule was not shown has nothing to draw.
  const drawn = trail.length > 1 && trail.some((t) => t.group !== "not_considered");
  if (!text && !drawn) return null;
  const biggest = Math.max(...trail.map((t) => Math.abs(t.gap ?? 0)), 1e-9);
  const W = 9;
  const H = 24;
  const label = trail
    .map(
      (t) =>
        `${sessionDay(t.session, false)}: ${
          t.group === "not_considered" || t.gap === null
            ? READING_WORD[t.group]
            : Math.abs(t.gap) < 0.0005
              ? `level${t.group === "signalled" ? ", signalled" : ""}`
              : `${formatFigure(Math.abs(t.gap), "percent", 1)} ${t.gap >= 0 ? "above" : "below"}${
                t.group === "signalled" ? ", signalled" : ""
              }`
        }`,
    )
    .join("; ");
  return (
    <div className="trail">
      {drawn && (
        <svg
          className="trail__bars"
          width={trail.length * W}
          height={H}
          viewBox={`0 0 ${trail.length * W} ${H}`}
          role="img"
          aria-label={`Recorded closes, oldest first. ${label}.`}
        >
          <line x1={0} x2={trail.length * W} y1={H / 2} y2={H / 2} className="trail__axis" />
          {trail.map((t, i) => {
            const h = t.gap === null ? 0 : (Math.abs(t.gap) / biggest) * (H / 2 - 1);
            return (
              <rect
                key={t.session}
                x={i * W + 1}
                width={W - 2}
                y={t.gap !== null && t.gap >= 0 ? H / 2 - h : H / 2}
                height={Math.max(h, 0.5)}
                className={`trail__bar is-${t.group}`}
              />
            );
          })}
        </svg>
      )}
      {text && <span className="trail__text">{text}</span>}
    </div>
  );
}
