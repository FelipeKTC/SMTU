"""
Sistema de Monitoramento de Tráfego Urbano (SMTU) — MVP
ECOT11A - Laboratório de Engenharia de Software I — UNIFEI
Autor: Felipe Kenji Tamagawa Cochofel

Ponto de entrada da aplicação: cria o app Flask, prepara o banco de
dados, inicia o motor de detecção (IA simulada) e sobe o servidor.
"""
from app import create_app
from app.database import init_db, seed_db, db_path
from app.ia_engine import IaEngine
from app.routes.stream import broadcast


def main():
    app = create_app()
    init_db()
    seed_db()

    engine = IaEngine(broadcast, interval=4.0)
    engine.start()

    print("=" * 62)
    print(" SMTU — Sistema de Monitoramento de Tráfego Urbano (MVP)")
    print("=" * 62)
    print(f" Banco de dados : {db_path()}")
    print(" Acesse         : http://127.0.0.1:5000")
    print(" Credenciais    : admin / admin123   |   operador / op12345")
    print(" Encerre com    : Ctrl+C")
    print("=" * 62)

    try:
        app.run(host="127.0.0.1", port=5000, threaded=True)
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()


if __name__ == "__main__":
    main()
