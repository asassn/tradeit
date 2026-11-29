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
import { Link, NavLink, Outlet } from "react-router-dom";
import { getForwardHealth, getHealth, type ForwardHealth, type Health } from "@/lib/api";
import { CommandPalette } from "./CommandPalette";
import { DisplayMenu } from "./DisplayMenu";
import { NAV } from "./nav";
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
            Trade<em>It</em>
          </span>
        </div>

        <nav className="rail__nav">
          {NAV.map((group) => (
            <div className="rail__group" key={group.label}>
              {group.label && <div className="rail__grouplabel">{group.label}</div>}
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `rail__link${isActive ? " is-on" : ""}`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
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

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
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
