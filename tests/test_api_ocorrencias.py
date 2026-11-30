"""CRUD de ocorrências + ciclo de validação (RS1) + regras do servidor."""
from app.database import query

CRIAR = {"camera_id": 1, "tipo": "Acidente", "descricao": "colisão de teste"}


def _criar(client):
    resp = client.post("/api/ocorrencias", json=CRIAR)
    assert resp.status_code == 201
    return resp.get_json()["ocorrencia"]


def _transicao(client, id_ocorrencia, evento):
    return client.post(
        f"/api/ocorrencias/{id_ocorrencia}/transicao", json={"evento": evento}
    )


def test_criar_manual_nasce_pendente(operador_logado):
    o = _criar(operador_logado)
    assert o["status"] == "Pendente"  # RN3
    assert o["origem"] == "Manual"


def test_listar_com_filtros(operador_logado):
    _criar(operador_logado)
    lista = operador_logado.get("/api/ocorrencias?status=Pendente&tipo=Acidente").get_json()
    assert all(o["status"] == "Pendente" and o["tipo"] == "Acidente" for o in lista["ocorrencias"])


def test_editar_e_excluir(operador_logado):
    o = _criar(operador_logado)

    edit = operador_logado.put(
        f"/api/ocorrencias/{o['id']}",
        json={"tipo": "Veículo Parado", "descricao": "atualizado"},
    )
    assert edit.status_code == 200
    assert edit.get_json()["ocorrencia"]["tipo"] == "Veículo Parado"

    excluir = operador_logado.delete(f"/api/ocorrencias/{o['id']}")
    assert excluir.status_code == 200
    assert operador_logado.get(f"/api/ocorrencias/{o['id']}").status_code == 404


def test_ciclo_confirmar_aciona_agentes(operador_logado):
    o = _criar(operador_logado)

    # não se pode confirmar sem abrir o modal antes (máquina de estados)
    assert _transicao(operador_logado, o["id"], "confirmar").status_code == 409

    assert _transicao(operador_logado, o["id"], "abrir_avaliacao").status_code == 200
    assert _transicao(operador_logado, o["id"], "confirmar").status_code == 200

    final = operador_logado.get(f"/api/ocorrencias/{o['id']}").get_json()["ocorrencia"]
    assert final["status"] == "Atendido"
    assert final["operador_nome"] == "Administrador da Central"

    despachos = query("SELECT acao, mensagem FROM despachos WHERE ocorrencia_id=?", (o["id"],))
    assert any(d["acao"] == "Agentes acionados" for d in despachos)


def test_ciclo_descartar_registra_retreino(operador_logado):
    o = _criar(operador_logado)
    _transicao(operador_logado, o["id"], "abrir_avaliacao")
    assert _transicao(operador_logado, o["id"], "descartar").status_code == 200

    assert query("SELECT id FROM falso_positivos WHERE ocorrencia_id=?", (o["id"],), one=True)

    # ocorrência descartada pode ser excluída (limpeza)
    assert operador_logado.delete(f"/api/ocorrencias/{o['id']}").status_code == 200


def test_ocorrencia_atendida_e_imutavel(operador_logado):
    o = _criar(operador_logado)
    _transicao(operador_logado, o["id"], "abrir_avaliacao")
    _transicao(operador_logado, o["id"], "confirmar")

    assert operador_logado.put(f"/api/ocorrencias/{o['id']}", json={"descricao": "x"}).status_code == 409
    assert operador_logado.delete(f"/api/ocorrencias/{o['id']}").status_code == 409


def test_abrir_avaliacao_e_idempotente(operador_logado):
    o = _criar(operador_logado)
    primeira = _transicao(operador_logado, o["id"], "abrir_avaliacao")
    segunda = _transicao(operador_logado, o["id"], "abrir_avaliacao")
    assert primeira.status_code == 200 and segunda.status_code == 200
    assert segunda.get_json()["ocorrencia"]["status"] == "Em Avaliação"


def test_cancelar_avaliacao_volta_para_pendente(operador_logado):
    o = _criar(operador_logado)
    _transicao(operador_logado, o["id"], "abrir_avaliacao")
    resp = _transicao(operador_logado, o["id"], "cancelar_avaliacao")
    assert resp.status_code == 200
    assert resp.get_json()["ocorrencia"]["status"] == "Pendente"


def test_validacao_de_entrada(operador_logado):
    assert (
        operador_logado.post("/api/ocorrencias", json={"camera_id": 1, "tipo": "Chuva"}).status_code
        == 400
    )
    assert (
        operador_logado.post("/api/ocorrencias", json={"camera_id": 999, "tipo": "Acidente"}).status_code
        == 400
    )
    assert operador_logado.get("/api/ocorrencias/9999").status_code == 404


def test_criar_exige_autenticacao(client):
    assert client.post("/api/ocorrencias", json=CRIAR).status_code == 401
