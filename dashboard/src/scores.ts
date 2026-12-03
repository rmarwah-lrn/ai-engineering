import type { Evaluation, EvaluationSet, Measures } from "./api";

export const setLabels: Record<EvaluationSet, string> = {
  evaluation: "Evaluation set",
  held_out: "Held-out set",
};

export function percent(share: number): string {
  return `${(share * 100).toFixed(0)}%`;
}

// Precision, recall and kappa can't be worked out on some sets, such as one
// with no approvals.
export function maybePercent(share: number | null): string {
  return share === null ? "–" : percent(share);
}

export function kappaText(kappa: number | null): string {
  return kappa === null ? "–" : kappa.toFixed(2);
}

export function setName(evaluation: Evaluation): string {
  const set = setLabels[evaluation.evaluation_set];
  return evaluation.tiny ? `${set}, tiny` : set;
}

export function hasMeasures(
  measures: Evaluation["measures"],
): measures is Measures {
  return "claims" in measures;
}
