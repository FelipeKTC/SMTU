"""
Fixtures compartilhadas: app Flask com banco SQLite temporário isolado
por teste e cliente de teste já autenticado.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app
from app.database import init_db, seed_db


@pytest.fixture()
def app_ctx(tmp_path, monkeypatch):
    """App configurado com banco novo em diretório temporário."""
    monkeypatch.setenv("TRAFEGO_DB", str(tmp_path / "teste.db"))
    app = create_app({"TESTING": True})
    init_db()
    seed_db()
    return app


@pytest.fixture()
def client(app_ctx):
    return app_ctx.test_client()


@pytest.fixture()
def operador_logado(client):
    resp = client.post("/api/auth/login", json={"login": "admin", "senha": "admin123"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return client
