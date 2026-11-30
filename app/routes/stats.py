from datetime import datetime, timedelta

from flask import Blueprint, jsonify

from app.auth import login_required
from app.database import query

stats_bp = Blueprint("stats", __name__)


@stats_bp.get("/api/stats")
@login_required
def estatisticas():
    # limite das últimas 24 horas (pra serie temporal)
    limite_24h = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")

    # contagem por status
    por_status = {}
    por_status["Pendente"] = 0
    por_status["Em Avaliação"] = 0
    por_status["Atendido"] = 0
    por_status["Descartado"] = 0
    linhas_status = query("SELECT status, COUNT(*) AS total FROM ocorrencias GROUP BY status")
    for linha in linhas_status:
        por_status[linha["status"]] = linha["total"]

    # contagem por tipo
    por_tipo = {}
    por_tipo["Acidente"] = 0
    por_tipo["Veículo Parado"] = 0
    por_tipo["Congestionamento"] = 0
    linhas_tipo = query("SELECT tipo, COUNT(*) AS total FROM ocorrencias GROUP BY tipo")
    for linha in linhas_tipo:
        por_tipo[linha["tipo"]] = linha["total"]

    # série das últimas 24 horas, hora por hora (preencho as horas sem ocorrência com 0)
    linhas_horas = query(
        "SELECT substr(criado_em, 12, 2) AS hora, COUNT(*) AS total "
        "FROM ocorrencias WHERE criado_em >= ? GROUP BY hora",
        (limite_24h,),
    )
    contagem_por_hora = {}
    for linha in linhas_horas:
        contagem_por_hora[linha["hora"]] = linha["total"]

    serie_24h = []
    agora_dt = datetime.now()
    horas_atras = 23
    while horas_atras >= 0:
        hora = (agora_dt - timedelta(hours=horas_atras)).strftime("%H")
        total = 0
        if hora in contagem_por_hora:
            total = contagem_por_hora[hora]
        serie_24h.append({"hora": hora + "h", "n": total})
        horas_atras = horas_atras - 1

    # câmeras com mais ocorrências
    top_cameras = query(
        "SELECT c.codigo, c.nome, COUNT(o.id) AS total "
        "FROM ocorrencias o JOIN cameras c ON c.id = o.camera_id "
        "GROUP BY o.camera_id ORDER BY total DESC LIMIT 5"
    )

    # números gerais pra os cartões
    resumo = query(
        "SELECT "
        " (SELECT COUNT(*) FROM ocorrencias WHERE status IN ('Pendente','Em Avaliação')) AS pendentes, "
        " (SELECT COUNT(*) FROM ocorrencias WHERE status = 'Atendido' AND criado_em >= ?) AS atendidas_24h, "
        " (SELECT COUNT(*) FROM ocorrencias WHERE status = 'Descartado') AS descartadas, "
        " (SELECT COUNT(*) FROM ocorrencias) AS total, "
        " (SELECT COUNT(*) FROM falso_positivos) AS retreinos",
        (limite_24h,),
        one=True,
    )

    # taxa de falso positivo = descartadas / (atendidas + descartadas)
    validadas = resumo["atendidas_24h"] + resumo["descartadas"]
    taxa = None
    if validadas > 0:
        taxa = round(resumo["descartadas"] / validadas, 3)
    resumo["taxa_falso_positivo"] = taxa

    # tempo médio entre criar e validar (em segundos), só das atendidas
    tempo = query(
        "SELECT AVG((julianday(atualizado_em) - julianday(criado_em)) * 86400.0) AS segundos "
        "FROM ocorrencias WHERE status = 'Atendido' AND atualizado_em IS NOT NULL",
        one=True,
    )
    tempo_medio = None
    if tempo["segundos"] is not None:
        tempo_medio = round(tempo["segundos"], 1)
    resumo["tempo_medio_validacao_s"] = tempo_medio

    return jsonify(
        resumo=resumo,
        por_status=por_status,
        por_tipo=por_tipo,
        serie_24h=serie_24h,
        top_cameras=top_cameras,
    )
