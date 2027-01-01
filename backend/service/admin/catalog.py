"""Single source of truth for admin setting guidance and destructive actions.

The dashboard renders this catalog directly: every entry states what the
setting does (`description`), what changes when it is edited (`effect`), and
which of the four risk levels applies (`risk`). No guidance prose is duplicated
in the frontend.

`risk` is also the apply mode enforced by `PUT /api/v1/admin/settings`:
`safe_live` writes an override and applies it immediately; the other levels
write an override that takes effect only after a restart, an index rebuild, or
an explicit destructive job.
"""

from __future__ import annotations

from dataclasses import dataclass

RISK_LEVELS: dict[str, str] = {
    "safe_live": "Aman langsung",
    "restart_required": "Butuh restart",
    "rebuild_index": "Butuh rebuild index",
    "destructive": "Berat / merusak",
}


@dataclass(frozen=True)
class SettingSpec:
    key: str
    label: str
    description: str
    effect: str
    risk: str
    type: str  # int | float | bool | str | csv | choice | secret
    field: str | None = None  # field on common.config.Settings, if any
    choices: tuple[str, ...] = ()
    min: float | None = None
    max: float | None = None
    secret: bool = False

    def to_dict(self) -> dict:
        payload = {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "effect": self.effect,
            "risk": self.risk,
            "risk_label": RISK_LEVELS[self.risk],
            "type": "secret" if self.secret else self.type,
            "choices": list(self.choices),
            "min": self.min,
            "max": self.max,
            "secret": self.secret,
            "runtime": self.field is not None,
        }
        return payload


@dataclass(frozen=True)
class ActionSpec:
    key: str
    label: str
    description: str
    effect: str
    risk: str = "destructive"
    confirm_phrase: str = ""
    command: str = ""

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "effect": self.effect,
            "risk": self.risk,
            "risk_label": RISK_LEVELS[self.risk],
            "confirm_phrase": self.confirm_phrase,
            "command": self.command,
        }


