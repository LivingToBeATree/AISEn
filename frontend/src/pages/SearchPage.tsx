import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import {
  Search,
  LoaderCircle,
  AlertCircle,
  BookOpen,
  Settings,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";

import SearchBar from "../features/search/components/SearchBar";
import SearchResults from "../features/search/components/SearchResults";
import { useSearchDocuments } from "../features/search/hooks/useSearchDocuments";
import { config } from "../app/config";
import type { SearchDocument } from "../features/search/types/search";
import { isApiError } from "../app/api";

function getJournalYearRange(results: SearchDocument[]): string | null {
  const years = results
    .map((result) => result.date?.match(/^(\d{4})(?:-\d{1,2}){0,2}$/)?.[1])
    .filter((year): year is string => year !== undefined)
    .map(Number)
    .filter((year) => year >= 1000 && year <= 9999);

  if (years.length === 0) {
    return null;
  }

  const firstYear = Math.min(...years);
  const lastYear = Math.max(...years);
  return firstYear === lastYear ? String(firstYear) : `${firstYear}–${lastYear}`;
}

function renderSummaryText(
  text: string,
  onCitationClick: (rank: number) => void,
): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*|\*[^*]+\*|\[\d+(?:\s*,\s*\d+)*\])/)
    .map((part, index) => {
      if (/^\*\*[^*]+\*\*$/.test(part)) {
        return <strong key={index}>{part.slice(2, -2)}</strong>;
      }

      if (/^\*[^*]+\*$/.test(part)) {
        return <em key={index}>{part.slice(1, -1)}</em>;
      }

      const citation = /^\[(\d+(?:\s*,\s*\d+)*)\]$/.exec(part);
      if (citation) {
        const ranks = citation[1].split(",").map((rank) => Number(rank.trim()));
        return (
          <Fragment key={index}>
            {ranks.map((rank, rankIndex) => (
              <Fragment key={rank}>
                {rankIndex > 0 && " "}
                <button
                  type="button"
                  className="academia-ai-citation"
                  onClick={() => onCitationClick(rank)}
                  aria-label={`Buka dokumen ${rank}`}
                >
                  [{rank}]
                </button>
              </Fragment>
            ))}
          </Fragment>
        );
      }

      return <Fragment key={index}>{part}</Fragment>;
    });
}

function scrollToDocument(rank: number) {
  const target = document.getElementById(`document-${rank}`);
  target?.scrollIntoView({ behavior: "smooth", block: "center" });
  target?.focus({ preventScroll: true });
}

function parseThreshold(raw: string | null): number {
  if (raw === null) return config.defaultThreshold;
  const value = Number(raw);
  if (!Number.isFinite(value)) return config.defaultThreshold;
  return Math.min(0.9, Math.max(0.1, value));
}

