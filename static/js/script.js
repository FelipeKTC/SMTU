
// ============================================================
// SMTU - script da página única (login, dashboard, ocorrências,
// estatísticas e perfil). tudo em um arquivo mesmo, sem módulos
// ============================================================

// ---------- helpers gerais ----------

function $(seletor) {
    return document.querySelector(seletor);
}

// função pra chamar a API. devolve { ok, status, dados }
async function chamarApi(url, opcoes) {
    if (!opcoes) {
        opcoes = {};
    }
    let init = { credentials: "same-origin", method: opcoes.metodo || "GET" };
    if (opcoes.corpo) {
        init.headers = { "Content-Type": "application/json" };
        init.body = JSON.stringify(opcoes.corpo);
    }
    let resposta = await fetch(url, init);

    let dados = null;
    try {
        dados = await resposta.json();
    } catch (e) {
        dados = null;
    }

    return { ok: resposta.ok, status: resposta.status, dados: dados };
}

function tratarErro(r) {
    // sessão expirou -> volta pro login. outros erros -> mostra o toast
    if (r.status === 401) {
        voltarAoLogin("Sessão expirada após 30 min de inatividade (RNF2.2). Faça login novamente.");
        return;
    }
    let mensagem = "erro inesperado";
    if (r.dados && r.dados.erro) {
        mensagem = r.dados.erro;
    }
    toast("Falha: " + mensagem, "alerta");
}

// ---------- estado global da página ----------

let estado = {
    usuario: null,
    cameras: [],
    ocorrencias: [],
    vista: "dashboard",
    feed: null, // a ocorrência que está aberta no modal agora
};

let timerDoToast = null;
let timerLembrete = null;
let eventSource = null;

// ---------- toast ----------

function toast(mensagem, tipo, duracao) {
    if (!duracao) {
        duracao = 4500;
    }
    let el = $("#toast");
    el.textContent = mensagem;
    if (tipo === "alerta") {
        el.classList.add("alerta");
    } else {
        el.classList.remove("alerta");
    }
    el.hidden = false;
    if (timerDoToast) {
        clearTimeout(timerDoToast);
    }
    timerDoToast = setTimeout(function () {
        el.hidden = true;
    }, duracao);
}

function tempoDecorrido(criadoEm) {
    let ms = Date.now() - new Date(criadoEm.replace(" ", "T")).getTime();
    let minutos = Math.floor(ms / 60000);
    if (minutos < 1) {
        return "agora";
    }
    if (minutos < 60) {
        return "há " + minutos + " min";
    }
    let horas = Math.floor(minutos / 60);
    return "há " + horas + " h " + (minutos % 60) + " min";
}

function ocorrenciasAtivas() {
    // ocorrências que ainda precisam de atenção do operador
    let ativas = [];
    for (let i = 0; i < estado.ocorrencias.length; i++) {
        let o = estado.ocorrencias[i];
        if (o.status === "Pendente" || o.status === "Em Avaliação") {
            ativas.push(o);
        }
    }
    return ativas;
}

function substituirOcorrencia(nova) {
    // troca a ocorrência na lista (ou coloca no começo se é nova)
    let posicao = -1;
    for (let i = 0; i < estado.ocorrencias.length; i++) {
        if (estado.ocorrencias[i].id === nova.id) {
            posicao = i;
            break;
        }
    }
    if (posicao >= 0) {
        estado.ocorrencias[posicao] = nova;
    } else {
        estado.ocorrencias.unshift(nova);
    }
}

// ---------- cache local (RNF2.3) ----------

function salvarCache() {
    let dados = {
        cameras: estado.cameras,
        ocorrencias: estado.ocorrencias,
        ts: Date.now(),
    };
    localStorage.setItem("smtu_cache", JSON.stringify(dados));
}

function usarCache() {
    // desenha a tela com o último estado salvo enquanto os dados novos não chegam
    let bruto = localStorage.getItem("smtu_cache");
    if (!bruto) {
        return false;
    }
    let cache = JSON.parse(bruto);
    if (!cache.cameras || cache.cameras.length === 0) {
        return false;
    }
    estado.cameras = cache.cameras;
    estado.ocorrencias = cache.ocorrencias;
    if (!estado.ocorrencias) {
        estado.ocorrencias = [];
    }
    renderDashboard();
    return true;
}

// ---------- login / sessão ----------

function mostrarLogin() {
    $("#app").hidden = true;
    $("#view-login").hidden = false;
}

function voltarAoLogin(motivo) {
    fecharFeed(true);
    if (eventSource) {
        eventSource.close();
        eventSource = null;
    }
    clearInterval(timerLembrete);
    estado.usuario = null;
    mostrarLogin();
    if (motivo) {
        $("#login-erro").textContent = motivo;
        $("#login-erro").hidden = false;
    }
}

function entrarApp(usuario) {
    estado.usuario = usuario;
    $("#view-login").hidden = true;
    $("#app").hidden = false;
    $("#usuario").textContent = usuario.nome + " · " + usuario.turno;
    usarCache(); // desenha com o cache enquanto os dados novos não chegam
    atualizarTudo();
    conectarStream();
}

async function verificarSessao() {
    // quando abre a página, pergunta ao servidor se já existe sessão ativa
    try {
        let r = await chamarApi("/api/auth/sessao");
        if (r.ok && r.dados.autenticado) {
            entrarApp(r.dados.operador);
        } else {
            mostrarLogin();
        }
    } catch (e) {
        mostrarLogin();
    }
}

function alternarAbaLogin(mostrarLogin_) {
    if (mostrarLogin_) {
        $("#tab-login").classList.add("active");
        $("#tab-cadastro").classList.remove("active");
        $("#form-login").hidden = false;
        $("#form-cadastro").hidden = true;
    } else {
        $("#tab-login").classList.remove("active");
        $("#tab-cadastro").classList.add("active");
        $("#form-login").hidden = true;
        $("#form-cadastro").hidden = false;
    }
    $("#login-erro").hidden = true;
    $("#cadastro-erro").hidden = true;
}

