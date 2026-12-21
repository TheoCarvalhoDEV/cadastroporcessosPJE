"""Cadastra um processo novo no PJe (rascunho, NÃO assina e NÃO protocola) a partir da pasta da cliente:
  - "Cadastro de Ação Judicial - <nome> - <classe>.docx"  -> dados do cadastro
  - "DOC 01] ....pdf", "DOC 02] ....pdf" ...              -> anexos, nessa ordem
  - o outro .pdf                                           -> petição inicial

Uso: python novo_processo.py ["pasta da cliente"]
Sem argumento, usa a pasta mais recente (com .docx) ao lado de "PROTOCOLAMENTO -10.04".
"""
import copy
import os
import re
import sys
import json
import time
import base64
import functools
import shutil
import subprocess
from urllib.parse import urljoin
import urllib.request
import unicodedata
import docx
import tribunais
import pyotp
import PyPDF2
from playwright.sync_api import sync_playwright, Error as ErroDoNavegador, TimeoutError as TempoEsgotado

SISTEMA = os.path.dirname(os.path.abspath(__file__))  # o código (vai igual para todo escritório)
PASTA = os.path.dirname(SISTEMA)                       # a pasta do robô; as pastas de clientes ficam ao lado dela
# No servidor (servidor/robo@.service) cada escritório roda um processo com ROBO_SERVIDOR=1 e a própria ROBO_DADOS;
# sem essas variáveis é o modo local de sempre.
SERVIDOR = os.environ.get("ROBO_SERVIDOR") == "1"
DADOS = os.environ.get("ROBO_DADOS") or os.path.join(PASTA, "dados_do_escritorio")  # login, configuração, Chrome, fotos
ARQUIVO_CONFIG = os.path.join(DADOS, "config.json")    # login do PJe no modo local
PROJETO = os.environ.get("ROBO_PROJETO", "")  # o projeto do Google Cloud (no servidor; no modo local, o Abrir cadastro.bat)
IA = bool(PROJETO)  # leitura da petição pela IA: no servidor e no modo local (com o gcloud deste computador logado)
# login do PJe no servidor: um segredo por escritório no Secret Manager (nunca no disco nem nos snapshots)
SEGREDO = f"projects/{PROJETO}/secrets/pje-login-{os.environ.get('ROBO_ESCRITORIO', '')}"
# leitura da petição pela IA (Gemini no Vertex AI, endereço global: o Gemini não responde em São Paulo); só no servidor
MODELO_IA = "gemini-3.8-flash"
ARQUIVO_LEITURA_IA = "leitura_ia.json"  # na pasta do cliente: a leitura da IA, valendo enquanto o PDF não mudar
TRIBUNAL = tribunais.TRIBUNAIS["TJMT"]  # o tribunal em uso; troca com usar_tribunal()
URL_LOGIN = "https://pje.tjmt.jus.br/pje/login.seam"
# páginas do PJe (de todos os tribunais) que chamam o PJeOffice
ORIGENS_PJEOFFICE = tuple(dict.fromkeys(o for t in tribunais.TRIBUNAIS.values() for o in t["origens"]))
# Mesmo link do menu "Processo > Novo processo"
URL_NOVO_PROCESSO = "https://pje.tjmt.jus.br/pje/Processo/cadastrar.seam?newInstance=true"
# Reabre um rascunho que existe (se foi excluído, o PJe responde "Erro inesperado")
URL_RASCUNHO = "https://pje.tjmt.jus.br/pje/Processo/update.seam?idProcesso={}"

# CNPJ do réu quando a peça não traz nenhum (o da peça vale mais); são os que o PJe tem cadastrados
CNPJ_CONHECIDO = {"ESTADO DE MATO GROSSO": "03507415000144"}
CNPJ_SEMPRE = set()  # réus conhecidos marcados em Ajustes para usar o CNPJ cadastrado mesmo que a peça traga outro

# Como o robô identifica o processo pela inicial (sem .docx): jurisdição, competência e classe saem do endereçamento
# e da ação, escolhidas entre as opções reais do PJe (mapa_pje.json); ver identificar(). Assunto e matéria a inicial
# não diz: saem do DICIONARIO do escritório; o que nada identificar sai do PADRAO. Os dois são editados na interface
# web (Configurações), que grava escritorio.json; ver carregar_escritorio(). Abaixo, os padrões do escritório JVO.
# Dicionário: quando TODAS as frases aparecem na inicial -> assunto e matéria. Vale a 1ª entrada que servir.
# A entrada pode ter "secundarios" (opcional): os assuntos secundários, num texto só separados por ponto e vírgula
# (nos Ajustes, um campo para cada um).
DICIONARIO = [
    {"frases": ["fgts"], "assunto": "10158 - FGTS/Fundo de Garantia por Tempo de Serviço",
     "materia": "DIREITO PROCESSUAL CIVIL E DO TRABALHO"},
    {"frases": ["cumprimento de sentença", "fazenda"],
     "assunto": "9517 - Título Executivo Judicial / Liquidação / Cumprimento / Execução",
     "materia": "DIREITO PROCESSUAL CIVIL E DO TRABALHO"},
]
PADRAO = {}  # {campo: valor} usado quando a inicial e o dicionário não dizem (ex.: {"matéria": "DIREITO CIVIL"})
PADRAO_SEMPRE = set()  # campos do PADRAO marcados em Ajustes para valer mesmo que a inicial (ou o dicionário) diga outro
ORGAOS_PUBLICOS = {}  # nome na inicial -> nome que o robô digita na busca (TRF1: INSS, União...); ver orgao_publico()
# regras de fábrica do TJMT: usar_tribunal("TJMT") volta a elas antes de reler o escritorio.json
_REGRAS_DE_FABRICA = copy.deepcopy((DICIONARIO, PADRAO, PADRAO_SEMPRE, CNPJ_CONHECIDO, CNPJ_SEMPRE))
# campos deduzidos (palpite, não leitura): se o .docx disser outra coisa, vale o .docx sem parar
REGRAS = ("jurisdição", "classe judicial", "assunto principal", "assuntos secundários", "matéria", "competência",
          "tipo ativo", "tipo passivo")
ARQUIVO_MAPA = os.path.join(SISTEMA, "mapa_pje.json")
# Anexos: nome começa com PREFIXO + número ("DOC 01] ...", "Doc. 2 - ..."); tipo do 1º e dos demais no PJe
PREFIXO_ANEXO = "DOC"
TIPOS_ANEXO = ("Documento de Identificação", "Documento de comprovação")
# Modelo de .docx do escritório: rótulo dele (minúsculo) -> campo do robô (ex.: "nome do autor" -> "nome completo")
ROTULOS_DOCX = {}

# Tipo de pessoa da parte -> rótulo da opção no modal "Associar parte" (a posição da opção muda conforme o
# tipo da parte, então o robô escolhe pelo rótulo). Órgão público é "Jurídica" + "Órgão público? Sim".
PESSOAS = {"FÍSICA": "Física", "JURÍDICA": "Jurídica", "ÓRGÃO PÚBLICO": "Jurídica",
           "ENTE OU AUTORIDADE": "Ente ou autoridade", "MINISTÉRIO PÚBLICO": "Ministério Público"}
# polo: (grade de partes, campo do tipo da parte, campo do tipo de pessoa, campo do nome, campo do CPF/CNPJ)
POLOS = {"A": ("gridPartesPoloAtivoList", "tipo ativo", "pessoa ativo", "nome completo", "cpf"),
         "P": ("gridPartesPoloPassivoList", "tipo passivo", "pessoa passivo", "entidade", "cnpj")}
RACA_PADRAO = "ND - NÃO DECLARADO"  # Raça/Cor é obrigatória e o documento não informa
LIMITE_INICIAL_MB, LIMITE_ANEXO_MB = 5, 15  # limites do PJe para PDF
ARQUIVO_CORRECOES = "correcoes.json"  # correções feitas na interface, dentro da pasta do cliente

# Pausa (segundos) depois de cada ação, para acompanhar na tela etapa por etapa.
# O elemento que o robô vai mexer fica contornado de vermelho. 0 = velocidade normal.
PAUSA_SEGUNDOS = 3
LOGIN_CERTIFICADO = False  # Ajustes: entrar no PJe com o certificado (PJeOffice deste PC) em vez de CPF, senha e código. Só no modo local
ASSINAR = False  # Ajustes: assinar os documentos no fim. Só no modo local: o PJeOffice e o certificado A1 estão neste PC

TENTATIVAS_AUTOMATICAS = 2  # por etapa, antes de pausar e pedir ajuda
ESPERA_PJE_FORA = 30        # segundos, quando o PJe responde com erro ou não carrega
SINAIS_PJE_FORA = ("erro inesperado", "bad gateway", "service unavailable", "gateway time", "temporariamente indispon")

CAMPOS_OBRIGATORIOS = [
    "matéria", "jurisdição", "classe judicial", "assunto principal",
    "tipo ativo", "pessoa ativo", "nome completo", "tipo passivo", "pessoa passivo", "entidade",
    "justiça gratuita", "pedido de liminar ou antecipação de tutela", "valor da causa", "segredo de justiça",
]

avisos = []

ARQUIVO_ESCRITORIO = os.path.join(DADOS, "escritorio.json")
ARQUIVO_HISTORICO = os.path.join(DADOS, "historico.jsonl")  # um acontecimento por linha: a tela Relatório soma daqui


def carregar_escritorio():
    """Personalização do escritório (escritorio.json, gravado pela interface web) por cima dos padrões acima.
    Sem o arquivo, valem os padrões. Devolve o que foi lido ({} sem arquivo)."""
    global DICIONARIO, PADRAO, PADRAO_SEMPRE, CNPJ_CONHECIDO, CNPJ_SEMPRE, ORGAOS_PUBLICOS, ASSINAR, LOGIN_CERTIFICADO, RACA_PADRAO, PAUSA_SEGUNDOS, PREFIXO_ANEXO, TIPOS_ANEXO, ROTULOS_DOCX
    tjmt = TRIBUNAL["sigla"] == "TJMT"
    if not os.path.exists(ARQUIVO_ESCRITORIO) and tjmt:
        ORGAOS_PUBLICOS = dict(TRIBUNAL["orgaos_padrao"])
        return {}
    e = {}
    if os.path.exists(ARQUIVO_ESCRITORIO):
        with open(ARQUIVO_ESCRITORIO, encoding="utf-8") as f:
            e = json.load(f)
    # regras por tribunal: o TJMT lê da raiz (como sempre foi); os outros, de "tribunais"."<sigla>", e o que falta lá fica vazio
    regras = e if tjmt else e.get("tribunais", {}).get(TRIBUNAL["sigla"], {})
    if not tjmt:
        DICIONARIO, PADRAO, CNPJ_CONHECIDO = [], {}, {}
    if "dicionario" in regras:
        DICIONARIO = [t for t in regras["dicionario"] if t.get("frases")]
    elif "acoes" in regras:  # configuração de antes de 04/11/2026 (tipos de ação): as frases continuam dando assunto e matéria
        DICIONARIO = [{"frases": a["frases"], "assunto": a.get("assunto", ""), "materia": a.get("materia", "")}
                      for a in regras["acoes"] if a.get("frases")]
    PADRAO = {k: v for k, v in regras.get("padrao", PADRAO).items() if v}
    PADRAO_SEMPRE = set(regras.get("padrao_sempre", [])) & set(PADRAO)
    CNPJ_CONHECIDO = {k.upper().strip(): re.sub(r"\D", "", v) for k, v in regras.get("partes_conhecidas", CNPJ_CONHECIDO).items()}
    CNPJ_SEMPRE = {k.upper().strip() for k in regras.get("cnpj_sempre", [])} & set(CNPJ_CONHECIDO)
    # o TJMT não tem órgãos públicos: a chave na raiz (arquivo editado à mão) não vale
    ORGAOS_PUBLICOS = dict(TRIBUNAL["orgaos_padrao"] if tjmt else regras.get("orgaos_publicos", TRIBUNAL["orgaos_padrao"]))
    RACA_PADRAO = e.get("raca_padrao") or RACA_PADRAO
    PAUSA_SEGUNDOS = e.get("pausa_segundos", PAUSA_SEGUNDOS)
    ASSINAR = bool(e.get("assinar_no_fim")) and not SERVIDOR
    LOGIN_CERTIFICADO = bool(e.get("login_certificado")) and not SERVIDOR
    PREFIXO_ANEXO = e.get("prefixo_anexo", PREFIXO_ANEXO)
    TIPOS_ANEXO = (regras.get("anexo_primeiro") or TIPOS_ANEXO[0], regras.get("anexo_demais") or TIPOS_ANEXO[1])
    ROTULOS_DOCX = {k.lower().strip(): v for k, v in e.get("rotulos_docx", ROTULOS_DOCX).items() if k.strip()}
    return e


def numero_do_anexo(nome):
    """'DOC 01] x.pdf' -> 1. Prefixo do escritório, sem diferença de maiúscula, aceita 'Doc. 01'. None se não for anexo."""
    m = re.match(rf"{re.escape(PREFIXO_ANEXO)}\.?\s*(\d+)", nome, re.I)
    return int(m[1]) if m else None


carregar_escritorio()


class Problema(Exception):
    """O que o robô não resolve sozinho (dado errado, PJe recusou...): pausa e pergunta o que fazer."""


class ConfirmarNome(Problema):
    """CPF bateu e o nome tem um nome a mais ou a menos (casamento, nome antigo): a pausa pergunta se é a mesma
    pessoa. `cpf` (só dígitos) entra em NOMES_CONFIRMADOS quando respondem que sim."""
    def __init__(self, mensagem, cpf):
        super().__init__(mensagem)
        self.cpf = cpf


NOMES_CONFIRMADOS = set()  # CPFs confirmados na pausa ("Sim, é a mesma pessoa") enquanto o robô está aberto


class Pulado(SystemExit):
    """Responderam 'Pular este cliente' numa pausa (para o relatório separar de erro)."""


def gravar_json(caminho, dados, indent=2):
    """Grava inteiro ou nada: escreve ao lado e troca (quem lê nunca pega o arquivo pela metade)."""
    with open(caminho + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=indent)
    os.replace(caminho + ".tmp", caminho)


def arquivos_da_pasta(pasta):
    """Separa o .docx (opcional), a petição inicial e os anexos 'DOC NN]' (ordenados pelo número). Confere os tamanhos.
    Sem .docx, devolve None no lugar dele: os dados saem só da inicial."""
    nomes = [n for n in os.listdir(pasta) if not n.startswith("~$")]  # listdir: nomes com [ ] quebram o glob
    docxs = [n for n in nomes if n.lower().endswith(".docx")]
    pdfs = [n for n in nomes if n.lower().endswith(".pdf")]
    anexos = sorted((n for n in pdfs if numero_do_anexo(n) is not None), key=numero_do_anexo)
    iniciais = [n for n in pdfs if n not in anexos]
    if len(docxs) > 1 or len(iniciais) != 1:
        sys.exit(f"A pasta precisa ter 1 PDF de inicial (fora os 'DOC NN]') e no máximo 1 .docx. Achei: {docxs + iniciais}")

    grandes = [f"{n} ({os.path.getsize(os.path.join(pasta, n)) / 1048576:.1f} MB)"
               for n, limite in [(iniciais[0], LIMITE_INICIAL_MB)] + [(a, LIMITE_ANEXO_MB) for a in anexos]
               if os.path.getsize(os.path.join(pasta, n)) > limite * 1048576]
    if grandes:
        sys.exit(f"Acima do limite do PJe (inicial {LIMITE_INICIAL_MB} MB, anexo {LIMITE_ANEXO_MB} MB): {grandes}")
    caminho = lambda n: os.path.join(pasta, n)
    return (caminho(docxs[0]) if docxs else None), caminho(iniciais[0]), [caminho(a) for a in anexos]


def ler_docx(caminho):
    """Junta as linhas 'Campo | Valor' das tabelas e os parágrafos 'Campo: valor' num dict (chaves em minúsculas).
    Sem .docx (caminho None), devolve vazio."""
    if not caminho:
        return {}
    doc = docx.Document(caminho)
    dados = {}
    for tabela in doc.tables:
        for linha in tabela.rows:
            celulas = [c.text.strip() for c in linha.cells]
            if len(celulas) >= 2 and celulas[0]:
                chave = celulas[0].lower()
                dados.setdefault(ROTULOS_DOCX.get(chave, chave), celulas[1])
    for p in doc.paragraphs:
        texto = p.text.strip()
        polo = re.match(r"Polo (Ativo|Passivo) \((.+)\)", texto)  # ex.: "Polo Ativo (Exequente)"
        if polo:
            dados[f"tipo {polo[1].lower()}"] = polo[2].upper()
        elif ":" in texto:
            chave, valor = texto.split(":", 1)
            chave = chave.strip().lower()
            dados.setdefault(ROTULOS_DOCX.get(chave, chave), valor.strip())
    # "Valor da Causa: A apurar ..." conta como faltando: só vale se tiver o número
    m = re.search(r"\d[\d.]*,\d{2}", dados.get("valor da causa", ""))
    dados["valor da causa"] = m[0] if m else ""
    return dados


# ponytail: cabe a inicial de todos os clientes da lista (com 32 e 53 clientes, toda atualização relia todos os PDFs);
# ~50 KB de texto cada. Com milhares de clientes, guardar em disco por data de modificação
@functools.lru_cache(maxsize=1024)
def _texto_do_pdf(caminho, modificado):
    return " ".join(" ".join((p.extract_text() or "") for p in PyPDF2.PdfReader(caminho).pages).split())


def texto_da_inicial(caminho):
    """Texto corrido da inicial (guardado enquanto o arquivo não mudar: a interface lê a mesma inicial várias vezes)."""
    return _texto_do_pdf(caminho, os.path.getmtime(caminho))


def dados_da_inicial(caminho):
    """O que dá para tirar da petição inicial: as regras de texto e, por cima, a leitura da IA (quando já existe para
    este PDF). O PDF quebra palavras e números com espaços ('013.975.611 -65'), por isso os padrões aceitam espaços
    e os números são limpos depois. Sem leitura da IA (local, falha, ainda lendo), valem só as regras."""
    return {**identificar(texto_da_inicial(caminho), os.path.basename(caminho))[0], **dados_da_ia(caminho)}


def motivos_da_inicial(caminho):
    """{campo: de onde o robô tirou o valor}, para mostrar na interface."""
    ia = dados_da_ia(caminho)
    conhecido = formatar_documento(CNPJ_CONHECIDO.get(ia.get("entidade", "").upper(), ""))
    return {**identificar(texto_da_inicial(caminho), os.path.basename(caminho))[1],
            **{c: "réu conhecido do escritório" if c == "cnpj" and v == conhecido else "lido pela IA na petição"
               for c, v in ia.items()}}


# ---------- leitura da petição pela IA ----------
# Cada escritório escreve a petição de um jeito; a IA lê qualquer modelo. O robô continua conferindo (CPF/CNPJ com
# dígito, valor no formato do PJe, réus conhecidos do escritório) e as regras de texto preenchem o que a IA não lê
# (jurisdição, competência, classe, assunto: escolhidos entre as opções reais do PJe e o dicionário do escritório).