SETTINGS_CATALOG: tuple[SettingSpec, ...] = (
    # --- Aman langsung ---------------------------------------------------
    SettingSpec(
        key="THRESHOLD_DEFAULT",
        label="Ambang kesamaan bawaan",
        description="Nilai kesamaan minimum yang dipakai saat pengguna tidak memilih ambang sendiri.",
        effect="Pencarian langsung jadi lebih ketat atau lebih longgar pada permintaan berikutnya; tidak mengubah dataindeks.",
        risk="safe_live",
        type="float",
        field="threshold_default",
        min=0.1,
        max=0.9,
    ),
    SettingSpec(
        key="THRESHOLD_MIN",
        label="Batas bawah ambang",
        description="Ambang kesamaan paling rendah yang boleh diminta pengguna lewat filter[threshold].",
        effect="Batas validasi berubah seketika; permintaan di bawah batas baru ditolak dengan 422.",
        risk="safe_live",
        type="float",
        field="threshold_min",
        min=0.0,
        max=0.9,
    ),
    SettingSpec(
        key="THRESHOLD_MAX",
        label="Batas atas ambang",
        description="Ambang kesamaan paling tinggi yang boleh diminta pengguna lewat filter[threshold].",
        effect="Batas validasi berubah seketika; permintaan di atas batas baru ditolak dengan 422.",
        risk="safe_live",
        type="float",
        field="threshold_max",
        min=0.1,
        max=1.0,
    ),
    SettingSpec(
        key="RATE_LIMIT_PER_MINUTE",
        label="Batas permintaan pencarian / menit",
        description="Jumlah maksimal permintaan GET /api/v1/journals per alamat IP dalam satu menit.",
        effect="Mulai berlaku seketika untuk permintaan baru; 0 mematikan pembatasan.",
        risk="safe_live",
        type="int",
        field="rate_limit_per_minute",
        min=0,
    ),
    SettingSpec(
        key="RATE_LIMIT_LLM_PER_MINUTE",
        label="Batas ringkasan LLM / menit",
        description="Jumlah maksimal pemanggilan Gemini per alamat IP dalam satu menit, terpisah dari batas pencarian.",
        effect="Mulai berlaku seketika; batas terlampaui membuat respons jatuh ke list_only, bukan error.",
        risk="safe_live",
        type="int",
        field="rate_limit_llm_per_minute",
        min=0,
    ),
    SettingSpec(
        key="SEARCH_N_RESULTS",
        label="Jumlah kandidat hasil",
        description="Jumlah kandidat teratas yang diambil dari ChromaDB sebelum difilter dan dipaginasi.",
        effect="Berlaku seketika; nilai lebih tinggi menambah beban query dan batas page[size].",
        risk="safe_live",
        type="int",
        field="n_results",
        min=1,
        max=100,
    ),
    SettingSpec(
        key="SUMMARY_TOP_K",
        label="Jumlah jurnal untuk ringkasan",
        description="Berapa hasil teratas yang dikirim ke Gemini saat menyusun ringkasan.",
        effect="Berlaku seketika; harus lebih kecil atau sama dengan SEARCH_N_RESULTS.",
        risk="safe_live",
        type="int",
        field="summary_top_k",
        min=1,
        max=100,
    ),
    SettingSpec(
        key="SUMMARY_ENABLED",
        label="Ringkasan AI aktif",
        description="Sakelar utama untuk menyalakan atau mematikan ringkasan Gemini pada hasil pencarian.",
        effect="Berlaku seketika; saat dimatikan, semua pencarian mengembalikan daftar jurnal saja tanpa memanggil LLM.",
        risk="safe_live",
        type="bool",
        field="summary_enabled",
    ),
    SettingSpec(
        key="LLM_TIMEOUT_SECONDS",
        label="Batas waktu Gemini (detik)",
        description="Waktu tunggu maksimal sebelum API berhenti menunggu Gemini dan memakai respons list_only.",
        effect="Berlaku seketika pada panggilan berikutnya; nilai terlalu kecil memicu fallback lebih sering.",
        risk="safe_live",
        type="float",
        field="llm_timeout_seconds",
        min=1.0,
        max=120.0,
    ),
    # --- Butuh restart ---------------------------------------------------
    SettingSpec(
        key="EMBED_DEVICE",
        label="Perangkat model embedding",
        description="Menentukan apakah model embedding dijalankan di CPU, CUDA/GPU, atau otomatis.",
        effect="Membutuhkan restart API; perangkat baru dipakai saat model dimuat ulang. Salah pilih dapat membuat startup gagal.",
        risk="restart_required",
        type="choice",
        field="embed_device",
        choices=("auto", "cpu", "cuda"),
    ),
    SettingSpec(
        key="GEMINI_API_KEY",
        label="Kunci API Gemini",
        description="Kredensial untuk memanggil layanan ringkasan Gemini.",
        effect="Membutuhkan restart API; kunci tidak pernah ditampilkan, hanya status terisi/belum terisi.",
        risk="restart_required",
        type="secret",
        secret=True,
    ),
    SettingSpec(
        key="GEMINI_MODEL",
        label="Model Gemini",
        description="Nama model Gemini yang dipakai untuk ringkasan hasil pencarian.",
        effect="Membutuhkan restart API; model yang tidak tersedia membuat ringkasan jatuh ke list_only.",
        risk="restart_required",
        type="str",
    ),
    SettingSpec(
        key="CORS_ALLOW_ORIGINS",
        label="Asal CORS yang diizinkan",
        description="Daftar origin (dipisah koma) yang boleh mengakses API dari browser, termasuk dashboard admin.",
        effect="Membutuhkan restart API; daftar kosong memblokir akses lintas origin dan wildcard tidak dapat memakai cookie admin.",
        risk="restart_required",
        type="csv",
        field="cors_allow_origins",
    ),
    SettingSpec(
        key="LOG_LEVEL",
        label="Tingkat log",
        description="Tingkat minimum pesan log yang ditulis oleh API dan ingestion.",
        effect="Membutuhkan restart API; DEBUG menambah volume log secara besar-besaran.",
        risk="restart_required",
        type="choice",
        field="log_level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
    ),
    SettingSpec(
        key="LOG_FORMAT",
        label="Format log",
        description="Format baris log: text untuk dibaca manusia atau json untuk dikumpulkan.",
        effect="Membutuhkan restart API; mengubah format tidak mengubah isi event.",
        risk="restart_required",
        type="choice",
        field="log_format",
        choices=("text", "json"),
    ),
    SettingSpec(
        key="LOG_FILE",
        label="File log",
        description="Path tambahan untuk menulis log ke file; kosong berarti hanya ke stdout.",
        effect="Membutuhkan restart API; path yang tidak dapat ditulis hanya memicu peringatan dan logging tetap jalan.",
        risk="restart_required",
        type="str",
        field="log_file",
    ),
    SettingSpec(
        key="TZ",
        label="Zona waktu",
        description="Zona IANA (mis. Asia/Jakarta) untuk cap waktu log dan jadwal Ofelia.",
        effect="Membutuhkan restart API; zona tidak valid membuat startup gagal.",
        risk="restart_required",
        type="str",
        field="timezone",
    ),
    SettingSpec(
        key="CUDA_TAG",
        label="Tag CUDA image Docker",
        description="Tag image torch/CUDA yang dipakai saat membangun image ingestion GPU.",
        effect="Berlaku saat rebuild image Docker, bukan saat API berjalan; salah tag membuat image tidak punya driver yang cocok.",
        risk="restart_required",
        type="str",
    ),
    SettingSpec(
        key="ALERT_WEBHOOK_URL",
        label="URL webhook alert",
        description="Tujuan webhook untuk notifikasi perubahan status /ready dari layanan watch.",
        effect="Membutuhkan restart watch; URL tidak pernah ditampilkan, hanya status terisi/belum terisi.",
        risk="restart_required",
        type="secret",
        secret=True,
    ),
    # --- Butuh rebuild index --------------------------------------------
    SettingSpec(
        key="EMBEDDING_MODEL",
        label="Model embedding",
        description="Model sentence-transformers yang dipakai untuk membuat vektor dokumen dan query.",
        effect="Membutuhkan rebuild index penuh; model baru tidak cocok dengan vektor lama hingga ingest ulang dijalankan.",
        risk="rebuild_index",
        type="str",
        field="model_name",
    ),
    SettingSpec(
        key="EMBED_DTYPE",
        label="Tipe presisi bobot",
        description="Presisi bobot model saat embedding: auto, float32, float16, atau bfloat16.",
        effect="Membutuhkan rebuild index penuh; metadata vektor lama mencatat dtype sebelumnya dan /ready akan menandai ketidakcocokan.",
        risk="rebuild_index",
        type="choice",
        field="embed_dtype",
        choices=("auto", "float32", "float16", "bfloat16"),
    ),
    SettingSpec(
        key="EMBED_MAX_SEQ_LENGTH",
        label="Jendela token maksimum",
        description="Batas panjang token teks yang diembed; 0 memakai batas bawaan model.",
        effect="Membutuhkan rebuild index penuh; mengubah jendela membuat panjang vektor tak lagi sejajar dengan indeks lama.",
        risk="rebuild_index",
        type="int",
        field="embed_max_seq_length",
        min=0,
    ),
)

