"""Búsqueda de obras descargables y URLs firmadas de GCS, compartidas por el Kobo y la API."""
import re
import unicodedata
from datetime import timedelta
from typing import Any

from app.bigquery.catalogo import agrupar_por_obra, get_by_id, listar_catalogo, ordenar_grupos
from app.config import get_settings
from app.gcs.storage import get_storage_client
from app.text_utils import fold

# Orden = prioridad del formato dentro de cada obra (EPUB primero).
CONTENT_TYPES = {
    ".epub": "application/epub+zip",
    ".kepub": "application/epub+zip",
    ".pdf": "application/pdf",
    ".cbz": "application/vnd.comicbook+zip",
    ".cbr": "application/vnd.comicbook-rar",
    ".mobi": "application/x-mobipocket-ebook",
    ".txt": "text/plain",
    ".rtf": "application/rtf",
}
_FORMAT_RANK = {ext.lstrip("."): i for i, ext in enumerate(CONTENT_TYPES)}


def extension(libro: dict) -> str:
    return (libro.get("extension") or "").lower()


def blob_path(uri_gcs: str) -> str:
    return uri_gcs.replace(f"gs://{get_settings().gcs_bucket}/", "", 1)


def ascii_filename(libro: dict) -> str:
    """Nombre ASCII puro: el navegador del Kobo es viejo y no confiamos en filename*=UTF-8."""
    base = f"{libro.get('nuevo_titulo') or 'libro'} - {libro.get('autor') or ''}".strip(" -")
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9 .,()'_-]+", "", base)
    base = re.sub(r"\s+", " ", base).strip(" .") or "libro"
    return base[:120] + extension(libro)


def content_disposition(libro: dict) -> str:
    return f'attachment; filename="{ascii_filename(libro)}"'


def buscar_obras(q: str, categoria: str = "") -> list[dict[str, Any]]:
    """Obras con al menos un formato descargable, más recientes primero (igual que "Recientes" en la web)."""
    rows = listar_catalogo(incluir_privados=True)
    rows = [r for r in rows if r.get("uri_gcs") and extension(r) in CONTENT_TYPES]
    if categoria:
        rows = [r for r in rows if fold(r.get("categoria")) == fold(categoria)]
    if q:
        # Sin acentos ni mayúsculas: escribir "á" en el teclado del Kobo es lento.
        needle = fold(q)
        rows = [r for r in rows if needle in fold(r.get("nuevo_titulo")) or needle in fold(r.get("autor"))]
    grupos = ordenar_grupos(agrupar_por_obra(rows), "fecha")
    for g in grupos:
        g["formatos"].sort(key=lambda f: _FORMAT_RANK.get(f["extension"].lower(), 99))
    return grupos


def libro_descargable(book_id: str) -> dict | None:
    libro = get_by_id(book_id, incluir_privados=True)
    if libro is None or not libro.get("uri_gcs") or extension(libro) not in CONTENT_TYPES:
        return None
    return libro


def url_firmada(libro: dict, minutos: int) -> str:
    """URL firmada V4 de GCS que descarga el libro con nombre ASCII y tipo forzados."""
    blob = get_storage_client().bucket(get_settings().gcs_bucket).blob(blob_path(libro["uri_gcs"]))
    return blob.generate_signed_url(
        version="v4",
        expiration=timedelta(minutes=minutos),
        method="GET",
        response_disposition=content_disposition(libro),
        response_type=CONTENT_TYPES[extension(libro)],
    )