_TEXTO_IA = lambda d: {"type": "STRING", "nullable": True, "description": d}
_SIMNAO_IA = lambda d: {"type": "BOOLEAN", "nullable": True, "description": d}
ESQUEMA_IA = {"type": "OBJECT", "required": ["autor_nome", "reu_nome", "valor_da_causa"], "properties": {
    "autor_nome": _TEXTO_IA("nome completo do autor/requerente"),
    "autor_cpf": _TEXTO_IA("CPF ou CNPJ do autor como aparece"),
    "autor_tipo_pessoa": {"type": "STRING", "enum": ["FÍSICA", "JURÍDICA"]},
    "autor_endereco": _TEXTO_IA("endereço completo do autor (rua, número, bairro, cidade/UF, CEP)"),
    "reu_nome": _TEXTO_IA("nome do réu/requerido como deve ir ao PJe"),
    "reu_cpf_cnpj": _TEXTO_IA("CPF ou CNPJ do réu, se a petição trouxer"),
    "reu_tipo_pessoa": {"type": "STRING", "enum": ["FÍSICA", "JURÍDICA", "ÓRGÃO PÚBLICO"]},
    "enderecamento": _TEXTO_IA("a frase de endereçamento do início da petição, literal"),
    "grau": {"type": "STRING", "enum": ["1º grau", "2º grau"],
             "description": "Juiz de Direito/Juizado/Vara = 1º grau; Desembargador/Tribunal/Câmara = 2º grau"},
    "comarca": _TEXTO_IA("comarca"), "juizo": _TEXTO_IA("juízo, ex.: Juizado Especial da Fazenda Pública, Vara Cível"),
    "nome_da_acao": _TEXTO_IA("nome da ação como a petição chama"),
    "valor_da_causa": _TEXTO_IA("valor da causa em reais, como na petição"),
    "justica_gratuita": _SIMNAO_IA("pede justiça gratuita?"),
    "liminar_ou_tutela": _SIMNAO_IA("pede liminar ou tutela de urgência/antecipada?"),
    "segredo_de_justica": _SIMNAO_IA("pede segredo de justiça?"),
    "prioridade": _TEXTO_IA("prioridade de tramitação pedida (idoso, doença grave...), senão null")}}
INSTRUCAO_IA = ("Você lê petições iniciais brasileiras e extrai os dados para o cadastro no PJe. Responda só com o JSON "
                "do esquema. Não invente: o que a petição não traz fica null. Copie nomes, CPF e CNPJ exatamente como "
                "aparecem.")
LIMITE_PDF_IA = 15 * 1024 * 1024  # maior que isso vai o texto extraído (o Gemini limita o tamanho do pedido)


_token_local = {"valor": None, "quando": 0}


def token_do_google():
    """Token da conta de serviço da máquina do Google. No modo local, o do login do gcloud deste computador, pedido
    de novo a cada 5 min (o gcloud pode devolver um perto de vencer). None sem nenhum dos dois."""
    if not SERVIDOR:
        if time.time() - _token_local["quando"] > 300:
            gcloud = shutil.which("gcloud")
            r = subprocess.run([gcloud, "auth", "print-access-token"], capture_output=True, text=True, timeout=60) \
                if gcloud else None
            _token_local.update(valor=r.stdout.strip() if r and r.returncode == 0 else None, quando=time.time())
        return _token_local["valor"]
    try:
        pedido = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/"
                                        "default/token", headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(pedido, timeout=3) as r:
            return json.load(r)["access_token"]
    except Exception:
        return None


def ler_com_ia(caminho_pdf):
    """Manda a petição (o próprio PDF: a extração de texto quebra palavras) ao Gemini e devolve o JSON do ESQUEMA_IA.
    Erro de rede ou do Google sobe (o leitor anota e tenta de novo mais tarde)."""
    token = token_do_google()
    if not (token and PROJETO):
        sys.exit("Sem acesso à IA do Google: neste computador, o gcloud precisa estar logado (gcloud auth login).")
    if os.path.getsize(caminho_pdf) <= LIMITE_PDF_IA:
        with open(caminho_pdf, "rb") as f:
            parte = {"inlineData": {"mimeType": "application/pdf", "data": base64.b64encode(f.read()).decode()}}
    else:
        parte = {"text": "PETIÇÃO INICIAL:\n\n" + texto_da_inicial(caminho_pdf)}
    corpo = {"systemInstruction": {"parts": [{"text": INSTRUCAO_IA}]}, "contents": [{"role": "user", "parts": [parte]}],
             "generationConfig": {"responseMimeType": "application/json", "responseSchema": ESQUEMA_IA, "temperature": 0}}
    url = (f"https://aiplatform.googleapis.com/v1/projects/{PROJETO}/locations/global/publishers/google/models/"
           f"{MODELO_IA}:generateContent")
    pedido = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"),
                                    headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=300) as r:
        resposta = json.load(r)
    return json.loads(resposta["candidates"][0]["content"]["parts"][0]["text"])


def _assinatura_pdf(caminho_pdf):
    st = os.stat(caminho_pdf)
    return {"pdf": os.path.basename(caminho_pdf), "tamanho": st.st_size, "modificado": st.st_mtime_ns}


def gravar_leitura_ia(caminho_pdf, dados=None, erro="", segundos=None):
    """Guarda a leitura (ou a falha) na pasta do cliente, presa a este PDF: trocou o PDF, lê de novo."""
    registro = {**_assinatura_pdf(caminho_pdf), "modelo": MODELO_IA, "quando": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "dados": dados or {}, "erro": erro, "segundos": segundos}
    gravar_json(os.path.join(os.path.dirname(caminho_pdf), ARQUIVO_LEITURA_IA), registro)


def leitura_ia(caminho_pdf):
    """A leitura guardada, se for deste PDF (senão None)."""
    try:
        with open(os.path.join(os.path.dirname(caminho_pdf), ARQUIVO_LEITURA_IA), encoding="utf-8") as f:
            registro = json.load(f)
        assinatura = _assinatura_pdf(caminho_pdf)
    except (OSError, ValueError):
        return None
    return registro if all(registro.get(k) == v for k, v in assinatura.items()) else None


def estado_ia(pasta):
    """'lida', 'erro' ou 'pendente' (None se a pasta não tem inicial)."""
    try:
        inicial = arquivos_da_pasta(pasta)[1]
    except SystemExit:
        return None
    registro = leitura_ia(inicial)
    return "pendente" if not registro else "erro" if registro.get("erro") else "lida"


def dados_da_ia(caminho_pdf):
    """A leitura da IA nos nomes de campo do robô, só com o que passou nas conferências. Fora do TJMT, nada: a IA
    não lê as pastas do TRF1 (uma leitura que veio junto com a pasta não vale)."""
    registro = leitura_ia(caminho_pdf) if TRIBUNAL["sigla"] == "TJMT" else None
    if not registro or registro.get("erro"):
        return {}
    ia = registro.get("dados") or {}
    texto = lambda chave: str(ia.get(chave) or "").strip()
    dados = {}
    if texto("autor_nome"):
        dados["nome completo"] = texto("autor_nome")
    doc = re.sub(r"\D", "", texto("autor_cpf"))
    if cpf_valido(doc) or cnpj_valido(doc):
        dados["cpf"] = formatar_documento(doc)
    if texto("autor_endereco"):
        dados["endereço"] = texto("autor_endereco")
    if texto("reu_nome"):
        dados["entidade"] = texto("reu_nome")
    conhecido = CNPJ_CONHECIDO.get(texto("reu_nome").upper(), "")
    # o CNPJ da peça vale mais; sem ele (ou com o réu marcado "sempre" em Ajustes), o do réu conhecido
    doc = "" if texto("reu_nome").upper() in CNPJ_SEMPRE else re.sub(r"\D", "", texto("reu_cpf_cnpj"))
    doc = doc if cpf_valido(doc) or cnpj_valido(doc) else re.sub(r"\D", "", conhecido)
    if cpf_valido(doc) or cnpj_valido(doc):
        dados["cnpj"] = formatar_documento(doc)
    for chave, campo in (("autor_tipo_pessoa", "pessoa ativo"), ("reu_tipo_pessoa", "pessoa passivo")):
        if texto(chave) in PESSOAS:
            dados[campo] = texto(chave)
    valor = formatar_valor(texto("valor_da_causa"))
    if valor and not erro_no_valor("valor da causa", valor):
        dados["valor da causa"] = valor
    for chave, campo in (("justica_gratuita", "justiça gratuita"), ("liminar_ou_tutela", "pedido de liminar ou antecipação de tutela"),
                         ("segredo_de_justica", "segredo de justiça")):
        if isinstance(ia.get(chave), bool):
            dados[campo] = "SIM" if ia[chave] else "NÃO"
    return dados


@functools.cache
def mapa_pje():
    """Opções da tela Novo processo lidas do PJe por mapear_pje.py: {matéria: {"jurisdicoes": {jurisdição:
    [competências]}, "classes": {competência: [classes]}}}. Vazio se não foram lidas (aí jurisdição, competência
    e classe ficam para escolher na interface). Quem relê o mapa chama mapa_pje.cache_clear()."""
    try:
        with open(ARQUIVO_MAPA, encoding="utf-8") as f:
            return json.load(f).get("materias", {})
    except (OSError, ValueError):
        return {}


def usar_tribunal(sigla):
    """Passa o robô para outro tribunal (endereços e mapa) e recarrega as regras do escritório. Devolve o que
    carregar_escritorio() devolver. Sigla desconhecida: ValueError."""
    global TRIBUNAL, URL_LOGIN, URL_NOVO_PROCESSO, URL_RASCUNHO, ARQUIVO_MAPA
    global DICIONARIO, PADRAO, PADRAO_SEMPRE, CNPJ_CONHECIDO, CNPJ_SEMPRE, TIPOS_ANEXO
    if sigla not in tribunais.TRIBUNAIS:
        raise ValueError(f"Tribunal desconhecido: {sigla}")
    TRIBUNAL = tribunais.TRIBUNAIS[sigla]
    # sem escritorio.json, carregar_escritorio() mantém o que está nas globais: parte sempre das de fábrica
    DICIONARIO, PADRAO, PADRAO_SEMPRE, CNPJ_CONHECIDO, CNPJ_SEMPRE = copy.deepcopy(_REGRAS_DE_FABRICA)
    TIPOS_ANEXO = TRIBUNAL["tipos_anexo"]  # os nomes dos tipos mudam de um PJe para outro
    URL_LOGIN, URL_NOVO_PROCESSO, URL_RASCUNHO = TRIBUNAL["url_login"], TRIBUNAL["url_novo"], TRIBUNAL["url_rascunho"]
    ARQUIVO_MAPA = os.path.join(SISTEMA, TRIBUNAL["mapa"])
    mapa_pje.cache_clear()
    return carregar_escritorio()


# palavras que não ajudam a escolher: artigos e o vocabulário de qualquer endereçamento
SEM_PESO = {"DE", "DA", "DO", "DAS", "DOS", "E", "A", "O", "AS", "OS", "EM", "NO", "NA", "AO", "OU", "POR", "PARA",
            "COM", "CONTRA", "LEI", "ART", "VARA", "VARAS", "JUIZ", "JUIZA", "JUIZO", "DIREITO", "COMARCA", "ESTADO",
            "MATO", "GROSSO", "ACAO", "EXCELENTISSIMO", "EXCELENTISSIMA", "SENHOR", "SENHORA", "DOUTOR", "DOUTORA"}
# sem pista na inicial, vale o caminho cível comum (pesa menos que uma pista de verdade)
PISTAS_PADRAO = {"PROCED", "COMUM", "CIVEL", "FEITO", "GERAI"}
SUFIXOS_JURISDICAO = ("JUIZADOS", "CÍVEL", "CRIMINAL", "SAÚDE")


def radicais(texto):
    """Palavras que importam, sem acento e sem plural, cortadas no começo ('JUIZADOS' e 'JUIZADO' -> 'JUIZAD')."""
    return {p.rstrip("S")[:6] for p in re.findall(r"[A-Z]{2,}", comparavel("texto", texto)) if p not in SEM_PESO}


def mais_parecida(opcoes, pistas):
    """A opção do PJe que mais combina com as pistas: palavra dela que está nas pistas soma 1 (0,4 se só está nas
    PISTAS_PADRAO), palavra que não está desconta 0,6. Empate: a de nome mais curto. None se nenhuma tem palavra."""
    def nota(opcao):
        r = radicais(re.sub(r"\(\d+\)", "", opcao))
        achou = r & (pistas | PISTAS_PADRAO)
        return sum(1 if p in pistas else 0.4 for p in achou) - 0.6 * len(r - achou) if achou else None
    notas = [(n, -len(o), o) for o in opcoes if (n := nota(o)) is not None]
    return max(notas)[2] if notas else None


def escolher_jurisdicao(enderecamento, jurisdicoes):
    """'...JUIZADO ESPECIAL ... DA COMARCA DE CÁCERES' -> 'CÁCERES JUIZADOS'. Acha a comarca (o nome da jurisdição
    sem JUIZADOS/CÍVEL/...) no endereçamento e, na família dela, a que combina: juizado, criminal, saúde ou cível."""
    junto = comparavel("texto", enderecamento).replace(" ", "")  # o PDF quebra palavras ("C UIABÁ")
    busca = junto  # o TRF1 diz "SUBSEÇÃO JUDICIÁRIA [FEDERAL] DE X"; TJMT: "COMARCA DE X" (tem prioridade)
    for marca in ("COMARCADE", "SUBSECAOJUDICIARIAFEDERALDE", "SUBSECAOJUDICIARIADE"):
        if marca in junto:
            busca = junto.split(marca, 1)[1][:40]
            break
    familias = {}
    for j in jurisdicoes:
        p = j.split()
        if m := re.fullmatch(r"Subseção Judiciária de (.+?)(?:-[A-Z]{2})?", j):  # TRF1: "Subseção Judiciária de Cáceres-MT"
            familias.setdefault(m[1], []).append(j)  # "Seção Judiciária de Mato Grosso" fica inteira: "MATO GROSSO" não rouba o par
            continue
        familias.setdefault(" ".join(p[:-1]) if len(p) > 1 and p[-1] in SUFIXOS_JURISDICAO else j, []).append(j)
    achadas = [b for b in familias if comparavel("texto", b).replace(" ", "") in busca]
    if not achadas:  # a peça escreve "NÚCLEO DE JUSTIÇA DIGITAL JUIZADOS ESPECIAIS", sem o "DOS" do PJe (17/12/2026)
        solto = parecido(enderecamento).replace(" ", "")  # sem de/da/do/dos; só nomes compostos, que não se confundem
        achadas = [b for b in familias if " " in b and parecido(b).replace(" ", "") in solto]
    if not achadas:
        return None
    base = max(achadas, key=len)  # "PRIMAVERA DO LESTE" e não "VERA"
    familia = familias[base]
    # sem a palavra JUÍZA antes de colar: colado, "JUÍZA DE DIREITO" vira "JUIZADEDIREITO" e "JUÍZA DOS FEITOS",
    # "JUIZADOSFEITOS", e a vara ia para os juizados. Colar continua achando o "JUIZ ADO" quebrado pelo PDF.
    # ponytail: um "JUÍZ A DOS" quebrado pelo PDF ainda engana; se aparecer, olhar o nome inteiro da vara
    pistas = re.sub(r"\bJUIZA\b(?!\s+DOS?\s+ESPECIA)", " ", comparavel("texto", enderecamento)).replace(" ", "")
    for pista, sufixo in (("JUIZADO", "JUIZADOS"), ("CRIMIN", "CRIMINAL"), ("SAUDE", "SAÚDE")):
        if pista in pistas and f"{base} {sufixo}" in familia:
            return f"{base} {sufixo}"
    return next((j for j in (f"{base} CÍVEL", base) if j in familia), familia[0])


def primeiro_documento(trecho, digitos):
    """Primeiro CPF (11) ou CNPJ (14) com dígito verificador certo no trecho, formatado. None se não houver."""
    for m in re.finditer(r"\d[\d.\s/-]{9,22}\d", trecho):
        d = re.sub(r"\D", "", m[0])
        if len(d) == digitos and (cpf_valido(d) if digitos == 11 else cnpj_valido(d)):
            return formatar_documento(d)
    return None


def reus_da_inicial(trecho):
    """Os réus do trecho que começa no nome do 1º (depois de "em desfavor de"): [(nome, documento ou None, endereço
    ou None)]. O trecho acaba em "o que faz pelos motivos" (ou "pelos motivos de fato", ou 3000 caracteres); os réus
    se separam por ", e" + nome em maiúsculas; o nome vai até a primeira vírgula; documento e endereço são os do
    próprio pedaço."""
    fim = re.search(r"o que faz pelos motivos|pelos motivos de fato", trecho, re.I)
    trecho = trecho[:fim.start() if fim and fim.start() < 3000 else 3000]
    reus = []
    for pedaco in re.split(r",\s+e\s+(?=[A-ZÀ-Ú]{2})", trecho):
        documento = (achar_documento(r"\[CNPJ\s*\]", pedaco) or achar_documento(r"\[CPF\s*\]", pedaco)
                     or primeiro_documento(pedaco, 14) or primeiro_documento(pedaco, 11))
        reus.append((pedaco.split(",", 1)[0].strip(), documento,
                     endereco_no(pedaco, r"(?:com endere[çc]o|com sede|sediad[ao]|residente e domiciliad[oa]) n[ao]")))
    return reus


def endereco_no(texto, inicio=r"residente e domiciliad[oa] n[ao]"):
    """'... residente e domiciliado na Rua X [Quadra 15] , nº 6 05, Bairro Y , Cáceres/Mato Grosso, Código ... [CEP]:
    782 05-515,' -> 'Rua X [Quadra 15], nº 6 05, Bairro Y, Cáceres/Mato Grosso, CEP 78205-515'. None sem CEP inteiro."""
    m = re.search(inicio + r"\s+(.+?)\s*,\s*C\s?ó\s?d\s?i\s?g\s?o.{0,40}?\[CEP\]\s*:?\s*([\d\s.-]+\d)", texto)
    cep = re.sub(r"\D", "", m[2]) if m else ""
    return re.sub(r"\s+([,.\]/])|(\[)\s+", r"\1\2", m[1]) + f", CEP {cep[:5]}-{cep[5:]}" if len(cep) == 8 else None


def achar_documento(marca, onde):
    m = re.search(marca + r"\s*sob o n\S*\s*(\d[\d./\s-]{10,20}\d)", onde, re.I)
    return re.sub(r"\s", "", m[1]) if m else None


