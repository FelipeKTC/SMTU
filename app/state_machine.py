
# maquina de estados da ocorrência (RN3 / diagrama de estados do Lab 3)
#
#   Pendente --> (operador clica) --> Em Avaliação
#   Em Avaliação --> confirmar --> Atendido   (fim, registra despacho)
#   Em Avaliação --> descartar --> Descartado (fim, registra retreino)
#   Em Avaliação --> fechar sem decidir --> volta pra Pendente
#
# Atendido e Descartado são estados finais, não mudam mais.


class TransicaoInvalida(Exception):
    # erro que a rota transforma em resposta 409
    def __init__(self, evento, status_atual):
        self.evento = evento
        self.status_atual = status_atual
        super().__init__("Evento '" + evento + "' inválido para ocorrência em status '" + status_atual + "'.")


# usado nas regras de editar/excluir das rotas
ESTADOS_TERMINAIS = ("Atendido", "Descartado")


def aplicar(evento, status_atual):
    # valida o evento contra o status atual e devolve o novo status.
    # se não puder, levanta TransicaoInvalida
    if evento == "abrir_avaliacao":
        if status_atual == "Pendente":
            return "Em Avaliação"

    elif evento == "cancelar_avaliacao":
        if status_atual == "Em Avaliação":
            return "Pendente"

    elif evento == "confirmar":
        if status_atual == "Em Avaliação":
            return "Atendido"

    elif evento == "descartar":
        if status_atual == "Em Avaliação":
            return "Descartado"

    # se chegou aqui é porque o evento não vale pro estado atual
    raise TransicaoInvalida(evento, status_atual)
