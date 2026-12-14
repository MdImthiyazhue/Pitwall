import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider, useRouteError } from "react-router-dom";
import "./index.css";
import { Layout } from "./components/Layout";
import Ask from "./pages/Ask";
import Home from "./pages/Home";

const RaceHub = lazy(() => import("./pages/RaceHub"));
const Season = lazy(() => import("./pages/Season"));
const wait = (el: React.ReactNode) => <Suspense fallback={<div className="p-8 text-muted">Loading…</div>}>{el}</Suspense>;

/** After a new deploy an open tab may ask for chunks that no longer exist: reload once to pick up the new build. */
function RouteError() {
  const err = useRouteError() as Error | undefined;
  const msg = String(err?.message ?? err ?? "");
  if (/dynamically imported module|Importing a module script failed|ChunkLoadError/i.test(msg) && !sessionStorage.getItem("pitwall.reloaded")) {
    sessionStorage.setItem("pitwall.reloaded", "1");
    window.location.reload();
    return null;
  }
  sessionStorage.removeItem("pitwall.reloaded");
  return (
    <div className="grid h-full place-items-center p-8 text-center">
      <div>
        <h1 className="font-display text-2xl font-bold">Something went wrong</h1>
        <p className="mt-2 text-muted">{msg || "Unexpected error"}</p>
        <button onClick={() => window.location.assign("/")} className="mt-4 rounded-lg bg-accent px-4 py-2 text-sm font-semibold">Back to Pitwall</button>
      </div>
    </div>
  );
}

const router = createBrowserRouter([
  {
    path: "/", element: <Layout />, errorElement: <RouteError />,
    children: [
      { index: true, element: <Home /> },
      { path: "ask", element: <Ask /> },
      { path: "c/:id", element: <Ask /> },
      { path: "race", element: wait(<RaceHub />) },
      { path: "season", element: wait(<Season />) },
      { path: "*", element: <Home /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
