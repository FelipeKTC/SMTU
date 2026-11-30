import os
import random
import sqlite3
from datetime import datetime, timedelta

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PADRAO = os.path.join(_ROOT, "trafego.db")


def db_path():
    # o caminho do banco pode ser trocado pela variavel TRAFEGO_DB (usado nos testes)
    return os.environ.get("TRAFEGO_DB", _PADRAO)


def agora():
    # timestamp no formato que uso em todo o banco
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def query(sql, params=(), one=False):
    # abre a conexao, roda o select e devolve os resultados como dicionarios
    conn = sqlite3.connect(db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    resultado = conn.execute(sql, params).fetchall()
    conn.close()

    if one:
        if len(resultado) == 0:
            return None
        return dict(resultado[0])

    lista = []
    for linha in resultado:
        lista.append(dict(linha))
    return lista


def execute(sql, params=()):
    # para insert/update/delete. devolve o id do registro inserido
    conn = sqlite3.connect(db_path(), timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    cursor = conn.execute(sql, params)
    conn.commit()
    id_gerado = cursor.lastrowid
    conn.close()
    return id_gerado


SCHEMA = """
CREATE TABLE IF NOT EXISTS operadores (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nome          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    login         TEXT NOT NULL UNIQUE,
    senha_hash    TEXT NOT NULL,
    turno         TEXT NOT NULL DEFAULT 'Diurno',
    criado_em     TEXT NOT NULL,
    atualizado_em TEXT
);

CREATE TABLE IF NOT EXISTS cameras (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo        TEXT NOT NULL UNIQUE,
    nome          TEXT NOT NULL,
    endereco_ip   TEXT NOT NULL,
    mapa_x        REAL NOT NULL,
    mapa_y        REAL NOT NULL,
    online        INTEGER NOT NULL DEFAULT 1,
    densidade     REAL NOT NULL DEFAULT 0.3,
    atualizado_em TEXT
);

CREATE TABLE IF NOT EXISTS ocorrencias (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id     INTEGER NOT NULL REFERENCES cameras(id),
    tipo          TEXT NOT NULL CHECK (tipo IN ('Acidente', 'Veículo Parado', 'Congestionamento')),
    status        TEXT NOT NULL DEFAULT 'Pendente' CHECK (status IN ('Pendente', 'Em Avaliação', 'Atendido', 'Descartado')),
    descricao     TEXT,
    confianca     REAL,
    origem        TEXT NOT NULL DEFAULT 'IA' CHECK (origem IN ('IA', 'Manual')),
    operador_id   INTEGER REFERENCES operadores(id),
    criado_em     TEXT NOT NULL,
    atualizado_em TEXT
);

CREATE TABLE IF NOT EXISTS despachos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ocorrencia_id INTEGER NOT NULL,
    operador_id   INTEGER REFERENCES operadores(id),
    acao          TEXT NOT NULL,
    mensagem      TEXT,
    criado_em     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS falso_positivos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ocorrencia_id INTEGER NOT NULL REFERENCES ocorrencias(id) ON DELETE CASCADE,
    tipo          TEXT NOT NULL,
    amostra_anonima TEXT,
    registrado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metricas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id     INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
    densidade     REAL NOT NULL,
    registrado_em TEXT NOT NULL
);
"""


def init_db():
    conn = sqlite3.connect(db_path())
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def seed_db(seed=42):
    # popula o banco com os usuarios e cameras iniciais, e um historico
    # de ocorrencias das ultimas 24h pra tabela de estatisticas nao ficar vazia
    rng = random.Random(seed)

    ja_tem_operador = query("SELECT id FROM operadores LIMIT 1")
    if not ja_tem_operador:
        from werkzeug.security import generate_password_hash

        operadores_iniciais = [
            ("Administrador da Central", "admin@prefeitura.gov.br", "admin", "admin123", "Integral"),
            ("Operador Exemplo", "operador@prefeitura.gov.br", "operador", "op12345", "Diurno"),
        ]
        for nome, email, login, senha, turno in operadores_iniciais:
            hash_senha = generate_password_hash(senha, method="pbkdf2:sha256")
            execute(
                "INSERT INTO operadores (nome, email, login, senha_hash, turno, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
                (nome, email, login, hash_senha, turno, agora()),
            )

    ja_tem_camera = query("SELECT id FROM cameras LIMIT 1")
    if not ja_tem_camera:
        cameras_iniciais = [
            ("CAM-01", "Av. das Amoreiras x Rua Ipê",      "10.12.0.101", 175, 145),
            ("CAM-02", "Av. Central — km 2",               "10.12.0.102", 500, 110),
            ("CAM-03", "Praça do Relógio",                 "10.12.0.103", 830, 175),
            ("CAM-04", "Viaduto Norte",                    "10.12.0.104", 300, 315),
            ("CAM-05", "Av. Leste-Oeste",                  "10.12.0.105", 620, 300),
            ("CAM-06", "Túnel Sul",                        "10.12.0.106", 170, 465),
            ("CAM-07", "Rotatória 24 de Maio",             "10.12.0.107", 525, 475),
            ("CAM-08", "Marginal do Ribeirão",             "10.12.0.108", 845, 445),
        ]
        for codigo, nome, ip, x, y in cameras_iniciais:
            densidade = round(rng.uniform(0.15, 0.55), 2)
            execute(
                "INSERT INTO cameras (codigo, nome, endereco_ip, mapa_x, mapa_y, online, densidade) VALUES (?, ?, ?, ?, ?, 1, ?)",
                (codigo, nome, ip, x, y, densidade),
            )

    # historico de ocorrencias pra enxer os graficos
    cameras = query("SELECT id FROM cameras ORDER BY id")
    ja_tem_ocorrencia = query("SELECT id FROM ocorrencias LIMIT 1")
    if len(cameras) > 0 and not ja_tem_ocorrencia:
        admin = query("SELECT id FROM operadores WHERE login = 'admin'", one=True)
        tipos = ["Acidente", "Veículo Parado", "Congestionamento"]
        status_possiveis = ["Pendente", "Em Avaliação", "Atendido", "Descartado"]
        agora_dt = datetime.now()
        contador = 0
        while contador < 36:
            camera = rng.choice(cameras)
            numero_sorte = rng.randint(0, 99)
            if numero_sorte < 35:
                tipo = "Acidente"
            elif numero_sorte < 65:
                tipo = "Veículo Parado"
            else:
                tipo = "Congestionamento"

            minutos_atras = rng.randint(10, 24 * 60)
            criado = (agora_dt - timedelta(minutes=minutos_atras)).strftime("%Y-%m-%d %H:%M:%S")
            validado = (agora_dt - timedelta(minutes=max(1, minutos_atras - rng.randint(1, 6)))).strftime("%Y-%m-%d %H:%M:%S")

            numero_status = rng.randint(0, 99)
            if numero_status < 12:
                status = status_possiveis[0]
            elif numero_status < 18:
                status = status_possiveis[1]
            elif numero_status < 63:
                status = status_possiveis[2]
            else:
                status = status_possiveis[3]

            operador_id = None
            if status == "Atendido" or status == "Descartado":
                operador_id = admin["id"]

            confianca = round(rng.uniform(0.62, 0.97), 2)
            execute(
                "INSERT INTO ocorrencias (camera_id, tipo, status, descricao, confianca, origem, operador_id, criado_em, atualizado_em) VALUES (?, ?, ?, NULL, ?, 'IA', ?, ?, ?)",
                (camera["id"], tipo, status, confianca, operador_id, criado, validado),
            )
            contador = contador + 1
