import { lazy, Suspense, useMemo } from "react";

// Plotly is ~3.5 MB: load it only when the first chart appears.
const Plot = lazy(async () => {
  const [{ default: createPlotlyComponent }, Plotly] = await Promise.all([
    import("react-plotly.js/factory"),
    import("plotly.js-dist-min"),
  ]);
  return { default: createPlotlyComponent((Plotly as { default?: unknown }).default ?? Plotly) };
});

type Fig = { data: unknown[]; layout: Record<string, unknown> };

export function PlotChart({ figure }: { figure: Fig }) {
  const height = (figure.layout?.height as number) || 420;
  const layout = useMemo(() => ({ ...figure.layout, autosize: true, height }), [figure, height]);
  return (
    <Suspense fallback={<div style={{ height }} className="flex items-center justify-center text-sm text-muted">Loading chart…</div>}>
      <Plot
        data={figure.data as Plotly.Data[]}
        layout={layout as Partial<Plotly.Layout>}
        config={{ displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d"], toImageButtonOptions: { format: "png", scale: 2 } }}
        useResizeHandler
        style={{ width: "100%", height }}
      />
    </Suspense>
  );
}
