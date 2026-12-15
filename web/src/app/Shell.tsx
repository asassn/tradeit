/**
 * The application shell: rail, header, and the keyboard layer.
 *
 * Three things live here and nowhere else, so every view inherits them and no
 * view has to remember them: the navigation, the theme and density
 * preferences (in the top bar's Display menu, not the rail), and **how
 * current the prices are**.
 *
 * Until 2026-11-28 the header named the databases attached ("record
 * decision_record.sqlite · corpus attached · capture attached"), because
 * reading one database while meaning another is this project's commonest
 * confusion. That statement now lives on Data and capture, under the hood,
 * where somebody checking looks for it: on every screen it was plumbing, and
 * the question every screen does raise is "how old is this?". An unreachable
 * record still shows here, because that is a failure, not a detail.
 */

import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigationType } from "react-router-dom";
import { getForwardHealth, getHealth, type ForwardHealth, type Health } from "@/lib/api";
import { CommandPalette } from "./CommandPalette";
import { DisplayMenu } from "./DisplayMenu";
import { NAV, TAGLINE, type NavGroup } from "./nav";
import "./Shell.css";

type Theme = "system" | "light" | "dark";
type Density = "comfortable" | "compact";

function usePreference<T extends string>(
  key: string,
  fallback: T,
  apply: (value: T) => void,
): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      return (localStorage.getItem(key) as T) ?? fallback;
    } catch {
      // Private windows and blocked site data throw here. A preference is a
      // convenience; it must never be able to stop the app rendering.
      return fallback;
    }
  });
  useEffect(() => {
    apply(value);
    try {
      localStorage.setItem(key, value);
    } catch {
      /* ignore — see above */
    }
  }, [key, value, apply]);
  return [value, setValue];
}

export function Shell() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [capture, setCapture] = useState<ForwardHealth | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [railOpen, setRailOpen] = useState(true);

  // A new screen opens at its top. The page scrolls as one document, so
  // without this each screen opened wherever the last one had been left --
  // most of all on a phone, where the tab bar is always in reach. Going back
  // is left alone, because there the old position is the wanted one.
  const { pathname } = useLocation();
  const arrivedBy = useNavigationType();
  useEffect(() => {
    if (arrivedBy !== "POP") window.scrollTo(0, 0);
  }, [pathname, arrivedBy]);

  const [theme, setTheme] = usePreference<Theme>(
    "tradeit.theme",
    "system",
    useCallback((value: Theme) => {
      const root = document.documentElement;
      if (value === "system") root.removeAttribute("data-theme");
      else root.setAttribute("data-theme", value);
    }, []),
  );

  const [density, setDensity] = usePreference<Density>(
    "tradeit.density",
    "comfortable",
    useCallback((value: Density) => {
      document.documentElement.setAttribute("data-density", value);
    }, []),
  );

  useEffect(() => {
    // Re-checked, not read once. A dashboard is left open; a record that
    // becomes reachable — or stops being — must change the header, and a
    // once-on-mount read leaves an error state that outlives its cause for
    // as long as the tab is open. Observed directly: the header went on
    // reading "record unreachable" through a fix and a server restart.
    let live = true;
    const check = () => {
      getHealth()
        .then((next) => {
          if (!live) return;
          setHealth(next);
          setHealthError(false);
          if (next.forward_attached) {
            getForwardHealth()
              .then((c) => live && setCapture(c))
              .catch(() => live && setCapture(null));
          }
        })
        .catch(() => live && setHealthError(true));
    };
    check();
    const timer = setInterval(check, 60_000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={`shell${railOpen ? "" : " shell--narrow"}`}>
      <aside className="rail">
        <div className="rail__brand">
          <button
            type="button"
            className="rail__toggle"
            onClick={() => setRailOpen((open) => !open)}
            aria-label={railOpen ? "Collapse navigation" : "Expand navigation"}
          >
            <span className="rail__mark" aria-hidden="true" />
          </button>
          <span className="rail__name">
            <span className="rail__word">
              Trade<em>It</em>
            </span>
            <span className="rail__tagline">{TAGLINE}</span>
          </span>
          {/* Phone only: the tab bar holds the five daily areas, and until
              2026-12-15 nothing on a phone led to the System screens except
              knowing to search for one by name. */}
          <Link className="rail__system" to="/system">
            System
          </Link>
        </div>

        <nav className="rail__nav" aria-label="Main">
          {NAV.map((group) => (
            <RailGroup group={group} key={group.label || "primary"} />
          ))}
        </nav>
      </aside>

      <div className="main">
        <header className="topbar">
          <button
            type="button"
            className="topbar__search"
            onClick={() => setPaletteOpen(true)}
          >
            {/* Two labels, one shown by width: on a phone the long one
                wrapped to four lines once the Display menu shared the bar,
                and a key shortcut means nothing without a keyboard. */}
            <span className="topbar__search-long">Search securities and views</span>
            <span className="topbar__search-short">Search</span>
            <kbd>⌘K</kbd>
          </button>

          <div className="topbar__sources">
            {healthError ? (
              <span className="topbar__source is-bad">record unreachable</span>
            ) : (
              <Freshness health={health} capture={capture} />
            )}
          </div>

          <DisplayMenu
            theme={{
              value: theme,
              set: setTheme,
              options: [
                ["system", "Match the device"],
                ["light", "Light"],
                ["dark", "Dark"],
              ],
            }}
            density={{
              value: density,
              set: setDensity,
              options: [
                ["comfortable", "Comfortable"],
                ["compact", "Compact"],
              ],
            }}
          />
        </header>

        <main className="content">
          <Outlet context={health} />
        </main>
      </div>

      {/* The phone's navigation: the five areas, always in reach at the
          bottom, as phone apps put them. Until 2026-12-08 the desktop rail
          became a strip of tabs scrolling sideways at the top, which hid
          three of the five off the edge. */}
      <nav className="tabbar" aria-label="Main, phone">
        {(NAV[0]?.items ?? []).map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) => `tabbar__link${isActive ? " is-on" : ""}`}
          >
            {item.label}
          </NavLink>
        ))}
      </nav>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}

