"""Autenticação: hash de senha, login, expiração de sessão (RNF2.2) e perfil."""
import time

from app.database import query


def test_cadastro_armazena_hash_nao_senha(client):
    resp = client.post(
        "/api/auth/registrar",
        json={
            "nome": "Novo Operador",
            "email": "novo@prefeitura.gov.br",
            "login": "novo",
            "senha": "minhasenha",
            "turno": "Noturno",
        },
    )
    assert resp.status_code == 201
    registro = query("SELECT senha_hash FROM operadores WHERE login='novo'", one=True)
    assert registro["senha_hash"].startswith("pbkdf2:")  # PBKDF2-SHA256
    assert "minhasenha" not in registro["senha_hash"]


def test_login_valido_e_invalido(client):
    ok = client.post("/api/auth/login", json={"login": "admin", "senha": "admin123"})
    assert ok.status_code == 200
    corpo = ok.get_json()
    assert corpo["operador"]["login"] == "admin"
    assert "senha_hash" not in corpo["operador"]  # hash nunca sai da API

    falha = client.post("/api/auth/login", json={"login": "admin", "senha": "errada"})
    assert falha.status_code == 401


def test_login_inexistente(client):
    assert client.post("/api/auth/login", json={"login": "fantasma", "senha": "x"}).status_code == 401


def test_registro_duplicado_rejeitado(client):
    resp = client.post(
        "/api/auth/registrar",
        json={"nome": "Duplicado", "email": "d@p.gov.br", "login": "admin", "senha": "senha123"},
    )
    assert resp.status_code == 409


def test_rotas_protegidas_exigem_sessao(client):
    assert client.get("/api/cameras").status_code == 401
    assert client.get("/api/ocorrencias").status_code == 401
    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/stream").status_code == 401


def test_sessao_expira_apos_30min_de_inatividade(client):
    client.post("/api/auth/login", json={"login": "admin", "senha": "admin123"})
    assert client.get("/api/auth/perfil").status_code == 200

    # simula 31 minutos parados
    with client.session_transaction() as sessao:
        sessao["ultima_atividade"] = time.time() - 31 * 60

    assert client.get("/api/auth/perfil").status_code == 401


def test_sessao_ativa_nao_expira(client):
    client.post("/api/auth/login", json={"login": "admin", "senha": "admin123"})
    with client.session_transaction() as sessao:
        sessao["ultima_atividade"] = time.time() - 5 * 60  # 5 min — dentro do TTL
    assert client.get("/api/auth/perfil").status_code == 200


def test_perfil_edicao_de_dados(operador_logado):
    resp = operador_logado.put(
        "/api/auth/perfil",
        json={"nome": "Administrador Geral", "turno": "Noturno"},
    )
    assert resp.status_code == 200
    perfil = operador_logado.get("/api/auth/perfil").get_json()["operador"]
    assert perfil["nome"] == "Administrador Geral"
    assert perfil["turno"] == "Noturno"


def test_troca_de_senha_exige_senha_atual(operador_logado):
    # sem informar a senha atual -> negado
    negado = operador_logado.put("/api/auth/perfil", json={"nova_senha": "novasenha1"})
    assert negado.status_code == 403

    # com a senha atual correta -> troca e re-login funciona
    ok = operador_logado.put(
        "/api/auth/perfil",
        json={"senha_atual": "admin123", "nova_senha": "novasenha1"},
    )
    assert ok.status_code == 200
    relogin = operador_logado.post("/api/auth/login", json={"login": "admin", "senha": "novasenha1"})
    assert relogin.status_code == 200
