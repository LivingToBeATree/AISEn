import { useState } from "react";
import { Search, X } from "lucide-react";

interface SearchBarProps {
  initialValue: string;
  onSubmit: (value: string) => void;
  onClear: () => void;
  placeholder?: string;
}

export default function SearchBar({
  initialValue,
  onSubmit,
  onClear,
  placeholder = "Cari topik atau kata kunci penelitian...",
}: SearchBarProps) {
  const [value, setValue] = useState(initialValue);

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(value);
      }}
      className="academia-search"
    >
      <Search className="ml-3 h-5 w-5 shrink-0 text-[#5e6058]" />

      <input
        type="search"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder={placeholder}
        aria-label="Kata kunci pencarian"
      />

      {value && (
        <button
          type="button"
          onClick={() => {
            setValue("");
            onClear();
          }}
          aria-label="Hapus pencarian"
          className="rounded-lg p-2 text-[#5e6058] hover:bg-[#eeece4]"
        >
          <X className="h-4 w-4" />
        </button>
      )}

      <button type="submit">Cari</button>
    </form>
  );
}
