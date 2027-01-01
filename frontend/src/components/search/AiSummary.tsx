import { BookOpen, Copy, List } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import SummaryText from "@/components/search/SummaryText";
import type { CitationSource } from "@/components/search/SummaryText";
import { SUMMARY_SOURCE_LIMIT } from "@/config/search";
import { extractCitationRanks } from "@/utils/citations";
import { copyText, formatCitation } from "@/utils/format";

interface AiSummaryProps {
  summary: string;
  resultCount: number;
  yearRange: string | null;
  sources: CitationSource[];
  onCitationClick: (rank: number) => void;
}

/** The Gemini overview above the result list, with clickable citations. */
export default function AiSummary({
  summary,
  resultCount,
  yearRange,
  sources,
  onCitationClick,
}: AiSummaryProps) {
  const [copied, setCopied] = useState<"summary" | "citations" | null>(null);

  const sections = summary
    .split(/\n{2,}/)
    .map((section) => section.trim())
    .filter(Boolean);

  const sourceCount = Math.min(resultCount, SUMMARY_SOURCE_LIMIT);
  const rangeLabel = yearRange ? ` · ${yearRange}` : "";

  const citationLines = useMemo(() => {
    const lines: string[] = [];
    for (const rank of extractCitationRanks(summary)) {
      const source = sources.find((item) => item.rank === rank);
      if (!source) continue;
      const citation = formatCitation({
        authors: source.authors,
        title: source.title,
        date: source.date,
        url: source.url,
      });
      if (citation) lines.push(`[${rank}] ${citation}`);
    }
    return lines;
  }, [summary, sources]);

  useEffect(() => {
    if (copied === null) return;
    const timer = window.setTimeout(() => setCopied(null), 1800);
    return () => window.clearTimeout(timer);
  }, [copied]);

  async function handleCopy() {
    const ok = await copyText(summary);
    if (!ok) return;
    setCopied("summary");
  }

  async function handleCopyCitations() {
    if (citationLines.length === 0) return;
    const ok = await copyText(citationLines.join("\n"));
    if (!ok) return;
    setCopied("citations");
  }

  return (
    <section className="ai-summary" aria-labelledby="ai-summary-title">
      <div className="ai-summary-header">
        <div className="ai-summary-icon">
          <BookOpen />
        </div>

        <div className="ai-summary-heading">
          <p className="ai-summary-eyebrow">AI overview</p>
          <h3 id="ai-summary-title" className="ai-summary-title">
            Ringkasan penelitian
          </h3>
          <p className="ai-summary-subtitle">
            Berdasarkan {sourceCount} jurnal paling relevan{rangeLabel}
          </p>
        </div>

        <div className="ai-summary-actions">
          <button
            type="button"
            className="ai-summary-copy"
            onClick={() => void handleCopy()}
          >
            <Copy />
            {copied === "summary" ? "Tersalin" : "Salin ringkasan"}
          </button>

          <button
            type="button"
            className="ai-summary-copy"
            onClick={() => void handleCopyCitations()}
            disabled={citationLines.length === 0}
            title={
              citationLines.length === 0
                ? "Tidak ada sitasi pada ringkasan"
                : "Salin semua sitasi yang dirujuk ringkasan"
            }
          >
            <List />
            {copied === "citations" ? "Tersalin" : "Salin sitasi"}
          </button>
        </div>
      </div>

      <div className="ai-summary-content">
        {sections.map((section, index) => (
          <p key={`${index}-${section.slice(0, 24)}`}>
            <SummaryText
              text={section}
              sources={sources}
              onCitationClick={onCitationClick}
            />
          </p>
        ))}
      </div>

      <div className="ai-summary-footer">
        <span className="ai-summary-source-dot" aria-hidden="true" />
        Referensi [n] merujuk ke nomor dokumen pada hasil pencarian. Arahkan
        kursor ke [n] untuk melihat detailnya.
      </div>
    </section>
  );
}