// ---------- alerta sonoro (Web Audio, sem arquivo de som) ----------

let contextoAudio = null;
let volumeAtual = 0.6;

function definirVolume(valor) {
    // valor vem de 0 a 100 do slider
    volumeAtual = valor / 100;
}

function bip(frequencia, duracao, atraso) {
    if (volumeAtual <= 0) {
        return;
    }
    if (contextoAudio === null) {
        contextoAudio = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (contextoAudio.state === "suspended") {
        contextoAudio.resume();
    }
    let osc = contextoAudio.createOscillator();
    let ganho = contextoAudio.createGain();
    let t0 = contextoAudio.currentTime + atraso;
    osc.type = "square";
    osc.frequency.value = frequencia;
    ganho.gain.setValueAtTime(0.0001, t0);
    ganho.gain.exponentialRampToValueAtTime(Math.max(0.001, volumeAtual * 0.5), t0 + 0.02);
    ganho.gain.exponentialRampToValueAtTime(0.0001, t0 + duracao);
    osc.connect(ganho);
    ganho.connect(contextoAudio.destination);
    osc.start(t0);
    osc.stop(t0 + duracao + 0.05);
}

function tocarAlertaSonoro() {
    // 3 bipes quando chega alerta novo (RS1, passo 2)
    bip(988, 0.16, 0);
    bip(988, 0.16, 0.22);
    bip(1319, 0.30, 0.44);
}

function tocarLembrete() {
    // bipe mais fraco enquanto ainda tem alerta pendente
    bip(784, 0.15, 0);
}

// ---------- mapa da cidade (SVG) ----------

function corDensidade(d) {
    if (d >= 0.8) {
        return "#cc4125";
    }
    if (d >= 0.5) {
        return "#e8a33d";
    }
    return "#4a90d9";
}

const FUNDO_MAPA = `
  <rect x="0" y="0" width="1000" height="620" fill="#fafafa"/>

  <!-- ribeirão (margem direita, fora do traçado das ruas) -->
  <path d="M 985 10 C 950 120, 988 220, 958 330 C 938 420, 985 480, 960 585 C 950 612, 958 618, 956 620"
        fill="none" stroke="#9dc3e6" stroke-width="14" stroke-linecap="round"/>
  <text x="992" y="330" font-size="12" fill="#4a7ab5" transform="rotate(90 992 330)">Ribeirão</text>

  <!-- ruas secundárias -->
  <g stroke="#c9c9c9" stroke-width="10" stroke-linecap="round">
    <line x1="175" y1="40" x2="175" y2="600"/>
    <line x1="760" y1="40" x2="760" y2="600"/>
    <line x1="760" y1="175" x2="794" y2="175"/>
    <line x1="40" y1="470" x2="920" y2="470"/>
    <path d="M 845 600 L 845 240 Q 845 213 830 213" fill="none"/>
  </g>

  <!-- avenidas principais -->
  <g stroke="#b0b0b0" stroke-width="18" stroke-linecap="round">
    <line x1="500" y1="40" x2="500" y2="600"/>
    <line x1="40" y1="305" x2="920" y2="305"/>
  </g>

  <!-- praça com canteiro central (Praça do Relógio) -->
  <circle cx="830" cy="175" r="40" fill="#b0b0b0"/>
  <circle cx="830" cy="175" r="20" fill="#dcefdc"/>

  <!-- faixas centrais -->
  <line x1="40" y1="305" x2="920" y2="305" stroke="#ffffff" stroke-width="2" stroke-dasharray="20 14"/>
  <line x1="500" y1="40" x2="500" y2="600" stroke="#ffffff" stroke-width="2" stroke-dasharray="20 14"/>

  <!-- quadras (sempre entre as ruas, sem cruzamentos) -->
  <g fill="#e9e9e9" stroke="#dcdcdc" stroke-width="1">
    <rect x="52"  y="52"  width="86"  height="216" rx="4"/>
    <rect x="214" y="52"  width="247" height="216" rx="4"/>
    <rect x="537" y="52"  width="184" height="216" rx="4"/>
    <rect x="797" y="52"  width="110" height="70"  rx="4"/>
    <rect x="52"  y="342" width="86"  height="90"  rx="4"/>
    <rect x="214" y="342" width="247" height="90"  rx="4"/>
    <rect x="52"  y="507" width="86"  height="90"  rx="4"/>
    <rect x="214" y="507" width="247" height="90"  rx="4"/>
    <rect x="537" y="507" width="184" height="90"  rx="4"/>
  </g>

  <!-- parque (ocupa uma quadra inteira) -->
  <rect x="537" y="342" width="184" height="90" rx="6" fill="#dcefdc" stroke="#b7d8b7" stroke-width="1"/>
  <text x="629" y="392" text-anchor="middle" font-size="13" fill="#2f7d3b">Parque Central</text>

  <!-- nomes das vias -->
  <text x="512" y="60"  font-size="13" fill="#777777">Av. Central</text>
  <text x="60"  y="293" font-size="13" fill="#777777">Av. Leste-Oeste</text>
`;

function desenharMapa(svg, cameras, aoClicar) {
    let htmlPinos = "";
    for (let i = 0; i < cameras.length; i++) {
        let c = cameras[i];
        let cor = "#2e8b57";
        if (!c.online) {
            cor = "#999999";
        } else if (c.alertas_ativos > 0) {
            cor = "#cc3333";
        }
        let classe = "pin";
        if (c.online && c.alertas_ativos > 0) {
            classe = "pin pisca";
        }
        let textoSemSinal = "";
        if (!c.online) {
            textoSemSinal = '<text x="0" y="34" text-anchor="middle" font-size="11" fill="#cc3333" font-weight="bold">sem sinal</text>';
        }
        htmlPinos += '<g class="' + classe + '" data-id="' + c.id + '" transform="translate(' + c.mapa_x + ',' + c.mapa_y + ')">'
            + '<title>' + c.codigo + " — " + c.nome + (c.online ? "" : " (SEM SINAL)") + " · densidade " + (c.densidade * 100).toFixed(0) + '%</title>'
            + '<rect x="22" y="-5" width="36" height="10" rx="2" fill="#ffffff" stroke="#b5b5b5" stroke-width="1"/>'
            + '<rect x="22" y="-5" width="' + (36 * Math.max(0.03, c.densidade)) + '" height="10" rx="2" fill="' + corDensidade(c.densidade) + '"/>'
            + '<circle r="15" fill="' + cor + '" stroke="#ffffff" stroke-width="2.5"/>'
            + '<text y="4.5" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#ffffff">' + c.codigo.split("-")[1] + "</text>"
            + '<text x="-16" y="-16" text-anchor="end" font-size="11.5" fill="#555555" font-weight="bold">' + c.codigo + "</text>"
            + textoSemSinal
            + "</g>";
    }
    svg.innerHTML = FUNDO_MAPA + htmlPinos;

    // liga o clique de cada pino
    let pinos = svg.querySelectorAll(".pin");
    for (let i = 0; i < pinos.length; i++) {
        let pino = pinos[i];
        let idDaCamera = parseInt(pino.getAttribute("data-id"));
        pino.addEventListener("click", function () {
            aoClicar(idDaCamera);
        });
    }
}

// ---------- quadro da câmera (texto do que a IA "veria") ----------

function nivelFluxo(d) {
    if (d >= 0.8) {
        return "intenso";
    }
    if (d >= 0.5) {
        return "moderado";
    }
    return "leve";
}

function textoDaAnomalia(tipo) {
    if (tipo === "Acidente") {
        return "colisão entre dois veículos no centro da imagem";
    }
    if (tipo === "Veículo Parado") {
        return "veículo imóvel na pista, com pisca-alerta acionado";
    }
    if (tipo === "Congestionamento") {
        return "fila de veículos parados ocupando as duas pistas";
    }
    return "padrão anômalo no fluxo";
}

function descreverQuadro(el, camera, ocorrencia) {
    // monta a descrição textual do quadro da câmera (laudo do classificador)
    let veiculos = Math.max(2, Math.round(3 + camera.densidade * 16 + Math.random() * 4));
    let horaAgora = new Date().toLocaleTimeString("pt-BR");

    let linhas = [];

    if (!camera.online) {
        linhas.push("*** SEM SINAL — ULTIMO FRAME CAPTURADO ***");
        linhas.push("Câmera: " + camera.codigo + " — " + camera.nome);
        linhas.push("Horário do último frame: " + horaAgora);
        linhas.push("");
    } else {
        linhas.push("Câmera: " + camera.codigo + " — " + camera.nome);
        linhas.push("Transmissão ao vivo — frame às " + horaAgora);
        linhas.push("");
    }

    linhas.push("Descrição do quadro analisado pela IA:");
    linhas.push(
        "  Via com 2 pistas em sentido único, fluxo " + nivelFluxo(camera.densidade) +
        " (densidade " + (camera.densidade * 100).toFixed(0) + "%)," +
        " aproximadamente " + veiculos + " veículos no quadro."
    );

    if (ocorrencia && ocorrencia.tipo) {
        let x1 = 170 + Math.floor(Math.random() * 60);
        let y1 = 110 + Math.floor(Math.random() * 40);
        let larguraCaixa = 140;
        let alturaCaixa = 90;
        if (ocorrencia.tipo === "Congestionamento") {
            larguraCaixa = 340;
            alturaCaixa = 120;
        }
        linhas.push("  ANOMALIA DETECTADA: " + ocorrencia.tipo + " — " + textoDaAnomalia(ocorrencia.tipo) + ".");
        linhas.push("  Caixa delimitadora (alto contraste): x=" + x1 + ".." + (x1 + larguraCaixa) + ", y=" + y1 + ".." + (y1 + alturaCaixa) + ".");
        if (ocorrencia.origem === "IA") {
            linhas.push("  Confiança da classificação: " + (ocorrencia.confianca * 100).toFixed(0) + "%.");
        } else {
            linhas.push("  Ocorrência registrada manualmente por operador (confiança: relato humano).");
        }
    } else {
        linhas.push("  Nenhuma anomalia identificada neste quadro.");
    }

    if (!camera.online) {
        linhas.push("");
        linhas.push("A transmissão ao vivo ficará indisponível até o restabelecimento do sinal.");
    }

    el.textContent = linhas.join("\n");
}

// ---------- gráficos (SVG montado na mão) ----------

function graficoBarras(container, pares, cor, altura) {
    if (!altura) {
        altura = 240;
    }
    if (pares.length === 0) {
        container.innerHTML = '<p class="vazio">Sem dados.</p>';
        return;
    }

    // acha o maior valor pra escalar as barras
    let maior = 1;
    for (let i = 0; i < pares.length; i++) {
        if (pares[i].valor > maior) {
            maior = pares[i].valor;
        }
    }

    let largura = Math.max(320, pares.length * 92);
    let margemEsq = 36;
    let margemDir = 10;
    let margemSup = 26;
    let margemInf = 40;
    let areaLargura = largura - margemEsq - margemDir;
    let areaAltura = altura - margemSup - margemInf;
    let passo = areaLargura / pares.length;
    let larguraBarra = Math.min(56, passo * 0.55);

    let svg = '<svg viewBox="0 0 ' + largura + ' ' + altura + '" role="img">';

    // linhas de grade com os números do eixo Y
    for (let i = 0; i <= 4; i++) {
        let y = margemSup + (areaAltura * i) / 4;
        let valor = Math.round(maior * (1 - i / 4));
        svg += '<line x1="' + margemEsq + '" y1="' + y + '" x2="' + (largura - margemDir) + '" y2="' + y + '" stroke="#d9d9d9" stroke-width="1"/>';
        svg += '<text x="' + (margemEsq - 6) + '" y="' + (y + 4) + '" font-size="11" fill="#666666" text-anchor="end">' + valor + "</text>";
    }

    // barras
    for (let i = 0; i < pares.length; i++) {
        let alturaBarra = (pares[i].valor / maior) * areaAltura;
        if (pares[i].valor > 0 && alturaBarra < 4) {
            alturaBarra = 4;
        }
        let x = margemEsq + i * passo + (passo - larguraBarra) / 2;
        let y = margemSup + areaAltura - alturaBarra;
        svg += '<rect x="' + x + '" y="' + y + '" width="' + larguraBarra + '" height="' + alturaBarra + '" rx="2" fill="' + cor + '">'
            + "<title>" + pares[i].rotulo + ": " + pares[i].valor + "</title></rect>";
        svg += '<text x="' + (x + larguraBarra / 2) + '" y="' + (y - 6) + '" font-size="12" font-weight="bold" fill="#333333" text-anchor="middle">' + pares[i].valor + "</text>";

        // rótulo embaixo (se tiver espaço, quebro em várias linhas)
        let pedacos = String(pares[i].rotulo).split(" ");
        for (let j = 0; j < pedacos.length; j++) {
            svg += '<text x="' + (x + larguraBarra / 2) + '" y="' + (altura - 22 + j * 13) + '" font-size="11" fill="#666666" text-anchor="middle">' + pedacos[j] + "</text>";
        }
    }

    svg += "</svg>";
    container.innerHTML = svg;
}

function graficoLinha(container, serie, altura) {
    if (!altura) {
        altura = 230;
    }
    if (serie.length === 0) {
        container.innerHTML = '<p class="vazio">Sem dados.</p>';
        return;
    }

    let largura = 920;
    let margemEsq = 36;
    let margemDir = 16;
    let margemSup = 20;
    let margemInf = 34;
    let areaLargura = largura - margemEsq - margemDir;
    let areaAltura = altura - margemSup - margemInf;

    let maior = 1;
    for (let i = 0; i < serie.length; i++) {
        if (serie[i].n > maior) {
            maior = serie[i].n;
        }
    }

    function pontoX(i) {
        return margemEsq + (areaLargura * i) / (serie.length - 1);
    }
    function pontoY(n) {
        return margemSup + areaAltura - (n / maior) * areaAltura;
    }

    // linha
    let caminhoLinha = "";
    for (let i = 0; i < serie.length; i++) {
        if (i > 0) {
            caminhoLinha += " L ";
        } else {
            caminhoLinha += "M ";
        }
        caminhoLinha += pontoX(i) + " " + pontoY(serie[i].n);
    }
    // área embaixo da linha
    let caminhoArea = caminhoLinha + " L " + pontoX(serie.length - 1) + " " + (margemSup + areaAltura) + " L " + pontoX(0) + " " + (margemSup + areaAltura) + " Z";

    let svg = '<svg viewBox="0 0 ' + largura + ' ' + altura + '" role="img">';
    for (let i = 0; i <= 3; i++) {
        let y = margemSup + (areaAltura * i) / 3;
        svg += '<line x1="' + margemEsq + '" y1="' + y + '" x2="' + (largura - margemDir) + '" y2="' + y + '" stroke="#d9d9d9"/>';
        svg += '<text x="' + (margemEsq - 6) + '" y="' + (y + 4) + '" font-size="11" fill="#666666" text-anchor="end">' + Math.round(maior * (1 - i / 3)) + "</text>";
    }
    svg += '<path d="' + caminhoArea + '" fill="rgba(68, 114, 196, 0.12)"/>';
    svg += '<path d="' + caminhoLinha + '" fill="none" stroke="#4472c4" stroke-width="2" stroke-linejoin="round"/>';

    for (let i = 0; i < serie.length; i++) {
        svg += '<circle cx="' + pontoX(i) + '" cy="' + pontoY(serie[i].n) + '" r="3" fill="#4472c4"><title>' + serie[i].hora + ": " + serie[i].n + "</title></circle>";
        if (i % 3 === 0) {
            svg += '<text x="' + pontoX(i) + '" y="' + (altura - 12) + '" font-size="11" fill="#666666" text-anchor="middle">' + serie[i].hora + "</text>";
        }
    }

    svg += "</svg>";
    container.innerHTML = svg;
}

// ---------- carregamento de dados ----------

async function atualizarTudo() {
    // busca câmeras e ocorrências e redesenha o dashboard
    let rCameras = await chamarApi("/api/cameras");
    let rOcorrencias = await chamarApi("/api/ocorrencias");

    if (rCameras.ok && rOcorrencias.ok) {
        estado.cameras = rCameras.dados.cameras;
        estado.ocorrencias = rOcorrencias.dados.ocorrencias;
        salvarCache();
        renderDashboard();
    } else {
        if (rCameras.status === 401) {
            tratarErro(rCameras);
        } else if (rOcorrencias.status === 401) {
            tratarErro(rOcorrencias);
        } else {
            toast("Falha ao atualizar os dados da central", "alerta");
        }
    }
}

async function carregarOcorrencias() {
    let r = await chamarApi("/api/ocorrencias");
    if (r.ok) {
        estado.ocorrencias = r.dados.ocorrencias;
        salvarCache();
        renderTabela();
    } else {
        tratarErro(r);
    }
}

// ---------- dashboard ----------

function renderDashboard() {
    if (estado.cameras.length === 0) {
        return;
    }
    desenharMapa($("#mapa"), estado.cameras, function (cameraId) {
        // clicou num pino: se a câmera tiver alerta ativo, abre o modal
        let ativa = null;
        let ativas = ocorrenciasAtivas();
        for (let i = 0; i < ativas.length; i++) {
            if (ativas[i].camera_id === cameraId) {
                ativa = ativas[i];
                break;
            }
        }
        if (ativa) {
            abrirFeed(ativa);
        } else {
            let cam = null;
            for (let i = 0; i < estado.cameras.length; i++) {
                if (estado.cameras[i].id === cameraId) {
                    cam = estado.cameras[i];
                    break;
                }
            }
            toast(cam.codigo + " — " + cam.nome + ": sem alerta ativo (densidade " + (cam.densidade * 100).toFixed(0) + "%)");
        }
    });
    renderAlertas();
}

function renderAlertas() {
    let ativas = ocorrenciasAtivas();
    $("#badge-alertas").textContent = ativas.length;
    $("#sem-alertas").hidden = ativas.length > 0;

    let html = "";
    for (let i = 0; i < ativas.length; i++) {
        let o = ativas[i];
        let classeExtra = "";
        if (o.status === "Em Avaliação") {
            classeExtra = " em-avaliacao";
        }
        let emAvaliacao = "";
        if (o.status === "Em Avaliação") {
            emAvaliacao = " · em avaliação";
        }
        html += '<li data-id="' + o.id + '" class="' + classeExtra + '">'
            + '<div class="al-topo">'
            + '<span class="al-tipo">' + o.tipo + "</span>"
            + '<span class="al-tempo">' + tempoDecorrido(o.criado_em) + "</span>"
            + "</div>"
            + '<span class="al-cam">' + o.camera_codigo + " — " + o.camera_nome + emAvaliacao + "</span>"
            + "</li>";
    }
    $("#lista-alertas").innerHTML = html;

    // clique em cada card de alerta
    let cards = $("#lista-alertas").querySelectorAll("li");
    for (let i = 0; i < cards.length; i++) {
        let card = cards[i];
        let idDaOcorrencia = parseInt(card.getAttribute("data-id"));
        card.addEventListener("click", function () {
            let o = null;
            for (let j = 0; j < estado.ocorrencias.length; j++) {
                if (estado.ocorrencias[j].id === idDaOcorrencia) {
                    o = estado.ocorrencias[j];
                    break;
                }
            }
            if (o) {
                abrirFeed(o);
            }
        });
    }
}

// ---------- tempo real (SSE) ----------

function setConectado(ok) {
    $("#conn-banner").hidden = ok;
}

function conectarStream() {
    if (eventSource) {
        eventSource.close();
    }
    eventSource = new EventSource("/api/stream");

    eventSource.onopen = function () {
        setConectado(true);
        atualizarTudo();
    };

    eventSource.onerror = function () {
        // RNF2.3: caiu a conexão -> mostra o banner e tenta de novo em 5 segundos
        setConectado(false);
        eventSource.close();
        eventSource = null;
        verificarSessaoAindaValida();
        setTimeout(conectarStream, 5000);
    };

    eventSource.addEventListener("nova_ocorrencia", function (ev) {
        let dados = JSON.parse(ev.data);
        let ocorrencia = dados.ocorrencia;
        estado.ocorrencias.unshift(ocorrencia);
        tocarAlertaSonoro();
        toast("ALERTA: " + ocorrencia.tipo + " — " + ocorrencia.camera_codigo + " (" + ocorrencia.camera_nome + ")", "alerta");
        salvarCache();
        renderDashboard();
        if (estado.vista === "ocorrencias") {
            renderTabela();
        }
    });

    eventSource.addEventListener("cameras_update", function (ev) {
        let dados = JSON.parse(ev.data);
        estado.cameras = dados.cameras;
        salvarCache();
        renderDashboard();

        // se o modal está aberto e a câmera dele caiu/voltou, atualiza o quadro (RS1)
        if (estado.feed) {
            let cam = null;
            for (let i = 0; i < estado.cameras.length; i++) {
                if (estado.cameras[i].id === estado.feed.camera.id) {
                    cam = estado.cameras[i];
                    break;
                }
            }
            if (cam && cam.online !== estado.feed.camera.online) {
                estado.feed.camera = cam;
                $("#feed-aviso").hidden = cam.online;
                descreverQuadro($("#feed-quadro"), cam, estado.feed.ocorrencia);
            }
        }
    });

    eventSource.addEventListener("ocorrencia_atualizada", function (ev) {
        let dados = JSON.parse(ev.data);
        let ocorrencia = dados.ocorrencia;
        substituirOcorrencia(ocorrencia);
        if (dados.mensagem) {
            toast(dados.mensagem);
        }
        salvarCache();
        renderDashboard();
        if (estado.vista === "ocorrencias") {
            renderTabela();
        }
        if (estado.feed && estado.feed.ocorrencia.id === ocorrencia.id) {
            estado.feed.ocorrencia = ocorrencia;
            renderModalFeed();
        }
    });

    eventSource.addEventListener("ocorrencia_excluida", function (ev) {
        let dados = JSON.parse(ev.data);
        let restantes = [];
        for (let i = 0; i < estado.ocorrencias.length; i++) {
            if (estado.ocorrencias[i].id !== dados.id) {
                restantes.push(estado.ocorrencias[i]);
            }
        }
        estado.ocorrencias = restantes;
        salvarCache();
        renderDashboard();
        if (estado.vista === "ocorrencias") {
            renderTabela();
        }
    });
}

async function verificarSessaoAindaValida() {
    // quando a conexão cai, checo se não foi porque a sessão expirou
    try {
        let r = await chamarApi("/api/auth/sessao");
        if (r.ok && r.dados.autenticado === false) {
            voltarAoLogin();
        }
    } catch (e) {
        // servidor fora mesmo, o banner de reconexão já está na tela
    }
}

// ---------- modal de validação (quadro da câmera) ----------

async function abrirFeed(ocorrencia) {
    // RN3: ocorrência só entra em "Em Avaliação" quando o operador abre o modal
    if (ocorrencia.status === "Pendente") {
        let r = await chamarApi("/api/ocorrencias/" + ocorrencia.id + "/transicao", {
            metodo: "POST",
            corpo: { evento: "abrir_avaliacao" },
        });
        if (!r.ok) {
            tratarErro(r);
            return;
        }
        ocorrencia = r.dados.ocorrencia;
        substituirOcorrencia(ocorrencia);
        renderAlertas();
    }

    let camera = null;
    for (let i = 0; i < estado.cameras.length; i++) {
        if (estado.cameras[i].id === ocorrencia.camera_id) {
            camera = estado.cameras[i];
            break;
        }
    }
    if (camera === null) {
        toast("Câmera não encontrada no estado atual", "alerta");
        return;
    }

    estado.feed = { ocorrencia: ocorrencia, camera: camera };
    renderModalFeed();
    $("#feed-aviso").hidden = camera.online;
    descreverQuadro($("#feed-quadro"), camera, ocorrencia);
    $("#modal-feed").showModal();
}

function renderModalFeed() {
    let o = estado.feed.ocorrencia;
    let camera = estado.feed.camera;

    $("#feed-titulo").textContent = o.tipo + " — " + camera.nome;
    let situacaoSinal = "sinal ativo";
    if (!camera.online) {
        situacaoSinal = "sem sinal";
    }
    $("#feed-camera").textContent = camera.codigo + " · IP " + camera.endereco_ip + " · " + situacaoSinal;
    $("#feed-tipo").textContent = o.tipo;
    $("#feed-status").textContent = o.status;
    $("#feed-status").setAttribute("data-status", o.status);

    if (o.origem === "IA") {
        $("#feed-confianca").textContent = "Confiança da IA: " + (o.confianca * 100).toFixed(0) + "%";
    } else {
        $("#feed-confianca").textContent = "Registro manual";
    }

    $("#feed-descricao").textContent = o.descricao || "Sem descrição adicional.";

    let validadoPor = "";
    if (o.operador_nome) {
        validadoPor = " · validada por " + o.operador_nome;
    }
    $("#feed-historico").textContent = "Registrada " + tempoDecorrido(o.criado_em) + validadoPor;

    let terminal = (o.status === "Atendido" || o.status === "Descartado");
    $("#btn-confirmar").disabled = o.status !== "Em Avaliação";
    $("#btn-descartar").disabled = o.status !== "Em Avaliação";
    $("#btn-confirmar").hidden = terminal;
    $("#btn-descartar").hidden = terminal;
}

async function aplicarTransicao(evento) {
    if (estado.feed === null) {
        return;
    }
    $("#btn-confirmar").disabled = true;
    $("#btn-descartar").disabled = true;

    let r = await chamarApi("/api/ocorrencias/" + estado.feed.ocorrencia.id + "/transicao", {
        metodo: "POST",
        corpo: { evento: evento },
    });

    if (r.ok) {
        substituirOcorrencia(r.dados.ocorrencia);
        salvarCache();
        renderDashboard();
        if (estado.vista === "ocorrencias") {
            renderTabela();
        }
        fecharFeed();
    } else {
        tratarErro(r);
        renderModalFeed();
    }
}

function fecharFeed(silencioso) {
    let dialog = $("#modal-feed");
    if (!dialog.open) {
        estado.feed = null;
        return;
    }
    let feed = estado.feed;
    dialog.close();
    estado.feed = null;

    // se fechou sem decidir, a ocorrência volta pra Pendente (alerta continua)
    if (!silencioso && feed && feed.ocorrencia.status === "Em Avaliação") {
        chamarApi("/api/ocorrencias/" + feed.ocorrencia.id + "/transicao", {
            metodo: "POST",
            corpo: { evento: "cancelar_avaliacao" },
        });
    }
}

// ---------- ocorrências (tabela / CRUD) ----------

function renderTabela() {
    let filtroStatus = $("#filtro-status").value;
    let filtroTipo = $("#filtro-tipo").value;

    // aplica os filtros
    let linhas = [];
    for (let i = 0; i < estado.ocorrencias.length; i++) {
        let o = estado.ocorrencias[i];
        if (filtroStatus !== "" && o.status !== filtroStatus) {
            continue;
        }
        if (filtroTipo !== "" && o.tipo !== filtroTipo) {
            continue;
        }
        linhas.push(o);
    }
    $("#tabela-vazia").hidden = linhas.length > 0;

    let html = "";
    for (let i = 0; i < linhas.length; i++) {
        let o = linhas[i];
        let terminal = (o.status === "Atendido" || o.status === "Descartado");

        let acoes = '<button class="btn outline" data-acao="ver" data-id="' + o.id + '">';
        if (terminal) {
            acoes += "Ver";
        } else {
            acoes += "Avaliar";
        }
        acoes += "</button>";
        if (!terminal) {
            acoes += '<button class="btn outline" data-acao="editar" data-id="' + o.id + '">Editar</button>';
        }
        if (o.status === "Pendente" || o.status === "Descartado") {
            acoes += '<button class="btn ghost" data-acao="excluir" data-id="' + o.id + '">Excluir</button>';
        }

        let confianca = "manual";
        if (o.origem === "IA") {
            confianca = (o.confianca * 100).toFixed(0) + "%";
        }

        html += "<tr>"
            + "<td>#" + o.id + "</td>"
            + "<td>" + o.tipo + "</td>"
            + "<td>" + o.camera_codigo + '<br><small class="meta">' + o.camera_nome + "</small></td>"
            + '<td><span class="chip-status" data-status="' + o.status + '">' + o.status + "</span></td>"
            + "<td>" + o.origem + "</td>"
            + "<td>" + confianca + "</td>"
            + "<td>" + o.criado_em + "</td>"
            + '<td><div class="acoes">' + acoes + "</div></td>"
            + "</tr>";
    }
    $("#corpo-tabela").innerHTML = html;
}

async function excluirOcorrencia(o) {
    let confirmou = confirm("Excluir a ocorrência #" + o.id + " (" + o.tipo + " em " + o.camera_codigo + ")?");
    if (!confirmou) {
        return;
    }
    let r = await chamarApi("/api/ocorrencias/" + o.id, { metodo: "DELETE" });
    if (r.ok) {
        let restantes = [];
        for (let i = 0; i < estado.ocorrencias.length; i++) {
            if (estado.ocorrencias[i].id !== o.id) {
                restantes.push(estado.ocorrencias[i]);
            }
        }
        estado.ocorrencias = restantes;
        salvarCache();
        renderTabela();
        toast("Ocorrência #" + o.id + " excluída");
    } else {
        tratarErro(r);
    }
}

function abrirEditar(o) {
    $("#editar-id").textContent = o.id;
    $("#editar-tipo").value = o.tipo;
    $("#editar-descricao").value = o.descricao || "";
    $("#editar-erro").hidden = true;
    $("#modal-editar").showModal();
}

// ---------- estatísticas ----------

async function carregarStats() {
    let r = await chamarApi("/api/stats");
    if (!r.ok) {
        tratarErro(r);
        return;
    }
    let s = r.dados;
    let resumo = s.resumo;

    // cartões de resumo
    let cartoes = [];
    cartoes.push({ rotulo: "Alertas ativos agora", valor: resumo.pendentes, cor: "#b3261e" });
    cartoes.push({ rotulo: "Atendidas (24 h)", valor: resumo.atendidas_24h, cor: "#1e7b34" });
    cartoes.push({ rotulo: "Total de ocorrências", valor: resumo.total, cor: "#222222" });

    let taxa = "—";
    if (resumo.taxa_falso_positivo !== null && resumo.taxa_falso_positivo !== undefined) {
        taxa = (resumo.taxa_falso_positivo * 100).toFixed(0) + "%";
    }
    cartoes.push({ rotulo: "Taxa de falsos positivos", valor: taxa, cor: "#9a6a00" });

    let tempoMedio = "—";
    if (resumo.tempo_medio_validacao_s !== null && resumo.tempo_medio_validacao_s !== undefined) {
        tempoMedio = resumo.tempo_medio_validacao_s.toFixed(0) + " s";
    }
    cartoes.push({ rotulo: "Tempo médio de validação", valor: tempoMedio, cor: "#1f6fb2" });
    cartoes.push({ rotulo: "Amostras p/ retreino", valor: resumo.retreinos, cor: "#555555" });

    let htmlCartoes = "";
    for (let i = 0; i < cartoes.length; i++) {
        htmlCartoes += '<div class="card"><div class="rotulo">' + cartoes[i].rotulo + '</div><div class="valor" style="color:' + cartoes[i].cor + '">' + cartoes[i].valor + "</div></div>";
    }
    $("#cards-resumo").innerHTML = htmlCartoes;

    // gráficos
    let paresTipo = [];
    let chavesTipo = ["Acidente", "Veículo Parado", "Congestionamento"];
    for (let i = 0; i < chavesTipo.length; i++) {
        paresTipo.push({ rotulo: chavesTipo[i], valor: s.por_tipo[chavesTipo[i]] });
    }
    graficoBarras($("#chart-tipo"), paresTipo, "#4472c4");

    let paresStatus = [];
    let chavesStatus = ["Pendente", "Em Avaliação", "Atendido", "Descartado"];
    for (let i = 0; i < chavesStatus.length; i++) {
        paresStatus.push({ rotulo: chavesStatus[i], valor: s.por_status[chavesStatus[i]] });
    }
    graficoBarras($("#chart-status"), paresStatus, "#70ad47");

    let paresCameras = [];
    for (let i = 0; i < s.top_cameras.length; i++) {
        paresCameras.push({ rotulo: s.top_cameras[i].codigo, valor: s.top_cameras[i].total });
    }
    graficoBarras($("#chart-cameras"), paresCameras, "#ed7d31");

    graficoLinha($("#chart-24h"), s.serie_24h);
}

// ---------- perfil ----------

async function carregarPerfil() {
    let r = await chamarApi("/api/auth/perfil");
    if (!r.ok) {
        tratarErro(r);
        return;
    }
    let o = r.dados.operador;
    estado.usuario = o;
    $("#usuario").textContent = o.nome + " · " + o.turno;
    $("#perfil-nome").value = o.nome;
    $("#perfil-email").value = o.email;
    $("#perfil-turno").value = o.turno;
    $("#perfil-meta").textContent = "Login: " + o.login + " · cadastrado em " + o.criado_em;
}

// ---------- navegação ----------

function alternarView(nome) {
    estado.vista = nome;
    let botoes = document.querySelectorAll("#nav button");
    for (let i = 0; i < botoes.length; i++) {
        if (botoes[i].getAttribute("data-view") === nome) {
            botoes[i].classList.add("active");
        } else {
            botoes[i].classList.remove("active");
        }
    }
    let vistas = ["dashboard", "ocorrencias", "stats", "perfil"];
    for (let i = 0; i < vistas.length; i++) {
        $("#view-" + vistas[i]).hidden = (vistas[i] !== nome);
    }

    if (nome === "dashboard") {
        renderDashboard();
    }
    if (nome === "ocorrencias") {
        carregarOcorrencias();
    }
    if (nome === "stats") {
        carregarStats();
    }
    if (nome === "perfil") {
        carregarPerfil();
    }
}

// ============================================================
// daqui pra baixo: ligação dos botões e inicialização
// ============================================================

// abas do login
$("#tab-login").addEventListener("click", function () { alternarAbaLogin(true); });
$("#tab-cadastro").addEventListener("click", function () { alternarAbaLogin(false); });

// formulário de login
$("#form-login").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    let formulario = new FormData(ev.target);
    let r = await chamarApi("/api/auth/login", {
        metodo: "POST",
        corpo: { login: formulario.get("login"), senha: formulario.get("senha") },
    });
    if (r.ok) {
        ev.target.reset();
        entrarApp(r.dados.operador);
    } else {
        $("#login-erro").textContent = r.dados.erro;
        $("#login-erro").hidden = false;
    }
});

