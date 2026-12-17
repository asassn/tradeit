import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter, Navigate, RouterProvider } from "react-router-dom";
import { Shell } from "@/app/Shell";
import { DecisionsView } from "@/views/DecisionsView";
import { PaperView } from "@/views/PaperView";
import { PlanView } from "@/views/PlanView";
import { NotificationsView } from "@/views/NotificationsView";
import { CaptureHealthView } from "@/views/CaptureHealthView";
import { RoadmapView } from "@/views/RoadmapView";
import { AskView } from "@/views/AskView";
import { OpportunitiesView } from "@/views/OpportunitiesView";
import { StrategiesView } from "@/views/StrategiesView";
import { StrategyCompareView } from "@/views/StrategyCompareView";
import { StrategyEditView } from "@/views/StrategyEditView";
import { BacktestsView } from "@/views/BacktestsView";
import { SystemView } from "@/views/SystemView";
import { SecuritiesView } from "@/views/SecuritiesView";
import { refreshWorker } from "@/lib/worker";
import "@/tokens/tokens.css";
import "@/tokens/base.css";

/**
 * A HASH router, deliberately.
 *
 * The bundle is served by FastAPI from a static mount with no catch-all
 * rewrite, so a browser-history route would 404 on a hard refresh or a pasted
 * link. A hash route needs no server cooperation at all, which keeps the
 * deployment story "FastAPI serves a directory" rather than "FastAPI serves a
 * directory and also knows every client route".
 */
const router = createHashRouter([
  {
    path: "/",
    element: <Shell />,
    children: [
      // **The paper book is home**: the portfolio the system recorded,
      // ahead of the plan for one an operator declares.
      { index: true, element: <Navigate to="/today" replace /> },
      { path: "today", element: <PaperView /> },
      // The address the home screen had until 2026-11-28; kept so a saved
      // link still lands on it.
      { path: "paper", element: <Navigate to="/today" replace /> },
      { path: "plan", element: <PlanView /> },
      { path: "opportunities", element: <OpportunitiesView /> },
      { path: "strategies", element: <StrategiesView /> },
      { path: "strategies/new", element: <StrategyEditView /> },
      { path: "strategies/compare", element: <StrategyCompareView /> },
      { path: "ask", element: <AskView /> },
      { path: "securities", element: <SecuritiesView /> },
      { path: "securities/:securityId", element: <SecuritiesView /> },
      { path: "system", element: <SystemView /> },
      { path: "system/backtests", element: <BacktestsView /> },
      // The addresses these had until 2026-12-15, kept for saved links.
      { path: "evidence/runs", element: <Navigate to="/system/backtests" replace /> },
      { path: "evidence/walkforward", element: <Navigate to="/system/backtests" replace /> },
      { path: "evidence/horizons", element: <Navigate to="/decisions?by=stock" replace /> },
      { path: "decisions", element: <DecisionsView /> },
      { path: "notifications", element: <NotificationsView /> },
      { path: "notifications/:sentId", element: <NotificationsView /> },
      { path: "system/capture", element: <CaptureHealthView /> },
      { path: "not-yet", element: <RoadmapView /> },
      { path: "*", element: <Navigate to="/today" replace /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);

void refreshWorker();
