/**
 * UI hook for document search.
 *
 * - Empty query -> `idle` state, no request.
 * - Query/threshold changes -> previous request is aborted by useRequestState.
 */

import { useRequestState } from "../../../app/hooks/useRequestState";
import type { UseRequestStateResult } from "../../../app/hooks/useRequestState";
import { searchDocuments } from "../services/searchApi";
import type { SearchResultPage } from "../types/search";

export function useSearchDocuments(
  query: string,
  threshold: number,
): UseRequestStateResult<SearchResultPage> {
  const trimmedQuery = query.trim();

  return useRequestState<SearchResultPage>(
    (signal) => searchDocuments({ query: trimmedQuery, threshold, signal }),
    { enabled: trimmedQuery.length > 0, key: [trimmedQuery, threshold] },
  );
}
