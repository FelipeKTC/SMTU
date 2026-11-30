"""Máquina de estados da Ocorrência (RN3)."""
import pytest

from app.state_machine import TransicaoInvalida, aplicar


def test_transicoes_validas():
    assert aplicar("abrir_avaliacao", "Pendente") == "Em Avaliação"
    assert aplicar("confirmar", "Em Avaliação") == "Atendido"
    assert aplicar("descartar", "Em Avaliação") == "Descartado"
    assert aplicar("cancelar_avaliacao", "Em Avaliação") == "Pendente"


def test_confirmar_exige_passar_por_avaliacao():
    # RN3: o operador precisa clicar no alerta (abrir o modal) antes de decidir
    with pytest.raises(TransicaoInvalida):
        aplicar("confirmar", "Pendente")
    with pytest.raises(TransicaoInvalida):
        aplicar("descartar", "Pendente")


def test_evento_inexistente():
    with pytest.raises(TransicaoInvalida):
        aplicar("evento_inexistente", "Pendente")


@pytest.mark.parametrize("estado", ["Atendido", "Descartado"])
@pytest.mark.parametrize(
    "evento", ["abrir_avaliacao", "cancelar_avaliacao", "confirmar", "descartar"]
)
def test_estados_terminais_sao_imutaveis(evento, estado):
    with pytest.raises(TransicaoInvalida):
        aplicar(evento, estado)
