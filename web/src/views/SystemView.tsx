import { Link } from "react-router-dom";
import { PhoneNotifications } from "@/components/PhoneNotifications";
import { PageHeader } from "@/components/Primitives";
import { NAV } from "@/app/nav";
import "./SystemView.css";

/**
 * The System screens, listed. On a computer the rail lists them already; on a
 * phone the rail is gone and the tab bar holds the five daily areas, so this
 * is the way in. Built from the same list as the rail, so neither can name a
 * screen the other does not.
 */
export function SystemView() {
  const system = NAV.find((group) => group.label === "System");
  return (
    <>
      <PageHeader
        title="System"
        subtitle="For checking how TradeIt works, rather than for using it day to day."
      />
      <PhoneNotifications />
      <ul className="system">
        {(system?.items ?? []).map((item) => (
          <li key={item.to}>
            <Link to={item.to}>
              <span className="system__name">{item.label}</span>
              <span className="system__hint">{item.hint}</span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
