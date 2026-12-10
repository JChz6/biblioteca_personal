import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

API_TOKEN = 'b' * 64
os.environ.update(OWNER_EMAIL='owner@example.test', GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
    SESSION_SECRET_KEY='test-secret-not-for-production', API_TOKEN=API_TOKEN)

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import get_settings
from app.routers import api

# Solo el router: importar app.main fijaría DATABASE_URL/PENDING_DIR para los demás tests.
app = FastAPI()
app.include_router(api.router)


def row(id, titulo, ext='.epub', categoria='Arte'):
    return {'id': id, 'nuevo_titulo': titulo, 'autor': 'Autor', 'extension': ext, 'privado': False, 'categoria': categoria,
            'uri_gcs': f'gs://biblioteca_personal/x/{id}{ext}', 'fecha_modificacion': datetime(2025, 1, 1)}


class ApiTests(unittest.TestCase):
    def setUp(self):
        get_settings.cache_clear()
        self.rows = [row(f'b{i:02}', f'Libro {i:02}') for i in range(30)] + [row('b00pdf', 'Libro 00', '.pdf')]
        patch('app.bigquery.catalogo.get_catalogo', side_effect=lambda: self.rows).start()
        client = MagicMock()
        self.blob = client.bucket.return_value.blob.return_value
        self.blob.generate_signed_url.return_value = 'https://storage.googleapis.com/x?sig'
        patch('app.descargas.get_storage_client', return_value=client).start()
        self.addCleanup(patch.stopall)
        self.c = TestClient(app, raise_server_exceptions=False)
        self.auth = {'Authorization': f'Bearer {API_TOKEN}'}

    def test_401_without_or_with_wrong_token(self):
        for headers in ({}, {'Authorization': 'Bearer nope'}, {'Authorization': API_TOKEN}):
            self.assertEqual(self.c.get('/api/libros', headers=headers).status_code, 401)
            self.assertEqual(self.c.get('/api/libros/b01', headers=headers).status_code, 401)

    def test_empty_api_token_turns_api_off(self):
        with patch.dict(os.environ, API_TOKEN=''):
            get_settings.cache_clear()
            self.assertEqual(self.c.get('/api/libros', headers={'Authorization': 'Bearer '}).status_code, 401)

    def test_404_through_cloudflare_tunnel_even_with_valid_token(self):
        headers = {**self.auth, 'Cf-Connecting-Ip': '203.0.113.9'}
        self.assertEqual(self.c.get('/api/libros', headers=headers).status_code, 404)
        self.assertEqual(self.c.get('/api/libros/b01', headers=headers).status_code, 404)

    def test_search_capped_at_20_and_groups_formats(self):
        r = self.c.get('/api/libros', headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 20)
        r = self.c.get('/api/libros?q=libro 00', headers=self.auth)
        self.assertEqual(r.json(), [{'titulo': 'Libro 00', 'autor': 'Autor', 'formatos': {'epub': 'b00', 'pdf': 'b00pdf'}}])

    def test_category_filter_raises_cap_to_300(self):
        self.rows += [row(f'p{i:03}', f'Psico {i:03}', categoria='Psicología') for i in range(301)]
        libros = self.c.get('/api/libros?categoria=psicologia', headers=self.auth).json()
        self.assertEqual(len(libros), 300)
        self.assertTrue(all(l['titulo'].startswith('Psico') for l in libros))

    def test_detail_with_signed_url_and_404(self):
        r = self.c.get('/api/libros/b01', headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['url'], 'https://storage.googleapis.com/x?sig')
        self.assertEqual(self.blob.generate_signed_url.call_args.kwargs['expiration'], timedelta(hours=1))
        self.assertEqual(self.c.get('/api/libros/nope', headers=self.auth).status_code, 404)


if __name__ == '__main__':
    unittest.main()