// formulário de cadastro
$("#form-cadastro").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    let formulario = new FormData(ev.target);
    let corpo = {};
    corpo.nome = formulario.get("nome");
    corpo.email = formulario.get("email");
    corpo.login = formulario.get("login");
    corpo.senha = formulario.get("senha");

    let r = await chamarApi("/api/auth/registrar", { metodo: "POST", corpo: corpo });
    if (!r.ok) {
        $("#cadastro-erro").textContent = r.dados.erro;
        $("#cadastro-erro").hidden = false;
        return;
    }

    // cadastrou, já faço o login
    let rLogin = await chamarApi("/api/auth/login", {
        metodo: "POST",
        corpo: { login: corpo.login, senha: corpo.senha },
    });
    if (rLogin.ok) {
        ev.target.reset();
        entrarApp(rLogin.dados.operador);
        toast("Operador cadastrado com sucesso. Bem-vindo(a)!");
    }
});

$("#btn-logout").addEventListener("click", async function () {
    await chamarApi("/api/auth/logout", { metodo: "POST" });
    voltarAoLogin();
});

// navegação entre as telas
$("#nav").addEventListener("click", function (ev) {
    let botao = ev.target.closest("button[data-view]");
    if (!botao) {
        return;
    }
    alternarView(botao.getAttribute("data-view"));
});

