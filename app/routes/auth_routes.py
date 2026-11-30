import re
import time

from flask import Blueprint, jsonify, request, session
from werkzeug.security import generate_password_hash, check_password_hash

from app.auth import login_required, operador_atual
from app.database import execute, query, agora

auth_bp = Blueprint("auth", __name__)

# regex que peguei pra validar email
REGEX_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
REGEX_LOGIN = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
TURNOS = ("Diurno", "Noturno", "Integral")

# colunas do operador que podem voltar pro navegador (sem o hash da senha)
COLUNAS_SEGURAS = "id, nome, email, login, turno, criado_em, atualizado_em"


@auth_bp.post("/api/auth/registrar")
def registrar():
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    nome = dados.get("nome", "").strip()
    email = dados.get("email", "").strip().lower()
    login = dados.get("login", "").strip()
    senha = dados.get("senha", "")
    turno = dados.get("turno", "Diurno")

    # validações dos campos
    erros = []
    if len(nome) < 3:
        erros.append("nome deve ter ao menos 3 caracteres")
    if not REGEX_EMAIL.match(email):
        erros.append("e-mail inválido")
    if not REGEX_LOGIN.match(login):
        erros.append("login deve ter 3–30 caracteres alfanuméricos (._ permitidos)")
    if len(senha) < 6:
        erros.append("senha deve ter ao menos 6 caracteres")
    if turno not in TURNOS:
        erros.append("turno inválido")
    if len(erros) > 0:
        return jsonify(erro="; ".join(erros)), 400

    # login e email tem que ser únicos
    ja_existe_login = query("SELECT id FROM operadores WHERE login = ?", (login,), one=True)
    if ja_existe_login:
        return jsonify(erro="login já cadastrado"), 409
    ja_existe_email = query("SELECT id FROM operadores WHERE email = ?", (email,), one=True)
    if ja_existe_email:
        return jsonify(erro="e-mail já cadastrado"), 409

    hash_senha = generate_password_hash(senha, method="pbkdf2:sha256")
    id_novo = execute(
        "INSERT INTO operadores (nome, email, login, senha_hash, turno, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
        (nome, email, login, hash_senha, turno, agora()),
    )
    return jsonify(mensagem="Operador cadastrado com sucesso", id=id_novo), 201


@auth_bp.post("/api/auth/login")
def login():
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    login_informado = dados.get("login", "").strip()
    senha = dados.get("senha", "")

    # busco o operador pelo login e comparo o hash da senha
    operador = query(
        "SELECT id, senha_hash, nome FROM operadores WHERE login = ?", (login_informado,), one=True
    )
    if operador is None:
        return jsonify(erro="Login ou senha incorretos"), 401
    if not check_password_hash(operador["senha_hash"], senha):
        return jsonify(erro="Login ou senha incorretos"), 401

    # guarda o id na sessão (cookie assinado pelo flask)
    session.clear()
    session["operador_id"] = operador["id"]
    session["ultima_atividade"] = time.time()

    perfil = query(
        "SELECT " + COLUNAS_SEGURAS + " FROM operadores WHERE id = ?", (operador["id"],), one=True
    )
    return jsonify(mensagem="Login realizado", operador=perfil)


@auth_bp.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify(mensagem="Sessão encerrada")


@auth_bp.get("/api/auth/sessao")
def sessao():
    # a página usa isso pra saber se já está logada quando abre
    operador = operador_atual()
    if operador is None:
        return jsonify(autenticado=False), 200
    return jsonify(autenticado=True, operador=operador)


@auth_bp.get("/api/auth/perfil")
@login_required
def perfil():
    return jsonify(operador=operador_atual())


@auth_bp.put("/api/auth/perfil")
@login_required
def atualizar_perfil():
    eu = operador_atual()
    dados = request.get_json(silent=True)
    if not dados:
        dados = {}

    # se o campo não veio, mantenho o que já estava
    nome = dados.get("nome", eu["nome"]).strip()
    email = dados.get("email", eu["email"]).strip().lower()
    turno = dados.get("turno", eu["turno"])
    nova_senha = dados.get("nova_senha")
    senha_atual = dados.get("senha_atual", "")

    # validações
    if len(nome) < 3:
        return jsonify(erro="nome deve ter ao menos 3 caracteres"), 400
    if not REGEX_EMAIL.match(email):
        return jsonify(erro="e-mail inválido"), 400
    if turno not in TURNOS:
        return jsonify(erro="turno inválido"), 400

    # email não pode ser de outro operador
    outro_com_esse_email = query(
        "SELECT id FROM operadores WHERE email = ? AND id != ?", (email, eu["id"]), one=True
    )
    if outro_com_esse_email:
        return jsonify(erro="e-mail já utilizado por outro operador"), 409

    # pra trocar a senha é obrigatório digitar a senha atual
    hash_novo = None
    if nova_senha:
        if len(nova_senha) < 6:
            return jsonify(erro="nova senha deve ter ao menos 6 caracteres"), 400
        registro = query("SELECT senha_hash FROM operadores WHERE id = ?", (eu["id"],), one=True)
        if not check_password_hash(registro["senha_hash"], senha_atual):
            return jsonify(erro="senha atual incorreta"), 403
        hash_novo = generate_password_hash(nova_senha, method="pbkdf2:sha256")

    if hash_novo:
        execute(
            "UPDATE operadores SET nome = ?, email = ?, turno = ?, senha_hash = ?, atualizado_em = ? WHERE id = ?",
            (nome, email, turno, hash_novo, agora(), eu["id"]),
        )
    else:
        execute(
            "UPDATE operadores SET nome = ?, email = ?, turno = ?, atualizado_em = ? WHERE id = ?",
            (nome, email, turno, agora(), eu["id"]),
        )

    return jsonify(mensagem="Perfil atualizado", operador=operador_atual())