/** One group of the rail. A collapsible group opens itself on one of its pages. */
function RailGroup({ group }: { group: NavGroup }) {
  const { pathname } = useLocation();
  const inside = group.items.some((item) => pathname.startsWith(item.to));
  const [open, setOpen] = useState(inside);
  useEffect(() => {
    if (inside) setOpen(true);
  }, [inside]);

  const links = group.items.map((item) => (
    <NavLink
      key={item.to}
      to={item.to}
      className={({ isActive }) =>
        `rail__link${item.hint ? " rail__link--primary" : ""}${isActive ? " is-on" : ""}`
      }
    >
      <span className="rail__label">{item.label}</span>
      {item.hint && <span className="rail__hint">{item.hint}</span>}
    </NavLink>
  ));

  if (!group.collapsible) return <div className="rail__group">{links}</div>;
  return (
    <div className="rail__group rail__group--folded">
      <button
        type="button"
        className="rail__grouplabel rail__fold"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span> {group.label}
        <span className="rail__count">{group.items.length}</span>
      </button>
      {open && links}
    </div>
  );
}

/**
 * How current the prices are, in one chip. Amber, and saying so in words,
 * when a trading session has closed and was not captured.
 */
function Freshness({
  health,
  capture,
}: {
  health: Health | null;
  capture: ForwardHealth | null;
}) {
  if (!health) return null;
  if (!health.forward_attached) {
    return <span className="topbar__source is-off">no price capture attached</span>;
  }
  if (!capture?.last_session) return null;
  const missed = capture.missed_count ?? 0;
  return (
    <Link
      to="/system/capture"
      className={`topbar__source topbar__fresh${missed > 0 ? " is-warn" : ""}`}
    >
      prices to <b>{capture.last_session}</b>
      {missed > 0 && ` · ${missed} session${missed === 1 ? "" : "s"} missed`}
    </Link>
  );
}
