/**
 * Search feature types.
 *
 * DTO types mirror the backend JSON:API response (`GET /api/v1/journals`).
 * Domain types are the small shape consumed by UI components.
 */

export interface JsonApiVersion {
  version: string;
}

export interface JournalAttributes {
  title: string;
  authors: string;
  abstract: string;
  url: string;
  date: string;
}

export interface JournalResourceMeta {
  /** Dense rank in the whole filtered set (1-based). */
  rank: number;
  /** Similarity score (higher = closer). */
  score: number;
}

export interface JournalResourceLinks {
  self: string;
}

export interface JournalResource {
  type: "journals";
  id: string;
  attributes: JournalAttributes;
  meta: JournalResourceMeta;
  links: JournalResourceLinks;
}

export interface PageMeta {
  size: number;
  number: number;
  total: number;
}

export interface JournalsMeta {
  query: string;
  threshold: number;
  status: SearchStatus;
  summary: string | null;
  summary_error: string | null;
  best_score: number | null;
  guidance: string[];
  page: PageMeta;
}

export interface CollectionLinks {
  self: string;
  first: string;
  last: string;
  prev: string | null;
  next: string | null;
}

export interface JournalsResponseDto {
  jsonapi: JsonApiVersion;
  links: CollectionLinks;
  meta: JournalsMeta;
  data: JournalResource[];
}

export interface JsonApiErrorObject {
  status?: string;
  code?: string;
  title?: string;
  detail?: string;
  source?: {
    pointer?: string;
    header?: string;
    parameter?: string;
  };
  meta?: {
    request_id?: string;
  };
}

export interface JsonApiErrorResponse {
  jsonapi?: JsonApiVersion;
  errors?: JsonApiErrorObject[];
}

export type SearchStatus = "full" | "list_only" | "no_results";

/** Legacy display shape kept for local mock fixtures. */
export interface SearchResult {
  peringkat: number;
  skor: number;
  judul: string;
  penulis: string;
  deskripsi: string;
  url: string;
  date: string;
}

export interface SearchDocument {
  id: string;
  rank: number;
  score: number;
  title: string;
  authors: string;
  abstract: string;
  url: string;
  date: string;
}

export interface SearchResultPage {
  query: string;
  threshold: number;
  status: SearchStatus;
  summary: string | null;
  summaryError: string | null;
  bestScore: number | null;
  guidance: string[];
  page: PageMeta;
  documents: SearchDocument[];
}

export interface SearchDocumentsParams {
  query: string;
  threshold: number;
  pageSize?: number;
  pageNumber?: number;
  signal?: AbortSignal;
}
