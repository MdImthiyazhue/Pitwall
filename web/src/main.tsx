import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import "./index.css";
import { Layout } from "./components/Layout";
import Ask from "./pages/Ask";

const RaceHub = lazy(() => import("./pages/RaceHub"));
const Season = lazy(() => import("./pages/Season"));
const wait = (el: React.ReactNode) => <Suspense fallback={<div className="p-8 text-muted">Loading…</div>}>{el}</Suspense>;

const router = createBrowserRouter([
  {
    path: "/", element: <Layout />,
    children: [
      { index: true, element: <Ask /> },
      { path: "c/:id", element: <Ask /> },
      { path: "race", element: wait(<RaceHub />) },
      { path: "season", element: wait(<Season />) },
      { path: "*", element: <Ask /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