function parsePage(raw: string | null): number {
  if (raw === null) return 1;
  const value = Number(raw);
  return Number.isInteger(value) && value >= 1 ? value : 1;
}

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  // URL is the single source of truth for search state.
  const query = searchParams.get("q") ?? "";
  const threshold = parseThreshold(searchParams.get("threshold"));
  const page = parsePage(searchParams.get("page"));

  const [optionsOpen, setOptionsOpen] = useState(false);
  const [pendingCitationRank, setPendingCitationRank] = useState<number | null>(null);

  const { state, refetch } = useSearchDocuments(query, threshold);
  const loading = state.status === "loading";
  const apiError = state.status === "error" ? state.error : null;
  const error = apiError?.message ?? null;
  const response = state.status === "success" ? state.data : null;
  const results = useMemo(() => response?.documents ?? [], [response]);
  const resultsPerPage = config.resultsPerPage;
  const totalPages = Math.max(1, Math.ceil(results.length / resultsPerPage));
  const currentPage = Math.min(page, totalPages);
  const pageStart = (currentPage - 1) * resultsPerPage;
  const paginatedResults = results.slice(pageStart, pageStart + resultsPerPage);
  const journalYearRange = getJournalYearRange(results.slice(0, 5));

  const summarySections = response?.summary
    ?.split(/\n{2,}/)
    .map((section) => section.trim())
    .filter(Boolean) ?? [];

  useEffect(() => {
    if (pendingCitationRank === null) return;
    const rank = pendingCitationRank;
    const frame = requestAnimationFrame(() => {
      scrollToDocument(rank);
      setPendingCitationRank(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [pendingCitationRank, currentPage, results]);

  useEffect(() => {
    if (!optionsOpen) return;

    function handlePointerDown(event: PointerEvent) {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (target.closest("[data-options-root]")) return;
      setOptionsOpen(false);
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOptionsOpen(false);
    }

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [optionsOpen]);

  function updateSearchParams(next: {
    q?: string;
    threshold?: number;
    page?: number;
  }) {
    const params = new URLSearchParams(searchParams);
    if (next.q !== undefined) {
      if (next.q) params.set("q", next.q);
      else params.delete("q");
    }
    if (next.threshold !== undefined) params.set("threshold", String(next.threshold));
    if (next.page !== undefined) params.set("page", String(next.page));
    setSearchParams(params, { replace: false });
  }

  function handleCitationClick(rank: number) {
    const targetPage = Math.ceil(rank / resultsPerPage);
    if (targetPage === currentPage) {
      scrollToDocument(rank);
      return;
    }
    setPendingCitationRank(rank);
    updateSearchParams({ page: targetPage });
  }

  function handleSearch(value: string) {
    const trimmed = value.trim();
    if (!trimmed) return;
    const params = new URLSearchParams();
    params.set("q", trimmed);
    params.set("threshold", String(threshold));
    params.set("page", "1");
    setSearchParams(params);
  }

  function handleClearSearch() {
    setSearchParams({});
  }

  function handleRelevanceChange(value: number) {
    updateSearchParams({ threshold: value, page: 1 });
    setOptionsOpen(false);
  }

  const retryAfterSeconds = apiError && isApiError(apiError)
    ? apiError.retryAfterSeconds
    : undefined;

  return (
    <main className="academia-page flex min-h-screen flex-col">
      <header className="academia-header">
        <div className="mx-auto max-w-5xl px-4 py-5 sm:px-6">
          <a href="/" className="flex w-fit items-center gap-3">
            <div className="academia-brand-icon">
              <BookOpen className="h-5 w-5" />
            </div>
            <div className="text-left">
              <h1 className="academia-brand-title text-lg font-bold">AISEn</h1>
              <p className="academia-brand-subtitle text-xs">
                Artificial Intelligence Search Engine
              </p>
            </div>
          </a>
        </div>
      </header>

      <section className="academia-search-section">
        <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
          <div className="mb-5 flex items-start justify-between gap-4">
            <div className="min-w-0">
              <h2 className="academia-section-title text-xl font-semibold">
                Temukan Penelitian
              </h2>
              <p className="academia-section-description mt-1 text-sm">
                Cari publikasi akademik menggunakan fitur pencarian
                berbasis kecerdasan buatan.
              </p>
            </div>

            <div className="relative shrink-0" data-options-root>
              <button
                type="button"
                onClick={() => setOptionsOpen((previous) => !previous)}
                aria-label="Pengaturan pencarian"
                aria-expanded={optionsOpen}
                aria-controls="search-options"
                className={`academia-options-button ${optionsOpen ? "is-active" : ""}`}
              >
                <Settings
                  className={`h-5 w-5 transition-transform duration-300 ${optionsOpen ? "rotate-90" : ""}`}
                />
                <span className="hidden sm:inline">Options</span>
                <ChevronDown
                  className={`h-4 w-4 transition-transform duration-300 ${optionsOpen ? "rotate-180" : ""}`}
                />
              </button>

              {optionsOpen && (
                <div id="search-options" className="academia-options-dropdown">
                  <div className="mb-4 flex items-center justify-between">
                    <h3>Preferensi Pencarian</h3>
                    <button
                      type="button"
                      onClick={() => setOptionsOpen(false)}
                      aria-label="Tutup pengaturan"
                      className="academia-options-close"
                    >
                      A-
                    </button>
                  </div>

                  <p className="mb-3 text-sm font-semibold text-[#243746]">
                    Relevansi data
                  </p>
                  <div className="academia-relevance-options" role="group" aria-label="Relevansi data">
                    <button
                      type="button"
                      onClick={() => handleRelevanceChange(config.relevancePresets.low)}
                      aria-pressed={threshold === config.relevancePresets.low}
                      className={threshold === config.relevancePresets.low ? "is-active" : ""}
                    >
                      Lemah
                    </button>
                    <button
                      type="button"
                      onClick={() => handleRelevanceChange(config.relevancePresets.medium)}
                      aria-pressed={threshold === config.relevancePresets.medium}
                      className={threshold === config.relevancePresets.medium ? "is-active" : ""}
                    >
                      Sedang
                    </button>
                    <button
                      type="button"
                      onClick={() => handleRelevanceChange(config.relevancePresets.high)}
                      aria-pressed={threshold === config.relevancePresets.high}
                      className={threshold === config.relevancePresets.high ? "is-active" : ""}
                    >
                      Tinggi
                    </button>
                  </div>
                  <p className="mt-3 text-xs text-[#5e6058]">
                    Ambang kemiripan minimum saat ini: {threshold.toFixed(2)}.
                  </p>
                </div>
              )}
            </div>
          </div>

          <SearchBar key={query} initialValue={query} onSubmit={handleSearch} onClear={handleClearSearch} />

          {response?.status === "full" && response.summary && (
            <section className="academia-ai-summary mt-6 -mb-8" aria-labelledby="ai-summary-title">
              <div className="academia-ai-summary-header">
                <div className="academia-ai-icon">
                  <BookOpen className="h-5 w-5" />
                </div>
                <div className="min-w-0">
                  <p className="academia-ai-eyebrow">AI overview</p>
                  <h3 id="ai-summary-title">Ringkasan penelitian</h3>
                  <p>
                    Berdasarkan {Math.min(results.length, 5)} jurnal paling relevan
                    {journalYearRange ? ` · ${journalYearRange}` : ""}
                  </p>
                </div>
              </div>
              <div className="academia-ai-summary-content">
                {summarySections.map((section, index) => (
                  <p key={`${index}-${section.slice(0, 24)}`}>
                    {renderSummaryText(section, handleCitationClick)}
                  </p>
                ))}
              </div>
              <div className="academia-ai-footer">
                <span className="academia-ai-source-dot" aria-hidden="true" />
                Referensi [n] merujuk ke nomor dokumen pada hasil pencarian.
              </div>
            </section>
          )}

          {response?.status === "list_only" && response.summaryError && (
            <div className="academia-ai-notice mt-6" role="status">
              Ringkasan AI belum tersedia: {response.summaryError}
            </div>
          )}
        </div>
      </section>

      <section className="academia-results mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6">
        {!query ? (
          <div className="py-20 text-center">
            <Search className="mx-auto h-10 w-10 text-slate-300" />
            <h2 className="mt-5 text-lg font-semibold text-slate-900">Mulai pencarian</h2>
            <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
              Masukkan topik, permasalahan, atau konsep penelitian yang ingin kamu temukan.
            </p>
          </div>
        ) : (
          <>
            <div className="mb-6">
              <p className="text-sm text-slate-500">Hasil pencarian untuk</p>
              <h2 className="mt-1 text-xl font-semibold text-slate-900 wrap-anywhere">
                "{query}"
              </h2>
              <p className="mt-2 text-sm text-slate-500" aria-live="polite">
                {loading
                  ? "Mencari dokumen..."
                  : error
                    ? "Pencarian gagal"
                    : response
                      ? `${response.status === "no_results" ? 0 : response.page.total >= 100 ? "100+" : response.page.total} dokumen ditemukan`
                      : null}
              </p>
            </div>

            {loading && (
              <div className="flex flex-col items-center py-16">
                <LoaderCircle className="h-8 w-8 animate-spin text-blue-700" />
                <p className="mt-4 text-sm text-slate-500">
                  Sedang mencari dokumen yang relevan...
                </p>
              </div>
            )}

            {!loading && error && (
              <div className="rounded-xl border border-red-200 bg-red-50 p-5" role="alert">
                <div className="flex items-center gap-2 text-red-700">
                  <AlertCircle className="h-5 w-5" />
                  <h3 className="font-semibold">Pencarian gagal</h3>
                </div>
                <p className="mt-2 text-sm text-red-600">{error}</p>
                {retryAfterSeconds !== undefined && (
                  <p className="mt-1 text-sm text-red-600">
                    Coba lagi dalam {retryAfterSeconds} detik.
                  </p>
                )}
                <button
                  type="button"
                  onClick={refetch}
                  className="mt-4 rounded-lg border border-red-300 px-3 py-2 text-sm font-medium text-red-700 hover:bg-red-100"
                >
                  Coba lagi
                </button>
              </div>
            )}

            {!loading && !error && results.length === 0 && (
              <div className="rounded-xl border border-slate-200 bg-white py-16 text-center">
                <Search className="mx-auto h-8 w-8 text-slate-300" />
                <h3 className="mt-4 font-semibold text-slate-800">
                  Tidak ada dokumen ditemukan
                </h3>
                {response?.guidance?.length ? (
                  <ul className="mx-auto mt-2 max-w-lg space-y-1 text-sm text-slate-500">
                    {response.guidance.map((line, index) => (
                      <li key={`${index}-${line.slice(0, 24)}`}>{line}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-sm text-slate-500">
                    Coba gunakan kata kunci atau deskripsi yang berbeda.
                  </p>
                )}
                {response?.bestScore !== null && response?.bestScore !== undefined && (
                  <p className="mt-3 text-sm text-slate-500">
                    Kemiripan tertinggi: {response.bestScore.toFixed(2)}.
                  </p>
                )}
              </div>
            )}

            {!loading && !error && results.length > 0 && (
              <>
                <SearchResults results={paginatedResults} />

                {totalPages > 1 && (
                  <nav className="academia-pagination mt-8" aria-label="Halaman hasil pencarian">
                    <p className="academia-pagination-summary">
                      Menampilkan {pageStart + 1}–{Math.min(pageStart + resultsPerPage, results.length)} dari{" "}
                      {results.length >= 100 ? "100+" : results.length} dokumen
                    </p>
                    <div className="academia-pagination-controls">
                      <button
                        type="button"
                        onClick={() => updateSearchParams({ page: currentPage - 1 })}
                        disabled={currentPage === 1}
                        aria-label="Halaman sebelumnya"
                      >
                        <ChevronLeft className="h-4 w-4" />
                        <span>Sebelumnya</span>
                      </button>
                      <span className="academia-pagination-page" aria-current="page">
                        {currentPage} / {totalPages}
                      </span>
                      <button
                        type="button"
                        onClick={() => updateSearchParams({ page: currentPage + 1 })}
                        disabled={currentPage === totalPages}
                        aria-label="Halaman berikutnya"
                      >
                        <span>Berikutnya</span>
                        <ChevronRight className="h-4 w-4" />
                      </button>
                    </div>
                  </nav>
                )}
              </>
            )}
          </>
        )}
      </section>
    </main>
  );
}
