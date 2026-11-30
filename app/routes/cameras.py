from flask import Blueprint, jsonify, request

from app.auth import login_required
from app.database import execute, query, agora
from app.routes.stream import broadcast

cameras_bp = Blueprint("cameras", __name__)

# atenção: o select tem que trazer o mapa_x e mapa_y, senão os pinos
# do mapa no dashboard desaparecem (já deu problema por causa disso)
SQL_CAMERAS = """
SELECT c.*,
       (SELECT COUNT(*) FROM ocorrencias o
         WHERE o.camera_id = c.id AND o.status IN ('Pendente', 'Em Avaliação')) AS alertas_ativos
FROM cameras c
ORDER BY c.id
"""


@cameras_bp.get("/api/cameras")
@login_required
def listar():
    cameras = query(SQL_CAMERAS)
    return jsonify(cameras=cameras)


@cameras_bp.post("/api/cameras/<int:id_camera>/simular")
@login_required
def simular_sinal(id_camera):
    # endpoint pra simular queda/restabelecimento de sinal na mão
    # (demonstra a exceção do cenário RS1)
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    if dados.get("online"):
        online = 1
    else:
        online = 0

    camera = query("SELECT id FROM cameras WHERE id = ?", (id_camera,), one=True)
    if camera is None:
        return jsonify(erro="Câmera inexistente"), 404

    execute("UPDATE cameras SET online = ?, atualizado_em = ? WHERE id = ?", (online, agora(), id_camera))

    cameras = query(SQL_CAMERAS)
    broadcast("cameras_update", {"cameras": cameras})

    if online == 1:
        mensagem = "Sinal restabelecido"
    else:
        mensagem = "Sinal da câmera interrompido (simulação)"
    return jsonify(mensagem=mensagem, cameras=cameras)