def identificar(texto, nome_arquivo):
    """Lê a inicial inteira: devolve ({campo: valor ou None}, {campo: de onde veio}). Jurisdição, competência e
    classe são escolhidas entre as opções do PJe pelo endereçamento e pela ação; assunto e matéria pelo DICIONARIO;
    o que faltar, pelo PADRAO do escritório."""
    minusculo, motivos = texto.lower(), {}

    def achar(padrao, limpar=lambda s: re.sub(r"\s", "", s), onde=texto):
        m = re.search(padrao, onde, re.I)
        return limpar(m[1]) if m else None

    # a quem a inicial se dirige: "EXCELENTÍSSIMO ... JUIZADO ESPECIAL ... DA COMARCA DE CÁCERES [ESTADO DE MATO GROSSO]"
    inicio = re.search(r"EXCELENT|\bAO\s+(?:DOUTO\s+)?JU[IÍ]Z|\bAO\s+N[UÚ]CLEO|\bAO\s+JUIZADO", texto, re.I)
    enderecamento, depois = "", texto
    if inicio:
        trecho = texto[inicio.start(): inicio.start() + 300]
        fim = re.search(r"ESTADO\s+DE\s+MATO\s+GROSSO|,", trecho[30:])
        enderecamento = trecho[:30 + fim.start()] if fim else trecho[:220]
        depois = re.sub(r"^\s*ESTADO\s+DE\s+MATO\s+GROSSO", "", texto[inicio.start() + len(enderecamento):])
    # o réu e a ação logo antes dele: "...vem propor a presente AÇÃO DE COBRANÇA – FGTS em desfavor de ESTADO DE MATO GROSSO,"
    # sem o "de" ("em desfavor BANCO X ,", erro de digitação visto em 17/12/2026) só depois de "em desfavor" e com
    # nome em maiúsculas: "em face disso," e "EM FACE DESTA DECISÃO," não são réu
    reu = re.search(r"\s(?:em\s+desfavor\s+(?:d[eoa]s?\s+|(?=(?-i:[A-ZÀ-Ú]{2})))|em\s+face\s+d[eoa]s?\s+)([^,]+?)\s*,",
                    depois, re.I)
    acao = re.split(r"\b(?:propor|ajuizar|promover|interpor|requerer|apresentar)\b",
                    depois[max(0, reu.start() - 250): reu.start()], flags=re.I)[-1] if reu else ""

    # partes. Nome como está na qualificação ("...ESTADO DE MATO GROSSO CICRANO DA SILVA PEREIRA , brasileiro"); o nome
    # do arquivo costuma vir sem "da/de/dos" e não bate com a Receita, por isso só serve de reserva
    qualificado = (re.search(r"MATO GROSSO\s+([A-ZÀ-Ú][A-ZÀ-Ú .'-]+?)\s*,\s*(?:brasileir|portador)", texto)
                   or re.match(r"\s*([A-ZÀ-Ú][A-ZÀ-Ú .'-]{4,}?)\s*,", depois))
    nome = qualificado[1].strip() if qualificado else re.split(r"\s*\[", nome_arquivo)[0]
    motivos["nome completo"] = "qualificação na inicial" if qualificado else "nome do arquivo da inicial"
    qualificacao_autor = depois[:reu.start()] if reu else depois[:1500]  # o CPF depois do réu é dele, não do autor
    cpf = achar(r"\[CPF\]\s*sob o n\S*\s*(\d[\d.\s-]{12,16}\d)") or primeiro_documento(qualificacao_autor, 11)
    entidade = reu[1].strip() if reu else None
    if entidade:
        motivos["entidade"] = f'"em desfavor de {entidade}"'
    cnpj = None
    sempre = bool(entidade) and entidade.upper() in CNPJ_SEMPRE  # Ajustes: usar o cadastrado mesmo com outro na peça
    if entidade and not sempre:  # o CNPJ da peça vale mais: o mesmo réu aparece com filiais diferentes (Estado: /0007-30, /0002-25)
        resto = depois[reu.end():][:600]
        cnpj = (achar(r"\[CNPJ\s*\]\s*sob o n\S*\s*(\d[\d./\s-]{16,20}\d)", onde=resto)
                or primeiro_documento(resto, 14) or primeiro_documento(resto, 11))
    if not cnpj and entidade and entidade.upper() in CNPJ_CONHECIDO:  # a peça não traz (ou "sempre"): o do réu conhecido
        motivos["cnpj"] = (f"réu conhecido{', marcado para usar sempre' if sempre else ''}: o robô usa o CNPJ cadastrado "
                           f"no PJe ({formatar_documento(CNPJ_CONHECIDO[entidade.upper()])})")
    reu_publico = identificar_pessoa(entidade, cnpj) == "ÓRGÃO PÚBLICO" if entidade else False

    # jurisdição -> competência -> classe, entre as opções do PJe; o que não der para identificar, o padrão do escritório
    def ou_padrao(campo, valor, motivo):
        if campo in PADRAO_SEMPRE and PADRAO.get(campo):  # Ajustes: o padrão vale mesmo que a inicial diga outro
            motivos[campo] = "padrão do escritório, marcado para usar sempre"
            return PADRAO[campo]
        if valor:
            motivos[campo] = motivo
            return valor
        if PADRAO.get(campo):
            motivos[campo] = "padrão do escritório"
        return PADRAO.get(campo)

    mapa = mapa_pje()
    pistas = radicais(enderecamento) | radicais(acao) | ({"FAZEND", "PUBLIC"} if reu_publico else set())
    jurisdicao = ou_padrao("jurisdição", escolher_jurisdicao(enderecamento, {j for m in mapa.values() for j in m["jurisdicoes"]}),
                           f'endereçamento: "...{" ".join(enderecamento.split()[-12:])}"')
    def competencias_de(m):  # TRF1 não tem Competência: a jurisdição vem com [] e as classes ficam em ""
        achadas = m["jurisdicoes"].get(jurisdicao)
        return [] if achadas is None else achadas or [""]
    competencias = sorted({c for m in mapa.values() for c in competencias_de(m)} - {""})
    competencia = ou_padrao("competência", mais_parecida(competencias, pistas),
                            "a que mais combina com o endereçamento" + (" e o réu público" if reu_publico else ""))
    chave = competencia or ""
    classes = sorted({k for m in mapa.values() if chave in competencias_de(m) for k in m["classes"].get(chave, [])})
    classe = ou_padrao("classe judicial", mais_parecida(classes, pistas),
                       f'a que mais combina com a ação: "{" ".join(acao.split()[-12:])}"' if acao.strip()
                       else "a que mais combina com o endereçamento")
    # assunto e matéria: dicionário do escritório. Matéria sem dicionário: entre as do PJe que têm essa jurisdição,
    # competência e classe, a única ou a que mais combina com a competência (Família e Sucessões -> DIREITO CIVIL > FAMÍLIA)
    texto_parecido = " " + parecido(texto) + " "
    termo = next((t for t in DICIONARIO if all(f" {parecido(f)} " in texto_parecido for f in t["frases"])), {})
    possiveis = [m for m, v in mapa.items() if chave in competencias_de(v) and classe in v["classes"].get(chave, [])]
    palpite = possiveis[0] if len(possiveis) == 1 else mais_parecida(possiveis, pistas | radicais(competencia or ""))
    dicio = f'dicionário: "{"; ".join(termo["frases"])}"' if termo else ""
    materia = ou_padrao("matéria", termo.get("materia") or palpite, dicio if termo.get("materia") else
                        "a única do PJe com essa jurisdição, competência e classe" if len(possiveis) == 1
                        else "palpite pela competência: confira")
    assunto = ou_padrao("assunto principal", termo.get("assunto"), dicio)
    # opcionais; os do padrão vão com o principal do padrão: a regra que achou o principal decide também os secundários
    regra_sem_secundarios = termo.get("assunto") and not termo.get("secundarios") and "assuntos secundários" not in PADRAO_SEMPRE
    secundarios = None if regra_sem_secundarios else ou_padrao("assuntos secundários", termo.get("secundarios"), dicio)

    # tipo da parte: pela palavra que a inicial usa; senão pela classe (juizado: requerente; cumprimento: exequente)
    papeis = (("exequente", "EXEQUENTE", "EXECUTADO"), ("requerente", "REQUERENTE", "REQUERIDO"))
    ativo, passivo = next(((a, p) for palavra, a, p in papeis if palavra in minusculo), (None, None))
    if not ativo and classe:
        ativo, passivo = (("EXEQUENTE", "EXECUTADO") if re.search(r"CUMPRIMENTO|EXECUÇÃO", classe) else
                          ("REQUERENTE", "REQUERIDO") if "JUIZADO" in classe else (None, None))
    # as formas de pedir; "preliminarmente" e "tutela" no sentido comum ("efetiva tutela") não são pedido
    pede_tutela = re.search(r"tutela\s+(?:de\s+urgência|antecipada|antecipatória|provisória|de\s+evidência|cautelar)"
                            r"|antecipação\s+(?:de|da|dos\s+efeitos\s+da)\s+tutela|\bliminar(?:mente)?\b", minusculo)
    # "sigilo" sozinho não vale: pedir a quebra do sigilo bancário do réu não é pedir segredo no processo
    pede_segredo = re.search(r"segredo\s+de\s+justiça|sigilo\s+(?:processual|dos\s+autos)|tramit\w+\s+(?:em|sob)\s+sigilo",
                             minusculo)
    # valor da causa: o da frase de fecho ("Dá-se à causa o valor de R$ ..."), que é a peça dizendo o valor; sem ela, o da
    # última menção a "valor da causa" que traz um valor. A expressão solta aparece em título de sumário e em pedidos
    # (honorários e custas "sobre o valor da causa"), seguida de outros valores, por isso vale menos que o fecho
    com_valor = r".{0,200}?R\$\s*(\d[\d.\s]*,\s*\d{2})"
    valores = (re.findall(r"(?:d[áa]-se|atribui-se)\s+(?:à|a)\s+causa" + com_valor, texto, re.I)
               or re.findall(r"valor\s+da\s+causa" + com_valor, texto, re.I))
    dados = {
        "endereço": endereco_no(texto),
        "nome completo": nome,
        "jurisdição": jurisdicao,
        "classe judicial": classe,
        "assunto principal": assunto or None,
        "assuntos secundários": secundarios or None,
        "matéria": materia,
        "competência": competencia,
        "cpf": cpf,
        "entidade": entidade,
        "cnpj": cnpj,
        "valor da causa": re.sub(r"\s", "", valores[-1]) if valores else None,
        "justiça gratuita": "SIM" if "justiça gratuita" in minusculo else None,
        "tipo ativo": ativo,
        "tipo passivo": passivo,
        "pedido de liminar ou antecipação de tutela": "SIM" if pede_tutela else "NÃO",
        "segredo de justiça": "SIM" if pede_segredo else "NÃO",
    }
    if TRIBUNAL["varios_reus"]:  # TRF1: vários réus, AUTOR/REU e Juízo 100% digital
        for n, (nome_reu, doc, endereco_reu) in enumerate(reus_da_inicial(depois[reu.start(1):]) if reu else [], 1):
            sufixo = "" if n == 1 else f" {n}"
            # ponytail: o endereço do réu não aparece na ficha (não dá para corrigir lá); só o vínculo no TRF1 usa
            dados[f"endereço passivo{sufixo}"] = endereco_reu
            busca, sempre_reu = orgao_publico(nome_reu), nome_reu.upper() in CNPJ_SEMPRE
            doc = None if sempre_reu else doc  # como no TJMT: "Sempre" vence o CNPJ da peça (preparar e parte usam o cadastrado)
            dados[f"entidade{sufixo}"], dados[f"cnpj{sufixo}"] = nome_reu, doc and formatar_documento(doc)  # órgão público também: o CNPJ escolhe a unidade
            if n > 1:
                dados[f"pessoa passivo{sufixo}"] = identificar_pessoa(nome_reu, doc)
            motivos.pop(f"cnpj{sufixo}", None)  # o do réu 1 (acima) valia para o CNPJ da peça, trocado aqui
            if not doc and nome_reu.upper() in CNPJ_CONHECIDO:
                motivos[f"cnpj{sufixo}"] = (f"réu conhecido{', marcado para usar sempre' if sempre_reu else ''}: o robô usa o "
                                            f"CNPJ cadastrado no PJe ({formatar_documento(CNPJ_CONHECIDO[nome_reu.upper()])})")
            elif busca:
                motivos[f"cnpj{sufixo}"] = f"órgão público do TRF1: o robô pesquisa pelo nome '{busca}' e escolhe a linha do CNPJ"
        dados["tipo ativo"], dados["tipo passivo"], dados["juízo 100% digital"] = "AUTOR", "REU", "SIM"
        motivos["tipo ativo"] = motivos["tipo passivo"] = "no TRF1 é sempre AUTOR e REU"
    return dados, motivos


def partes_do_endereco(endereco):
    """'Rua X [Quadra 15], nº 605, Bairro Y, Cáceres/Mato Grosso, CEP 78205-515' -> campos da aba ENDEREÇOS.
    O que vem entre [ ] vira complemento; sem número = 'S/N'; sem bairro (zona rural) = o logradouro. None se não der."""
    m = re.fullmatch(r"(.+?),?\s*CEP\s*(\d{5})-?(\d{3})", (endereco or "").strip())
    if not m:
        return None
    complemento = " ".join(re.findall(r"\[([^\]]*)\]", m[1]))
    partes = [p.strip() for p in re.sub(r"\s*\[[^\]]*\]", "", m[1]).split(",") if p.strip()]
    if len(partes) < 2:
        return None
    numero = next((p for p in partes[1:-1] if re.match(r"(s/\s*n|n\s?[º°o]\b|n\.)", p, re.I)), "")
    bairro = next((p for p in partes[1:-1] if p != numero), partes[0])
    return {"cep": f"{m[2]}-{m[3]}", "logradouro": partes[0], "bairro": re.sub(r"^Bairro\s+", "", bairro),
            "numero": re.sub(r"\D", "", numero) or "S/N", "complemento": complemento[:50],
            "cidade": partes[-1].split("/")[0].strip()}


def comparavel(campo, valor):
    """Forma de comparar o .docx com a inicial: só os dígitos nos números; sem acento e maiúsculo no resto."""
    if campo in ("cpf", "cnpj", "valor da causa"):
        return re.sub(r"\D", "", valor)
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
    if campo in ("nome completo", "entidade"):  # o PDF quebra nomes com espaço ("WESL EY"): compara sem espaços
        return "".join(sem_acento.upper().split())
    return " ".join(sem_acento.upper().split())


PARTICULAS = {"DA", "DE", "DO", "DAS", "DOS", "E"}


def mesma_pessoa(nome_a, nome_b):
    """Mesmo nome com sobrenome a mais ou a menos (casamento, nome antigo): mesmo primeiro nome e o mais curto
    inteiro, na ordem, dentro do mais longo. 'da/de/dos' não contam. Só serve depois que o CPF já bateu."""
    if comparavel("nome completo", nome_a) == comparavel("nome completo", nome_b):
        return True
    a, b = ([p for p in comparavel("", n).split() if p not in PARTICULAS] for n in (nome_a, nome_b))
    curto, longo = sorted((a, b), key=len)
    if len(curto) < 2 or curto[0] != longo[0]:
        return False
    resto = iter(longo)
    return all(p in resto for p in curto)  # cada nome do curto aparece no longo, na mesma ordem


def orgao_publico(nome):
    """Nome de busca do órgão público da lista do tribunal (ORGAOS_PUBLICOS) a que o nome da inicial se refere, ou None."""
    p = parecido(nome)
    for chave, busca in ORGAOS_PUBLICOS.items():
        if not parecido(chave) or not parecido(busca):  # linha vazia na lista: "" está em todo nome
            continue
        if f" {parecido(chave)} " in f" {p} " or parecido(busca) in p:
            return busca
    return None


def identificar_pessoa(nome, documento):
    """Tipo de pessoa pelo nome e pelo CPF/CNPJ. '' quando não dá para saber (fica pendente para escolher na tela)."""
    nome_simples = comparavel("nome", nome or "")
    digitos = re.sub(r"\D", "", documento or "")
    if "MINISTERIO PUBLICO" in nome_simples:
        return "MINISTÉRIO PÚBLICO"
    if (nome or "").upper() in CNPJ_CONHECIDO or orgao_publico(nome or "") or re.match(r"(ESTADO|MUNICIPIO|UNIAO|FAZENDA PUBLICA)\b", nome_simples):
        return "ÓRGÃO PÚBLICO"
    return {11: "FÍSICA", 14: "JURÍDICA"}.get(len(digitos), "")


def chaves_do_reu(n):
    """Campos do réu n (1, 2, ...): (tipo de pessoa, nome, CNPJ). O réu 1 usa os campos de sempre."""
    sufixo = "" if n == 1 else f" {n}"
    return f"pessoa passivo{sufixo}", f"entidade{sufixo}", f"cnpj{sufixo}"


def numeros_dos_reus(dados):
    """[1] mais os réus 2, 3... que têm nome preenchido, em ordem."""
    return [1] + sorted(int(m[1]) for c, v in dados.items() if v and (m := re.fullmatch(r"entidade (\d+)", c)) and int(m[1]) >= 2)


def pessoas_do_processo(dados):
    """[(tipo de pessoa, nome, documento)] do autor e de cada réu. Só o TRF1 tem mais de um réu."""
    reus = numeros_dos_reus(dados) if TRIBUNAL["varios_reus"] else [1]
    return [POLOS["A"][2:]] + [chaves_do_reu(n) for n in reus]


def completar_com_inicial(dados, inicial, fixos=()):
    """Preenche o que faltar no .docx com a petição inicial e confere o que estiver nos dois.
    Se divergirem, para (melhor parar do que cadastrar com dado errado). Os campos em `fixos` (corrigidos
    na interface) valem mais que a inicial. No fim, exige os obrigatórios."""
    for campo, da_inicial in dados_da_inicial(inicial).items():
        no_docx = dados.get(campo, "")
        if campo in fixos or not da_inicial:
            continue
        if not no_docx:
            dados[campo] = da_inicial
        elif campo not in REGRAS and comparavel(campo, no_docx) != comparavel(campo, da_inicial):
            sys.exit(f"'{campo}' diverge: o .docx diz '{no_docx}' e a inicial diz '{da_inicial}'. Corrija antes de rodar.")
    if TRIBUNAL["varios_reus"]:  # TRF1: AUTOR e REU, a não ser que a ficha corrija
        for campo, valor in (("tipo ativo", "AUTOR"), ("tipo passivo", "REU")):
            if campo not in fixos:
                dados[campo] = valor
    for c_pessoa, c_nome, c_doc in pessoas_do_processo(dados):  # tipo de pessoa: se ninguém disse, deduz
        if not dados.get(c_pessoa):
            dados[c_pessoa] = identificar_pessoa(dados.get(c_nome), dados.get(c_doc))

    faltando = [c for c in CAMPOS_OBRIGATORIOS if not dados.get(c)]
    if faltando:
        sys.exit(f"Não achei na inicial (nem no .docx): {', '.join(faltando)}. Preencha na ficha do cliente.")
    if not re.sub(r"\D", "", dados["valor da causa"]).strip("0"):
        sys.exit("Valor da causa zerado no .docx e na inicial.")
    return dados


def pastas_de_clientes(raiz):
    """Pastas de clientes em 'Cadastro de processo' (com um PDF de inicial ou um .docx), fora 'Concluído' e a
    pasta do robô."""
    def eh_cliente(pasta):
        return any((f.lower().endswith(".docx") and not f.startswith("~$"))
                   or (f.lower().endswith(".pdf") and numero_do_anexo(f) is None) for f in os.listdir(pasta))
    return sorted(os.path.join(raiz, n) for n in os.listdir(raiz)
                  if n not in ("Concluído", "Lixeira") and os.path.join(raiz, n) != PASTA and os.path.isdir(os.path.join(raiz, n))
                  and eh_cliente(os.path.join(raiz, n)))


def cpf_valido(digitos):
    """Confere os dois dígitos verificadores do CPF (pega erro de digitação)."""
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False
    for n in (9, 10):
        resto = sum(int(digitos[i]) * (n + 1 - i) for i in range(n)) * 10 % 11
        if resto % 10 != int(digitos[n]):
            return False
    return True


