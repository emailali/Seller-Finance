import type { ExpenseTreatment } from "./types.ts";

const INVENTORY_TERMS =
  /\b(re-?stock(s|ed|ing)?|stocks?|inventor(y|ies)|merchandise|supplier[\s-]+purchases?|purchased?\s+from\s+suppliers?|(goods|items|products)\s+(for|to)\s+(resale|resell|sell)|replenish(es|ed|ing|ment|ments)?)\b/i;
/** Stock, inventory, goods. \b does not work on Arabic letters. */
const INVENTORY_TERMS_AR = /مخزون|بضاعة|بضائع/;

/** True when the text reads like buying goods to sell, which belongs in COGS. */
export function looksLikeInventory(...texts: string[]): boolean {
  return texts.some((text) => INVENTORY_TERMS.test(text) || INVENTORY_TERMS_AR.test(text));
}

export interface TreatmentState {
  treatment: ExpenseTreatment;
  /** True once a person picked it, or it came from a saved entry. */
  chosen: boolean;
}

/**
 * How the treatment follows the wording. New inventory wording always asks
 * again, starting from "exclude". Losing the wording never moves a treatment
 * that a person chose or that was already saved.
 */
export function followWording(state: TreatmentState, before: boolean, after: boolean): TreatmentState {
  if (after && !before) return { treatment: "excluded_inventory", chosen: false };
  if (!after && before && !state.chosen) return { treatment: "operating", chosen: false };
  return state;
}