// relógio no topo
setInterval(function () {
    $("#relogio").textContent = new Date().toLocaleTimeString("pt-BR");
}, 1000);

// volume do alerta sonoro (RNF2.4) - guardo a escolha também
let volumeSalvo = localStorage.getItem("smtu_volume");
if (!volumeSalvo) {
    volumeSalvo = 60;
}
$("#volume").value = volumeSalvo;
definirVolume(Number(volumeSalvo));
$("#volume").addEventListener("input", function (ev) {
    definirVolume(Number(ev.target.value));
    localStorage.setItem("smtu_volume", ev.target.value);
});

// lembrete sonoro enquanto tiver alerta pendente
timerLembrete = setInterval(function () {
    if (estado.usuario && ocorrenciasAtivas().length > 0) {
        tocarLembrete();
    }
}, 12000);

// filtros da tabela
$("#filtro-status").addEventListener("change", renderTabela);
$("#filtro-tipo").addEventListener("change", renderTabela);

// botões da tabela de ocorrências
$("#corpo-tabela").addEventListener("click", function (ev) {
    let botao = ev.target.closest("button[data-acao]");
    if (!botao) {
        return;
    }
    let idDaOcorrencia = parseInt(botao.getAttribute("data-id"));
    let o = null;
    for (let i = 0; i < estado.ocorrencias.length; i++) {
        if (estado.ocorrencias[i].id === idDaOcorrencia) {
            o = estado.ocorrencias[i];
            break;
        }
    }
    if (!o) {
        return;
    }
    let acao = botao.getAttribute("data-acao");
    if (acao === "ver") {
        abrirFeed(o);
    }
    if (acao === "editar") {
        abrirEditar(o);
    }
    if (acao === "excluir") {
        excluirOcorrencia(o);
    }
});