def cnpj_valido(digitos):
    """Confere os dois dígitos verificadores do CNPJ."""
    if len(digitos) != 14 or digitos == digitos[0] * 14:
        return False
    for n in (12, 13):
        pesos = list(range(n - 7, 1, -1)) + list(range(9, 1, -1))
        resto = sum(int(d) * p for d, p in zip(digitos, pesos)) % 11
        if (0 if resto < 2 else 11 - resto) != int(digitos[n]):
            return False
    return True


def erro_documento(pessoa, documento):
    """O documento combina com o tipo de pessoa? Física só com CPF; jurídica e órgão público só com CNPJ;
    Ministério Público e ente/autoridade não precisam (o PJe busca pelo nome). '' se estiver certo."""
    digitos = re.sub(r"\D", "", documento or "")
    if pessoa == "FÍSICA":
        if len(digitos) == 14:
            return "é um CNPJ, mas pessoa física precisa de CPF"
        return "" if cpf_valido(digitos) else ("falta o CPF" if not digitos else "CPF inválido (confira os números)")
    if pessoa in ("JURÍDICA", "ÓRGÃO PÚBLICO"):
        if len(digitos) == 11:
            return "é um CPF, mas pessoa jurídica precisa de CNPJ"
        return "" if cnpj_valido(digitos) else ("falta o CNPJ" if not digitos else "CNPJ inválido (confira os números)")
    return ""


def formatar_documento(valor):
    """11 dígitos -> 000.000.000-00; 14 -> 00.000.000/0000-00; o resto fica como está."""
    d = re.sub(r"\D", "", valor)
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return valor


def formatar_valor(valor):
    """'9493,48', '9.493' ou 'R$ 9493' -> '9.493,48' / '9.493,00'. Ponto como decimal ('9493.48') fica como está
    (é ambíguo) e o erro_no_valor avisa."""
    v = valor.replace("R$", "").strip()
    m = re.fullmatch(r"(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?", v)
    if not m:
        return valor
    return f"{int(m[1].replace('.', '')):,}".replace(",", ".") + "," + (m[2] or "00").ljust(2, "0")


def sem_secundarios(valor):
    """'Nenhum', 'Não há', 'Não aplicável' no .docx ou na ficha: este processo não tem assuntos secundários, mesmo
    que a regra de assunto ou o padrão do escritório tragam."""
    return bool(re.fullmatch(r"(NAO( HA| TEM| SE APLICA| APLICAVEL)?|NENHUMA?)\.?", comparavel("", valor or "")))


def erro_no_valor(campo, valor):
    """Confere o formato dos campos que o robô digita em campo com máscara. '' se estiver certo."""
    digitos = re.sub(r"\D", "", valor)
    if (campo == "cpf" or re.fullmatch(r"cnpj( \d+)?", campo)) and valor.strip():
        if len(digitos) not in (11, 14):
            return "precisa ter 11 dígitos (CPF) ou 14 (CNPJ)"
        if not (cpf_valido(digitos) if len(digitos) == 11 else cnpj_valido(digitos)):
            return f"{'CPF' if len(digitos) == 11 else 'CNPJ'} inválido (confira os números)"
    if campo == "juízo 100% digital" and valor not in ("SIM", "NÃO"):
        return "escolha SIM ou NÃO"
    if campo.startswith("pessoa ") and valor not in PESSOAS:
        return f"escolha um destes: {', '.join(PESSOAS)}"
    if campo == "valor da causa" and not (re.fullmatch(r"\d[\d.]*,\d{2}", valor.strip()) and digitos.strip("0")):
        return "o valor da causa precisa estar no formato 1.234,56 e ser maior que zero"
    if campo in ("assunto principal", "assuntos secundários") and valor.strip() and not (
            campo == "assuntos secundários" and sem_secundarios(valor)):
        # cada assunto começa pelo código: é por ele que o robô pesquisa no PJe. Os secundários vêm num texto só,
        # separados por ponto e vírgula (a tela mostra um campo para cada um e junta ao salvar)
        assuntos = [a.strip() for a in re.split(r"[;\n]", valor) if a.strip()]
        sem_codigo = next((a for a in assuntos if not re.match(r"\d", a)), "" if assuntos else valor.strip())
        if sem_codigo:
            return f'"{sem_codigo}" está sem o código do PJe na frente (ex.: 10158 - FGTS)'
        if campo == "assuntos secundários" and (junto := next((a for a in assuntos if re.search(r"\s\d{3,}\s*-\s", a)), "")):
            return f'"{junto}" tem mais de um assunto no mesmo campo: ponha cada um no seu'
    return ""


def ler_correcoes(pasta):
    """Correções feitas na interface ({campo: valor}), gravadas na pasta do cliente."""
    caminho = os.path.join(pasta, ARQUIVO_CORRECOES)
    if not os.path.exists(caminho):
        return {}
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        sys.exit(f"O arquivo {ARQUIVO_CORRECOES} da pasta está corrompido: apague-o e corrija os dados de novo.")


def salvar_correcoes(pasta, correcoes):
    """Grava as correções; sem nenhuma, apaga o arquivo."""
    caminho = os.path.join(pasta, ARQUIVO_CORRECOES)
    if not correcoes:
        if os.path.exists(caminho):
            os.remove(caminho)
        return
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(correcoes, f, ensure_ascii=False, indent=2)


def valores_para_corrigir(pasta):
    """Para o formulário da interface: {campo: (valor no .docx, valor na inicial, correção salva)}.
    Para (SystemExit) se o problema for de arquivo, que não se corrige no formulário."""
    caminho_docx, inicial, _ = arquivos_da_pasta(pasta)
    do_docx, da_inicial, correcoes = ler_docx(caminho_docx), dados_da_inicial(inicial), ler_correcoes(pasta)
    base = {**{k: v for k, v in da_inicial.items() if v}, **{k: v for k, v in do_docx.items() if v}}
    # réu acrescentado ou tirado na ficha (só o nome dos réus 2, 3...: no TJMT a sugestão continua a de sempre)
    base = {**base, **{k: v for k, v in correcoes.items() if re.fullmatch(r"entidade ([2-9]|\d\d+)", k)}}
    for c_pessoa, c_nome, c_doc in pessoas_do_processo(base):  # sugestão do tipo de pessoa (vai na coluna "inicial")
        da_inicial.setdefault(c_pessoa, identificar_pessoa(base.get(c_nome), base.get(c_doc)))
    return {c: (do_docx.get(c, ""), da_inicial.get(c) or "", correcoes.get(c, ""))
            for c in set(do_docx) | set(da_inicial) | set(correcoes)}


def preparar(pasta):
    """Lê e confere a pasta da cliente ANTES de abrir o PJe. Para (SystemExit com a mensagem) se houver problema.
    'origem' diz de onde veio cada campo: '.docx', 'inicial' ou 'corrigido' (na interface)."""
    caminho_docx, inicial, anexos = arquivos_da_pasta(pasta)
    do_docx = ler_docx(caminho_docx)
    correcoes = ler_correcoes(pasta)
    errados = [f"{c}: {m}" for c, v in correcoes.items() if (m := erro_no_valor(c, v))]
    if errados:
        sys.exit(f"Correção inválida: {'; '.join(errados)}")
    dados = completar_com_inicial({**do_docx, **correcoes}, inicial, fixos=correcoes)
    for campo in ("assunto principal", "assuntos secundários"):  # venha de onde vier: sem o código o robô não acha no PJe
        if erro := erro_no_valor(campo, dados.get(campo) or ""):
            sys.exit(f"{campo.capitalize()}: {erro}. Corrija na ficha do cliente.")
    for c_pessoa, c_nome, c_doc in pessoas_do_processo(dados):  # cada tipo de pessoa exige um documento
        pessoa, nome = dados[c_pessoa], dados[c_nome]
        if pessoa not in PESSOAS:
            sys.exit(f"Tipo de pessoa inválido para '{nome}': '{pessoa}'. Escolha na ficha do cliente.")
        doc = dados.get(c_doc, "") or (CNPJ_CONHECIDO.get(nome.upper(), "") if pessoa == "ÓRGÃO PÚBLICO" else "")
        erro = "" if TRIBUNAL["varios_reus"] and pessoa == "ÓRGÃO PÚBLICO" and orgao_publico(nome) else erro_documento(pessoa, doc)
        if erro:
            sys.exit(f"'{nome}' ({pessoa.lower()}): {erro}. Corrija na ficha do cliente.")
    origem = {c: ("corrigido" if c in correcoes else
                  "regra" if (c.startswith("pessoa ") or c in REGRAS) and not do_docx.get(c) else
                  "inicial" if dados[c] and not do_docx.get(c) else ".docx") for c in dados}
    return {"pasta": pasta, "dados": dados, "inicial": inicial, "anexos": anexos, "origem": origem}


# ---------- o navegador: Playwright com o Google Chrome instalado ----------
# Tudo que mexe no navegador roda na mesma linha de execução (o Playwright exige): a interface web tem uma só
# linha de trabalho para o robô (app_web.trabalhador).

_playwright = None


def abrir_navegador():
    """O Chrome instalado no computador, com o perfil do robô (dados_do_escritorio/Perfil_PJe guarda a sessão do
    PJe). Alertas do PJe são aceitos e vão para o Console."""
    global _playwright
    if _playwright is None:
        _playwright = sync_playwright().start()
    args = ["--disable-blink-features=AutomationControlled", "--disable-notifications"]
    # no servidor não há tela: Chrome sem janela num tamanho fixo (as fotos das pausas saem iguais às do escritório)
    # em português e no horário de Cuiabá: o serviço do servidor não tem idioma, e o robô reconhece as mensagens do
    # PJe pelo texto ("Código inválido"); em inglês ele não reconheceria e tentaria o código de novo
    tela = dict(headless=True, viewport={"width": 1366, "height": 768}, locale="pt-BR",
                timezone_id="America/Cuiaba") if SERVIDOR else \
        dict(headless=False, no_viewport=True, args=["--start-maximized"] + args)
    try:
        contexto = _playwright.chromium.launch_persistent_context(
            os.path.join(DADOS, "Perfil_PJe"), channel="chrome", **{"args": args, **tela},
            ignore_default_args=["--enable-automation"])
    except ErroDoNavegador as e:
        if "is not found" in str(e):
            sys.exit("O robô usa o Google Chrome deste computador e não o encontrou. Instale o Chrome e tente de novo.")
        raise
    contexto.set_default_timeout(30000)
    # o PJe fala com o PJeOffice deste computador (localhost:8800); sem isto o Chrome pergunta "acessar outros apps e
    # serviços neste dispositivo" a cada assinatura. Só os endereços do PJe (login e TJMT); os outros sites continuam perguntando
    for origem in ORIGENS_PJEOFFICE:
        contexto.grant_permissions(["local-network-access"], origin=origem)
    pagina = contexto.pages[0] if contexto.pages else contexto.new_page()

    pagina.on("dialog", responder_alerta)
    return pagina


def responder_alerta(dialogo):
    """Alerta do navegador: anota (o login com certificado só avisa por alerta, ex.: PJeOffice fechado) e aceita.
    Pergunta de excluir/remover o robô recusa: nenhuma etapa dele exclui nada, e aceitar apagou um anexo do
    rascunho (18/12/2026, alguém mexendo no Chrome enquanto o robô recarregava a página)."""
    log(f"  Alerta do navegador: {dialogo.message}")
    alertas.append(dialogo.message)
    if re.search(r"exclu|remov|apag", dialogo.message, re.I):
        log("  (recusado: o robô não exclui nada)")
        dialogo.dismiss()
    else:
        dialogo.accept()


def esperar_ate(condicao, timeout=30, intervalo=0.25):
    """Repete condicao() até dar algo verdadeiro (e devolve) ou passar o tempo (TempoEsgotado). A página
    redesenhando no meio (elemento sumiu, página trocou) conta como 'ainda não'."""
    limite = time.time() + timeout
    while True:
        try:
            valor_ = condicao()
        except ErroDoNavegador as e:
            if "closed" in str(e).lower():  # Chrome fechado: não adianta esperar
                raise
            valor_ = None
        if valor_:
            return valor_
        if time.time() > limite:
            raise TempoEsgotado(f"Tempo esgotado ({timeout} s) esperando a tela do PJe.")
        time.sleep(intervalo)


def logado(d):
    """Qualquer página do PJe com sessão aberta (painel, Quadro de avisos, aviso novo...) tem o link de Sair.
    Não depender da página que o PJe abre depois do login: ela muda (ex.: Quadro de avisos de 20/10/2026)."""
    return bool(d.query_selector("[id='tabConsultaProcesso_lbl']") or d.query_selector("a[href*='logout.seam']"))


@functools.cache
def cliente_segredos():
    from google.cloud import secretmanager  # só o servidor precisa da biblioteca
    return secretmanager.SecretManagerServiceClient()


