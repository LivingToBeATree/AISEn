import type { SearchDocument } from "../types/search";
import SearchResultCard from "./SearchResultCard";

interface SearchResultsProps {
  results: SearchDocument[];
}

export default function SearchResults({ results }: SearchResultsProps) {
  return (
    <div className="space-y-4">
      {results.map((result) => (
        <div key={result.id} id={`document-${result.rank}`} tabIndex={-1}>
          <SearchResultCard result={result} />
        </div>
      ))}
    </div>
  );
}