// modal de validação
$("#btn-fechar-modal").addEventListener("click", function () { fecharFeed(); });
$("#btn-confirmar").addEventListener("click", function () { aplicarTransicao("confirmar"); });
$("#btn-descartar").addEventListener("click", function () { aplicarTransicao("descartar"); });

// nova ocorrência manual
$("#btn-nova").addEventListener("click", function () {
    let opcoes = "";
    for (let i = 0; i < estado.cameras.length; i++) {
        opcoes += '<option value="' + estado.cameras[i].id + '">' + estado.cameras[i].codigo + " — " + estado.cameras[i].nome + "</option>";
    }
    $("#nova-camera").innerHTML = opcoes;
    $("#nova-erro").hidden = true;
    $("#form-nova").reset();
    $("#modal-nova").showModal();
});
$("#btn-cancelar-nova").addEventListener("click", function () { $("#modal-nova").close(); });

$("#form-nova").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    let r = await chamarApi("/api/ocorrencias", {
        metodo: "POST",
        corpo: {
            camera_id: Number($("#nova-camera").value),
            tipo: $("#nova-tipo").value,
            descricao: $("#nova-descricao").value.trim(),
        },
    });
    if (r.ok) {
        substituirOcorrencia(r.dados.ocorrencia);
        salvarCache();
        $("#modal-nova").close();
        renderTabela();
        renderDashboard();
        toast("Ocorrência #" + r.dados.ocorrencia.id + " registrada (status Pendente — RN3)");
    } else {
        $("#nova-erro").textContent = r.dados.erro;
        $("#nova-erro").hidden = false;
    }
});