def ler_config():
    """Login do PJe deste escritório: cpf, senha, totp_key (e totp_qr). Modo local: config.json; servidor: o
    segredo do escritório no Secret Manager. Escritório novo, que ainda não salvou o login: {}."""
    if SERVIDOR:
        from google.api_core.exceptions import NotFound
        try:
            versao = cliente_segredos().access_secret_version(request={"name": SEGREDO + "/versions/latest"})
        except NotFound:
            return {}
        return json.loads(versao.payload.data)
    try:
        with open(ARQUIVO_CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def gravar_config(config):
    """Grava o login do PJe. No servidor, cria a versão nova do segredo e destrói as anteriores (a senha velha
    não fica guardada)."""
    if SERVIDOR:
        cliente = cliente_segredos()
        nova = cliente.add_secret_version(request={"parent": SEGREDO, "payload": {
            "data": json.dumps(config, ensure_ascii=False).encode("utf-8")}})
        for v in cliente.list_secret_versions(request={"parent": SEGREDO, "filter": "state:ENABLED"}):
            if v.name != nova.name:
                cliente.destroy_secret_version(request={"name": v.name})
        return
    gravar_json(ARQUIVO_CONFIG, config)


ERRO_LOGIN = "#input-error, #input-error-otp-code, .kc-feedback-text, .alert-error, #mensagemErroLogin, .rich-messages"
ERRO_NA_TELA = ".rich-messages, .alert-danger"  # os avisos do PJe nas telas do cadastro
# órgão público do TRF1 (pesquisa pelo nome; telas lidas em 18/12/2026)
SEL_ORGAO_NOME = "input[id$=':preCadastroPessoaFisica_nomePJ']"
SEL_ORGAO_PESQUISAR = "input[id$=':btnPesquisarOrgaoPublico']"
SEL_ORGAO_RESULTADO = "[id='preCadastroPessoaFisicaForm:orgaoPublicoList'] tbody tr"  # 5 por página; o CNPJ é a última célula
SEL_ORGAO_PROXIMA = "[id='preCadastroPessoaFisicaForm:orgaoPublicoListPanel'] .rich-inslider-inc-horizontal"
# ponytail: o botão de inserir não foi visto no TRF1 (aparece depois de escolher a linha); este é o do TJMT. Confirmar na Tarefa 10.
SEL_ORGAO_INSERIR = "input[id$=':btnInserirOrgPub']"
MAX_PAGINAS_ORGAO = 200  # o INSS tem 131 páginas de unidades
SEL_JUIZO_DIGITAL = "input[id$='solicitadoJuizo100PorCentoDigitalSelectOneRadio:{}']"  # 0 = Sim, 1 = Não (aba Características)
NOVO_AUTENTICADOR = "#kc-totp-settings-form"  # página do QR: o PJe quer um autenticador novo (pediram 'Configurar novo dispositivo')
CONFIGURE_NO_ROBO = "Em Configurações > Login do PJe, clique em 'Configurar o código pelo robô'."


def limpar_chave(chave):
    """A chave do autenticador sem espaços e hífens, em maiúsculas (a tela mostra a chave em grupos de 4; quem copia
    de lá traz os espaços). '' se não for uma chave base32 válida (só A-Z e 2-7: um '1' costuma ser um I ou L)."""
    chave = re.sub(r"[\s-]", "", chave or "").upper().rstrip("=")
    try:
        base64.b32decode(chave + "=" * (-len(chave) % 8))
    except ValueError:  # binascii.Error
        return ""
    return chave


CHAVE_INVALIDA = ("a chave do autenticador está errada: ela só tem letras de A a Z e números de 2 a 7 (confira se "
                  "não trocou I por 1, O por 0 ou B por 8)")


def _protobuf(dados):
    """[(número do campo, valor)] de uma mensagem protobuf (só o que a exportação do Google Authenticator usa)."""
    def varint(i):
        n = s = 0
        while True:
            c = dados[i]
            i += 1
            n, s = n | (c & 0x7F) << s, s + 7
            if not c & 0x80:
                return n, i
    i, campos = 0, []
    while i < len(dados):
        chave, i = varint(i)
        tipo = chave & 7
        if tipo == 0:
            valor, i = varint(i)
        elif tipo == 2:
            n, i = varint(i)
            valor, i = dados[i:i + n], i + n
        elif tipo in (1, 5):
            n = 8 if tipo == 1 else 4
            valor, i = dados[i:i + n], i + n
        else:
            raise ValueError(f"protobuf tipo {tipo}")
        campos.append((chave >> 3, valor))
    return campos


def contas_do_texto_qr(texto):
    """As contas de 2 fatores de um QR: [{chave, emissor, nome}]. Aceita o QR de cadastro (otpauth://totp/...) e o de
    'Transferir contas' do Google Authenticator (otpauth-migration://...). Só TOTP de 6 dígitos (o do PJe)."""
    from urllib.parse import urlparse, parse_qs, unquote
    url = urlparse(texto.strip())
    q = parse_qs(url.query)
    if url.scheme == "otpauth" and url.netloc == "totp":
        nome = unquote(url.path.lstrip("/"))
        emissor = q.get("issuer", [nome.split(":")[0] if ":" in nome else ""])[0]
        contas = [{"chave": q.get("secret", [""])[0], "emissor": emissor, "nome": nome.split(":", 1)[-1]}]
    elif url.scheme == "otpauth-migration":
        contas = []
        for n, v in _protobuf(base64.b64decode(q.get("data", [""])[0])):
            if n != 1:
                continue
            p = dict(_protobuf(v))  # 1 chave, 2 nome, 3 emissor, 4 algoritmo, 5 dígitos, 6 tipo (0 = não informado)
            if p.get(4, 1) in (0, 1) and p.get(5, 1) in (0, 1) and p.get(6, 2) in (0, 2):  # SHA1, 6 dígitos, TOTP
                contas.append({"chave": base64.b32encode(p.get(1, b"")).decode(), "emissor": p.get(3, b"").decode(),
                               "nome": p.get(2, b"").decode()})
    else:
        return []
    return [{**c, "chave": limpar_chave(c["chave"])} for c in contas if limpar_chave(c["chave"])]


def conta_do_pje_no_qr(imagem):
    """A conta do PJe num QR (bytes da imagem: print ou foto). Para (ValueError com a mensagem) se não der."""
    import io
    import zxingcpp  # leitor de QR (pequeno, sem dependências)
    from PIL import Image, ImageOps
    try:
        foto = ImageOps.exif_transpose(Image.open(io.BytesIO(imagem))).convert("L")
    except Exception:
        raise ValueError("Não consegui abrir a imagem. Envie um print ou foto (PNG ou JPG).")
    textos = [r.text for r in zxingcpp.read_barcodes(foto)]
    if not textos:
        raise ValueError("Não achei um QR na imagem. Tire um print com o QR inteiro e nítido.")
    contas = [c for t in textos for c in contas_do_texto_qr(t)]
    if not contas:
        raise ValueError("Esse QR não é de um app autenticador. Use o QR do PJe ou o de 'Transferir contas' do Google Authenticator.")
    do_pje = [c for c in contas if re.search(r"pje|pdpj|jus\.?br|tjmt", f"{c['emissor']} {c['nome']}", re.I)]
    if len(contas) == 1 or len(do_pje) == 1:
        return (do_pje or contas)[0]
    nomes = ", ".join(c["emissor"] or c["nome"] for c in contas)
    raise ValueError(f"O QR tem {len(contas)} contas ({nomes}) e não sei qual é a do PJe. "
                     "Exporte só a conta do PJe no Google Authenticator e envie de novo.")


def mensagens_da_tela(d, seletor=ERRO_LOGIN):
    """As mensagens de erro que o PJe mostra (no login, por padrão), juntas numa linha."""
    return " | ".join(e.inner_text().strip() for e in d.query_selector_all(seletor) if e.inner_text().strip())


def cpf_e_senha(d, config):
    """Tela de login: CPF, senha e Entrar. Devolve a tela seguinte: 'codigo', 'novo autenticador' ou 'logado'."""
    d.goto(URL_LOGIN)
    # O perfil pode já ter sessão ativa: espera o formulário de login OU o painel
    esperar_ate(lambda: d.query_selector("#username") or logado(d))
    if logado(d):
        return "logado"
    log("Fazendo login (CPF e senha)...")
    for tentativa in range(3):  # a tela de login às vezes se redesenha enquanto o robô digita
        try:
            visivel(d, "#username").fill(re.sub(r"\D", "", config["cpf"]))
            visivel(d, "#password").fill(config["senha"])
            break
        except ErroDoNavegador:
            if tentativa == 2:
                raise
            d.wait_for_timeout(2000)
    # O PJe alterna entre duas telas de login: a nova (botão kc-login) e a antiga loginOld.seam (botão btnEntrar,
    # visto em 20/10/2026). Clica no botão que existir.
    botao = next((e for e in d.query_selector_all("#kc-login, #btnEntrar, input[type='submit'][value='Entrar']")
                  if e.is_visible()), None)
    if not botao:
        sys.exit("A tela de login do PJe mudou: não achei o botão Entrar. Entre à mão no Chrome do robô e tente de novo.")
    botao.click()
    # depois da senha: o código de 2 fatores, a página do QR (dispositivo novo pedido) ou, às vezes, direto o painel
    try:
        esperar_ate(lambda: d.query_selector("#otp") or d.query_selector(NOVO_AUTENTICADOR) or logado(d)
                    or mensagens_da_tela(d), 60)
    except TempoEsgotado:
        sys.exit("Depois do CPF e senha o PJe mostrou uma tela que o robô não conhece. Termine o login à mão no "
                 "Chrome do robô e tente de novo.")
    if d.query_selector("#otp"):
        return "codigo"
    if d.query_selector(NOVO_AUTENTICADOR):
        return "novo autenticador"
    if logado(d):
        return "logado"
    sys.exit(f"O PJe recusou o login: {mensagens_da_tela(d)}")


alertas = []  # mensagens dos alertas do navegador (o handler de abrir_navegador guarda aqui)
ESPERA_CERTIFICADO = 120  # s: na 1ª vez o PJeOffice pode abrir a janela dele (escolher o certificado, senha)
entrou_com_certificado = False  # a sessão aberta agora foi feita com o certificado (a de senha não busca CPF novo na Receita)


def com_certificado(d):
    """Login pelo botão CERTIFICADO DIGITAL: a página chama o PJeOffice deste computador (localhost:8800), que
    assina o desafio com o certificado e o PJe entra. Os erros chegam como alerta do navegador."""
    global entrou_com_certificado
    d.goto(URL_LOGIN)
    esperar_ate(lambda: d.query_selector("#kc-pje-office") or logado(d))
    if not logado(d):
        log("Fazendo login (certificado digital, pelo PJeOffice)...")
        alertas.clear()
        clicar(d, "#kc-pje-office")
        try:
            esperar_ate(lambda: logado(d) or d.query_selector("#otp") or d.query_selector(NOVO_AUTENTICADOR) or alertas
                        or mensagens_da_tela(d), ESPERA_CERTIFICADO)
        except TempoEsgotado:
            sys.exit(f"O PJeOffice não respondeu em {ESPERA_CERTIFICADO // 60} minutos. Veja se ele abriu uma janela pedindo "
                     "para escolher o certificado ou a senha dele, e tente de novo.")
        if "encontrar o PJe Office" in " ".join(alertas):
            sys.exit("O PJeOffice não está aberto neste computador. Abra o PJeOffice Pro (precisa dele e do certificado "
                     "instalados aqui) e tente de novo, ou, em Ajustes > Acesso ao PJe, volte para CPF, senha e código.")
        if d.query_selector(NOVO_AUTENTICADOR):
            sys.exit("O PJe está pedindo para cadastrar um autenticador novo (alguém clicou em 'Configurar novo "
                     "dispositivo'). " + CONFIGURE_NO_ROBO)
        if d.query_selector("#otp"):  # o PJe pede o código de 2 fatores também depois do certificado
            digitar_codigo(d, ler_config())
        elif not logado(d):
            sys.exit(f"O login com certificado não deu certo: {' | '.join(alertas) or mensagens_da_tela(d)}")
    entrou_com_certificado = True


def sair_do_pje(d):
    sair = d.query_selector("a[href*='logout.seam']")
    if sair:
        d.goto(urljoin(d.url, sair.get_attribute("href")))


def com_senha(d):
    """Login por CPF + senha + código TOTP, os três do config.json."""
    global entrou_com_certificado
    entrou_com_certificado = False
    config = ler_config()
    if not (config.get("cpf") and config.get("senha")):
        sys.exit("Falta o login do PJe (CPF e senha). Preencha em Configurações > Login do PJe e clique em Salvar alterações.")
    tela = cpf_e_senha(d, config)
    if tela == "novo autenticador":  # não conclui sozinho no meio do cadastro: trocaria o código do celular do advogado
        sys.exit("O PJe está pedindo para cadastrar um autenticador novo (alguém clicou em 'Configurar novo dispositivo'). "
                 + CONFIGURE_NO_ROBO)
    if tela == "codigo":
        digitar_codigo(d, config)


def digitar_codigo(d, config):
    """Tela do código de 2 fatores (vem depois da senha e também depois do certificado): o código da chave guardada."""
    if not config.get("totp_key"):
        sys.exit("Falta a chave do autenticador do PJe. " + CONFIGURE_NO_ROBO)
    chave = limpar_chave(config["totp_key"])
    if not chave:
        sys.exit(f"{CHAVE_INVALIDA[0].upper()}{CHAVE_INVALIDA[1:]}. Cole de novo em Configurações > Login do PJe "
                 "ou clique em 'Configurar o código pelo robô'.")
    visivel(d, "#otp").fill(pyotp.TOTP(chave).now())
    visivel(d, "xpath=//input[@type='submit' or @value='VALIDAR' or @value='Validar']").click()
    try:
        esperar_ate(lambda: logado(d) or mensagens_da_tela(d), 40)
    except TempoEsgotado:
        pass  # a espera de entrar() dá o erro de tempo (e o cadastro tenta de novo)
    if "inválido" in mensagens_da_tela(d).lower():
        sys.exit("O PJe recusou o código do autenticador: a chave guardada não vale mais (alguém configurou um "
                 "dispositivo novo?). " + CONFIGURE_NO_ROBO)


def entrar(d):
    """Login no PJe: com o certificado (PJeOffice) se estiver ligado em Ajustes, senão CPF, senha e código.
    Se a sessão ainda estiver ativa (e foi feita do jeito escolhido), só confere o painel."""
    certificado = LOGIN_CERTIFICADO or TRIBUNAL["certificado"]
    try:
        if d.url.startswith(TRIBUNAL["base"]) and logado(d):  # sessão de outro tribunal não vale
            if not certificado or entrou_com_certificado:
                return d  # recuperando no meio do cadastro com a sessão viva: não precisa logar de novo
            # sessão de senha (ou de antes de reabrir o robô) e agora é com certificado: sai e entra de novo
            log("Saindo do PJe para entrar com o certificado...")
            sair_do_pje(d)
    except ErroDoNavegador:
        pass
    com_certificado(d) if certificado else com_senha(d)
    esperar_ate(lambda: logado(d), 40)
    if "QuadroAviso" in d.url:  # aviso novo do tribunal: o robô segue, mas mostra no Console
        titulos = [e.inner_text().strip() for e in d.query_selector_all(
            "[id*='quadroAvisoPapelMensagem'] h1, [id*='quadroAvisoPapelMensagem'] h2, [id*='quadroAvisoPapelMensagem'] h3")
            if e.inner_text().strip()]
        log(f"  O PJe abriu o Quadro de avisos{': ' + ' / '.join(titulos[:3]) if titulos else ''}. Seguindo.")
    log("Login OK.")
    return d


def chave_do_texto(textos):
    """A chave que o PJe mostra em 'Não foi possível ler o código QR?': 32 letras/números em grupos de 4."""
    return next((t.replace(" ", "") for t in textos if re.fullmatch(r"[A-Z2-7]{4}( [A-Z2-7]{4}){5,}", t.strip())), None)


# Link do e-mail do PJe: https de um endereço da Justiça. Conferido no texto cru e não com urlparse, que lê "\" e "@"
# diferente do Chrome (https://golpe.com\@x.jus.br passa no urlparse e abre o golpe.com).
LINK_DA_JUSTICA = re.compile(r"https://(?:[a-z0-9-]+\.)+jus\.br(?:[/?#][^\s\\]*)?", re.I | re.A)


def configurar_codigo(d, pedir_link, guardar):
    """Primeiro acesso ou chave perdida: cadastra o robô como autenticador do PJe (2 fatores).
    Depois do CPF e senha, se o PJe pedir o código, clica em 'Configurar novo dispositivo' e espera o link do e-mail
    (pedir_link(pediu) devolve o link colado na interface); se já mostrar a página do QR, segue direto. Na página do
    QR lê a chave e o QR da MESMA abertura (cada abertura gera outra chave), chama guardar(chave, qr) ANTES de concluir
    (se algo cair depois, a chave não se perde) e conclui com o código gerado da chave. O dispositivo novo substitui o
    antigo: o celular precisa escanear o mesmo QR."""
    config = ler_config()
    if not (config.get("cpf") and config.get("senha")):
        sys.exit("Salve o CPF e a senha do PJe antes de configurar o código.")
    if logado(d):  # com a sessão aberta o PJe não mostra a tela do código: sai antes
        log("Saindo do PJe para configurar o código...")
        sair_do_pje(d)
    tela = cpf_e_senha(d, config)
    if tela == "logado":
        sys.exit("O PJe entrou sem pedir o código de 2 fatores: não há o que configurar.")
    if tela == "codigo":
        pedir = next((e for e in d.query_selector_all("a, button") if e.is_visible()
                      and "novo dispositivo" in (e.inner_text() or "").lower()), None)
        if pedir:
            log("Pedindo ao PJe um dispositivo novo (o PJe manda um e-mail com o link)...")
            pedir.click()
            d.wait_for_timeout(3000)
            campo = d.query_selector("#username")  # se o PJe perguntar de quem é a conta
            if campo and campo.is_visible():
                campo.fill(re.sub(r"\D", "", config["cpf"]))
                next(e for e in d.query_selector_all("input[type='submit'], button[type='submit']") if e.is_visible()).click()
                d.wait_for_timeout(3000)
            aviso = mensagens_da_tela(d)
            if aviso:
                log(f"  O PJe disse: {aviso}")
        else:
            log("Não achei no PJe o 'Configurar novo dispositivo': peça pelo PJe e cole o link do e-mail.")
        if not d.query_selector(NOVO_AUTENTICADOR):
            d.goto(pedir_link(bool(pedir)))
            if not LINK_DA_JUSTICA.fullmatch(d.url):  # redirecionou para outro site ou para um endereço da própria máquina
                d.goto("about:blank")  # a foto da parada não pode guardar a página de fora
                sys.exit("O link levou o Chrome para fora do PJe. Cole o link do e-mail do PJe, sem mudar nada nele.")
            try:
                esperar_ate(lambda: d.query_selector(NOVO_AUTENTICADOR), 60)
            except TempoEsgotado:
                sys.exit(f"O link não abriu a página do QR (pode ter expirado ou já ter sido usado). {mensagens_da_tela(d)} "
                         "Clique em 'Configurar o código pelo robô' de novo.")
    log("Lendo a chave na página do QR...")
    imagem = d.query_selector("#kc-totp-secret-qr-code, img[alt*='Barcode']")  # o QR (alt 'Figure: Barcode' no PJe)
    qr = (imagem.get_attribute("src") or "") if imagem else ""
    qr = qr if qr.startswith("data:image") else ""
    segredo = d.query_selector("input[name='totpSecret']")  # a mesma chave do QR, escondida no formulário
    if segredo and segredo.get_attribute("value"):
        chave = base64.b32encode(segredo.get_attribute("value").encode()).decode().rstrip("=")
    else:  # sem o campo escondido: a chave em texto; o QR desta abertura já não vale
        clicar(d, "#mode-manual")
        chave = esperar_ate(lambda: chave_do_texto(d.evaluate(
            "() => [...document.querySelectorAll('p, span, code, strong, div')].map(e => e.innerText.trim())")), 30)
        qr = ""
    guardar(chave, qr)
    log("Cadastrando o robô como autenticador...")
    visivel(d, "#totp").fill(pyotp.TOTP(chave).now())
    visivel(d, "#saveTOTPBtn").click()
    try:
        esperar_ate(lambda: logado(d) or mensagens_da_tela(d) or not d.query_selector(NOVO_AUTENTICADOR), 60)
    except TempoEsgotado:
        pass
    if d.query_selector(NOVO_AUTENTICADOR):
        sys.exit(f"O PJe não aceitou o cadastro do autenticador: {mensagens_da_tela(d) or 'sem mensagem'}.")
    log("Autenticador cadastrado: o robô já gera o código sozinho.")
    return chave, qr


def navegador(logar=True):
    """O Chrome do robô, logado. Se a janela foi fechada, abre outro e faz o login (logar=False: só abre)."""
    global navegador_atual
    if navegador_atual is not None:
        try:
            if not navegador_atual.is_closed():
                navegador_atual.title()  # dá erro se o Chrome do robô foi fechado
                return navegador_atual
        except Exception:
            pass
        fechar_navegador()
    log("Abrindo o Chrome do robô...")
    # guarda a página ANTES do login: se o login parar (senha errada, código recusado...), o Chrome continua aberto
    # com o perfil travado, e a próxima tentativa tem de reaproveitá-lo em vez de abrir outro (que falharia)
    navegador_atual = abrir_navegador()
    return entrar(navegador_atual) if logar else navegador_atual


def fechar_navegador():
    """Fecha o Chrome do robô (no servidor, quando a fila do escritório acaba: libera memória para os outros)."""
    global navegador_atual
    if navegador_atual is not None:
        try:
            navegador_atual.context.close()
        except Exception:  # já fechado
            pass
    navegador_atual = None


# ---------- utilitários de tela ----------

saida = lambda linha: print(linha, flush=True)  # a interface troca por uma função que escreve na tela
parar = False  # a interface liga quando clicam em Parar; o robô para na próxima ação
navegador_atual = None  # a página do Chrome do robô; navegador() abre outro se a janela for fechada


def pedir_ajuda(etapa, nome_etapa, problema, foto, confirmar=""):
    """Chamada quando o robô não consegue seguir. A interface troca por uma função que mostra o painel de
    pausa e devolve 'repetir', 'continuar' ou 'pular' (com `confirmar`, um CPF: também 'mesma pessoa').
    Na linha de comando, para no primeiro problema."""
    return "pular"


def log(msg):
    saida(f"[{time.strftime('%H:%M:%S')}] {msg}")


def anotar(tipo, **campos):
    """Guarda um acontecimento (cadastro, pausa, resolvido sozinho, correção) no histórico deste escritório.
    Se não der para gravar, o cadastro segue."""
    linha = json.dumps({"tipo": tipo, "quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "tribunal": TRIBUNAL["sigla"], **campos}, ensure_ascii=False)
    try:
        os.makedirs(os.path.dirname(ARQUIVO_HISTORICO), exist_ok=True)
        with open(ARQUIVO_HISTORICO, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError as e:
        log(f"  Não consegui anotar no histórico do relatório ({e}).")


def resumo(erro):
    """Mensagem curta de uma exceção (as do navegador vêm com o registro inteiro da tentativa)."""
    msg = str(erro).split("\n")[0].replace("Message:", "").strip()
    return f"{type(erro).__name__}: {msg}" if msg else type(erro).__name__


def valor(e):
    return e.evaluate("e => e.value")  # o valor de agora (o atributo value guarda só o inicial)


def destacar(e):
    """Rola até o elemento e contorna de vermelho: mostra na tela o que o robô vai mexer."""
    e.evaluate("e => { e.scrollIntoView({block: 'center'}); e.style.outline = '3px solid red'; }")


def descrever(d, e, seletor):
    """Nome legível do botão/campo para o log (texto, rótulo do rádio ou valor); senão o seletor."""
    if e.get_attribute("type") == "radio":
        rotulo = d.query_selector(f"label[for='{e.get_attribute('id')}']")
        return rotulo.inner_text().strip() if rotulo else seletor
    return (e.inner_text() or e.get_attribute("value") or e.get_attribute("title") or "").strip()[:60] or seletor


SEM_AJAX = """() => ['_viewRoot:status.start', 'modalStatus', 'modalStatusContainer'].every(id => {
    const e = document.getElementById(id); return !e || e.style.display == 'none'; })"""


def aguardar(d):
    """Espera o AJAX do PJe (RichFaces) terminar e faz a pausa de acompanhamento."""
    d.wait_for_timeout(500)
    esperar_ate(lambda: d.evaluate(SEM_AJAX), 60)
    if "errorUnexpected" in d.url:
        raise RuntimeError("O PJe respondeu 'Erro inesperado'.")  # dá para refazer a etapa
    if parar:
        sys.exit("Parado pelo usuário.")
    if PAUSA_SEGUNDOS:
        d.wait_for_timeout(PAUSA_SEGUNDOS * 1000)


def visivel(d, seletor, timeout=30):
    return esperar_ate(lambda: next((e for e in d.query_selector_all(seletor) if e.is_visible()), None), timeout)


def clicar(d, seletor):
    e = visivel(d, seletor)
    log(f"    clicar: {descrever(d, e, seletor)}")
    for tentativa in range(3):
        try:
            destacar(e)
            d.wait_for_timeout(PAUSA_SEGUNDOS * 500)
            e.click(timeout=10000)
            break
        except ErroDoNavegador:
            if tentativa == 2:
                raise
            aguardar(d)  # tela de "carregando" na frente, ou o PJe redesenhou o botão: espera e acha de novo
            e = visivel(d, seletor)
    aguardar(d)


def parecido(texto):
    """Forma de comparar com as opções do PJe sem depender de acento, maiúscula, pontuação e 'e/de/da/do'
    ('DIREITO ADMINISTRATIVO OUTRAS MATÉRIAS DIREITO PÚBLICO' = 'Direito Administrativo e Outras Matérias de Direito Público')."""
    palavras = re.sub(r"[^A-Z0-9 ]", " ", comparavel("opção", texto)).split()
    return " ".join(p for p in palavras if p not in ("E", "DE", "DA", "DO", "DAS", "DOS"))


def com_busca(e):
    """Lista com busca (select2, ex.: Tipo da Parte desde 23/10/2026): o <select> de verdade fica escondido."""
    return "select2-hidden-accessible" in (e.get_attribute("class") or "")


def lista(d, seletor, timeout=30):
    """O <select> do seletor que está na tela: visível, ou escondido por uma lista com busca."""
    return esperar_ate(lambda: next((e for e in d.query_selector_all(seletor) if com_busca(e) or e.is_visible()), None),
                       timeout)


def opcoes_da_lista(campo):
    """[(valor, texto)] das opções do <select> (lidas na página: funciona com o <select> escondido)."""
    return [tuple(o) for o in campo.evaluate("s => Array.from(s.options).map(o => [o.value, o.textContent.trim()])")]


def opcoes_validas(d, seletor):
    """Os textos das opções da lista, sem o 'Selecione' (para mostrar na pausa o que o PJe tem)."""
    return [t for _, t in opcoes_da_lista(lista(d, seletor)) if t and "selecione" not in t.lower()]


def escolher(d, seletor, texto):
    """Seleciona a opção de texto igual a `texto` (ou que termine com ele, ex.: '(12078)'). Se não houver igual,
    aceita a escrita parecida (sem acento, 'e/de/do'...). Sem nenhuma, pausa mostrando as opções que o PJe tem."""
    def opcao():
        opcoes = opcoes_da_lista(lista(d, seletor))
        achou = ([o for o in opcoes if o[1] == texto] or [o for o in opcoes if o[1].endswith(texto)]
                 or [o for o in opcoes if parecido(o[1]) == parecido(texto)])
        return achou[0] if achou else None
    log(f"    escolher: {texto}")
    destacar(lista(d, seletor))
    try:
        escolhida, rotulo = esperar_ate(opcao, 30)
    except TempoEsgotado:
        raise Problema(f"Opção '{texto}' não existe no PJe. Opções da lista: {' | '.join(opcoes_validas(d, seletor)[:15])}. "
                       "Escolha a certa na ficha do cliente e clique em Tentar de novo, ou escolha à mão no Chrome e clique em Continuar.")
    if rotulo != texto:
        log(f"    (no PJe está escrito '{rotulo}')")
    campo = lista(d, seletor)
    if com_busca(campo):  # a lista com busca só avisa o PJe pela troca via jQuery (a tela muda e o AJAX dispara)
        campo.evaluate("(s, v) => jQuery(s).val(v).trigger('change')", escolhida)
    else:
        campo.select_option(value=escolhida)
    aguardar(d)


def digitar(d, seletor, digitos):
    """Campos com máscara (CPF, CNPJ, valor): a máscara posiciona o cursor logo depois do foco e alguns
    campos disparam AJAX no foco. Então foca, espera, limpa, volta ao início e digita tecla a tecla,
    conferindo os dígitos (até 3 tentativas)."""
    log(f"    digitar: {digitos}")
    for _ in range(3):
        visivel(d, seletor).evaluate("e => { e.scrollIntoView({block: 'center'}); e.focus(); }")
        d.wait_for_timeout(500)
        aguardar(d)
        campo = visivel(d, seletor)  # o AJAX do foco pode redesenhar o campo
        destacar(campo)
        campo.focus()
        for tecla in ("Control+A", "Delete", "Home"):
            d.keyboard.press(tecla)
        d.keyboard.type(digitos, delay=50)
        if re.sub(r"\D", "", valor(campo)) == digitos:
            return campo
    raise RuntimeError(f"O campo {seletor} ficou '{valor(campo)}', esperado {digitos}.")  # dá para refazer a etapa


# ---------- abas do cadastro ----------

def dados_iniciais(d, dados):
    """Tela Novo processo (vista em 04/11/2026): Matéria -> Jurisdição -> Competência -> Classe, nessa ordem, porque
    cada lista só se enche depois da escolha anterior. Depois clica em Incluir, que cria o rascunho."""
    d.goto(URL_NOVO_PROCESSO)
    esperar_ate(lambda: d.query_selector("[id='form_lbl']"))  # aba "Dados iniciais"
    escolher(d, "select[id$=':areaDireitoCombo']", dados["matéria"])
    escolher(d, "select[id$=':jurisdicaoCombo']", dados["jurisdição"])
    competencia(d, dados)
    codigo = re.search(r"\((\d+)\)", dados["classe judicial"])[1]
    escolher(d, "select[id$=':classeJudicialCombo']", f"({codigo})")
    try:
        clicar(d, "input[id$=':incluiProcessoButton']")  # cria o rascunho
        esperar_ate(lambda: d.query_selector("[id='assunto_lbl']"), 40)
    except Exception:
        if id_do_rascunho(d):  # criou e a tela demorou: cadastrar() continua dele
            raise
        # falha técnica aqui faria o robô refazer a etapa e clicar em Incluir de novo: rascunho repetido
        raise Problema("O PJe não abriu o rascunho depois do Incluir: não sei se ele chegou a ser criado. Confira no PJe a "
                       "lista de processos não protocolados: se apareceu um rascunho novo deste cliente, exclua-o. Depois "
                       "clique em Tentar de novo.") from None


def competencia(d, dados):
    """Lista Competência (desde 23/10/2026, logo depois da jurisdição). O valor vem da leitura da inicial, do .docx
    ou da ficha; sem ele, pausa mostrando as opções do PJe. Sem a lista na tela (PJe antigo), não faz nada."""
    seletor = "select[id$=':comboConflitoCompetencia']"
    if not d.query_selector(seletor):
        return
    if dados.get("competência"):
        escolher(d, seletor, dados["competência"])
        return
    try:  # as opções chegam pelo AJAX da jurisdição
        esperar_ate(lambda: len(opcoes_da_lista(lista(d, seletor))) > 1)
    except TempoEsgotado:
        pass
    raise Problema(f"O robô não sabe a COMPETÊNCIA deste processo. Opções do PJe: {' | '.join(opcoes_validas(d, seletor)[:20])}. Escolha na "
                   "ficha do cliente e clique em Tentar de novo, ou escolha no Chrome a competência e a classe, clique em "
                   "Incluir e depois em Continuar.")


def codigos_de_assunto(texto):
    """'1156 - DIREITO DO CONSUMIDOR, 7779 - Indenização...' -> ['1156', '7779']: o código no começo e depois de
    cada vírgula ou ponto e vírgula (no TRF1 um assunto complementar só entra depois de um que não seja)."""
    return re.findall(r"(?:^|[,;\n])\s*(\d+)(?=\s*(?:-|[,;\n]|$))", texto)  # "Reajuste de 28,86%": o 86 não é código


def assunto(d, dados):
    """O assunto principal e depois os secundários (opcionais), na ordem: para cada código, digita, pesquisa e clica
    em Adicionar no resultado de baixo. Um assunto sem o código na frente pausa: se fosse ignorado, o processo seria
    protocolado sem ele."""
    principal, secundarios = dados["assunto principal"] or "", dados.get("assuntos secundários") or ""
    if sem_secundarios(secundarios):
        secundarios = ""
    erro = ("falta o assunto principal" if not principal.strip() else
            erro_no_valor("assunto principal", principal) or erro_no_valor("assuntos secundários", secundarios))
    if erro:
        raise Problema(f"Assunto: {erro}. Corrija na ficha do cliente e clique em Tentar de novo.")
    clicar(d, "[id='assunto_lbl']")
    for codigo in codigos_de_assunto(principal) + codigos_de_assunto(secundarios):
        no_processo = f"xpath=//table[starts-with(@id,'l_processoAssuntoListList')]//td[normalize-space()='{codigo}']"
        if d.query_selector_all(no_processo):
            log(f"  O assunto {codigo} já está no processo.")
            continue
        visivel(d, "input[id$=':codAssuntoTrf']").fill(codigo)
        clicar(d, "[id='r_processoAssuntoListSearchForm:search']")
        try:
            adicionar = visivel(d, f"xpath=//table[starts-with(@id,'r_processoAssuntoListList')]//tr[td[normalize-space()="
                                   f"'{codigo}']]//a[@title='Adicionar']")
        except TempoEsgotado:  # ex.: 1156 é só a categoria (DIREITO DO CONSUMIDOR) e a pesquisa dá 0 resultados
            raise Problema(f"O PJe não achou o assunto {codigo} para escolher (ou ele é só uma categoria). Confira o "
                           "código em Ajustes (ou na ficha do cliente), adicione o assunto à mão e clique em Continuar.")
        adicionar.click()
        aguardar(d)
        esperar_ate(lambda: d.query_selector_all(no_processo))


def linhas_da_grade(d, grid):
    return [tr.inner_text() for tr in d.query_selector_all(f"[id^='{grid}'] tr")]


def ja_vinculado(d, grid, nome):
    """Aba Partes: a parte já está na grade do polo? (para refazer a etapa sem duplicar)"""
    clicar(d, "[id='tabPartes_lbl']")
    return any(nome.upper() in t.upper() for t in linhas_da_grade(d, grid))


def abrir_modal_parte(d, polo, tipo):
    """polo 'A' (ativo) ou 'P' (passivo), com a aba Partes aberta. O clique do '+' é no td pai do botão."""
    visivel(d, f"#addParte{polo}").query_selector("xpath=..").click()
    aguardar(d)
    escolher(d, "[id^='mpAssociarParteProcesso'] select", tipo)
    try:  # o 2º passo (Física, Jurídica...) chega pelo AJAX da escolha; escolher_pessoa diz o que fazer se não vier
        esperar_ate(lambda: d.query_selector_all("input[id*=':tipoPessoa:']"))
    except TempoEsgotado:
        pass


def vincular(d, botao, grid, nome):
    clicar(d, botao)
    try:
        esperar_ate(lambda: any(nome.upper() in t.upper() for t in linhas_da_grade(d, grid)))
    except TempoEsgotado:
        raise Problema(f"Não consegui vincular {nome}: {mensagens_da_tela(d, ERRO_NA_TELA) or 'o PJe não mostrou mensagem'}")


def escolher_pessoa(d, pessoa):
    """Marca o tipo de pessoa pelo rótulo: a posição da opção muda conforme o tipo da parte
    (ex.: com EXEQUENTE não aparece 'Ente ou autoridade')."""
    rotulo = PESSOAS[pessoa]
    for radio in d.query_selector_all("input[id*=':tipoPessoa:']"):
        texto = d.query_selector(f"label[for='{radio.get_attribute('id')}']")
        if texto and texto.inner_text().strip().startswith(rotulo):
            clicar(d, f"input[id='{radio.get_attribute('id')}']")
            return
    raise Problema(f"Para esse tipo da parte, o PJe não oferece '{rotulo}'. Troque o tipo de pessoa "
                   "na ficha do cliente, ou vincule à mão e clique em Continuar.")


def orgao_publico_pelo_nome(d, busca, grid, cnpj=None):
    """TRF1: pesquisa o órgão pelo nome e escolhe a linha. Com `cnpj`, passa as páginas do resultado até a linha desse
    CNPJ (o INSS tem uma unidade por CNPJ); sem, só vale se o resultado tiver uma linha."""
    visivel(d, SEL_ORGAO_NOME).fill(busca)
    clicar(d, SEL_ORGAO_PESQUISAR)

    def linhas():  # [(nome, cnpj, id do rádio)] da página; o CNPJ é a última célula
        achadas = []
        for tr in d.query_selector_all(SEL_ORGAO_RESULTADO):
            celulas = [td.inner_text().strip() for td in tr.query_selector_all("td")]
            radio = tr.query_selector("div[id$=':radionButtonOrgao']")
            if len(celulas) >= 3 and radio:
                achadas.append((celulas[-3], celulas[-1], radio.get_attribute("id")))
        return achadas

    def total():
        m = re.search(r"(\d+)\s+resultados?\s+encontrados?", d.inner_text("body"), re.I)
        return m[1] if m else len(linhas())

    if cnpj:
        alvo, achou = re.sub(r"\D", "", cnpj), None  # só os dígitos: a tabela pode vir sem máscara
        for n in range(1, MAX_PAGINAS_ORGAO + 1):
            pagina = linhas()
            achou = next((l for l in pagina if re.sub(r"\D", "", l[1]) == alvo), None)
            if achou:
                break
            if parar:
                sys.exit("Parado pelo usuário.")
            if n % 10 == 0:
                log(f"    Procurando o CNPJ {cnpj}: página {n} ({total()} resultados)...")
            # a seta direto, sem clicar(): o destaque e a pausa em cada uma das 131 páginas do INSS somavam ~10 minutos
            visivel(d, SEL_ORGAO_PROXIMA).click()
            try:  # na última página a seta não muda nada; 10 s para uma página lenta não virar "não achei"
                esperar_ate(lambda: linhas() != pagina, 10)
            except TempoEsgotado:
                break
        if not achou:
            raise Problema(f"Não achei o CNPJ {cnpj} entre os {total()} resultados de '{busca}'. "
                           "Escolha o certo, clique em Inserir e depois em Continuar.")
    else:
        pagina = linhas()
        if len(pagina) != 1:
            nomes = "; ".join(f"{n} ({c})" for n, c, _ in pagina[:10]) or "nenhum resultado"
            raise Problema(f"A busca '{busca}' trouxe {total()} resultados: {nomes}. "
                           "Escolha o certo, clique em Inserir e depois em Continuar.")
        achou = pagina[0]
    clicar(d, f"[id='{achou[2]}'] a")
    # a grade mostra "... - CNPJ: 00.000.000/0000-00": conferir pelo CNPJ da linha não depende de acento no nome
    vincular(d, SEL_ORGAO_INSERIR, grid, formatar_documento(achou[1]) or busca)


def parte(d, dados, polo, n=1):
    """Vincula a parte do polo ('A' ativo, 'P' passivo) pelo caminho do tipo de pessoa dela. `n`: qual réu (TRF1)."""
    grid, c_papel, c_pessoa, c_nome, c_doc = POLOS[polo]
    if polo == "P":
        c_pessoa, c_nome, c_doc = chaves_do_reu(n)
    pessoa, nome = dados[c_pessoa], dados[c_nome]
    endereco = dados.get("endereço" if polo == "A" else c_pessoa.replace("pessoa", "endereço")) or ""  # o da inicial
    doc = re.sub(r"\D", "", dados.get(c_doc) or "") or CNPJ_CONHECIDO.get(nome.upper(), "")  # conferido em preparar()
    pelo_nome = pessoa == "ÓRGÃO PÚBLICO" and TRIBUNAL["orgao_pelo_nome"]
    busca = (orgao_publico(nome) or nome) if pelo_nome else nome  # o nome que o PJe acha, e que a grade mostra
    # a grade mostra "NOME - CPF: 000.000.000-00": procurar pelo documento não depende de como o nome foi escrito
    procurar = formatar_documento(doc) if doc else "MINISTÉRIO PÚBLICO" if pessoa == "MINISTÉRIO PÚBLICO" else busca
    if ja_vinculado(d, grid, procurar):
        log(f"  {nome} já está no polo {'ativo' if polo == 'A' else 'passivo'}.")
        return
    abrir_modal_parte(d, polo, dados[c_papel])
    escolher_pessoa(d, pessoa)
    if pessoa == "FÍSICA":
        pessoa_fisica(d, nome, doc, grid, endereco, dados.get("raça", "") if polo == "A" else "")
    elif pessoa == "ÓRGÃO PÚBLICO":  # Jurídica + órgão público, buscado pelo CNPJ
        clicar(d, "input[id$='isOrgaoPublico1SelectOneRadio:0']")    # Órgão público? Sim
        if pelo_nome:  # TRF1: não tem busca pelo CNPJ
            return orgao_publico_pelo_nome(d, busca, grid, formatar_documento(doc) if doc else None)
        digitar(d, "input[id$=':preCadastroPessoaFisica_cnpjPessoaJuridica']", doc)
        clicar(d, "input[id$=':btnPesquisarOrgaoPublico2']")
        clicar(d, "a[id*=':preCadastroPessoaFisica_orgaoPublicoList:0:']")
        vincular(d, "input[id$=':btnInserirOrgPub']", grid, formatar_documento(doc))
    elif pessoa == "MINISTÉRIO PÚBLICO":  # o PJe já mostra o MP-MT na lista
        clicar(d, "a[id*=':preCadastroPessoaFisica_orgaoPublicoList2:0:']")
        vincular(d, "input[id$=':btnInserirOrgPub2']", grid, "MINISTÉRIO PÚBLICO")
    elif pessoa == "JURÍDICA":
        pessoa_juridica(d, nome, doc, grid, endereco)
    else:  # ENTE OU AUTORIDADE: a busca pelo nome pode trazer muitas páginas; quem escolhe é a pessoa
        visivel(d, "input[id$=':preCadastroPessoaFisica_nomeEnte']").fill(nome)
        clicar(d, "input[id$=':btnPesquisarEnte']")
        raise Problema(f"Ente ou autoridade pesquisado pelo nome '{nome}'. Escolha o certo na lista, clique em "
                       "Inserir e depois em Continuar.")


# 2º passo da empresa: a lista logo depois do rótulo "Razão social da parte no processo" (foto do usuário, TRF1)
SEL_RAZAO_SOCIAL = ("xpath=//*[contains(normalize-space(text()), 'Razão social da parte')]/following::select[1]")


TIPO_DE_EMPRESA = {"LTDA", "LIMITADA", "SA", "ME", "EPP", "EIRELI"}  # a inicial costuma escrever sem


def mesma_empresa(nome, razao, fantasia=""):
    """O nome da petição é o da Receita (ou o fantasia)? Sem pontuação, acento e o tipo da empresa: 'S/A' e 'S.A.',
    'EMPRESA X' e 'EMPRESA X LTDA' são o mesmo nome."""
    def so_letras(n):
        palavras = (re.sub(r"[^A-Z0-9]", "", p) for p in comparavel("", n).split())
        return "".join(p for p in palavras if p not in TIPO_DE_EMPRESA)
    return bool(so_letras(nome)) and so_letras(nome) in (so_letras(razao), so_letras(fantasia))


def pessoa_juridica(d, nome, cnpj, grid, endereco=""):
    """Empresa (não órgão público) pelo CNPJ: pesquisa, confere o nome da Receita, Confirmar, escolhe a razão social
    (só o TRF1 mostra a lista), confere o endereço e vincula, como a pessoa física. Caminho visto no TJMT em 17/12/2026
    e no TRF1 em 18/12/2026, com empresas rés de verdade."""
    clicar(d, "input[id$='isOrgaoPublico1SelectOneRadio:1']")    # Órgão público? Não
    digitar(d, "input[id$=':preCadastroPessoaFisica_nrCPJ']", cnpj)
    clicar(d, "input[id$=':pesquisarDocumentoPrincipal']")
    try:  # o PJe preenche o nome da empresa (Receita) no 1º passo
        passo, razao = esperar_ate(lambda: resultado_do_cpf(d))
    except TempoEsgotado:
        raise Problema(f"O PJe não trouxe a empresa do CNPJ {formatar_documento(cnpj)}. Vincule '{nome}' à mão e "
                       "clique em Continuar.")
    if not passo:
        raise nao_trouxe("CNPJ", formatar_documento(cnpj), razao)
    razao = razao.strip()
    fantasia = next((valor(e).strip() for e in d.query_selector_all("input[id$=':dsNomeFantasia']")), "")
    if not mesma_empresa(nome, razao, fantasia):  # outro nome: quem decide é a pessoa
        if cnpj not in NOMES_CONFIRMADOS:
            raise ConfirmarNome(f"O CNPJ {formatar_documento(cnpj)} é de '{razao}'"
                                f"{f' (nome fantasia {fantasia!r})' if fantasia else ''} e o documento diz '{nome}'. "
                                "É a mesma empresa?", cnpj)
        avisos.append(f"Nome na Receita '{razao}' e no documento '{nome}': você confirmou que é a mesma empresa; "
                      "vinculada com o nome da Receita.")
    if passo == 1:  # direto no 2º passo (empresa que o PJe já conhece), não existe o Confirmar
        clicar(d, "input[id$=':btnConfirmarCadastro']")
    esperar_ate(lambda: d.query_selector("[id='formInserirParteProcesso:enderecoUsuario_lbl']"))  # o 2º passo abriu
    tipo = d.query_selector("select[id$=':tpParteAlteracao']")  # como na física: o servidor só registra com 'change'
    if tipo:
        tipo.evaluate("e => e.dispatchEvent(new Event('change'))")
        aguardar(d)
    if d.query_selector(SEL_RAZAO_SOCIAL):  # TRF1: "Razão social da parte no processo"; o TJMT não tem a lista
        try:
            opcoes = esperar_ate(lambda: opcoes_validas(d, SEL_RAZAO_SOCIAL))
        except TempoEsgotado:
            raise Problema(f"A lista 'Razão social da parte no processo' de '{nome}' veio vazia. Escolha à mão, "
                           "confira o endereço, clique em Vincular e depois em Continuar.")
        escolher(d, SEL_RAZAO_SOCIAL, opcoes[0])  # ponytail: a 1ª razão social; o aviso abaixo mostra qual foi
        if len(opcoes) > 1:
            avisos.append(f"{nome}: o PJe ofereceu {len(opcoes)} razões sociais ({' | '.join(opcoes)}); o robô "
                          f"escolheu '{opcoes[0]}'. Confira no rascunho.")
        aguardar(d)
    conferir_endereco(d, razao, endereco)
    vincular(d, "input[id$=':btnInserirParteProcesso']", grid, formatar_documento(cnpj))


def partes_passivas(d, dados):
    """Polo passivo: cada réu (o TRF1 pode ter vários; o TJMT tem um)."""
    for n in numeros_dos_reus(dados) if TRIBUNAL["varios_reus"] else [1]:
        parte(d, dados, "P", n)


def pessoa_fisica(d, nome, cpf, grid, endereco="", raca=""):
    """Pessoa física pelo CPF: confere o nome da Receita, endereço e Raça/Cor (a da ficha; vazia, a padrão do
    escritório), e vincula."""
    digitar(d, "input[id$=':preCadastroPessoaFisica_nrCPF']", cpf)
    clicar(d, "input[id$=':pesquisarDocumentoPrincipal']")
    passo, nome_receita = esperar_ate(lambda: resultado_do_cpf(d))
    if not passo:
        raise nao_trouxe("CPF", cpf, nome_receita)
    if comparavel("nome completo", nome_receita) != comparavel("nome completo", nome):
        primeiro = [comparavel("", n).split()[:1] for n in (nome_receita, nome)]
        if primeiro[0] != primeiro[1]:  # outro primeiro nome: mais provável o CPF estar errado
            raise Problema(f"O CPF {cpf} é de '{nome_receita}', mas o documento diz '{nome}'. Parei sem vincular.")
        digitos = re.sub(r"\D", "", cpf)
        if digitos not in NOMES_CONFIRMADOS:  # mesmo primeiro nome, o resto muda: quem decide é a pessoa
            diferenca = ("um nome a mais ou a menos" if mesma_pessoa(nome_receita, nome)
                         else "o primeiro nome é o mesmo, mas o resto muda")
            raise ConfirmarNome(f"O CPF {cpf} é de '{nome_receita}' e o documento diz '{nome}': {diferenca}. "
                                "São a mesma pessoa?", digitos)
        avisos.append(f"Nome na Receita '{nome_receita.strip()}' e no documento '{nome}': você confirmou que é a "
                      "mesma pessoa; vinculado com o nome da Receita.")
    nome = nome_receita.strip()  # daqui em diante, o nome como a Receita escreve
    if passo == 1:  # pessoa já cadastrada no PJe: ele pula direto para o 2º passo
        clicar(d, "input[id$=':btnConfirmarCadastro']")
    # 2º passo: o tipo aparece preenchido, mas o servidor só registra com um 'change'. Isso zera a Raça/Cor,
    # então tem que vir antes dela.
    lista(d, "select[id$=':tpParteAlteracao']").evaluate("e => e.dispatchEvent(new Event('change'))")
    aguardar(d)
    conferir_endereco(d, nome, endereco)
    clicar(d, "[id='formInserirParteProcesso:informacoesPessoaisRichTab_lbl']")
    if d.query_selector("select[id$=':raca']"):
        escolher(d, "select[id$=':raca']", raca or RACA_PADRAO)
        avisos.append(f"Raça/Cor de {nome} marcada como '{raca or RACA_PADRAO}'"
                      f"{'' if raca else ' (padrão do escritório)'}; profissão não preenchida.")
    else:  # pessoa que o PJe já conhece: Raça/Cor aparece "ocultado", sem lista para escolher
        avisos.append(f"Raça/Cor de {nome}: o PJe já tem (aparece 'ocultado'), o robô não mexeu; profissão não preenchida.")
    vincular(d, "input[id$=':btnInserirParteProcesso']", grid, formatar_documento(cpf))


def nao_trouxe(tipo, documento, aviso):
    """O Problema de quando o PJe não acha o CPF/CNPJ pesquisado (com o que fazer se ele pedir o certificado)."""
    return Problema(f"O PJe não trouxe o {tipo} {documento}: {aviso}" + (
        f" Entrando com CPF e senha, o PJe não busca {tipo} novo na Receita. Pule este cliente, mude em Ajustes > "
        "Acesso ao PJe para Certificado digital e mande cadastrar de novo." if "certificado digital" in aviso
        and not LOGIN_CERTIFICADO else ""))


def resultado_do_cpf(d):
    """O que o PJe mostrou depois de Pesquisar o CPF ou o CNPJ: (1, nome) no 1º passo (o campo do nome muda de id:
    civil na pessoa física, dsNomePJ na empresa), (2, nome) quando abre direto o 2º passo, (0, aviso) com mensagem de
    erro; nada ainda: None."""
    for passo, seletor in ((1, "input[id$=':dsNomeCivil'], input[id$=':nomeCivil'], input[id$=':dsNomePJ']"),
                           (2, "input[id$=':nomeDecoration:nome']")):
        campo = next((e for e in d.query_selector_all(seletor) if e.is_visible()), None)
        if campo and valor(campo).strip():
            return passo, valor(campo)
    # a caixa de mensagem some sozinha em 4 s: lê o texto mesmo escondida (o PJe a redesenha a cada pesquisa)
    aviso = " | ".join(t for t in (" ".join(e.text_content().split()) for e in d.query_selector_all(".rich-messages")) if t)
    return (0, aviso) if aviso else None


def enderecos_da_parte(d):
    return [" ".join(tr.inner_text().split()) for tr in
            d.query_selector_all("table[id*='enderecoGridTabList'] tbody tr") if tr.inner_text().strip()]


def conferir_endereco(d, nome, endereco=""):
    """Aba ENDEREÇOS da parte: precisa ter endereço cadastrado. Sem nenhum, cadastra o da inicial. No TRF1 o
    endereço do processo é o da inicial: usa a linha com o CEP dela e, se o PJe não tem esse CEP, cadastra.
    (No TJMT usa o que já está lá: o 'Usar no processo' já vem marcado e clicar desmarca/dá erro.)"""
    clicar(d, "[id='formInserirParteProcesso:enderecoUsuario_lbl']")
    enderecos = enderecos_da_parte(d)
    cep = (partes_do_endereco(endereco) or {}).get("cep") if TRIBUNAL["marcar_endereco"] else None
    if not enderecos or (cep and not any(cep in e for e in enderecos)):
        cadastrar_endereco(d, nome, endereco)
        enderecos = enderecos_da_parte(d)
    log(f"  Endereço(s) de {nome}: {' / '.join(enderecos)}")
    usado = usar_endereco_no_processo(d, cep)
    avisos.append(f"Endereço usado para {nome}: {usado} (confira se está atualizado).")


def usar_endereco_no_processo(d, cep=None):
    """TRF1: o 'Usar no processo' vem desmarcado e o PJe recusa vincular sem ele ("Selecione ao menos um
    endereço"): marca a linha do `cep` (o da inicial) ou, sem ele, a 1ª. No TJMT não mexe. Devolve o endereço usado."""
    linhas = [tr for tr in d.query_selector_all("table[id*='enderecoGridTabList'] tbody tr") if tr.inner_text().strip()]
    linha = next((tr for tr in linhas if cep and cep in tr.inner_text()), linhas[0])
    if TRIBUNAL["marcar_endereco"]:
        caixa = linha.query_selector("input[type='radio'], input[type='checkbox']")
        if caixa and not caixa.is_checked():  # ponytail: sem caixa reconhecível, o vincular avisa como antes
            destacar(caixa)
            log("    marcar: Usar no processo")
            caixa.click()
            aguardar(d)
    return " ".join(linha.inner_text().split())


def sugestao_do_cep(d):
    """A sugestão que o PJe abre ao digitar o CEP. None se ele não conhece o CEP: aí a lista mostra só
    'Termo não encontrado', que não é endereço (clicar nela travava a tela no TRF1)."""
    try:
        linha = esperar_ate(lambda: next((tr for tr in d.query_selector_all("table[id$=':suggest'] tr")
                                          if tr.is_visible() and tr.inner_text().strip()), None), 20)
    except TempoEsgotado:
        return None
    return None if "não encontrado" in linha.inner_text().lower() else linha


def cadastrar_endereco(d, nome, endereco):
    """Aba ENDEREÇOS > Adicionar endereço: digita o CEP, escolhe a sugestão (o PJe preenche Estado/Cidade e,
    em CEP de rua, logradouro e bairro), completa o que ficou vazio com a inicial e clica Incluir."""
    partes = partes_do_endereco(endereco)
    if not partes:
        raise Problema(f"{nome} não tem endereço cadastrado no PJe e não achei o endereço na inicial. Cadastre o "
                       "endereço da parte no Chrome (ou preencha na ficha do cliente) e clique em Tentar de novo.")
    log(f"  {nome}: cadastrando no PJe o endereço da inicial ({endereco}).")
    cep = visivel(d, "input[id$=':cadastroPartePessoaEnderecoCEP']")
    destacar(cep)
    cep.fill("")
    cep.focus()
    d.keyboard.type(partes["cep"], delay=100)  # a sugestão só abre com os 9 caracteres (00000-000), tecla a tecla
    sugestao = sugestao_do_cep(d)
    if not sugestao:
        raise Problema(f"O PJe não achou o CEP {partes['cep']} de {nome}. O CEP pode estar errado na inicial: "
                       "corrija na ficha do cliente (ou cadastre o endereço no Chrome) e clique em Tentar de novo.")
    log(f"    escolher: {' '.join(sugestao.inner_text().split())}")
    sugestao.click()
    aguardar(d)
    # o Número só libera depois que o PJe processa o CEP: ele é o sinal de que dá para preencher
    esperar_ate(lambda: any(x.is_enabled() for x in d.query_selector_all(
        "input[id$=':cadastroPartePessoaEndereconumeroEndereco']")), 20)
    for campo in ("Bairro", "Logradouro", "numeroEndereco", "complemento"):
        seletor = f"input[id$=':cadastroPartePessoaEndereco{'' if campo[0].islower() else 'nome'}{campo}']"
        texto = partes[{"numeroEndereco": "numero"}.get(campo, campo.lower())]
        e = visivel(d, seletor)
        # CEP de rua: o PJe preenche e TRAVA bairro e logradouro (cinza). Campo travado ou já preenchido fica como está.
        if texto and e.is_enabled() and not valor(e).strip():
            destacar(e)
            log(f"    digitar: {texto}")
            e.fill(texto)
        elif valor(e).strip():
            log(f"    {campo}: '{valor(e).strip()}' (preenchido pelo PJe)")
    clicar(d, "input[id$=':cadastroPartePessoaEnderecobtnGravarEndereco']")
    try:  # a lista pode já ter outros endereços: espera a linha deste CEP
        esperar_ate(lambda: any(partes["cep"] in e for e in enderecos_da_parte(d)))
    except TempoEsgotado:
        raise Problema(f"O PJe não incluiu o endereço de {nome}: {mensagens_da_tela(d, ERRO_NA_TELA) or 'sem mensagem'}. Cadastre no Chrome e "
                       "clique em Tentar de novo.")
    avisos.append(f"Endereço de {nome} cadastrado no PJe a partir da inicial: {endereco}.")


def juizo_digital(d, dados):
    """Aba Características, só no TRF1: 'Deseja solicitar juízo 100% digital?'"""
    if TRIBUNAL["juizo_digital"]:
        sim = dados.get("juízo 100% digital", "SIM").strip().upper().startswith("S")
        clicar(d, SEL_JUIZO_DIGITAL.format(0 if sim else 1))


def caracteristicas(d, dados):
    sim = lambda chave: dados[chave].strip().upper().startswith("S")
    clicar(d, "[id='processoPrioridadeProcesso_lbl']")
    clicar(d, f"input[id$='justicaGratuitaSelectOneRadio:{0 if sim('justiça gratuita') else 1}']")
    clicar(d, f"input[id$='tutelaLiminarSelectOneRadio:{0 if sim('pedido de liminar ou antecipação de tutela') else 1}']")
    juizo_digital(d, dados)

    digitar(d, "input[id$=':valorCausa']", re.sub(r"\D", "", dados["valor da causa"]))  # já conferido em completar_com_inicial()
    clicar(d, "input[id$=':salvaCaracteristicaProcessoButton']")  # sem Salvar a seção não grava

    if sim("segredo de justiça"):
        clicar(d, "input[id='frmSegredoSig:selectOneRadio:0']")
        clicar(d, "input[id='frmSegredoSig:grvSegredo']")

    prioridade = dados.get("prioridade de processo", "")
    opcoes = [t for _, t in opcoes_da_lista(lista(d, "select[id$=':prioridadeProcesso']"))]
    match = next((o for o in opcoes if o.lower() == prioridade.lower()), None)
    if match:
        ja = " ".join(tr.inner_text() for tr in d.query_selector_all("[id^='processoPrioridadeProcessoAbaList'] tbody tr"))
        if match.lower() in ja.lower():
            log(f"  Prioridade '{match}' já está no processo.")
        else:
            escolher(d, "select[id$=':prioridadeProcesso']", match)
            clicar(d, "input[id='formAddPrioridadeProcesso:save']")
    else:
        avisos.append(f"Prioridade não definida (documento diz: '{prioridade}').")


def tipo_do_anexo(i):
    """Tipo no PJe: o 1º anexo (DOC 01, documentos pessoais) e os demais, conforme TIPOS_ANEXO do escritório."""
    return TIPOS_ANEXO[0] if i == 0 else TIPOS_ANEXO[1]


def documentos_no_rascunho(d):
    """Quantos documentos o rascunho já tem. Lê a aba 'Protocolar inicial', que só mostra (o robô não clica em nada nela).
    Espera o contador da lista: sem documento nenhum o PJe mostra '0 resultados encontrados' (página guardada numa
    pausa), então contador ausente é aba ainda carregando. Contar 0 aí faria a etapa reenviar tudo em dobro."""
    clicar(d, "[id='informativo_lbl']")
    contador = esperar_ate(lambda: d.query_selector("xpath=//table[@id='processoDocumentoGridList']"
                                                    "/following-sibling::span[contains(., 'resultados encontrados')]"))
    return int(re.match(r"\d+", contador.inner_text().strip())[0])


def aba_documentos(d):
    """Abre a aba Incluir petições em modo 'Arquivo PDF'. Com o rascunho reaberto o PJe (TJMT e TRF1) marca 'Editor
    de texto', e aí não mostra nem o ADICIONAR dos anexos nem o botão Assinar (visto em 16/12 e 18/12/2026)."""
    clicar(d, "[id='novoAnexo_lbl']")
    pdf = d.query_selector("[id='raTipoDocPrincipal:0']")
    if pdf and not pdf.is_checked():  # já em PDF: não clica (o clique dispara AJAX à toa)
        clicar(d, "[id='raTipoDocPrincipal:0']")


def assinar_liberado(d):
    """Enquanto falta classificar, o botão diz 'Aguardando a classificação dos documentos'."""
    return valor(visivel(d, "#btn-assinador")) == "Assinar documento(s)"


def documentos(d, inicial, anexos, refazendo=False):
    """Sobe a inicial (tipo 'Petição Inicial', já vem marcado) e depois os anexos, um de cada vez.
    Ao refazer a etapa, confere antes quantos documentos o rascunho já tem (não reenvia)."""
    if refazendo:
        ja, total = documentos_no_rascunho(d), 1 + len(anexos)
        if ja == total:
            log("  A inicial e os anexos já estão no rascunho.")
            return
        if ja > total:
            raise Problema(f"O rascunho tem {ja} documentos e a pasta só {total} (a inicial e {total - 1} anexos). "
                           "Confira na aba Protocolar inicial se algum foi enviado duas vezes e clique em Continuar.")
        if ja:
            continuar_documentos(d, anexos, ja, total)
            return
    descricao = os.path.splitext(os.path.basename(inicial))[0]  # exatamente como a inicial está nomeada na pasta

    def preencher_descricao():
        campo = visivel(d, "input[id='ipDescDecoration:ipDesc']")
        if valor(campo) != descricao:
            campo.fill(descricao)
            campo.evaluate("e => e.blur()")
            aguardar(d)

    aba_documentos(d)
    preencher_descricao()
    d.query_selector("input[id$=':uploadDocumentoPrincipal:file']").set_input_files(inicial)
    # o campo de anexos só aparece depois que a inicial sobe
    esperar_ate(lambda: d.query_selector_all("input.dz-hidden-input"), 120)
    aguardar(d)
    preencher_descricao()  # o envio pode voltar o campo para "Petição Inicial"
    log(f"Inicial enviada ({descricao}). Enviando anexos...")
    for i, anexo in enumerate(anexos):
        adicionar_anexo(d, i, anexo)
        log(f"  ({i + 1}/{len(anexos)}) {os.path.basename(anexo)} -> {tipo_do_anexo(i)}")
    esperar_ate(lambda: assinar_liberado(d))


ESPERA_ASSINATURA = 180  # s: o PJeOffice pode pedir a senha do certificado A1 na tela deste computador
PJEOFFICE_FORA = "[id='mpPJeOfficeIndisponivelContainer']"  # janela do PJe "O aplicativo PJeOffice não está disponível!"
PJE_ASSINOU = "text=Documento(s) assinado(s) com sucesso"  # o que o PJe do TJMT mostra (15/12/2026)
PJE_ERRO = ".rich-messages .alert-danger"  # faixa vermelha do PJe, ex.: "Erro ao tentar validar o certificado ... (CRL)"


def assinar(d, total, cliente=""):
    """Clica em 'Assinar documento(s)' (aba Incluir petições) e espera o PJeOffice deste computador assinar com o
    certificado A1. NÃO protocola: protocolar continua com o advogado.
    Só assina com os `total` documentos da pasta no rascunho: a etapa 6 pode ter sido "continuada" pela metade."""
    ja = documentos_no_rascunho(d)
    if ja != total:
        raise Problema(f"O rascunho tem {ja} de {total} documentos da pasta: não assino pela metade. Anexe o que "
                       "falta na aba Incluir petições e clique em Repetir (ou assine à mão e clique em Continuar).")
    aba_documentos(d)  # a contagem fica na aba Protocolar inicial: volta para a dos documentos
    try:
        esperar_ate(lambda: assinar_liberado(d))
    except TempoEsgotado:
        raise Problema("O botão 'Assinar documento(s)' não está disponível. Se os documentos já estão assinados, "
                       "clique em Continuar; senão, assine à mão no PJe e clique em Continuar.")

    def faixa_de_erro():
        faixa = d.query_selector(PJE_ERRO)
        return faixa.inner_text().strip() if faixa and faixa.is_visible() else ""

    ja_estava = faixa_de_erro()  # faixa de uma tentativa anterior ainda na tela: não é erro desta assinatura
    clicar(d, "#btn-assinador")

    def situacao():
        fora = d.query_selector(PJEOFFICE_FORA)
        if fora and fora.is_visible():
            return "sem PJeOffice"
        erro = faixa_de_erro()  # antes do sucesso: assinando só uma parte, o PJe pode mostrar os dois
        if erro and erro != ja_estava:
            return f"erro: {erro}"
        return "assinado" if d.query_selector(PJE_ASSINOU) else None

    # Só a mensagem de sucesso do PJe vale como "assinado". O botão sumir não vale: com erro no meio (16/12/2026, o
    # PJe não conseguiu validar o certificado, "CRL ... Read timed out") ele some com 7 de 15 documentos assinados.
    try:
        fim = esperar_ate(situacao, ESPERA_ASSINATURA, 1)
    except TempoEsgotado:
        raise Problema(f"O PJe não mostrou 'Documento(s) assinado(s) com sucesso' em {ESPERA_ASSINATURA // 60} "
                       "minutos. Confira se o PJeOffice pediu a senha do certificado e se todos os documentos estão "
                       "assinados no PJe; se estão, clique em Continuar, senão clique em Repetir.")
    if fim == "sem PJeOffice":
        raise Problema("O PJeOffice não está aberto neste computador. Abra o PJeOffice e clique em Repetir.")
    if fim != "assinado":
        raise Problema(f"O PJe deu erro ao assinar e pode ter assinado só uma parte dos documentos ({fim[6:]}). "
                       "Clique em Repetir para assinar o que falta (ou assine à mão no PJe e clique em Continuar).")
    aguardar(d)
    guardar_tela(cliente, "assinatura")  # prova do que o PJe mostrou depois de assinar
    log("Documentos assinados pelo PJeOffice.")


def continuar_documentos(d, anexos, ja, total):
    """Retoma o envio de onde parou. Os documentos sobem na ordem (inicial, DOC 01, DOC 02...), então com `ja`
    no rascunho faltam os anexos a partir do DOC `ja`. Volta à aba Incluir petições e manda só esses."""
    faltam = anexos[ja - 1:]
    nomes = "; ".join(os.path.basename(a) for a in faltam)
    log(f"  O rascunho já tem {ja} de {total} documentos. Continuando do {os.path.basename(faltam[0])}...")
    aba_documentos(d)
    try:
        esperar_ate(lambda: d.query_selector_all("input.dz-hidden-input"))
    except TempoEsgotado:
        # ponytail: a aba depois da inicial salva ainda não foi vista pelo robô; a foto/HTML da pausa mostra como ela é
        raise Problema(f"Não achei onde adicionar anexos na aba Incluir petições. Faltam {len(faltam)}: {nomes}. "
                       f"Envie à mão (tipo '{TIPOS_ANEXO[1]}') e clique em Continuar.")
    base = len(d.query_selector_all(".dz-preview"))  # o que a lista já mostra fica antes dos novos
    for k, anexo in enumerate(faltam):
        adicionar_anexo(d, ja - 1 + k, anexo, linha=base + k)
        log(f"  ({ja + k}/{len(anexos)}) {os.path.basename(anexo)} -> {tipo_do_anexo(ja - 1 + k)}")
    try:
        esperar_ate(lambda: assinar_liberado(d))
    except TempoEsgotado:
        pass  # quem confirma é a contagem abaixo
    agora = documentos_no_rascunho(d)
    if agora != total:
        raise Problema(f"Depois de continuar o envio, o rascunho tem {agora} de {total} documentos. Confira na aba "
                       "Protocolar inicial, envie o que faltar à mão e clique em Continuar.")


CLASSIFICAR_ANEXO = """([linha, tipo]) => {
    const l = document.querySelectorAll('.dz-preview')[linha];
    const s = l && l.querySelector("select[id$=':tipoDoc']");
    if (!s) return false;
    const o = Array.from(s.options).find(o => o.textContent.trim() == tipo);
    if (!o) return 'sem opção';
    l.scrollIntoView({block: 'center'}); l.style.outline = '3px solid red';
    jQuery(s).val(o.value).trigger('change');
    return true;
}"""


def adicionar_anexo(d, i, anexo, linha=None):
    """Um anexo: escolhe o arquivo, classifica e espera o PJe receber. O PJe só sobe o arquivo
    DEPOIS de classificado, então esperar o upload antes de escolher o tipo trava.
    `i` = posição do anexo (define o tipo); `linha` = posição dele na lista da tela (muda ao continuar um envio)."""
    linha = i if linha is None else linha
    # O arquivo vai direto no campo escondido do Dropzone (o botão ADICIONAR abre a janela do Windows, que o robô
    # não opera). Rebusca: o Dropzone troca o campo a cada arquivo.
    d.query_selector_all("input.dz-hidden-input")[0].set_input_files(anexo)
    esperar_ate(lambda: len(d.query_selector_all(".dz-preview")) > linha, 60)

    log(f"    classificar: {os.path.basename(anexo)} -> {tipo_do_anexo(i)}")
    d.wait_for_timeout(PAUSA_SEGUNDOS * 500)
    # O Dropzone redesenha a lista enquanto sobe/classifica: a linha é achada pelo número DENTRO da página, na hora.
    # O select é select2 (escondido): troca pelo jQuery para disparar o AJAX do PJe.
    achou = esperar_ate(lambda: d.evaluate(CLASSIFICAR_ANEXO, [linha, tipo_do_anexo(i)]))
    if achou == "sem opção":
        raise Problema(f"O PJe não oferece o tipo '{tipo_do_anexo(i)}' para {os.path.basename(anexo)}.")

    def enviado():
        classe = d.evaluate("linha => { const l = document.querySelectorAll('.dz-preview')[linha]; return l ? l.className : ''; }", linha)
        return "erro" if "dz-error" in classe else "dz-success" in classe
    if esperar_ate(enviado, 300) == "erro":
        raise Problema(f"O PJe recusou {os.path.basename(anexo)}: {d.query_selector_all('.dz-preview')[linha].inner_text()}")
    aguardar(d)


# ---------- imprevistos: recuperar, guardar a tela, refazer a etapa ----------

def esperar(segundos):
    """time.sleep que atende o Parar."""
    for _ in range(segundos):
        if parar:
            sys.exit("Parado pelo usuário.")
        time.sleep(1)


def pje_fora(d):
    """A página é de erro do PJe ou do servidor (fora do ar, gateway)?"""
    try:
        texto = d.inner_text("body", timeout=5000)[:3000].lower()
        return "errorUnexpected" in d.url or any(s in texto for s in SINAIS_PJE_FORA)
    except Exception:
        return True


def recuperar(id_rascunho):
    """Antes de refazer uma etapa: garante o Chrome aberto e logado e reabre o rascunho (alertas do PJe já são
    aceitos sozinhos, ver abrir_navegador)."""
    d = navegador()
    if pje_fora(d):
        log(f"  O PJe não respondeu direito. Esperando {ESPERA_PJE_FORA} s...")
        esperar(ESPERA_PJE_FORA)
    entrar(d)  # se a sessão caiu, faz o login; se não, só confere o painel
    if id_rascunho:
        abrir_rascunho(d, id_rascunho)


def abrir_rascunho(d, id_rascunho):
    """Reabre um rascunho do PJe e espera a tela dele carregar."""
    d.goto(URL_RASCUNHO.format(id_rascunho))
    esperar_ate(lambda: d.query_selector("[id='tabPartes_lbl']"))
    aguardar(d)


def guardar_tela(nome_cliente, etapa):
    """Foto e HTML da página em erros/, para ver depois o que o PJe mostrou. Devolve o caminho da foto ('' se não deu).
    Só guarda página da Justiça: o que o Chrome mostrar de outro lugar (um link que levou para fora, o robô de outro
    escritório em 127.0.0.1) não pode ir para erros/, que o usuário baixa. Confere antes e depois de fotografar,
    porque a página pode trocar no meio."""
    base = os.path.join(DADOS, "erros", f"{time.strftime('%Y-%m-%d %H%M%S')} - {nome_cliente} - etapa {etapa}")
    da_justica = lambda: LINK_DA_JUSTICA.fullmatch(navegador_atual.url)
    try:
        if not da_justica():
            return ""
        foto, html = navegador_atual.screenshot(), navegador_atual.content()
        if not da_justica():
            return ""
        os.makedirs(os.path.dirname(base), exist_ok=True)
        with open(base + ".png", "wb") as f:
            f.write(foto)
        with open(base + ".html", "w", encoding="utf-8") as f:
            f.write(html)
        return base + ".png"
    except Exception:  # Chrome fechado: fica sem foto
        return ""


def id_do_rascunho(d):
    try:
        m = re.search(r"idProcesso=(\d+)", d.url)
    except Exception:
        return None
    return m[1] if m else None


ETAPAS = [  # (nome, função(driver, cliente, refazendo))
    ("Dados iniciais", lambda d, c, r: dados_iniciais(d, c["dados"])),
    ("Assuntos", lambda d, c, r: assunto(d, c["dados"])),
    ("Partes - polo ativo", lambda d, c, r: parte(d, c["dados"], "A")),
    ("Partes - polo passivo", lambda d, c, r: partes_passivas(d, c["dados"])),
    ("Características", lambda d, c, r: caracteristicas(d, c["dados"])),
    ("Petições e documentos", lambda d, c, r: documentos(d, c["inicial"], c["anexos"], r)),
]
ETAPA_ASSINATURA = ("Assinatura", lambda d, c, r: assinar(d, 1 + len(c["anexos"]), os.path.basename(c["pasta"])))


def etapas_do_cadastro():
    """As 6 etapas e, se ligada em Ajustes (só no modo local), a assinatura no fim."""
    return ETAPAS + [ETAPA_ASSINATURA] if ASSINAR else ETAPAS


ARQUIVO_RASCUNHO = "rascunho.json"  # na pasta do cliente: o rascunho que o robô já criou no PJe


def rascunho_salvo(pasta):
    """idProcesso do rascunho que o robô já criou para o cliente (None se ainda não criou)."""
    try:
        with open(os.path.join(pasta, ARQUIVO_RASCUNHO), encoding="utf-8") as f:
            return str(json.load(f)["idProcesso"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def salvar_rascunho(pasta, id_rascunho):
    """Guarda o número do rascunho na pasta: se o cadastro parar (Pular, Chrome fechado, programa reiniciado),
    o próximo continua dele em vez de criar outro."""
    try:
        with open(os.path.join(pasta, ARQUIVO_RASCUNHO), "w", encoding="utf-8") as f:
            json.dump({"idProcesso": id_rascunho, "criado_em": time.strftime("%Y-%m-%d %H:%M")}, f)
    except OSError as e:
        log(f"  Não consegui guardar o número do rascunho na pasta ({e}). Se o cadastro parar, o próximo cria outro.")


def continuar_rascunho(pasta):
    """Abre o rascunho salvo do cliente. Devolve o id, ou None se não há ou se o PJe não abre mais (excluído ou
    protocolado: aí cria outro). Outra falha (PJe fora...) para o cadastro, para não criar rascunho repetido."""
    id_rascunho = rascunho_salvo(pasta)
    if not id_rascunho:
        return None
    for _ in range(2):  # um "Erro inesperado" só pode ser soluço do PJe: sumiu é quando se repete
        try:
            recuperar(id_rascunho)  # na 2ª vez espera ESPERA_PJE_FORA antes, porque a página é a de erro
            break
        except Exception:
            try:
                sumiu = "errorUnexpected" in navegador_atual.url
            except Exception:
                sumiu = False
            if not sumiu:
                raise
    else:
        log(f"  O rascunho {id_rascunho} não abre mais no PJe (excluído ou protocolado): vou criar outro.")
        return None
    log(f"Continuando o rascunho que o robô já tinha criado: {URL_RASCUNHO.format(id_rascunho)}")
    return id_rascunho


def cadastrar(cliente):
    """Cadastra um cliente já conferido por preparar(), etapa por etapa. Falha técnica: recupera e refaz a
    etapa (até TENTATIVAS_AUTOMATICAS vezes). O que não resolve: pedir_ajuda(). Devolve as pendências.
    Se o cliente já tem rascunho (rascunho.json), continua dele: as etapas 2 a 6 conferem o que já está feito."""
    avisos.clear()
    dados_, origem_ = cliente["dados"], cliente["origem"]
    reus = numeros_dos_reus(dados_)  # réu tirado na ficha: o que sobrou dele não é vinculado, não entra no "confira"
    tirado = lambda c: (m := re.fullmatch(r"(?:entidade|cnpj|pessoa passivo) (\d+)", c)) and int(m[1]) not in reus
    da_inicial = [f"{c} ({dados_[c]})" for c, o in origem_.items() if o == "inicial" and not tirado(c)]
    por_regra = [f"{c} ({dados_[c]})" for c, o in origem_.items() if o == "regra" and not tirado(c)]
    if da_inicial:
        avisos.append(f"Tirado da inicial, confira: {'; '.join(da_inicial)}.")
    if por_regra:
        avisos.append(f"Identificado por regra (não está escrito na inicial), confira: {'; '.join(por_regra)}.")
    pasta_nome = os.path.basename(cliente["pasta"])
    id_rascunho = continuar_rascunho(cliente["pasta"])
    continuando = bool(id_rascunho)  # rascunho de antes: toda etapa confere o que já existe (documentos não sobem 2x)
    de_outro = id_do_rascunho(navegador_atual)  # numa fila a página ainda é a do cliente anterior: não é deste

    def rascunho_criado():
        """O número do rascunho que a etapa 1 criou (None enquanto a página não mudar de rascunho)."""
        achado = id_do_rascunho(navegador_atual)
        return achado if achado != de_outro else None
    recarregar = False
    etapas = etapas_do_cadastro()
    for n, (nome, etapa) in enumerate(etapas, 1):
        log(f"== Etapa {n}/{len(etapas)}: {nome} ==")
        if n == 1 and id_rascunho:
            log("Etapa 1/6 já feita: o rascunho existe.")
            continue
        falhas = 0
        while True:
            confirmar = ""  # CPF quando a pausa pergunta "São a mesma pessoa?"
            try:
                if recarregar:
                    recuperar(id_rascunho)
                etapa(navegador(), cliente, recarregar or continuando)
                recarregar = False
                if falhas:  # falhou, refez e passou: engasgo que o robô resolveu sozinho
                    anotar("sozinho", cliente=pasta_nome, etapa=nome, problema=problema, vezes=falhas)
                break
            except Problema as e:
                problema, confirmar = str(e), getattr(e, "cpf", "")
            except Exception as e:  # técnico: tempo esgotado, elemento sumiu, PJe fora, Chrome fechado...
                id_rascunho = id_rascunho or rascunho_criado()
                recarregar = True
                if n == 1 and id_rascunho:  # caiu depois de criar o rascunho: a etapa 1 já está feita
                    break
                falhas += 1
                problema = resumo(e)
                if falhas <= TENTATIVAS_AUTOMATICAS:
                    log(f"  Falhou ({problema}). Tentando de novo ({falhas}/{TENTATIVAS_AUTOMATICAS})...")
                    continue
            log(f"  PAUSADO: {problema}")
            foto = guardar_tela(pasta_nome, n)
            resposta = pedir_ajuda(n, nome, problema, foto, confirmar=confirmar)
            anotar("pausa", cliente=pasta_nome, etapa=nome, problema=problema, foto=os.path.basename(foto or ""),
                   resposta="parar" if parar else resposta)
            recarregar = True
            if resposta == "pular":
                raise Pulado(problema)
            if resposta == "continuar":
                avisos.append(f"Etapa {n} ({nome}) feita à mão: confira.")
                break
            if resposta == "mesma pessoa" and confirmar:  # refaz a etapa: agora o nome passa
                NOMES_CONFIRMADOS.add(confirmar)
            falhas = 0  # "repetir"
        if n == 1:
            id_rascunho = id_rascunho or rascunho_criado()
            if not id_rascunho:
                sys.exit("Não achei o número do rascunho (idProcesso) na página depois dos Dados iniciais.")
            log(f"Rascunho criado: {URL_RASCUNHO.format(id_rascunho)}")
            salvar_rascunho(cliente["pasta"], id_rascunho)
        log(f"Etapa {n}/{len(etapas)} concluída.")

    if ETAPA_ASSINATURA in etapas:
        avisos.append("Documentos assinados com o certificado (PJeOffice): confira na aba Protocolar inicial antes de protocolar.")
    else:
        avisos.append("Documentos enviados mas NÃO assinados: confira e clique em 'Assinar documento(s)' antes de protocolar.")
    pendencias = list(dict.fromkeys(avisos))  # etapa refeita pode repetir aviso
    log(f"Pronto. O processo {'foi assinado mas NÃO foi' if ETAPA_ASSINATURA in etapas else 'NÃO foi assinado nem'} protocolado. Pendências:")
    for a in pendencias:
        log(f"  - {a}")
    return pendencias


if __name__ == "__main__":
    if len(sys.argv) > 1:
        pasta = sys.argv[1]
    else:
        pastas = pastas_de_clientes(os.path.dirname(PASTA))
        if not pastas:
            sys.exit("Nenhuma pasta de cliente encontrada. Uso: python novo_processo.py \"pasta da cliente\"")
        pasta = max(pastas, key=os.path.getmtime)

    cliente = preparar(pasta)
    log(f"Pasta: {os.path.basename(pasta)}")
    for chave in CAMPOS_OBRIGATORIOS:
        log(f"  {chave}: {cliente['dados'][chave]}  ({cliente['origem'][chave]})")
    if cliente["dados"].get("assuntos secundários"):
        log(f"  assuntos secundários: {cliente['dados']['assuntos secundários']}  ({cliente['origem']['assuntos secundários']})")
    log(f"  inicial: {os.path.basename(cliente['inicial'])}")
    for k, a in enumerate(cliente["anexos"]):
        log(f"  anexo: {os.path.basename(a)} -> {tipo_do_anexo(k)}")

    navegador()
    cadastrar(cliente)
