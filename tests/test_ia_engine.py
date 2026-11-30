"""Motor de IA simulado: regra de congestionamento, deduplicação,
câmeras offline e atualização de métricas (tudo determinístico)."""
import random

from app.database import execute, query
from app.ia_engine import IaEngine


def _motor(eventos, probs=None, semente=7):
    return IaEngine(
        lambda ev, dados: eventos.append((ev, dados)),
        rng=random.Random(semente),
        probs=probs,
    )


def _limpar_historico_camera(camera_id):
    execute("DELETE FROM ocorrencias WHERE camera_id=?", (camera_id,))


def test_regra_de_densidade_gera_congestionamento(app_ctx):
    _limpar_historico_camera(1)
    execute("UPDATE cameras SET densidade=0.9 WHERE id=1")  # >= limite de 0.80
    eventos = []
    _motor(eventos, probs={"acidente": 0, "veiculo_parado": 0, "queda_sinal": 0}).tick()

    criadas = query("SELECT tipo FROM ocorrencias WHERE camera_id=1")
    assert any(o["tipo"] == "Congestionamento" for o in criadas)
    assert any(ev == "nova_ocorrencia" for ev, _ in eventos)
    # confiança proporcional à densidade, dentro da faixa esperada
    o = query("SELECT confianca FROM ocorrencias WHERE camera_id=1 AND tipo='Congestionamento'", one=True)
    assert 0.60 <= o["confianca"] <= 0.99


def test_densidade_baixa_nao_gera_congestionamento(app_ctx):
    _limpar_historico_camera(1)
    execute("UPDATE cameras SET densidade=0.2 WHERE id=1")
    eventos = []
    _motor(eventos, probs={"acidente": 0, "veiculo_parado": 0, "queda_sinal": 0}).tick()
    assert not query("SELECT id FROM ocorrencias WHERE camera_id=1 AND tipo='Congestionamento'", one=True)
    # nenhuma detecção nova foi publicada (apenas o ciclo de fluxo das câmeras)
    assert not any(ev == "nova_ocorrencia" for ev, _ in eventos)


def test_nao_duplica_ocorrencia_ativa(app_ctx):
    _limpar_historico_camera(1)
    execute("UPDATE cameras SET densidade=0.95 WHERE id=1")
    motor = _motor([], probs={"acidente": 0, "veiculo_parado": 0, "queda_sinal": 0})
    motor.tick()
    motor.tick()
    motor.tick()
    n = query(
        "SELECT COUNT(*) AS n FROM ocorrencias WHERE camera_id=1 AND tipo='Congestionamento'",
        one=True,
    )["n"]
    assert n == 1


def test_camera_offline_nao_detecta(app_ctx):
    _limpar_historico_camera(1)
    execute("UPDATE cameras SET online=0, densidade=0.95 WHERE id=1")
    eventos = []
    _motor(eventos, probs={"acidente": 1, "veiculo_parado": 1, "queda_sinal": 0}).tick()
    # câmera 1 está sem sinal: nenhuma detecção para ela
    assert not query("SELECT id FROM ocorrencias WHERE camera_id=1", one=True)
    # câmeras online com probabilidade 1 geraram detecção
    assert query("SELECT id FROM ocorrencias WHERE camera_id=2", one=True)


def test_tick_publica_cameras_update_e_registra_metricas(app_ctx):
    eventos = []
    _motor(eventos, probs={"acidente": 0, "veiculo_parado": 0, "queda_sinal": 0}).tick()
    assert any(ev == "cameras_update" for ev, _ in eventos)
    _, dados = next((ev, d) for ev, d in eventos if ev == "cameras_update")
    assert len(dados["cameras"]) == query("SELECT COUNT(*) AS n FROM cameras", one=True)["n"]
    # o broadcast precisa carregar os mesmos campos da API (mapa_x/mapa_y),
    # senão os pinos colapsam no canto superior esquerdo do mapa
    assert "mapa_x" in dados["cameras"][0]
    assert "mapa_y" in dados["cameras"][0]
    assert "online" in dados["cameras"][0]
    # métricas de fluxo registradas para todas as câmeras
    assert query("SELECT COUNT(*) AS n FROM metricas", one=True)["n"] >= 8


def test_densidade_permite_nova_deteccao_apos_validacao(app_ctx):
    """Após o operador atender o alerta, a regra volta a aplicar (ciclo evolutivo)."""
    _limpar_historico_camera(1)
    execute("UPDATE cameras SET densidade=0.9 WHERE id=1")
    eventos = []
    motor = _motor(eventos, probs={"acidente": 0, "veiculo_parado": 0, "queda_sinal": 0})
    motor.tick()
    execute(
        "UPDATE ocorrencias SET status='Atendido' WHERE camera_id=1 AND tipo='Congestionamento'"
    )
    motor.tick()
    n = query(
        "SELECT COUNT(*) AS n FROM ocorrencias WHERE camera_id=1 AND tipo='Congestionamento'",
        one=True,
    )["n"]
    assert n == 2
