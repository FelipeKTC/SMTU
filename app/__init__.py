import os
import time
from datetime import datetime

from flask import Flask, session, send_from_directory, jsonify


def create_app(config_overrides=None):
    app = Flask(
        __name__,
        static_folder="../static",
        static_url_path="/",
    )

    app.config["SECRET_KEY"] = os.environ.get("TRAFEGO_SECRET_KEY", "dev-smtu-chave-insegura-troque-em-producao")
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # RNF2.2: sessão expira depois de 30 minutos sem uso
    app.config["SESSION_TTL_MINUTES"] = 30

    if config_overrides:
        for chave, valor in config_overrides.items():
            app.config[chave] = valor

    app.json.ensure_ascii = False

    # expira a sessão do operador se ele ficou parado demais (RNF2.2).
    # roda antes de toda requisição
    @app.before_request
    def expira_sessao_inativa():
        if session.get("operador_id"):
            ultima = session.get("ultima_atividade")
            agora = time.time()
            limite = app.config["SESSION_TTL_MINUTES"] * 60
            if ultima is None or (agora - ultima) > limite:
                session.clear()
            else:
                session["ultima_atividade"] = agora

    # rotas da API
    from app.routes.auth_routes import auth_bp
    from app.routes.ocorrencias import ocorrencias_bp
    from app.routes.cameras import cameras_bp
    from app.routes.stats import stats_bp
    from app.routes.stream import stream_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(ocorrencias_bp)
    app.register_blueprint(cameras_bp)
    app.register_blueprint(stats_bp)
    app.register_blueprint(stream_bp)

    # página única (a navegação entre telas é feita por javascript)
    @app.route("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    return app
