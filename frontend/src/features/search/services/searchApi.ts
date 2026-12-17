import { apiClient } from "../../../app/api";
import { config } from "../../../app/config";
import type {
  JournalResource,
  JournalsResponseDto,
  SearchDocument,
  SearchDocumentsParams,
  SearchResultPage,
} from "../types/search";

const JOURNALS_PATH = "/api/v1/journals";
const DEFAULT_PAGE_SIZE = 100;

function mapDocument(resource: JournalResource): SearchDocument {
  const attributes = resource.attributes;
  const meta = resource.meta;
  return {
    id: resource.id,
    rank: meta.rank,
    score: meta.score,
    title: attributes.title,
    authors: attributes.authors,
    abstract: attributes.abstract,
    url: attributes.url,
    date: attributes.date,
  };
}

export function mapJournalsResponse(dto: JournalsResponseDto): SearchResultPage {
  const meta = dto.meta;
  return {
    query: meta.query,
    threshold: meta.threshold,
    status: meta.status,
    summary: meta.summary,
    summaryError: meta.summary_error,
    bestScore: meta.best_score,
    guidance: meta.guidance ?? [],
    page: meta.page,
    documents: (dto.data ?? []).map(mapDocument),
  };
}

export async function searchDocuments(
  params: SearchDocumentsParams,
): Promise<SearchResultPage> {
  const { query, threshold, signal } = params;
  const pageSize = params.pageSize ?? DEFAULT_PAGE_SIZE;
  const pageNumber = params.pageNumber ?? 1;

  const dto = await apiClient.get<JournalsResponseDto>(JOURNALS_PATH, {
    signal,
    params: {
      "filter[q]": query,
      "filter[threshold]": threshold,
      "page[size]": pageSize,
      "page[number]": pageNumber,
    },
  });

  return mapJournalsResponse(dto);
}

export const SEARCH_FETCH_PAGE_SIZE = DEFAULT_PAGE_SIZE;
export const SEARCH_DEFAULT_THRESHOLD = config.defaultThreshold;
