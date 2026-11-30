from functools import wraps

from flask import session, jsonify

from app.database import query


def operador_atual():
    # devolve o operador que está logado na sessão, ou None.
    # nunca devolve o hash da senha
    id_na_sessao = session.get("operador_id")
    if not id_na_sessao:
        return None
    return query(
        "SELECT id, nome, email, login, turno, criado_em, atualizado_em FROM operadores WHERE id = ?",
        (id_na_sessao,),
        one=True,
    )


def login_required(funcao):
    # decorator pra colocar nas rotas que precisam de login.
    # sem login devolve 401
    @wraps(funcao)
    def wrapper(*args, **kwargs):
        if operador_atual() is None:
            return jsonify(erro="Não autenticado. Faça login para acessar o sistema."), 401
        return funcao(*args, **kwargs)

    return wrapper
