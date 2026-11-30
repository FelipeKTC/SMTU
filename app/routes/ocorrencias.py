from flask import Blueprint, jsonify, request

from app.auth import login_required, operador_atual
from app.database import execute, query, agora
from app.routes.stream import broadcast
from app.state_machine import ESTADOS_TERMINAIS, TransicaoInvalida, aplicar

ocorrencias_bp = Blueprint("ocorrencias", __name__)

# tipos que o banco aceita (tem um CHECK na tabela com esses mesmos valores)
TIPOS = ["Acidente", "Veículo Parado", "Congestionamento"]

# select que junta a ocorrência com o nome da câmera e de quem validou.
# uso esse texto em vários lugares
SELECT_OCORRENCIA = """
SELECT o.*, c.codigo AS camera_codigo, c.nome AS camera_nome, c.online AS camera_online,
       op.nome AS operador_nome
FROM ocorrencias o
JOIN cameras c ON c.id = o.camera_id
LEFT JOIN operadores op ON op.id = o.operador_id
"""


def buscar_ocorrencia(id_ocorrencia):
    # busca uma ocorrência pelo id, já com os dados da câmera
    return query(SELECT_OCORRENCIA + " WHERE o.id = ?", (id_ocorrencia,), one=True)


@ocorrencias_bp.get("/api/ocorrencias")
@login_required
def listar():
    # pego tudo do banco e filtro no python pelos filtros que vieram na url
    status_filtro = request.args.get("status")
    tipo_filtro = request.args.get("tipo")
    camera_filtro = request.args.get("camera_id")

    todas = query(SELECT_OCORRENCIA + " ORDER BY o.criado_em DESC, o.id DESC")

    resultado = []
    for o in todas:
        if status_filtro and o["status"] != status_filtro:
            continue
        if tipo_filtro and o["tipo"] != tipo_filtro:
            continue
        if camera_filtro and o["camera_id"] != int(camera_filtro):
            continue
        resultado.append(o)
        if len(resultado) >= 200:
            break

    return jsonify(ocorrencias=resultado)


@ocorrencias_bp.get("/api/ocorrencias/<int:id_ocorrencia>")
@login_required
def obter(id_ocorrencia):
    o = buscar_ocorrencia(id_ocorrencia)
    if o is None:
        return jsonify(erro="Ocorrência não encontrada"), 404
    return jsonify(ocorrencia=o)


@ocorrencias_bp.post("/api/ocorrencias")
@login_required
def criar():
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    camera_id = dados.get("camera_id")
    tipo = dados.get("tipo", "").strip()
    descricao = dados.get("descricao", "").strip()
    if descricao == "":
        descricao = None

    if tipo not in TIPOS:
        return jsonify(erro="tipo deve ser um de: " + ", ".join(TIPOS)), 400
    camera = query("SELECT id FROM cameras WHERE id = ?", (camera_id,), one=True)
    if camera is None:
        return jsonify(erro="câmera inexistente"), 400

    # RN3: toda ocorrência nasce Pendente. registro manual tem confiança 1.0
    id_novo = execute(
        "INSERT INTO ocorrencias (camera_id, tipo, status, descricao, confianca, origem, criado_em) "
        "VALUES (?, ?, 'Pendente', ?, 1.0, 'Manual', ?)",
        (camera_id, tipo, descricao, agora()),
    )

    # guarda no log que o operador criou manualmente
    execute(
        "INSERT INTO despachos (ocorrencia_id, operador_id, acao, mensagem, criado_em) VALUES (?, ?, 'Criada (manual)', NULL, ?)",
        (id_novo, operador_atual()["id"], agora()),
    )

    o = buscar_ocorrencia(id_novo)
    broadcast("nova_ocorrencia", {"ocorrencia": o})
    return jsonify(mensagem="Ocorrência registrada", ocorrencia=o), 201


@ocorrencias_bp.put("/api/ocorrencias/<int:id_ocorrencia>")
@login_required
def editar(id_ocorrencia):
    o = buscar_ocorrencia(id_ocorrencia)
    if o is None:
        return jsonify(erro="Ocorrência não encontrada"), 404

    # ocorrência já resolvida não pode mexer
    if o["status"] in ESTADOS_TERMINAIS:
        return jsonify(erro="Ocorrência '" + o["status"] + "' é terminal e não pode ser editada"), 409

    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    tipo = dados.get("tipo", o["tipo"]).strip()
    descricao = dados.get("descricao", "").strip()
    if tipo not in TIPOS:
        return jsonify(erro="tipo deve ser um de: " + ", ".join(TIPOS)), 400

    if descricao == "":
        descricao = None

    execute(
        "UPDATE ocorrencias SET tipo = ?, descricao = ?, atualizado_em = ? WHERE id = ?",
        (tipo, descricao, agora(), id_ocorrencia),
    )
    execute(
        "INSERT INTO despachos (ocorrencia_id, operador_id, acao, mensagem, criado_em) VALUES (?, ?, 'Editada', NULL, ?)",
        (id_ocorrencia, operador_atual()["id"], agora()),
    )

    o = buscar_ocorrencia(id_ocorrencia)
    broadcast("ocorrencia_atualizada", {"ocorrencia": o})
    return jsonify(mensagem="Ocorrência atualizada", ocorrencia=o)


