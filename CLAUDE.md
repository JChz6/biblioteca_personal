# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Menos es más

Regla general de todos los desarrollos: lo mínimo indispensable para que funcione con calidad.
- Nada de código, opciones ni scripts "por si acaso". Lo que ya no se usa se borra (git lo guarda); los scripts de un solo uso, tras ejecutarse.
- Tests solo donde un fallo costaría caro (en esta app: acceso no autorizado, token/OAuth/CSRF, subidas maliciosas, pérdida de libros o del catálogo). Un test por comportamiento, sin variantes del mismo caso.
- Ante dos soluciones que funcionan, la más corta.

## Qué es

App FastAPI (una sola imagen Docker) para la biblioteca personal de ebooks. El catálogo vive en BigQuery (una fila por archivo, clave `id`), los archivos en GCS, y usuarios y subidas pendientes en SQLite. El README explica la configuración (`.env`), la seguridad y el despliegue.

```bash
./venv/bin/uvicorn app.main:app --reload --port 8010   # app web
./venv/bin/python -m unittest discover -s tests          # tests (simulan BigQuery y GCS)
```

## Mapa

- `app/main.py`: la app web, con login de Google, catálogo, subidas, panel del dueño y la API.
- `app/kobo/main.py`: el servicio del Kobo, en el contenedor `kobo` con otro entrypoint de la misma imagen. HTML sin JS y token en la ruta.
- `app/routers/api.py`: API JSON de solo lectura para Sofi, con `Authorization: Bearer <API_TOKEN>`. Solo se puede usar desde la red Docker `ai_brain`: lo que trae `Cf-Connecting-Ip` recibe 404.
- `app/descargas.py`: búsqueda de obras descargables y URLs firmadas de GCS, compartidas por el Kobo y la API.
- `app/bigquery/catalogo.py`: el catálogo con caché en memoria (`get_catalogo`) y la agrupación por obra (mismo título y autor, varios formatos). Publicar un libro hace un upsert: carga a una tabla temporal, `MERGE` por `id` y borra la temporal.
- `app/security.py`: CSRF por `Origin`, autorización y límites de cuerpo antes de parsear formularios.
- `app/services/approval.py`: publica en GCS y BigQuery las subidas aprobadas.

## Despliegue

Lo hace la sesión de Claude de ai_brain en serverus (`docker compose`): aquí solo se implementa, se prueba y se hace push.
