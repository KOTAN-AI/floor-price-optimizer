// Chart palette. Categorical slots validated with the dataviz palette validator
// (light surface #fcfcfb): blue / orange / aqua pass CVD and normal-vision checks.
// Aqua is below 3:1 contrast, so wherever it appears it is direct-labelled.
export const C = {
  series1: "#2a78d6",
  series2: "#eb6834",
  series3: "#1baf7a",
  muted: "#b9b8b1", // de-emphasised marks (e.g. infeasible candidates)
  ink: "#0b0b0b",
  ink2: "#52514e",
  axis: "#898781",
  grid: "#e1e0d9",
  baseline: "#c3c2b7",
  surface: "#fcfcfb",
  good: "#0ca30c",
  goodText: "#006300",
  warning: "#fab219",
  critical: "#d03b3b",
  ciBand: "#cde2fb",
};

export const axisProps = {
  stroke: C.baseline,
  tick: { fill: C.axis, fontSize: 11 },
  tickLine: false,
} as const;

export const gridProps = {
  stroke: C.grid,
  strokeDasharray: undefined,
  vertical: false,
} as const;