// editar ocorrência
$("#btn-cancelar-editar").addEventListener("click", function () { $("#modal-editar").close(); });

$("#form-editar").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    let id = Number($("#editar-id").textContent);
    let r = await chamarApi("/api/ocorrencias/" + id, {
        metodo: "PUT",
        corpo: { tipo: $("#editar-tipo").value, descricao: $("#editar-descricao").value.trim() },
    });
    if (r.ok) {
        substituirOcorrencia(r.dados.ocorrencia);
        salvarCache();
        $("#modal-editar").close();
        renderTabela();
        toast("Ocorrência #" + id + " atualizada");
    } else {
        $("#editar-erro").textContent = r.dados.erro;
        $("#editar-erro").hidden = false;
    }
});

// salvar dados do perfil
$("#form-perfil").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    $("#perfil-erro").hidden = true;
    let r = await chamarApi("/api/auth/perfil", {
        metodo: "PUT",
        corpo: {
            nome: $("#perfil-nome").value.trim(),
            email: $("#perfil-email").value.trim(),
            turno: $("#perfil-turno").value,
        },
    });
    if (r.ok) {
        estado.usuario = r.dados.operador;
        $("#usuario").textContent = r.dados.operador.nome + " · " + r.dados.operador.turno;
        $("#perfil-meta").textContent = "Login: " + r.dados.operador.login + " · atualizado em " + r.dados.operador.atualizado_em;
        toast("Perfil atualizado com sucesso");
    } else {
        $("#perfil-erro").textContent = r.dados.erro;
        $("#perfil-erro").hidden = false;
    }
});

// trocar senha
$("#form-senha").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    $("#senha-erro").hidden = true;
    let nova = $("#senha-nova").value;
    if (nova !== $("#senha-confirmar").value) {
        $("#senha-erro").textContent = "A confirmação não confere com a nova senha";
        $("#senha-erro").hidden = false;
        return;
    }
    let r = await chamarApi("/api/auth/perfil", {
        metodo: "PUT",
        corpo: { senha_atual: $("#senha-atual").value, nova_senha: nova },
    });
    if (r.ok) {
        ev.target.reset();
        toast("Senha alterada com sucesso");
    } else {
        $("#senha-erro").textContent = r.dados.erro;
        $("#senha-erro").hidden = false;
    }
});

// início: pergunta ao servidor se já tem sessão ativa
verificarSessao();
