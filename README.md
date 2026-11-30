# SMTU — Sistema de Monitoramento de Tráfego Urbano (MVP)

**Autor:** Felipe Kenji Tamagawa Cochofel
**Disciplina:** ECOT11A — Laboratório de Engenharia de Software I (UNIFEI)

---

## Descrição da proposta

Sistema para a central de controle de tráfego da prefeitura que monitora câmeras
de segurança urbanas e detecta automaticamente anomalias de tráfego
(**acidentes**, **veículos parados** e **congestionamentos severos**). Ao detectar
uma anomalia, o sistema dispara um **alerta visual e sonoro em tempo real** no
dashboard com o mapa da cidade; o operador abre o modal com o feed da câmera
(caixa delimitadora sobre a anomalia), avalia a imagem e então **confirma a
ocorrência (acionando agentes de trânsito)** ou **descarta o falso positivo**
(registrando amostra anônima para retreino da IA).

O acesso é restrito a operadores cadastrados (login/senha). O sistema **não
realiza fiscalização**, sem leitura de placas e sem multas automáticas (RN1).

> **Nota do MVP:** o módulo de visão computacional é representado por um
> **motor de detecção simulado** (thread com regras probabilísticas e regra
> automatizada de densidade → congestionamento). A substituição por inferência
> real (OpenCV/YOLO sobre RTSP) está prevista na seção *Evolução do Sistema*
> do documento de requisitos.

## Níveis de complexidade cobertos

| Nível | Funcionalidades |
|---|---|
| **Básico** | Cadastro e login com hash de senha; dashboard com mapa da cidade e câmeras plotadas; alerta visual (pino piscando) + sonoro em tempo real; modal de validação com a descrição textual do quadro da câmera (cena + coordenadas da caixa delimitadora) |
| **Intermediário** | Edição e gerenciamento de perfil do operador (dados + senha); persistência dinâmica em banco SQLite; CRUD completo de ocorrências (criar/listar com filtros/editar/excluir) com máquina de estados validada no servidor |
| **Avançado** | Regras de negócio automatizadas (densidade ≥ 80% ⇒ congestionamento; transições de estado rejeitadas se inválidas; despacho de agentes; fila de retreino); notificações em tempo real via SSE; dashboard de estatísticas com gráficos dinâmicos; resiliência (cache local + reconexão a cada 5 s — RNF2.3) e simulação de queda de câmera (RS1) |

## Tecnologias

- **Python 3.11** + **Flask** (API REST + SSE)
- **SQLite** (persistência, via biblioteca padrão `sqlite3` — zero dependências nativas)
- **HTML/CSS/JavaScript puro** (SPA sem build e sem CDN — funciona offline)
- **pytest** (testes de unidade e integração de API)
- Web Audio API (bipe de alerta sintetizado), SVG (mapa e gráficos); o quadro da câmera é apresentado como **descrição textual** do que a IA "veria" (cena + coordenadas da bounding box)

## Como executar

Pré-requisito: **Python 3.10+** instalado.

```bash
# 1. Entre na pasta do projeto
cd sistema-monitoramento-trafego

# 2. Crie e ative um ambiente virtual (opcional, recomendado)
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Execute o sistema
python app.py
```

Acesse **http://127.0.0.1:5000** no navegador.

### Credenciais de demonstração

| Login | Senha | Perfil |
|---|---|---|
| `admin` | `admin123` | Administrador da Central |
| `operador` | `op12345` | Operador Exemplo |

Também é possível criar novas contas na aba **"Cadastrar operador"** da tela de login.

### Rodando os testes

```bash
python -m pytest tests/ -v
```

A suíte cobre: máquina de estados (RN3), autenticação e expiração de sessão
(RNF2.2), CRUD da API com regras de negócio (RS1) e o motor de detecção (RF01).

## Roteiro de demonstração sugerido

1. Faça login e observe o **dashboard**: mapa com as 8 câmeras, barras de
   densidade de fluxo e alertas ativos piscando em vermelho.
2. Aguarde alguns segundos, o motor de IA gera novas ocorrências e o alerta
   **pisca + toca o bipe** no instante da detecção (ajuste o volume no topo).
3. Clique no pino da câmera em alerta (ou no card do painel esquerdo): o modal
   abre com a **descrição textual do quadro analisado pela IA**, conteúdo da
   cena e coordenadas da caixa delimitadora sobre a anomalia.
4. **Confirmar Ocorrência e Acionar Agentes** → status "Atendido" + registro de
   despacho; ou **Descartar Falso Positivo** → amostra anônima vai para a fila
   de retreino (visível em Estatísticas).
5. Abra **Ocorrências**: CRUD completo com filtros por status/tipo, criação
   manual, edição e exclusão conforme as regras.
6. Em **Estatísticas**: cartões (pendentes, atendidas 24 h, taxa de falsos
   positivos, tempo médio de validação) e gráficos dinâmicos.
7. Em **Perfil**: altere nome/e-mail/turno e a senha (exige senha atual).
8. Para demonstrar a exceção do cenário RS1 (queda de sinal), use:
   `POST /api/cameras/1/simular` com corpo `{"online": false}` ou aguarde o
   motor simular a queda sozinho; o modal exibirá *"Sinal da câmera
   indisponível, exibindo último frame capturado"*.
9. Derrube o servidor (`Ctrl+C`) e reinicie-o para ver o **cache local +
   reconexão** (RNF2.3) em ação.

## Estrutura do projeto

```
sistema-monitoramento-trafego/
├── app.py                    # ponto de entrada (servidor + motor IA)
├── requirements.txt
├── app/
│   ├── __init__.py           # factory Flask + expiração de sessão (RNF2.2)
│   ├── database.py           # esquema SQLite + seed
│   ├── auth.py               # hash PBKDF2, sessão, login_required
│   ├── state_machine.py      # máquina de estados da ocorrência (RN3)
│   ├── ia_engine.py          # motor de detecção simulado (thread)
│   └── routes/
│       ├── auth_routes.py    # cadastro/login/logout/perfil
│       ├── ocorrencias.py    # CRUD + transições + despacho
│       ├── cameras.py        # estado do mapa + simulação de queda
│       ├── stats.py          # dados dos dashboards
│       └── stream.py         # SSE (notificações em tempo real)
├── static/                   # SPA (HTML/CSS/JS puro, sem CDN)
├── tests/                    # pytest (36 testes)
└── docs/                     # documento de requisitos (PDF) + diagramas
```

## Documentação

O documento completo de requisitos (com os 4 diagramas UML, arquitetura,
planejamento Kanban e planos de teste) está em
`docs/Documento_de_Requisitos_Sistema_Monitoramento_Trafego.pdf`.
