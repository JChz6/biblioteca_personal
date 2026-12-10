"""API JSON de solo lectura para Sofi (asistente en Telegram). Auth: Authorization: Bearer <API_TOKEN>."""
import hmac
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import get_settings
from app.descargas import buscar_obras, extension, libro_descargable, url_firmada

MAX_RESULTADOS = 20
MAX_POR_CATEGORIA = 300  # una estantería entera, para que Sofi razone por tema


def require_token(request: Request) -> None:
    # Solo para la red Docker interna: lo que entra por el túnel de Cloudflare trae esta cabecera.
    if "cf-connecting-ip" in request.headers:
        raise HTTPException(404, "Not Found")
    expected = get_settings().api_token.encode()
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    # Sin API_TOKEN la API está apagada: compare_digest(b"", b"") daría True.
    if not expected or scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected):
        raise HTTPException(401, "No autorizado", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])


@router.get("/categorias")
def categorias() -> dict[str, int]:
    """Obras descargables por categoría, de más a menos."""
    return dict(Counter(g["categoria"] for g in buscar_obras("") if g.get("categoria")).most_common())


@router.get("/libros")
def buscar(q: str = "", categoria: str = "") -> list[dict]:
    limite = MAX_POR_CATEGORIA if categoria else MAX_RESULTADOS
    return [
        {"titulo": g.get("nuevo_titulo"), "autor": g.get("autor"),
         "formatos": {f["extension"].lower(): f["id"] for f in g["formatos"]}}
        for g in buscar_obras(q.strip()[:100], categoria.strip())[:limite]
    ]


@router.get("/libros/{book_id}")
def ficha(book_id: str) -> dict:
    libro = libro_descargable(book_id)
    if libro is None:
        raise HTTPException(404, "Libro no encontrado")
    return {
        "id": libro["id"], "titulo": libro.get("nuevo_titulo"), "autor": libro.get("autor"),
        "categoria": libro.get("categoria"), "formato": extension(libro).lstrip("."),
        "url": url_firmada(libro, 60),
    }
