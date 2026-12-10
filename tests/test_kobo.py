import logging
import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

_TMP = tempfile.TemporaryDirectory()
TOKEN = "a" * 64
os.environ.update(OWNER_EMAIL='owner@example.test', GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
    SESSION_SECRET_KEY='test-secret-not-for-production', BASE_URL='https://library.example.test',
    DATABASE_URL=f'sqlite:///{_TMP.name}/test.db', PENDING_DIR=f'{_TMP.name}/pending', KOBO_TOKEN=TOKEN)

from fastapi.testclient import TestClient

from app.kobo import main as kobo


def row(id, titulo, autor='Autor', ext='.epub', privado=False, fecha=datetime(2025, 1, 1)):
    return {'id': id, 'nuevo_titulo': titulo, 'autor': autor, 'extension': ext, 'privado': privado,
            'uri_gcs': f'gs://biblioteca_personal/x/{id}{ext}', 'fecha_modificacion': fecha}


ROWS = [
    row('pub1', 'Cien años: soledad', 'García Márquez', fecha=datetime(2024, 1, 1)),
    row('pub1pdf', 'Cien años: soledad', 'García Márquez', ext='.pdf', fecha=datetime(2024, 1, 1)),
    row('priv1', 'Secreto', 'X', privado=True, fecha=datetime(2026, 5, 1)),
    row('mobi1', 'Mobi', 'Y', ext='.mobi', fecha=datetime(2025, 6, 1)),
    row('fb21', 'Solo FB2', 'Z', ext='.fb2', fecha=datetime(2026, 9, 1)),
    row('nuevo', 'Árbol nuevo', 'W', fecha=datetime(2026, 10, 1)),
]


class KoboTests(unittest.TestCase):
    def setUp(self):
        kobo._failures.clear()
        kobo._sizes.clear()
        kobo.get_kobo_settings.cache_clear()
        self.rows = list(ROWS)
        patch('app.bigquery.catalogo.get_catalogo', side_effect=lambda: self.rows).start()
        patch('app.kobo.main.get_catalogo', side_effect=lambda: self.rows).start()
        self.blob = MagicMock()
        self.blob.generate_signed_url.return_value = 'https://storage.googleapis.com/x?X-Goog-Signature=abc'
        client = MagicMock()
        client.bucket.return_value.blob.return_value = self.blob
        client.list_blobs.return_value = [SimpleNamespace(name='x/pub1.epub', size=1_234_567),
                                          SimpleNamespace(name='x/pub1pdf.pdf', size=45_000)]
        patch('app.kobo.main.get_storage_client', return_value=client).start()
        patch('app.descargas.get_storage_client', return_value=client).start()
        self.addCleanup(patch.stopall)
        self.c = TestClient(kobo.app, raise_server_exceptions=False)

    def test_generic_404s(self):
        for path in ['/', f'/k/{TOKEN[:-1]}b/', f'/k/{TOKEN}', '/k/x/', '/login', '/subir', '/docs',
                     '/openapi.json', '/k/x/d/pub1', f'/k/{TOKEN}/p/pub1']:
            r = self.c.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 404, path)
            self.assertEqual(r.text, 'Not Found', path)

    def test_read_only(self):
        for method in ('post', 'put', 'delete', 'patch'):
            self.assertEqual(getattr(self.c, method)(f'/k/{TOKEN}/').status_code, 404)

    def test_signed_redirect(self):
        r = self.c.get(f'/k/{TOKEN}/d/pub1', follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers['location'].startswith('https://storage.googleapis.com/'))
        kw = self.blob.generate_signed_url.call_args.kwargs
        self.assertEqual(kw['version'], 'v4')
        self.assertEqual(kw['response_type'], 'application/epub+zip')
        self.assertEqual(kw['response_disposition'], 'attachment; filename="Cien anos soledad - Garcia Marquez.epub"')

    def test_rate_limit_blocks_after_failures(self):
        h = {'CF-Connecting-IP': '203.0.113.9'}
        with patch.object(kobo, 'MAX_FAILURES', 3):
            for _ in range(3):
                self.assertEqual(self.c.get('/k/wrong/', headers=h).status_code, 404)
            self.assertEqual(self.c.get(f'/k/{TOKEN}/', headers=h).status_code, 429)
            self.assertEqual(self.c.get(f'/k/{TOKEN}/', headers={'CF-Connecting-IP': '203.0.113.10'}).status_code, 200)

    def test_token_masked_in_access_log(self):
        rec = logging.LogRecord('uvicorn.access', logging.INFO, '', 0, '%s "%s %s HTTP/%s" %d',
                                ('1.2.3.4', 'GET', f'/k/{TOKEN}/d/pub1', '1.1', 302), None)
        kobo._MaskTokenFilter().filter(rec)
        self.assertNotIn(TOKEN, rec.getMessage())
        self.assertIn('/k/***/d/pub1', rec.getMessage())

    def test_short_token_rejected(self):
        os.environ['KOBO_TOKEN'] = 'short'
        kobo.get_kobo_settings.cache_clear()
        try:
            with self.assertRaises(Exception):
                kobo.get_kobo_settings()
        finally:
            os.environ['KOBO_TOKEN'] = TOKEN


if __name__ == '__main__':
    unittest.main()