ACTIONS_CATALOG: tuple[ActionSpec, ...] = (
    ActionSpec(
        key="run_ingest",
        label="Jalankan ingest",
        description="Menjalankan pipeline ingestion (harvest, normalize, filter, embed) atau sinkronisasi inkremental OAI.",
        effect="Menulis ulang file state TEMP_DIR dan memperbarui koleksi ChromaDB; memblokir job berat lain sampai selesai.",
        confirm_phrase="JALANKAN INGEST",
        command="python -m ingestion --all",
    ),
    ActionSpec(
        key="rebuild_index",
        label="Rebuild index penuh",
        description="Membangun ulang seluruh koleksi vektor dari dokumen yang sudah dinormalisasi dengan konfigurasi model saat ini.",
        effect="Menghapus dan mengisi ulang koleksi ChromaDB; pencarian dapat menampilkan hasil tidak lengkap saat berjalan.",
        confirm_phrase="REBUILD INDEX",
        command="python -m ingestion --index --fresh",
    ),
    ActionSpec(
        key="delete_data",
        label="Hapus data",
        description="Menghapus direktori data vektor dan/atau state TEMP_DIR (file resume, history, lock).",
        effect="Destruktif dan tidak dapat dibatalkan: koleksi hilang sehingga API tidak siap melayani sampai ingest ulang selesai.",
        confirm_phrase="HAPUS DATA",
        command="",
    ),
)

SPEC_BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in SETTINGS_CATALOG}
ACTION_BY_KEY: dict[str, ActionSpec] = {action.key: action for action in ACTIONS_CATALOG}


def catalog_payload() -> dict:
    """The full guidance document served to the dashboard."""
    return {
        "risk_levels": RISK_LEVELS,
        "settings": [spec.to_dict() for spec in SETTINGS_CATALOG],
        "actions": [action.to_dict() for action in ACTIONS_CATALOG],
    }
