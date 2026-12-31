"use client";

import { useCallback, useState } from "react";
import { useAsync } from "@/hooks/use-async";
import { api, type ReportQuery } from "@/lib/api";
import type { OrderMatch, OrderStage } from "@/lib/types";

export interface OrderFilters {
  stage?: OrderStage;
  match?: OrderMatch;
  statement?: { id: string; name: string };
  search?: string;
}

/** Filters belong to the range and marketplace that they were picked under. */
export function useOrders({ from, to, marketplace, currency }: ReportQuery, first: OrderFilters = {}) {
  const range = `${from} ${to} ${marketplace} ${currency}`;
  const [picked, setPicked] = useState<{ range: string; filters: OrderFilters; offset: number } | null>({ range, filters: first, offset: 0 });
  const { filters, offset } = picked?.range === range ? picked : { filters: {} as OrderFilters, offset: 0 };
  const { stage, match, statement, search } = filters;
  const statementId = statement?.id;
  const { data, error, loading, retry } = useAsync(useCallback(
    () => api.listOrders({ from, to, marketplace, currency, stage, match, statementId, search, offset }),
    [from, to, marketplace, currency, stage, match, statementId, search, offset],
  ));
  return {
    // Figures of another range must not stand next to these dates.
    data: data?.period.from === from && data.period.to === to && data.marketplace === marketplace
      && (!currency || data.currency === currency) ? data : null,
    error, loading, retry, filters,
    /** Always back to the first page. */
    setFilters: (next: OrderFilters) => setPicked({ range, filters: next, offset: 0 }),
    setOffset: (next: number) => setPicked({ range, filters, offset: next }),
  };
}
export type Orders = ReturnType<typeof useOrders>;