@ocorrencias_bp.delete("/api/ocorrencias/<int:id_ocorrencia>")
@login_required
def excluir(id_ocorrencia):
    o = buscar_ocorrencia(id_ocorrencia)
    if o is None:
        return jsonify(erro="Ocorrência não encontrada"), 404

    # só deixo excluir Pendente (cadastro errado) e Descartado (limpeza).
    # Atendido e Em Avaliação ficam
    if o["status"] != "Pendente" and o["status"] != "Descartado":
        return jsonify(erro="Exclusão permitida apenas para status 'Pendente' ou 'Descartado' (atual: " + o["status"] + ")"), 409

    execute("DELETE FROM ocorrencias WHERE id = ?", (id_ocorrencia,))
    execute(
        "INSERT INTO despachos (ocorrencia_id, operador_id, acao, mensagem, criado_em) VALUES (?, ?, 'Excluída', ?, ?)",
        (id_ocorrencia, operador_atual()["id"], o["tipo"] + " em " + o["camera_codigo"], agora()),
    )
    broadcast("ocorrencia_excluida", {"id": id_ocorrencia})
    return jsonify(mensagem="Ocorrência excluída")


@ocorrencias_bp.post("/api/ocorrencias/<int:id_ocorrencia>/transicao")
@login_required
def transicao(id_ocorrencia):
    # aplica um evento da máquina de estados (RS1 - validação da ocorrência)
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}
    evento = dados.get("evento", "").strip()

    o = buscar_ocorrencia(id_ocorrencia)
    if o is None:
        return jsonify(erro="Ocorrência não encontrada"), 404

    # se outro operador já abriu o modal, não dá erro, só avisa que já está em avaliação
    if evento == "abrir_avaliacao" and o["status"] == "Em Avaliação":
        return jsonify(mensagem="Ocorrência já está em avaliação", ocorrencia=o)

    # aqui a máquina de estados valida se pode ou não (409 se não puder)
    try:
        novo_status = aplicar(evento, o["status"])
    except TransicaoInvalida as erro:
        return jsonify(erro=str(erro)), 409

    agora_ts = agora()
    eu = operador_atual()
    execute(
        "UPDATE ocorrencias SET status = ?, operador_id = ?, atualizado_em = ? WHERE id = ?",
        (novo_status, eu["id"], agora_ts, id_ocorrencia),
    )

    mensagem = None
    if evento == "confirmar":
        # confirmou: registra o acionamento dos agentes de trânsito
        mensagem = "Agentes de trânsito acionados para " + o["camera_codigo"] + " — " + o["camera_nome"]
        execute(
            "INSERT INTO despachos (ocorrencia_id, operador_id, acao, mensagem, criado_em) VALUES (?, ?, 'Agentes acionados', ?, ?)",
            (id_ocorrencia, eu["id"], mensagem, agora_ts),
        )
    elif evento == "descartar":
        # descartou: registra o falso positivo como amostra anônima pro retreino (LGPD)
        mensagem = "Falso positivo registrado como amostra anônima para retreino da IA"
        execute(
            "INSERT INTO despachos (ocorrencia_id, operador_id, acao, mensagem, criado_em) VALUES (?, ?, 'Falso positivo descartado', ?, ?)",
            (id_ocorrencia, eu["id"], mensagem, agora_ts),
        )
        execute(
            "INSERT INTO falso_positivos (ocorrencia_id, tipo, amostra_anonima, registrado_em) VALUES (?, ?, ?, ?)",
            (id_ocorrencia, o["tipo"], "camera=" + o["camera_codigo"] + ";confianca=" + str(o["confianca"]) + ";origem=" + o["origem"], agora_ts),
        )

    o = buscar_ocorrencia(id_ocorrencia)
    broadcast("ocorrencia_atualizada", {"ocorrencia": o, "mensagem": mensagem})
    if mensagem is None:
        mensagem = "Status alterado para " + novo_status
    return jsonify(mensagem=mensagem, ocorrencia=o)
