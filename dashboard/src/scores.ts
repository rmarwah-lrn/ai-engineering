import type { Evaluation, EvaluationSet, Measures } from "./api";

export const setLabels: Record<EvaluationSet, string> = {
  evaluation: "Evaluation set",
  held_out: "Held-out set",
};

export function percent(share: number): string {
  return `${(share * 100).toFixed(0)}%`;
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
