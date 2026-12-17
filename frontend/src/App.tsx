import { BrowserRouter, Route, Routes } from "react-router";
import SearchPage from "./pages/SearchPage";
import { useApiStatus } from "./app/useApiStatus";
import "./App.css";

function ApiStatusBanner() {
  const { status, detail } = useApiStatus();

  if (status === "ok" || status === "checking") {
    return null;
  }

  const title =
    status === "not_ready" ? "API belum siap." : "API tidak terjangkau.";
  const description =
    status === "not_ready"
      ? "Layanan aktif, tetapi indeks pencarian belum siap. Coba lagi setelah ingest/index selesai."
      : "Pencarian tidak akan berfungsi sampai layanan tersedia kembali. Halaman ini mencoba lagi secara otomatis setiap 30 detik.";

  return (
    <div className="app-banner" role="alert">
      <span className="app-banner-title">{title}</span>
      <span>{description}</span>
      {detail && <span className="app-banner-detail">{detail}</span>}
    </div>
  );
}

function App() {
  return (
    <>
      <ApiStatusBanner />
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/search" element={<SearchPage />} />
        </Routes>
      </BrowserRouter>
    </>
  );
}

export default App;
