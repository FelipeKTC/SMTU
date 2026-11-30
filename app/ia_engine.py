import random
import threading

from app.database import execute, query, agora


# motor de detecção de anomalias (RF01).
#
# no MVP o módulo de visão computacional é simulado aqui dentro: uma
# thread que roda um ciclo a cada 4 segundos e, pra cada câmera,
# decide se "detectou" alguma anomalia. quando detecta, cria a
# ocorrência como Pendente (RN3) e avisa o dashboard pela função de
# broadcast (que manda o evento por SSE).
#
# a regra do congestionamento é automática: densidade >= 80% dá
# congestionamento na hora. acidente e veículo parado saem por sorteio
# (simulando o classificador de imagem).


class IaEngine:
    def __init__(self, broadcast, interval=4.0, rng=None, probs=None):
        self.broadcast = broadcast
        self.interval = interval

        # o rng pode ser passado pronto (os testes usam isso pra ficar determinístico)
        if rng is None:
            self.rng = random.Random()
        else:
            self.rng = rng

        # probabilidades padrão de detecção por ciclo
        self.prob_acidente = 0.012
        self.prob_parado = 0.010
        self.prob_queda_sinal = 0.01
        self.prob_retorno_sinal = 0.25

        # os testes podem trocar as probabilidades passando um dicionário
        if probs is not None:
            if "acidente" in probs:
                self.prob_acidente = probs["acidente"]
            if "veiculo_parado" in probs:
                self.prob_parado = probs["veiculo_parado"]
            if "queda_sinal" in probs:
                self.prob_queda_sinal = probs["queda_sinal"]

        self.parar = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.rodar, daemon=True)
        self.thread.start()

    def stop(self):
        self.parar.set()

    def rodar(self):
        # loop da thread: espera o intervalo e roda um ciclo de detecção
        while not self.parar.wait(self.interval):
            try:
                self.tick()
            except Exception as erro:
                # se der erro num ciclo, imprimo e tento no próximo
                # (o motor não pode derrubar o servidor)
                print("[motor-ia] erro no ciclo:", erro)

    def tick(self):
        # um ciclo completo: procura anomalia em cada câmera, atualiza
        # a densidade do fluxo e mexe no sinal das câmeras
        cameras = query("SELECT * FROM cameras ORDER BY id")
        for camera in cameras:
            self.procurar_anomalia(camera)
        self.atualizar_fluxo()
        self.mexer_sinal()

    def ja_tem_ativa(self, camera_id, tipo):
        # não deixo criar duas ocorrências do mesmo tipo na mesma câmera
        # enquanto a primeira ainda não foi resolvida
        achou = query(
            "SELECT id FROM ocorrencias WHERE camera_id = ? AND tipo = ? "
            "AND status IN ('Pendente', 'Em Avaliação') LIMIT 1",
            (camera_id, tipo),
            one=True,
        )
        if achou is None:
            return False
        return True

    def criar_ocorrencia(self, camera, tipo, confianca, descricao):
        id_novo = execute(
            "INSERT INTO ocorrencias (camera_id, tipo, status, descricao, confianca, origem, criado_em) "
            "VALUES (?, ?, 'Pendente', ?, ?, 'IA', ?)",
            (camera["id"], tipo, descricao, round(confianca, 2), agora()),
        )
        registro = query(
            "SELECT o.*, c.codigo AS camera_codigo, c.nome AS camera_nome, c.online AS camera_online, "
            "op.nome AS operador_nome "
            "FROM ocorrencias o "
            "JOIN cameras c ON c.id = o.camera_id "
            "LEFT JOIN operadores op ON op.id = o.operador_id "
            "WHERE o.id = ?",
            (id_novo,),
            one=True,
        )
        self.broadcast("nova_ocorrencia", {"ocorrencia": registro})

    def procurar_anomalia(self, camera):
        # câmera sem sinal não detecta nada
        if not camera["online"]:
            return

        # regra do congestionamento: via muito cheia -> congestionamento severo
        if camera["densidade"] >= 0.80 and not self.ja_tem_ativa(camera["id"], "Congestionamento"):
            # confiança cresce conforme a densidade passa do limite
            confianca = 0.60 + 0.35 * (camera["densidade"] - 0.80) / 0.20
            texto = "Densidade de fluxo em " + str(round(camera["densidade"] * 100)) + "% — fila avançando lentamente"
            self.criar_ocorrencia(camera, "Congestionamento", confianca, texto)

        # acidente sai por sorteio
        if self.rng.random() < self.prob_acidente and not self.ja_tem_ativa(camera["id"], "Acidente"):
            confianca = self.rng.uniform(0.70, 0.98)
            self.criar_ocorrencia(camera, "Acidente", confianca, "Colisão identificada no fluxo — veículos com geometria anômala")

        # veículo parado também por sorteio (senão tenta o acidente)
        elif self.rng.random() < self.prob_parado and not self.ja_tem_ativa(camera["id"], "Veículo Parado"):
            confianca = self.rng.uniform(0.65, 0.95)
            self.criar_ocorrencia(camera, "Veículo Parado", confianca, "Veículo imóvel por período prolongado em via de fluxo")

    def atualizar_fluxo(self):
        # a densidade de cada câmera anda um pouco pra cima e pra baixo
        # (simula o fluxo de veículos mudando), e guardo uma métrica no banco
        cameras = query("SELECT id, densidade FROM cameras")
        for camera in cameras:
            delta = self.rng.uniform(-0.08, 0.08)
            nova_densidade = camera["densidade"] + delta
            if nova_densidade > 0.99:
                nova_densidade = 0.99
            if nova_densidade < 0.05:
                nova_densidade = 0.05
            nova_densidade = round(nova_densidade, 2)

            execute(
                "UPDATE cameras SET densidade = ?, atualizado_em = ? WHERE id = ?",
                (nova_densidade, agora(), camera["id"]),
            )
            execute(
                "INSERT INTO metricas (camera_id, densidade, registrado_em) VALUES (?, ?, ?)",
                (camera["id"], nova_densidade, agora()),
            )

        # mando a lista completa pro mapa. o select TEM que trazer o mapa_x
        # e mapa_y, senão os pinos do dashboard desaparecem (já deu bug por isso)
        cameras_completas = query(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM ocorrencias o "
            " WHERE o.camera_id = c.id AND o.status IN ('Pendente', 'Em Avaliação')) AS alertas_ativos "
            "FROM cameras c ORDER BY c.id"
        )
        self.broadcast("cameras_update", {"cameras": cameras_completas})

    def mexer_sinal(self):
        # de vez em quando uma câmera "cai" e depois volta
        # (pra demonstrar a exceção do cenário RS1)
        cameras = query("SELECT id, online FROM cameras")
        for camera in cameras:
            if camera["online"] == 1 and self.rng.random() < self.prob_queda_sinal:
                execute("UPDATE cameras SET online = 0, atualizado_em = ? WHERE id = ?", (agora(), camera["id"]))
            elif camera["online"] == 0 and self.rng.random() < self.prob_retorno_sinal:
                execute("UPDATE cameras SET online = 1, atualizado_em = ? WHERE id = ?", (agora(), camera["id"]))
