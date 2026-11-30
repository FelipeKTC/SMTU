import json
import queue
import threading

from flask import Blueprint, Response

from app.auth import login_required

stream_bp = Blueprint("stream", __name__)

# canal de notificações em tempo real (SSE). cada navegador conectado
# tem uma fila; quando alguém chama broadcast, o evento cai em todas
# as filas e o gerador escreve no formato de evento do SSE
clientes = []
lock = threading.Lock()


def broadcast(evento, dados):
    # manda um evento pra todos os navegadores conectados
    texto = json.dumps(dados, ensure_ascii=False)
    with lock:
        copia_das_filas = []
        for fila in clientes:
            copia_das_filas.append(fila)
    for fila in copia_das_filas:
        fila.put_nowait((evento, texto))


@stream_bp.get("/api/stream")
@login_required
def stream():
    # o navegador abre essa rota com EventSource e fica recebendo eventos.
    # a cada 15s sem evento mando um ping pra conexão não morrer
    fila = queue.Queue()
    with lock:
        clientes.append(fila)

    def gerador():
        try:
            yield ": conectado\n\n"
            while True:
                try:
                    evento, texto = fila.get(timeout=15)
                    yield "event: " + evento + "\ndata: " + texto + "\n\n"
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            # quando o navegador desconecta, tiro a fila da lista
            with lock:
                if fila in clientes:
                    clientes.remove(fila)

    return Response(
        gerador(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
