"""Testes sem PJe. Rodar: python test_novo_processo.py"""
import contextlib
import copy
import json
import os
import re
import tempfile
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sistema"))  # o código
# pasta de dados vazia: sem isto os testes leem os Ajustes de verdade deste computador (assinar no fim, "Usar este")
os.environ["ROBO_DADOS"] = tempfile.mkdtemp()
from unittest import mock
import docx
from playwright.sync_api import TimeoutError as TimeoutException
import novo_processo as robo

robo.ARQUIVO_HISTORICO = os.path.join(tempfile.mkdtemp(), "historico.jsonl")  # o relatório de verdade não recebe testes

# os testes não dependem da configuração deste computador (escritorio.json): valem o dicionário e o padrão da JVO
robo.DICIONARIO = [
    {"frases": ["fgts"], "assunto": "10158 - FGTS/Fundo de Garantia por Tempo de Serviço", "materia": "DIREITO PROCESSUAL CIVIL E DO TRABALHO"},
    {"frases": ["cumprimento de sentença", "fazenda"], "assunto": "9517 - Título Executivo Judicial / Liquidação / Cumprimento / Execução",
     "materia": "DIREITO PROCESSUAL CIVIL E DO TRABALHO"}]
robo.PADRAO = {}

OBRIGATORIOS = {c: "X" for c in robo.CAMPOS_OBRIGATORIOS if not c.startswith("pessoa ")} | {
    "cpf": "111.444.777-35", "valor da causa": "1.000,00", "entidade": "ESTADO DE MATO GROSSO", "assunto principal": "10158 - FGTS"}


def pasta_de_cliente(campos):
    """Pasta temporária com um .docx (tabela Campo|Valor) e uma inicial (o PDF não é lido: dados_da_inicial é trocado)."""
    pasta = tempfile.mkdtemp()
    doc = docx.Document()
    tabela = doc.add_table(rows=0, cols=2)
    for campo, valor in campos.items():
        linha = tabela.add_row().cells
        linha[0].text, linha[1].text = campo, valor
    doc.save(os.path.join(pasta, "Cadastro de Ação Judicial - Fulana - Classe.docx"))
    open(os.path.join(pasta, "Fulana [Ação].pdf"), "wb").close()
    return pasta


def test_token_da_ia_no_modo_local():
    """Modo local: o token da IA vem do gcloud deste computador e fica guardado por 5 min (um pedido só)."""
    robo._token_local.update(valor=None, quando=0)
    with mock.patch.object(robo, "SERVIDOR", False), mock.patch("shutil.which", return_value="gcloud"), \
            mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="abc\n")) as rodar:
        assert robo.token_do_google() == "abc" and robo.token_do_google() == "abc"
    assert rodar.call_count == 1
    robo._token_local.update(valor=None, quando=0)


def test_erro_no_valor():
    assert robo.erro_no_valor("cpf", "111.444.777-35") == ""
    assert robo.erro_no_valor("cpf", "111.444.777-3")
    assert robo.erro_no_valor("cnpj", "") == ""
    assert robo.erro_no_valor("cnpj", "03.507.415/0001-4")
    assert robo.erro_no_valor("valor da causa", "9.493,48") == ""
    assert robo.erro_no_valor("valor da causa", "9493")      # sem centavos: viraria 94,93
    assert robo.erro_no_valor("valor da causa", "0,00")
    assert robo.erro_no_valor("matéria", "qualquer") == ""


def test_logado_em_qualquer_pagina_do_pje():
    pagina = lambda ids=(), links=(): mock.Mock(query_selector=lambda s: (
        1 if any(f"'{i}'" in s for i in ids) or (s == "a[href*='logout.seam']" and links) else None))
    assert robo.logado(pagina(ids=("tabConsultaProcesso_lbl",)))   # painel
    assert robo.logado(pagina(links=True))                          # Quadro de avisos (20/10/2026)
    assert not robo.logado(pagina(ids=("username",)))               # tela de login


def test_opcao_parecida():
    pje = "DIREITO ADMINISTRATIVO E OUTRAS MATÉRIAS DE DIREITO PÚBLICO"
    assert robo.parecido("DIREITO ADMINISTRATIVO OUTRAS MATÉRIAS DIREITO PÚBLICO") == robo.parecido(pje)
    assert robo.parecido("Direito Administrativo e Outras Materias de Direito Publico") == robo.parecido(pje)
    assert robo.parecido("DIREITO PROCESSUAL CIVIL E DO TRABALHO") != robo.parecido(pje)


def test_endereco_da_inicial():
    texto = ("residente e domiciliado na Rua Santa Maria [Quadra nº 15] , nº 6 05, Bairro Marajoara , Cáceres /Mato "
             "Grosso, Código Endereçame nto Postal [CEP]: 782 05-515, por seu patrono")
    endereco = robo.identificar(texto, "x.pdf")[0]["endereço"]
    assert endereco == "Rua Santa Maria [Quadra nº 15], nº 6 05, Bairro Marajoara, Cáceres/Mato Grosso, CEP 78205-515"
    assert robo.partes_do_endereco(endereco) == {"cep": "78205-515", "logradouro": "Rua Santa Maria",
        "bairro": "Marajoara", "numero": "605", "complemento": "Quadra nº 15", "cidade": "Cáceres"}
    rural = robo.partes_do_endereco("Zona Rural [Lote 263], Mirassol D’Oeste/Mato Grosso, CEP 78280-000")
    assert (rural["logradouro"], rural["bairro"], rural["numero"]) == ("Zona Rural", "Zona Rural", "S/N")
    assert robo.partes_do_endereco("Rua X, s/nº, Centro, Indiavaí/MT, CEP 78295000")["numero"] == "S/N"
    assert robo.partes_do_endereco("sem CEP nenhum") is None


def test_correcao_vale_mais_que_docx_e_inicial():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {"valor da causa": "9.493,48"}):
        try:
            robo.preparar(pasta)
            assert False, "devia parar: .docx e inicial divergem"
        except SystemExit as e:
            assert "diverge" in str(e)
        robo.salvar_correcoes(pasta, {"valor da causa": "9.493,48"})
        cliente = robo.preparar(pasta)
    assert cliente["dados"]["valor da causa"] == "9.493,48"
    assert cliente["origem"]["valor da causa"] == "corrigido"
    assert cliente["origem"]["cpf"] == ".docx"


def test_correcao_invalida_para():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    robo.salvar_correcoes(pasta, {"cpf": "123"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        try:
            robo.preparar(pasta)
            assert False, "devia parar: CPF corrigido inválido"
        except SystemExit as e:
            assert "cpf" in str(e)


def test_salvar_correcoes_vazio_apaga():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    robo.salvar_correcoes(pasta, {"cpf": "111.444.777-35"})
    assert os.path.exists(os.path.join(pasta, robo.ARQUIVO_CORRECOES))
    robo.salvar_correcoes(pasta, {})
    assert not os.path.exists(os.path.join(pasta, robo.ARQUIVO_CORRECOES))


def test_correcoes_corrompidas():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    with open(os.path.join(pasta, robo.ARQUIVO_CORRECOES), "w", encoding="utf-8") as f:
        f.write("{ isso não é json")
    try:
        robo.ler_correcoes(pasta)
        assert False, "devia parar com mensagem"
    except SystemExit as e:
        assert robo.ARQUIVO_CORRECOES in str(e)


def test_sem_cnpj_para_antes_do_pje():
    pasta = pasta_de_cliente(OBRIGATORIOS | {"entidade": "MUNICÍPIO DE CUIABÁ"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        try:
            robo.preparar(pasta)
            assert False, "devia parar: executado sem CNPJ"
        except SystemExit as e:
            assert "CNPJ" in str(e)


def test_valores_para_corrigir():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    robo.salvar_correcoes(pasta, {"matéria": "Y"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {"valor da causa": "9.493,48", "cnpj": None}):
        valores = robo.valores_para_corrigir(pasta)
    assert valores["valor da causa"] == ("1.000,00", "9.493,48", "")
    assert valores["matéria"] == ("X", "", "Y")
    assert valores["cnpj"] == ("", "", "")


def test_tjmt_sugestao_do_tipo_de_pessoa_nao_usa_a_correcao():
    """Como era antes da chave: a coluna "inicial" do tipo de pessoa vem só do .docx e da inicial."""
    pasta = pasta_de_cliente(OBRIGATORIOS | {"entidade": "BANCO X"})
    robo.salvar_correcoes(pasta, {"cnpj": "11.222.333/0001-81"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):  # inicial sem documentos
        assert robo.valores_para_corrigir(pasta)["pessoa passivo"] == ("", "", "")


# ---------- inicial sem .docx e documento x tipo de pessoa ----------

TEXTO_INICIAL = ("EXCELENTÍSSIMO SENHOR DOUTOR JUIZ DE DIREITO DA VARA ESPECIALIZADA DA FAZENDA PÚBLICA DA COMARCA DE "
                 "CUIABÁ ESTADO DE MATO GROSSO FULANA DE TAL SOUZA, brasileira, inscrita no Cadastro Pessoas Físicas [CPF] "
                 "sob o n° 529.982.247 -25, ... AÇÃO COLETIVA EM FASE DE CUMPRIMENTO DE SENTENÇA ... em desfavor do "
                 "ESTADO DE MATO GROSSO, pessoa jurídica ... exequente ... justiça gratuita ... Do Valor da Causa ... "
                 "R$ 8.333,31")


def lido(trecho):
    """O que identificar() tira de TEXTO_INICIAL com `trecho` no lugar do fim ('Do Valor da Causa ... R$ 8.333,31')."""
    return robo.identificar(TEXTO_INICIAL.replace("Do Valor da Causa ... R$ 8.333,31", trecho), "x.pdf")[0]


def test_segredo_de_justica_so_quando_a_peca_pede():
    """'Sigilo' sozinho não basta: pedir a quebra do sigilo bancário do réu não é pedir segredo no processo."""
    assert lido("requer a quebra do sigilo bancário e fiscal do executado")["segredo de justiça"] == "NÃO"
    assert lido("nada sobre o assunto")["segredo de justiça"] == "NÃO"
    for pede in ("requer que o feito tramite em segredo de justiça", "requer a decretação do sigilo processual",
                 "requer a tramitação sob sigilo"):
        assert lido(pede)["segredo de justiça"] == "SIM", pede


def test_pedido_de_liminar_nas_formas_em_que_a_peca_pede():
    campo = "pedido de liminar ou antecipação de tutela"
    for pede in ("requer a concessão de tutela de urgência", "requer a tutela provisória de urgência",
                 "requer a antecipação dos efeitos da tutela", "seja concedida tutela de evidência",
                 "requer, liminarmente, a suspensão dos descontos", "requer a concessão de liminar inaudita altera pars"):
        assert lido(pede)[campo] == "SIM", pede
    # nas iniciais reais: "preliminarmente" e "tutela" no sentido comum não são pedido
    for nao_pede in ("Preliminarmente, quanto à alegada prevenção", "meios capazes de propiciar sua adequada e efetiva tutela"):
        assert lido(nao_pede)[campo] == "NÃO", nao_pede


def test_valor_da_causa_e_o_da_ultima_mencao():
    """A expressão aparece antes em título de sumário e em pedidos (honorários 'sobre o valor da causa'), seguida de
    outros valores; a que vale é a que fecha a peça."""
    sumario = ("Do Valor da Causa " + "x " * 150 + "danos morais de R$ 10.000,00 " + "x " * 150
               + "Dá-se à causa o valor de R$ 25.000,00")
    assert lido(sumario)["valor da causa"] == "25.000,00"
    honorarios = ("honorários de 20% sobre o valor da causa, além de R$ 3.000,00 de danos materiais " + "x " * 150
                  + "Atribui-se à causa o valor de R$ 25.000,00")
    assert lido(honorarios)["valor da causa"] == "25.000,00"
    assert lido("Do Valor da Causa ... R$ 8.333,31")["valor da causa"] == "8.333,31"  # uma menção só: como antes
    assert lido("Do Valor da Causa: a apurar em liquidação")["valor da causa"] is None  # sem número: falta preencher


def test_valor_da_causa_da_frase_de_fecho_vale_mais_que_mencao_depois_dela():
    """'Dá-se à causa o valor de...' é a peça dizendo o valor; 'valor da causa' depois disso (custas, honorários
    calculados sobre ele) vem com outros valores."""
    depois_do_fecho = "Dá-se à causa o valor de R$ 25.000,00. Custas calculadas sobre o valor da causa, no total de R$ 500,00"
    assert lido(depois_do_fecho)["valor da causa"] == "25.000,00"
    dois_fechos = "Dá-se à causa o valor de R$ 10.000,00 " + "x " * 150 + "retificando, atribui-se à causa o valor de R$ 25.000,00"
    assert lido(dois_fechos)["valor da causa"] == "25.000,00"  # dois fechos: o último


def test_cnpj_do_reu_vem_da_peca_e_o_conhecido_so_quando_ela_nao_traz():
    com_cnpj = TEXTO_INICIAL.replace("pessoa jurídica ...", "pessoa jurídica, inscrita no [CNPJ/MF] sob o nº 03.507.415/0007 -30,")
    with mock.patch.dict(robo.CNPJ_CONHECIDO, {"ESTADO DE MATO GROSSO": "03507415000144"}, clear=True):
        assert robo.identificar(com_cnpj, "X.pdf")[0]["cnpj"] == "03.507.415/0007-30"
        d, motivos = robo.identificar(TEXTO_INICIAL, "X.pdf")
        assert d["cnpj"] is None and "réu conhecido" in motivos["cnpj"]  # preparar() usa o cadastrado
        with mock.patch.object(robo, "CNPJ_SEMPRE", {"ESTADO DE MATO GROSSO"}):  # Ajustes: "Sempre"
            d, motivos = robo.identificar(com_cnpj, "X.pdf")
            assert d["cnpj"] is None and "usar sempre" in motivos["cnpj"]


def test_padrao_marcado_sempre_vale_mais_que_a_inicial():
    padrao = {"jurisdição": "CUIABÁ CÍVEL", "matéria": "DIREITO CIVIL", "assunto principal": "1 - Outro"}
    with mock.patch.object(robo, "PADRAO", padrao):
        d, _ = robo.identificar(TEXTO_INICIAL, "X.pdf")  # sem marcar: a inicial e o dicionário valem mais
        assert d["matéria"] == "DIREITO PROCESSUAL CIVIL E DO TRABALHO" and d["assunto principal"].startswith("9517")
        with mock.patch.object(robo, "PADRAO_SEMPRE", {"matéria", "assunto principal"}):  # Ajustes: "Usar este"
            d, motivos = robo.identificar(TEXTO_INICIAL, "X.pdf")
            assert d["matéria"] == "DIREITO CIVIL" and d["assunto principal"] == "1 - Outro"
            assert "usar sempre" in motivos["matéria"] and "usar sempre" not in motivos.get("jurisdição", "")


def test_mesma_pessoa_com_sobrenome_a_mais_ou_a_menos():
    # o caso de 16/12/2026: a Receita sem o sobrenome do casamento que a petição ainda usa
    assert robo.mesma_pessoa("VANDERLEIA GONCALVES SANTANA", "VANDERLEIA GONÇALVES SANTANA FURLANI")
    assert robo.mesma_pessoa("MARIA DA SILVA SOUZA", "Maria Silva")  # 'da' não conta; ao contrário também vale
    assert robo.mesma_pessoa("ANA PAULA COSTA", "ANA PAULA DE OLIVEIRA COSTA")  # sobrenome no meio
    assert robo.mesma_pessoa("WESLEY SOUZA", "WESL EY SOUZA")  # o PDF quebrou o nome: igual sem espaços
    assert not robo.mesma_pessoa("VANDERLEIA SANTANA", "VALDIRENE SANTANA")  # outro primeiro nome
    assert not robo.mesma_pessoa("MARIA SOUZA", "MARIA SILVA")  # outro sobrenome
    assert not robo.mesma_pessoa("MARIA", "MARIA SILVA")  # só o primeiro nome não basta
    assert not robo.mesma_pessoa("ANA COSTA PAULA", "ANA PAULA COSTA")  # fora de ordem


def test_regras_tiram_da_inicial_o_que_o_docx_dava():
    d = robo.identificar(TEXTO_INICIAL, "Fulana de Tal Souza [Ação Execução].pdf")[0]
    assert d["jurisdição"] == "CUIABÁ CÍVEL"
    assert d["classe judicial"].endswith("(12078)") and d["assunto principal"].startswith("9517")
    assert d["matéria"] == "DIREITO PROCESSUAL CIVIL E DO TRABALHO"
    assert (d["cpf"], d["entidade"], d["valor da causa"]) == ("529.982.247-25", "ESTADO DE MATO GROSSO", "8.333,31")
    assert (d["tipo ativo"], d["tipo passivo"]) == ("EXEQUENTE", "EXECUTADO")
    outra = robo.identificar("COMARCA DE SINOP ESTADO DE MATO GROSSO ação de cobrança", "X [Ação].pdf")[0]
    assert outra["jurisdição"] is None and outra["classe judicial"] is None  # não chuta: fica para escolher


def test_regra_fgts_juizado():
    texto = ("EXCELENTÍSSIMA SENHORA DOUTORA JUÍZA DE DIREITO DO NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS DO "
             "ESTADO DE MATO GROSSO CICRANO DA SILVA PEREIRA , brasileiro, ... [CPF] sob o nº 390.533.447 -05, ... "
             "propor a presente AÇÃO DE COBRANÇA – FUNDO DE GARANTI A DO TEMPO DE SERVIÇO [FGTS] em desfavor de "
             "ESTADO DE MATO GROSSO , pessoa jurídica ... Juizado Especial da Fazenda Pública ... REQUERENTE ... "
             "Do Valor da Causa Dá-se à presente o valor de R$ 1.621,00")
    d = robo.identificar(texto, "Cicrano Silva Pereira [Ação Cobrança Indenizatória Substitutiva [FGTS].pdf")[0]
    assert d["nome completo"] == "CICRANO DA SILVA PEREIRA"  # da qualificação, não do nome do arquivo (sem o "DA")
    assert robo.comparavel("nome completo", "BELTR ANO RODRIGUES DOS SANTOS") == robo.comparavel("nome completo", "Beltrano Rodrigues dos Santos")
    assert d["jurisdição"] == "NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS"
    assert d["classe judicial"] == "PROCEDIMENTO DO JUIZADO ESPECIAL DA FAZENDA PÚBLICA (14695)"
    assert d["assunto principal"].startswith("10158")
    assert (d["tipo ativo"], d["tipo passivo"]) == ("REQUERENTE", "REQUERIDO")
    # Juizado da Fazenda de comarca: vai para os JUIZADOS da comarca (não para a vara cível), mesmo com o PDF
    # quebrando a palavra ("C UIABÁ"); comarca fora da tabela fica pendente
    juizado = lambda comarca: robo.identificar(texto.replace(
        "NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS DO", f"JUIZADO ESPECIAL DA FAZENDA PÚBLICA DA COMARCA DE {comarca}"),
        "X [Ação].pdf")[0]["jurisdição"]
    assert juizado("C UIABÁ") == "CUIABÁ JUIZADOS"
    assert juizado("CÁCERES") == "CÁCERES JUIZADOS"
    assert juizado("VÁRZEA GRANDE") == "VÁRZEA GRANDE JUIZADOS"
    assert juizado("SINOP") == "SINOP JUIZADOS"  # qualquer comarca do PJe, sem tabela
    assert juizado("GOTHAM") is None  # comarca que o PJe não tem: fica para escolher
    # caso de 17/12/2026: a peça escreve sem o "DOS" que o PJe põe no nome; caía no padrão "CUIABÁ CÍVEL"
    with mock.patch.object(robo, "PADRAO", {"jurisdição": "CUIABÁ CÍVEL"}):
        d, motivos = robo.identificar(texto.replace("DIGITAL DOS JUIZADOS", "DIGITAL JUIZADOS"), "X [Ação].pdf")
    assert d["jurisdição"] == "NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS" and "endereçamento" in motivos["jurisdição"]
    assert d["competência"] == "Juizado Especial de Fazenda Pública"  # e a competência sai da jurisdição certa
    assert d["classe judicial"] == "PROCEDIMENTO DO JUIZADO ESPECIAL DA FAZENDA PÚBLICA (14695)"


def test_juiza_de_direito_nao_vira_juizado():
    """Caso de 17/12/2026: colado, 'JUÍZA DE DIREITO' vira 'JUIZADEDIREITO', que contém 'JUIZAD', e a vara
    cível ia para os JUIZADOS. Com 'JUIZ de Direito' não acontecia."""
    jurisdicoes = {"CÁCERES", "CÁCERES JUIZADOS"}
    vara = "EXCELENTÍSSIM A SENHOR A DOUTOR A JUÍZA DE DIREITO D A VARA CÍVEL DA COMARCA DE CÁCERES"
    assert robo.escolher_jurisdicao(vara, jurisdicoes) == "CÁCERES"
    assert robo.escolher_jurisdicao(vara.replace("JUÍZA DE DIREITO D A", "JUÍZA DA"), jurisdicoes) == "CÁCERES"
    assert robo.escolher_jurisdicao(vara.replace("JUÍZA DE DIREITO D A", "JUÍZA DOS FEITOS DA"), jurisdicoes) == "CÁCERES"
    juizado = vara.replace("D A VARA CÍVEL", "DO JUIZADO ESPECIAL CÍVEL")
    assert robo.escolher_jurisdicao(juizado, jurisdicoes) == "CÁCERES JUIZADOS"
    assert robo.escolher_jurisdicao(juizado.replace("JUIZADO", "JUIZ ADO"), jurisdicoes) == "CÁCERES JUIZADOS"  # PDF quebrou
    assert robo.escolher_jurisdicao(juizado.replace("JUIZADO", "JUIZA DO"), jurisdicoes) == "CÁCERES JUIZADOS"  # idem


def test_reu_sem_o_de_depois_de_em_desfavor():
    """Caso de 17/12/2026: a peça diz 'em desfavor BANCO X' e a ficha saía sem réu e sem CNPJ."""
    texto = ("EXCELENTÍSSIMA JUÍZA DE DIREITO DA VARA CÍVEL DA COMARCA DE CÁCERES ESTADO DE MATO GROSSO FULANO DE TAL , "
             "brasileiro, vem propor a presente AÇÃO DE REPETIÇÃO DE INDÉBITO em desfavor BANCO EXEMPLO SA , pessoa "
             "jurídica de direito privado, inscrita no [CNPJ] sob o nº 11.222.333/0001 -81, com sede ... Em face disso, "
             "requer a procedência.")
    d = robo.identificar(texto, "X [Ação].pdf")[0]
    assert (d["entidade"], d["cnpj"]) == ("BANCO EXEMPLO SA", "11.222.333/0001-81")
    sem_reu = robo.identificar(texto.replace("em desfavor BANCO EXEMPLO SA ,", "contra o banco,"), "X [Ação].pdf")[0]
    assert sem_reu["entidade"] is None  # "Em face disso," não é réu: sem "de", só vale nome em maiúsculas
    gritado = texto.replace("em desfavor BANCO EXEMPLO SA ,", "contra o banco,").replace("Em face disso,", "EM FACE DESTA DECISÃO,")
    assert robo.identificar(gritado, "X [Ação].pdf")[0]["entidade"] is None  # sem "de" só depois de "em desfavor"


def test_identifica_processos_de_outros_tipos():
    """Jurisdição, competência e classe saem do endereçamento, da ação e do réu, entre as opções lidas do PJe."""
    casos = [
        ("EXCELENTÍSSIMO SENHOR JUIZ DE DIREITO DO JUIZADO ESPECIAL CÍVEL DA COMARCA DE SINOP ESTADO DE MATO GROSSO "
         "MARIA DA SILVA, brasileira, inscrita no CPF sob o nº 111.444.777-35, vem propor a presente AÇÃO DE INDENIZAÇÃO "
         "POR DANOS MORAIS em face de BANCO EXEMPLO S.A., pessoa jurídica de direito privado, inscrita no CNPJ sob o nº "
         "11.222.333/0001-81. Dá-se à causa o valor de R$ 10.000,00.",
         ("SINOP JUIZADOS", "Juizado Especial Cível", "PROCEDIMENTO DO JUIZADO ESPECIAL CÍVEL (436)", "BANCO EXEMPLO S.A.",
          "11.222.333/0001-81", "111.444.777-35", "10.000,00")),
        ("EXCELENTÍSSIMO SENHOR DOUTOR JUIZ DE DIREITO DA 2ª VARA CÍVEL DA COMARCA DE RONDONÓPOLIS - MT JOÃO PEREIRA, "
         "brasileiro, CPF 111.444.777-35, vem ajuizar AÇÃO DE COBRANÇA em desfavor de EMPRESA X LTDA, CNPJ 11.222.333/0001-81",
         ("RONDONÓPOLIS", "Cível de Feitos Gerais", "PROCEDIMENTO COMUM CÍVEL (7)", "EMPRESA X LTDA", "11.222.333/0001-81",
          "111.444.777-35", None)),
        ("EXCELENTÍSSIMO SENHOR JUIZ DE DIREITO DA VARA ESPECIALIZADA DE FAMÍLIA E SUCESSÕES DA COMARCA DE CUIABÁ ANA LIMA, "
         "brasileira, vem propor AÇÃO DE ALIMENTOS em face de PEDRO LIMA, brasileiro, CPF 111.444.777-35",
         ("CUIABÁ CÍVEL", "Família e Sucessões", "ALIMENTOS - LEI ESPECIAL Nº 5.478/68 (69)", "PEDRO LIMA",
          "111.444.777-35", None, None)),  # o CPF depois do réu é do réu, não da autora
        ("EXCELENTÍSSIMA SENHORA JUÍZA DE DIREITO DO NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS DO ESTADO DE MATO "
         "GROSSO CARLA SOUZA, brasileira, vem propor AÇÃO DE COBRANÇA em desfavor do MUNICÍPIO DE SINOP, pessoa jurídica "
         "de direito público, CNPJ 11.222.333/0001-81",
         ("NÚCLEO DE JUSTIÇA DIGITAL DOS JUIZADOS ESPECIAIS", "Juizado Especial de Fazenda Pública",
          "PROCEDIMENTO DO JUIZADO ESPECIAL DA FAZENDA PÚBLICA (14695)", "MUNICÍPIO DE SINOP", "11.222.333/0001-81", None, None)),
    ]
    campos = ("jurisdição", "competência", "classe judicial", "entidade", "cnpj", "cpf", "valor da causa")
    for texto, esperado in casos:
        d, motivos = robo.identificar(texto, "X.pdf")
        assert tuple(d[c] for c in campos) == esperado, (tuple(d[c] for c in campos), esperado)
        assert "endereçamento" in motivos["jurisdição"]
    d, _ = robo.identificar(casos[2][0], "X.pdf")
    assert d["matéria"] == "DIREITO CIVIL > FAMíLIA"  # palpite pela competência (sem dicionário); o PJe escreve "FAMíLIA"
    assert robo.identificar(casos[0][0], "X.pdf")[0]["tipo ativo"] == "REQUERENTE"  # juizado: pela classe


def test_pasta_sem_docx_funciona_so_com_a_inicial():
    raiz = tempfile.mkdtemp()
    pasta = os.path.join(raiz, "Fulana")
    os.makedirs(pasta)
    open(os.path.join(pasta, "Fulana de Tal Souza [Ação Execução].pdf"), "wb").close()
    open(os.path.join(pasta, "DOC 01] Documentos.pdf"), "wb").close()
    with mock.patch.object(robo, "dados_da_inicial", lambda c: robo.identificar(TEXTO_INICIAL, os.path.basename(c))[0]):
        cliente = robo.preparar(pasta)
    assert cliente["dados"]["classe judicial"].endswith("(12078)")
    assert cliente["origem"]["classe judicial"] == "regra" and cliente["origem"]["cpf"] == "inicial"
    assert len(cliente["anexos"]) == 1
    assert robo.pastas_de_clientes(raiz) == [pasta]  # aparece na lista mesmo sem .docx


def test_personalizacao_do_escritorio():
    """escritorio.json (gravado pela interface web) troca dicionário, padrão, prefixo/tipo dos anexos e rótulos do .docx."""
    nomes = ("DICIONARIO", "PADRAO", "PADRAO_SEMPRE", "CNPJ_CONHECIDO", "CNPJ_SEMPRE", "ASSINAR", "LOGIN_CERTIFICADO", "RACA_PADRAO", "PAUSA_SEGUNDOS", "PREFIXO_ANEXO", "TIPOS_ANEXO", "ROTULOS_DOCX")
    antes = {n: getattr(robo, n) for n in nomes}
    pasta = tempfile.mkdtemp()
    arquivo = os.path.join(pasta, "escritorio.json")
    with open(arquivo, "w", encoding="utf-8") as f:
        robo.json.dump({"dicionario": [{"frases": ["dano moral"], "assunto": "10433 - Indenização por Dano Moral",
                                        "materia": "DIREITO CIVIL > RESPONSABILIDADE CIVIL"}],
                        "padrao": {"jurisdição": "SINOP", "competência": ""},
                        "prefixo_anexo": "Anexo", "anexo_primeiro": "Procuração ou substabelecimento",
                        "rotulos_docx": {"Nome do Autor": "nome completo"}}, f)
    try:
        with mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arquivo):
            robo.carregar_escritorio()
        d, motivos = robo.identificar("EXCELENTÍSSIMO JUIZ DA VARA ÚNICA ... indenização por DANO MORAL em face de X, ...", "X.pdf")
        assert d["assunto principal"].startswith("10433") and d["matéria"] == "DIREITO CIVIL > RESPONSABILIDADE CIVIL"
        assert motivos["matéria"] == 'dicionário: "dano moral"'
        assert d["jurisdição"] == "SINOP" and motivos["jurisdição"] == "padrão do escritório"  # o endereçamento não diz a comarca
        assert d["competência"] == "Cível de Feitos Gerais"  # escolhida dentro da jurisdição padrão
        # configuração antiga (tipos de ação) continua valendo como dicionário
        with open(arquivo, "w", encoding="utf-8") as f:
            robo.json.dump({"acoes": [{"frases": ["fgts"], "assunto": "10158", "materia": "M", "classe": "X"}]}, f)
        with mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arquivo):
            robo.carregar_escritorio()
        assert robo.DICIONARIO == [{"frases": ["fgts"], "assunto": "10158", "materia": "M"}]
        assert robo.numero_do_anexo("ANEXO 03 - holerites.pdf") == 3 and robo.numero_do_anexo("DOC 01].pdf") is None
        assert robo.tipo_do_anexo(0) == "Procuração ou substabelecimento" and robo.tipo_do_anexo(1) == "Documento de comprovação"
        doc = docx.Document()
        doc.add_paragraph("Nome do Autor: FULANA DE TAL")
        doc.save(os.path.join(pasta, "c.docx"))
        assert robo.ler_docx(os.path.join(pasta, "c.docx"))["nome completo"] == "FULANA DE TAL"
    finally:
        for n, v in antes.items():
            setattr(robo, n, v)


def test_docx_vale_mais_que_a_regra():
    pasta = pasta_de_cliente(OBRIGATORIOS | {"jurisdição": "VÁRZEA GRANDE CÍVEL"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {"jurisdição": "CUIABÁ CÍVEL"}):
        assert robo.preparar(pasta)["dados"]["jurisdição"] == "VÁRZEA GRANDE CÍVEL"  # regra não trava o cadastro


def test_digitos_verificadores():
    assert robo.cpf_valido("52998224725") and not robo.cpf_valido("52998224726") and not robo.cpf_valido("11111111111")
    assert robo.cnpj_valido("03507415000144") and not robo.cnpj_valido("03507415000145")


def test_documento_combina_com_o_tipo_de_pessoa():
    assert robo.erro_documento("FÍSICA", "529.982.247-25") == ""
    assert "CPF" in robo.erro_documento("FÍSICA", "03.507.415/0001-44")       # CNPJ em pessoa física
    assert "CNPJ" in robo.erro_documento("JURÍDICA", "529.982.247-25")        # CPF em pessoa jurídica
    assert "inválido" in robo.erro_documento("ÓRGÃO PÚBLICO", "03.507.415/0001-45")
    assert robo.erro_documento("MINISTÉRIO PÚBLICO", "") == ""
    assert robo.erro_documento("ENTE OU AUTORIDADE", "") == ""


def test_preparar_recusa_cpf_em_pessoa_juridica():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    robo.salvar_correcoes(pasta, {"pessoa ativo": "JURÍDICA"})  # ativo tem CPF, mas marcaram jurídica
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        try:
            robo.preparar(pasta)
            assert False, "devia parar: CPF em pessoa jurídica"
        except SystemExit as e:
            assert "CNPJ" in str(e)


def test_formatacao():
    assert robo.formatar_valor("9493,48") == "9.493,48"
    assert robo.formatar_valor("9.493") == "9.493,00"
    assert robo.formatar_valor("R$ 9493,4") == "9.493,40"
    assert robo.formatar_valor("9493.48") == "9493.48"  # ambíguo: não mexe (o erro_no_valor avisa)
    assert robo.formatar_documento("52998224725") == "529.982.247-25"
    assert robo.formatar_documento("03507415000144") == "03.507.415/0001-44"


# ---------- tipo de pessoa das partes ----------

def test_identificar_pessoa():
    assert robo.identificar_pessoa("FULANA DE TAL SOUZA", "529.982.247-25") == "FÍSICA"
    assert robo.identificar_pessoa("ESTADO DE MATO GROSSO", "") == "ÓRGÃO PÚBLICO"
    assert robo.identificar_pessoa("MUNICÍPIO DE CUIABÁ", "03.533.064/0001-46") == "ÓRGÃO PÚBLICO"
    assert robo.identificar_pessoa("Ministério Público do Estado de Mato Grosso", "") == "MINISTÉRIO PÚBLICO"
    assert robo.identificar_pessoa("BANCO AGIBANK S.A", "10.664.513/0001-50") == "JURÍDICA"
    assert robo.identificar_pessoa("FULANO", "") == ""  # sem documento: fica pendente


def test_preparar_deduz_tipo_de_pessoa():
    pasta = pasta_de_cliente(OBRIGATORIOS)
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        cliente = robo.preparar(pasta)
    assert cliente["dados"]["pessoa ativo"] == "FÍSICA" and cliente["origem"]["pessoa ativo"] == "regra"
    assert cliente["dados"]["pessoa passivo"] == "ÓRGÃO PÚBLICO"


def test_pessoa_pendente_para_no_preparar():
    pasta = pasta_de_cliente(OBRIGATORIOS | {"entidade": "FULANO DE TAL"})  # sem CPF/CNPJ do passivo
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        try:
            robo.preparar(pasta)
            assert False, "devia parar: tipo de pessoa do passivo desconhecido"
        except SystemExit as e:
            assert "pessoa passivo" in str(e)
        robo.salvar_correcoes(pasta, {"pessoa passivo": "ENTE OU AUTORIDADE"})  # escolhido na tela
        cliente = robo.preparar(pasta)
    assert cliente["dados"]["pessoa passivo"] == "ENTE OU AUTORIDADE"


def test_ministerio_publico_nao_precisa_de_documento():
    pasta = pasta_de_cliente(OBRIGATORIOS | {"entidade": "MINISTÉRIO PÚBLICO DO ESTADO DE MATO GROSSO"})
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {}):
        assert robo.preparar(pasta)["dados"]["pessoa passivo"] == "MINISTÉRIO PÚBLICO"


def test_erro_no_valor_pessoa():
    assert robo.erro_no_valor("pessoa ativo", "FÍSICA") == ""
    assert robo.erro_no_valor("pessoa ativo", "PESSOA")
    assert robo.erro_no_valor("cpf", "03.507.415/0001-44") == ""  # polo ativo pode ser empresa (CNPJ)


class ElementoFalso:
    def __init__(self, id_="", text=""):
        self.id_, self.text = id_, text

    def get_attribute(self, nome):
        return self.id_

    def inner_text(self):
        return self.text


class ModalFalso:
    """Modal 'Associar parte' com os rótulos de tipo de pessoa de um papel qualquer."""
    def __init__(self, rotulos):
        self.radios = [ElementoFalso(f"f:tipoPessoa:{i}") for i in range(len(rotulos))]
        self.rotulos = {r.id_: ElementoFalso(text=t) for r, t in zip(self.radios, rotulos)}

    def query_selector_all(self, seletor):
        return self.radios

    def query_selector(self, seletor):
        return next((self.rotulos[i] for i in self.rotulos if f"'{i}'" in seletor), None)


def test_escolher_pessoa_pelo_rotulo_e_nao_pela_posicao():
    cliques = []
    # com EXEQUENTE o PJe mostra só 3 opções: o MP fica na posição 2 (com EXECUTADO, fica na 3)
    modal = ModalFalso(["Física", "Jurídica", "Ministério Público do Estado de Mato Grosso"])
    with mock.patch.multiple(robo, clicar=lambda d, s: cliques.append(s)):
        robo.escolher_pessoa(modal, "MINISTÉRIO PÚBLICO")
        assert cliques == ["input[id='f:tipoPessoa:2']"]
        try:
            robo.escolher_pessoa(modal, "ENTE OU AUTORIDADE")
            assert False, "devia pausar: essa opção não existe para esse papel"
        except robo.Problema:
            pass


def rodar_parte(pessoa, nome, doc="", ja=False):
    """parte() com o PJe trocado por gravadores. Devolve (ações, Problema ou None)."""
    acoes = []
    grava = lambda tipo: (lambda d, *a: acoes.append((tipo,) + a))
    campo = mock.Mock()
    dados = {"tipo passivo": "EXECUTADO", "pessoa passivo": pessoa, "entidade": nome, "cnpj": doc}
    with mock.patch.multiple(robo, ja_vinculado=lambda d, g, n: ja, abrir_modal_parte=grava("modal"),
                             escolher_pessoa=grava("pessoa"), clicar=grava("clicar"), digitar=grava("digitar"),
                             vincular=grava("vincular"), visivel=lambda d, s: campo, saida=lambda l: None):
        try:
            robo.parte(None, dados, "P")
            return acoes, None
        except robo.Problema as e:
            return acoes, e


def test_parte_orgao_publico_pelo_cnpj():
    acoes, problema = rodar_parte("ÓRGÃO PÚBLICO", "ESTADO DE MATO GROSSO")
    assert problema is None
    assert ("digitar", "input[id$=':preCadastroPessoaFisica_cnpjPessoaJuridica']", "03507415000144") in acoes
    # confere na grade pelo CNPJ formatado, como o PJe mostra ("ESTADO DE MATO GROSSO - CNPJ: 03.507.415/0001-44")
    assert acoes[-1] == ("vincular", "input[id$=':btnInserirOrgPub']", "gridPartesPoloPassivoList", "03.507.415/0001-44")


def rodar_assinatura(depois_do_clique, no_rascunho=20):
    """assinar() de 20 documentos com o PJe trocado: depois do clique, a página fica como `depois_do_clique` diz
    ('sucesso': a mensagem do PJe; 'sumiu': o botão some sem mensagem; 'erro': o botão some e o PJe mostra a faixa
    vermelha; 'sem PJeOffice': o PJe mostra a janela do PJeOffice indisponível).
    `no_rascunho` = quantos documentos o PJe mostra na aba Protocolar inicial."""
    clicou = []
    botao, janela, faixa = mock.Mock(), mock.Mock(), mock.Mock()
    botao.is_visible.return_value = janela.is_visible.return_value = faixa.is_visible.return_value = True
    faixa.inner_text.return_value = ("Erro ao tentar validar o certificado Can not verify Certificate Revocation "
                                     "List (CRL). Reason: Read timed out")
    def achar(seletor):
        if depois_do_clique == "erro antigo" and seletor == robo.PJE_ERRO:
            return faixa  # a faixa já estava na tela antes do clique e continua lá
        if "#btn-assinador" not in clicou:
            return botao if seletor == "#btn-assinador" else None
        if depois_do_clique == "sem PJeOffice":
            return janela if seletor == robo.PJEOFFICE_FORA else botao
        return {"sucesso": {robo.PJE_ASSINOU: mock.Mock()}, "erro": {robo.PJE_ERRO: faixa},
                "sucesso e erro": {robo.PJE_ASSINOU: mock.Mock(), robo.PJE_ERRO: faixa}}.get(depois_do_clique, {}).get(seletor)
    d = mock.Mock(query_selector=achar)
    with mock.patch.multiple(robo, assinar_liberado=lambda d: True, clicar=lambda d, s: clicou.append(s),
                             valor=lambda e: "Assinar documento(s)", aguardar=lambda d: None,
                             documentos_no_rascunho=lambda d: no_rascunho, ESPERA_ASSINATURA=0,
                             guardar_tela=lambda *a: None, log=lambda *a: None), \
         mock.patch.object(robo.time, "sleep", lambda s: None):
        try:
            robo.assinar(d, 20, cliente="Fulana")
            return clicou, None
        except robo.Problema as e:
            return clicou, e


def test_assinar_clica_e_espera_o_pjeoffice():
    clicou, problema = rodar_assinatura("sucesso")
    assert clicou == ["[id='novoAnexo_lbl']", "#btn-assinador"] and problema is None
    clicou, problema = rodar_assinatura("sem PJeOffice")
    assert clicou[-1] == "#btn-assinador" and "PJeOffice não está aberto" in str(problema)


def test_erro_do_pje_ao_assinar_pausa_em_vez_de_dar_por_assinado():
    # dois casos de 16/12/2026: o PJe não conseguiu validar o certificado (CRL), assinou 7 de 15, o botão
    # sumiu e o robô deu por assinado
    clicou, problema = rodar_assinatura("erro")
    assert clicou[-1] == "#btn-assinador"
    assert "Certificate Revocation List" in str(problema) and "Repetir" in str(problema)
    # faixa vermelha que já estava na tela antes do clique (tentativa anterior) não é erro desta assinatura
    clicou, problema = rodar_assinatura("sucesso e erro")  # assinou só uma parte: a faixa de erro vale mais
    assert "deu erro ao assinar" in str(problema)
    clicou, problema = rodar_assinatura("erro antigo")
    assert clicou[-1] == "#btn-assinador" and "deu erro ao assinar" not in str(problema)


def test_botao_sumir_sem_a_mensagem_de_sucesso_nao_conta_como_assinado():
    # caso de 17/12/2026: tela em branco depois do clique, nem sucesso nem erro
    clicou, problema = rodar_assinatura("sumiu")
    assert clicou[-1] == "#btn-assinador" and "assinado(s) com sucesso" in str(problema)


def test_aba_documentos_volta_para_arquivo_pdf():
    """Rascunho reaberto: o PJe marca 'Editor de texto' e esconde anexos e o botão Assinar. O robô marca 'Arquivo PDF'."""
    def abrir(pdf_marcado):
        clicou = []
        radio = SimpleNamespace(is_checked=lambda: pdf_marcado)
        d = SimpleNamespace(query_selector=lambda s: radio if s == "[id='raTipoDocPrincipal:0']" else None)
        with mock.patch.object(robo, "clicar", lambda d, s: clicou.append(s)):
            robo.aba_documentos(d)
        return clicou
    assert abrir(False) == ["[id='novoAnexo_lbl']", "[id='raTipoDocPrincipal:0']"]
    assert abrir(True) == ["[id='novoAnexo_lbl']"]  # já em PDF: não clica (o clique dispara AJAX à toa)


def test_nao_assina_se_falta_documento_no_rascunho():
    # caso Flanca: subiu até o DOC 15 (16 de 20), a etapa 6 foi "continuada" e o robô assinou assim mesmo
    clicou, problema = rodar_assinatura("sumiu", no_rascunho=16)
    assert "#btn-assinador" not in clicou
    assert "16 de 20" in str(problema)


def test_assinatura_so_entra_nas_etapas_quando_ligada():
    with mock.patch.object(robo, "ASSINAR", False):
        assert robo.etapas_do_cadastro() == robo.ETAPAS
    with mock.patch.object(robo, "ASSINAR", True):
        assert robo.etapas_do_cadastro() == robo.ETAPAS + [robo.ETAPA_ASSINATURA]


def test_parte_ministerio_publico():
    acoes, problema = rodar_parte("MINISTÉRIO PÚBLICO", "MINISTÉRIO PÚBLICO DO ESTADO DE MATO GROSSO")
    assert problema is None and acoes[-1][:2] == ("vincular", "input[id$=':btnInserirOrgPub2']")


def test_parte_juridica_vai_pelo_cnpj_e_ente_pausa_depois_de_pesquisar():
    chamadas = []
    with mock.patch.object(robo, "pessoa_juridica", lambda d, nome, cnpj, grid, endereco: chamadas.append((nome, cnpj))):
        acoes, problema = rodar_parte("JURÍDICA", "EMPRESA INVENTADA LTDA", "11.222.333/0001-81")
    assert chamadas == [("EMPRESA INVENTADA LTDA", "11222333000181")] and problema is None
    acoes, problema = rodar_parte("ENTE OU AUTORIDADE", "SECRETARIA DE SAÚDE")
    assert ("clicar", "input[id$=':btnPesquisarEnte']") in acoes and problema


def test_empresa_e_vinculada_sozinha_pelo_cnpj():
    """TJMT (17/12/2026): Pesquisar traz razão social e nome fantasia; Confirmar abre o 2º passo, sem a lista de razão
    social do TRF1; o endereço é o de conferir_endereco; 'Vincular parte ao processo' é o mesmo botão da pessoa física."""
    cnpj, receita = "11222333000181", "FINANCEIRA INVENTADA S.A. CREDITO, FINANCIAMENTO E INVESTIMENTO"

    def rodar(documento, razao=receita, fantasia="FINANCEIRA INVENTADA", confirmados=(), passo=1):
        acoes = []
        grava = lambda tipo: (lambda d, *a: acoes.append((tipo,) + a))
        segundo_passo = lambda s: mock.Mock() if "enderecoUsuario_lbl" in s else None  # TJMT: sem a lista de razão social
        d = mock.Mock(query_selector_all=lambda s: [CampoFalso(fantasia)] if "dsNomeFantasia" in s else [],
                      query_selector=segundo_passo)
        with mock.patch.multiple(robo, clicar=grava("clicar"), digitar=grava("digitar"), vincular=grava("vincular"),
                                 conferir_endereco=grava("endereço"), aguardar=lambda d: None, saida=lambda l: None,
                                 resultado_do_cpf=lambda d: (passo, razao) if razao else (0, "CNPJ não encontrado na Receita."),
                                 NOMES_CONFIRMADOS=set(confirmados), avisos=[]):
            try:
                robo.pessoa_juridica(d, documento, cnpj, "grid", "Rua Inventada, CEP 78000-000")
                return acoes, None, list(robo.avisos)
            except robo.Problema as e:
                return acoes, e, []

    # a petição escreve "S/A" e sem vírgula; a Receita, "S.A." e com vírgula: é o mesmo nome, nem pergunta
    acoes, problema, avisos = rodar("FINANCEIRA INVENTADA S/A CRÉDITO FINANCIAMENTO E INVESTIMENTO")
    assert problema is None and [a[:2] for a in acoes] == [
        ("clicar", "input[id$='isOrgaoPublico1SelectOneRadio:1']"), ("digitar", "input[id$=':preCadastroPessoaFisica_nrCPJ']"),
        ("clicar", "input[id$=':pesquisarDocumentoPrincipal']"), ("clicar", "input[id$=':btnConfirmarCadastro']"),
        ("endereço", receita), ("vincular", "input[id$=':btnInserirParteProcesso']")]
    assert acoes[-2][2] == "Rua Inventada, CEP 78000-000"  # o endereço da inicial vai para a conferência
    assert acoes[-1][2:] == ("grid", "11.222.333/0001-81")  # confere na grade pelo CNPJ formatado
    assert rodar("Financeira Inventada")[1] is None  # o nome fantasia também serve
    assert rodar("EMPRESA INVENTADA", razao="EMPRESA INVENTADA LTDA", fantasia="")[1] is None  # sem o LTDA: o mesmo
    # sem nome fantasia no PJe, um nome que não bate (ou que some ao tirar a pontuação) não passa por igual a "vazio"
    for sem_fantasia in ("BANCO INVENTADO S.A.", "---", "LTDA"):
        assert isinstance(rodar(sem_fantasia, fantasia="")[1], robo.ConfirmarNome)
    # se o PJe abrir direto o 2º passo (como faz com pessoa física que já conhece), não existe o Confirmar para clicar
    acoes, problema, _ = rodar("FINANCEIRA INVENTADA", passo=2)
    assert problema is None and acoes[-1][0] == "vincular" and not any("btnConfirmarCadastro" in a[1] for a in acoes)
    # outro nome: pergunta antes de confirmar; respondido que sim, vincula e avisa
    acoes, problema, _ = rodar("BANCO INVENTADO S.A.")
    assert isinstance(problema, robo.ConfirmarNome) and problema.cpf == cnpj and "11.222.333/0001-81" in str(problema)
    assert "BANCO INVENTADO S.A." in str(problema) and receita in str(problema) and len(acoes) == 3  # parou no Pesquisar
    acoes, problema, avisos = rodar("BANCO INVENTADO S.A.", confirmados={cnpj})
    assert problema is None and acoes[-1][0] == "vincular" and any("BANCO INVENTADO S.A." in a for a in avisos)
    # o PJe não achou o CNPJ: para sem vincular
    acoes, problema, _ = rodar("FINANCEIRA", razao="")
    assert type(problema) is robo.Problema and "CNPJ não encontrado" in str(problema) and acoes[-1][0] == "clicar"


def test_resultado_do_cpf_reconhece_o_nome_da_empresa():
    tela = mock.Mock(query_selector_all=lambda s: [CampoFalso("FINANCEIRA INVENTADA S.A.")] if "dsNomePJ" in s else [])
    assert robo.resultado_do_cpf(tela) == (1, "FINANCEIRA INVENTADA S.A.")


def test_parte_ja_vinculada_nao_abre_o_modal():
    acoes, problema = rodar_parte("ÓRGÃO PÚBLICO", "ESTADO DE MATO GROSSO", ja=True)
    assert acoes == [] and problema is None


# ---------- etapas com retomada (sem PJe: etapas e Chrome falsos) ----------

CLIENTE = {"pasta": r"C:\x\Fulana", "dados": {}, "inicial": "", "anexos": [], "origem": {}}
URL_COM_RASCUNHO = "https://pje.tjmt.jus.br/pje/Processo/update.seam?idProcesso=123"


class ChromeFalso:
    url = "https://pje.tjmt.jus.br/pje/Processo/cadastrar.seam"


def etapa(*roteiro, chamadas=None):
    """Etapa falsa: a cada chamada, segue o roteiro (exceção = falha, função = roda, nada = sucesso)."""
    roteiro = list(roteiro)

    def rodar(d, cliente, refazendo):
        if chamadas is not None:
            chamadas.append(refazendo)
        acao = roteiro.pop(0) if roteiro else None
        if isinstance(acao, BaseException):
            raise acao
        if acao:
            acao(d)
    return rodar


def cria_rascunho(d):
    d.url = URL_COM_RASCUNHO


def cria_e_cai(d):
    d.url = URL_COM_RASCUNHO
    raise TimeoutException("caiu depois de criar")


def rodar(etapas, respostas=()):
    """cadastrar() com etapas falsas. Devolve (pendências ou SystemExit, ids passados a recuperar, perguntas)."""
    chrome, recuperou, perguntas, respostas = ChromeFalso(), [], [], list(respostas)

    def ajuda(n, nome, problema, foto, confirmar=""):
        perguntas.append((n, problema) + ((confirmar,) if confirmar else ()))
        return respostas.pop(0)
    with mock.patch.multiple(robo, ETAPAS=etapas, navegador=lambda: chrome, navegador_atual=chrome,
                             recuperar=recuperou.append, guardar_tela=lambda *a: "", pedir_ajuda=ajuda,
                             saida=lambda linha: None):
        try:
            resultado = robo.cadastrar(CLIENTE)
        except SystemExit as e:
            resultado = e
    return resultado, recuperou, perguntas


def seis(**trocas):
    """As 6 etapas falsas (a 1ª cria o rascunho); trocas={'e<n>': etapa} substitui a etapa n."""
    etapas = [("E1", etapa(cria_rascunho))] + [(f"E{n}", etapa()) for n in range(2, 7)]
    for n, f in trocas.items():
        etapas[int(n[1:]) - 1] = (f"E{n[1:]}", f)
    return etapas


def test_falha_tecnica_recupera_e_refaz():
    chamadas = []
    pend, recuperou, perguntas = rodar(seis(e2=etapa(TimeoutException("lento"), chamadas=chamadas)))
    assert isinstance(pend, list) and not perguntas
    assert recuperou == ["123"] and chamadas == [False, True]


def test_tres_falhas_pausa_e_continuar():
    pend, recuperou, perguntas = rodar(seis(e2=etapa(*[TimeoutException("x")] * 3)), respostas=["continuar"])
    assert [n for n, _ in perguntas] == [2]
    assert len(recuperou) == 3  # 2 automáticas + antes da etapa 3 (depois do "continuar")
    assert any("Etapa 2 (E2) feita à mão" in p for p in pend)


def test_problema_pausa_direto_e_repetir():
    chamadas = []
    pend, recuperou, perguntas = rodar(seis(e3=etapa(robo.Problema("sem endereço"), chamadas=chamadas)),
                                       respostas=["repetir"])
    assert perguntas == [(3, "sem endereço")]
    assert recuperou == ["123"] and chamadas == [False, True]
    assert isinstance(pend, list)


def test_nome_a_mais_pergunta_e_segue_quando_confirmam():
    chamadas, cpf = [], "12345678909"
    pergunta = robo.ConfirmarNome("um nome a mais ou a menos. São a mesma pessoa?", cpf)

    def passa_se_confirmado(d):
        if cpf not in robo.NOMES_CONFIRMADOS:
            raise pergunta
    with mock.patch.object(robo, "NOMES_CONFIRMADOS", set()):
        pend, _, perguntas = rodar(seis(e3=etapa(passa_se_confirmado, passa_se_confirmado, chamadas=chamadas)),
                                   respostas=["mesma pessoa"])
        assert perguntas == [(3, str(pergunta), cpf)]  # a pausa recebeu o CPF para perguntar
        assert chamadas == [False, True] and isinstance(pend, list)  # refez a etapa e seguiu
        assert robo.NOMES_CONFIRMADOS == {cpf}


def test_pessoa_fisica_pergunta_quando_o_primeiro_nome_bate():
    class Passou(Exception):
        pass

    def tentar(receita, documento, confirmados=()):
        def clicar(d, seletor):
            if "btnConfirmarCadastro" in seletor:
                raise Passou()  # passou da conferência do nome
        with mock.patch.multiple(robo, digitar=lambda *a: None, clicar=clicar,
                                 resultado_do_cpf=lambda d: (1, receita), NOMES_CONFIRMADOS=set(confirmados)):
            try:
                robo.pessoa_fisica(None, documento, "123.456.789-09", "grid")
            except Exception as e:
                return e
    ana = ("ANA SILVA OLIVEIRA", "ANA SILVA OLIVEIRA PRADO")
    assert isinstance(tentar(*ana), robo.ConfirmarNome) and tentar(*ana).cpf == "12345678909"
    assert isinstance(tentar(*ana, confirmados={"12345678909"}), Passou)  # confirmado: segue
    assert isinstance(tentar("ANA SILVA OLIVEIRA", "ANA SILVA OLIVEIRA"), Passou)  # igual: nem pergunta
    ana = tentar("ANA FRANCISCA LIMA", "ANA VALERIA DA LIMA")  # caso de 17/12/2026: o nome do meio muda
    assert isinstance(ana, robo.ConfirmarNome) and "o resto muda" in str(ana)
    outro = tentar("MARIA SOUZA", "ANA SILVA")  # outro primeiro nome: para como antes, sem a pergunta
    assert type(outro) is robo.Problema and "Parei sem vincular" in str(outro)


class CampoFalso:
    def __init__(self, texto, visivel=True):
        self.texto, self.visivel = texto, visivel

    def is_visible(self):
        return self.visivel

    def evaluate(self, js):
        return self.texto

    def text_content(self):
        return self.texto


class TelaDoCpf:
    """Modal 'Associar parte' depois de Pesquisar o CPF: {seletor que o robô procura: [campos]}."""
    def __init__(self, **campos):
        self.campos = campos

    def query_selector_all(self, seletor):
        chave = ("nome1" if "nomeCivil" in seletor else "nome2" if "nomeDecoration" in seletor
                 else "aviso" if seletor == ".rich-messages" else None)
        return self.campos.get(chave, [])


def test_resultado_do_cpf_reconhece_as_tres_telas_do_pje():
    # 1º passo (dsNomeCivil ou nomeCivil, conforme a tela), 2º passo direto (pessoa já no PJe), aviso de erro
    assert robo.resultado_do_cpf(TelaDoCpf(nome1=[CampoFalso("MARIA DA SILVA")])) == (1, "MARIA DA SILVA")
    assert robo.resultado_do_cpf(TelaDoCpf(nome2=[CampoFalso("JOANA PRADO")])) == (2, "JOANA PRADO")
    receita = "Não foi possível recuperar os dados ... Funcionalidade permitida apenas para usuários com certificado digital."
    # o aviso some da tela em 4 s: vale mesmo escondido
    assert robo.resultado_do_cpf(TelaDoCpf(aviso=[CampoFalso(""), CampoFalso(receita, False)])) == (0, receita)
    # carregando: campo vazio, campo escondido, caixa de aviso vazia -> ainda não
    assert robo.resultado_do_cpf(TelaDoCpf(nome1=[CampoFalso("")], nome2=[CampoFalso("X", False)],
                                           aviso=[CampoFalso(" ")])) is None


def test_pessoa_fisica_segue_quando_o_pje_pula_para_o_2o_passo_e_para_no_aviso():
    class Passou(Exception):
        pass
    clicados = []

    def tentar(resultado):
        def lista(d, seletor):
            raise Passou()  # chegou no 2º passo
        with mock.patch.multiple(robo, digitar=lambda *a: None, clicar=lambda d, s: clicados.append(s), lista=lista,
                                 resultado_do_cpf=lambda d: resultado, NOMES_CONFIRMADOS=set()):
            try:
                robo.pessoa_fisica(None, "JOANA PRADO", "987.654.321-00", "grid")
            except Exception as e:
                return e
    assert isinstance(tentar((2, "JOANA PRADO")), Passou)
    assert not any("btnConfirmarCadastro" in s for s in clicados)  # no 2º passo não tem o Confirmar
    erro = tentar((0, "... Funcionalidade permitida apenas para usuários com certificado digital."))
    assert type(erro) is robo.Problema and "987.654.321-00" in str(erro) and "Certificado digital" in str(erro)
    outro = tentar((0, "CPF inválido."))
    assert type(outro) is robo.Problema and "CPF inválido." in str(outro) and "Certificado digital" not in str(outro)
    with mock.patch.object(robo, "LOGIN_CERTIFICADO", True):  # já entra com certificado: não manda trocar
        erro = tentar((0, "... Funcionalidade permitida apenas para usuários com certificado digital."))
        assert "Certificado digital" not in str(erro)


class LoginComCertificado:
    """Tela de login do PJe de mentira: o botão CERTIFICADO DIGITAL faz o que ao_clicar mandar (entrar ou dar alerta)."""
    def __init__(self, ao_clicar, logado=False):
        self.ao_clicar, self.logado, self.idas, self.url, self.codigo = ao_clicar, logado, [], "https://pje.tjmt.jus.br/pje/Painel/painel_usuario/advogado.seam", False

    def goto(self, url):
        self.idas.append(url)

    def query_selector(self, seletor):
        if seletor == "#kc-pje-office":
            return None if self.logado else object()
        if seletor == "#otp":
            return object() if self.codigo else None
        return object() if self.logado and ("logout" in seletor or "tabConsulta" in seletor) else None

    def query_selector_all(self, seletor):
        return []


def test_login_com_certificado():
    def entrar(tela, entrou_antes=False):
        saidas = []

        def sair(d):
            saidas.append(1)
            d.logado = False
        def codigo(d, config):
            d.codigo, d.logado = False, True
        with mock.patch.multiple(robo, LOGIN_CERTIFICADO=True, entrou_com_certificado=entrou_antes, sair_do_pje=sair,
                                 digitar_codigo=codigo,
                                 clicar=lambda d, s: d.ao_clicar(d), ler_config=lambda: {}, ESPERA_CERTIFICADO=1):
            try:
                robo.entrar(tela)
                return "entrou", robo.entrou_com_certificado, saidas
            except SystemExit as e:
                return str(e), robo.entrou_com_certificado, saidas

    def entra(d):
        d.logado = True
    # sem CPF nem senha guardados: entra pelo PJeOffice
    assert entrar(LoginComCertificado(entra)) == ("entrou", True, [])
    # depois do certificado o PJe pede o código de 6 números: o robô digita e entra
    def pede_codigo(d):
        d.codigo = True
    assert entrar(LoginComCertificado(pede_codigo)) == ("entrou", True, [])
    # PJeOffice fechado: a página só dá um alerta
    msg, _, _ = entrar(LoginComCertificado(lambda d: robo.alertas.append("Não foi possível encontrar o PJe Office.")))
    assert "PJeOffice não está aberto" in msg and "CPF, senha e código" in msg
    msg, _, _ = entrar(LoginComCertificado(lambda d: None))  # PJeOffice esperando alguém na janela dele
    assert "não respondeu" in msg
    # sessão aberta com senha (não busca CPF novo na Receita): sai e entra com o certificado
    assert entrar(LoginComCertificado(entra, logado=True)) == ("entrou", True, [1])
    # sessão já feita com o certificado: segue sem sair nem abrir o login
    tela = LoginComCertificado(entra, logado=True)
    assert entrar(tela, entrou_antes=True) == ("entrou", True, []) and tela.idas == []


def test_raca_ocultada_pelo_pje_nao_trava_o_vinculo():
    """Pessoa que o PJe já conhece: Raça/Cor vem 'ocultado', sem a lista. O robô não espera por ela e vincula."""
    def tentar(tem_lista):
        feito = []
        tela = SimpleNamespace(query_selector=lambda s: object() if tem_lista and "raca" in s else None)
        with mock.patch.multiple(robo, digitar=lambda *a: None, clicar=lambda d, s: None, aguardar=lambda d: None,
                                 lista=lambda d, s: SimpleNamespace(evaluate=lambda js: None),
                                 conferir_endereco=lambda *a: None, resultado_do_cpf=lambda d: (2, "PEDRO LIMA"),
                                 escolher=lambda d, s, t: feito.append(t),
                                 vincular=lambda d, b, g, n: feito.append("vinculou"), avisos=[]):
            robo.pessoa_fisica(tela, "PEDRO LIMA", "111.222.333-96", "grid")
            return feito, robo.avisos[:]
    feito, avisos = tentar(False)
    assert feito == ["vinculou"] and any("ocultado" in a for a in avisos)
    feito, _ = tentar(True)
    assert feito == [robo.RACA_PADRAO, "vinculou"]


def test_pular_cliente():
    resultado, _, _ = rodar(seis(e4=etapa(robo.Problema("CPF de outra pessoa"))), respostas=["pular"])
    assert isinstance(resultado, SystemExit) and "CPF de outra pessoa" in str(resultado)


def test_assunto_principal_entra_primeiro_e_depois_os_secundarios():
    no_processo, digitado = ["10433"], []  # a grade de cima da aba Assuntos e o que foi pesquisado
    d = mock.Mock(query_selector_all=lambda s: [c for c in no_processo if f"='{c}'" in s])

    def visivel(d_, seletor, timeout=30):
        if "codAssuntoTrf" in seletor:
            return mock.Mock(fill=digitado.append)
        return mock.Mock(click=lambda: no_processo.append(robo.re.search(r"='(\d+)'", seletor)[1]))  # Adicionar

    with mock.patch.object(robo, "clicar"), mock.patch.object(robo, "aguardar"), mock.patch.object(robo, "visivel", visivel):
        robo.assunto(d, {"assunto principal": "10158 - FGTS/Fundo de Garantia",
                         "assuntos secundários": "10433 - Indenização por Dano Moral ;9517;"})
        assert digitado == ["10158", "9517"] and no_processo == ["10433", "10158", "9517"]  # o 10433 já estava: pulado
        robo.assunto(d, {"assunto principal": "10158 - FGTS"})  # secundários são opcionais
        for nenhum in ("Nenhum", "Não há", "NÃO APLICÁVEL"):  # o .docx ou a ficha dizendo que não tem
            robo.assunto(d, {"assunto principal": "10158 - FGTS", "assuntos secundários": nenhum})
            assert robo.erro_no_valor("assuntos secundários", nenhum) == ""
        errados = ({"assunto principal": "FGTS"}, {"assunto principal": ";"},
                   {"assunto principal": "10999 - Outro", "assuntos secundários": "10888 - Mais um; Dano Moral"})
        for errado in errados:  # assunto sem código: pausa, não some em silêncio
            try:
                robo.assunto(d, errado)
                assert False
            except robo.Problema as e:
                assert "código" in str(e)
        assert digitado == ["10158", "9517"]  # e não adiciona nem os que estavam certos
    assert robo.erro_no_valor("assuntos secundários", "10433 - Dano Moral; 9517") == ""
    # um por linha (célula do .docx): nenhum fica de fora sem aviso; dois no mesmo campo pausa
    assert robo.codigos_de_assunto("10433 - Dano Moral\n7780 - Dano Material") == ["10433", "7780"]
    assert "código" in robo.erro_no_valor("assuntos secundários", "10433 - Dano Moral\nOutro")
    assert "mais de um" in robo.erro_no_valor("assuntos secundários", "10433 - Dano Moral e 7780 - Dano Material")
    assert robo.codigos_de_assunto("10350 - Reajuste de 28,86%") == ["10350"]  # número com vírgula no nome não é código
    assert robo.codigos_de_assunto("1156 - DIREITO DO CONSUMIDOR, 7779 - Indenização") == ["1156", "7779"]
    assert not robo.sem_secundarios("Não-Cumulatividade") and robo.sem_secundarios("Nenhuma.")  # o texto inteiro
    assert "código" in robo.erro_no_valor("assuntos secundários", "10433 - Dano Moral; Outro")
    assert "código" in robo.erro_no_valor("assunto principal", "FGTS")
    assert "assuntos secundários" not in robo.CAMPOS_OBRIGATORIOS and "assunto principal" in robo.CAMPOS_OBRIGATORIOS


def test_nenhum_tira_os_secundarios_da_regra_e_assunto_sem_codigo_para_antes_do_pje():
    with mock.patch.object(robo, "dados_da_inicial", lambda c: {"assuntos secundários": "7780 - Outro"}):  # a regra dá
        assert robo.preparar(pasta_de_cliente(OBRIGATORIOS))["dados"]["assuntos secundários"] == "7780 - Outro"
        cliente = robo.preparar(pasta_de_cliente(OBRIGATORIOS | {"assuntos secundários": "Não há"}))  # este cliente não tem
        assert cliente["dados"]["assuntos secundários"] == "Não há"
        for campo in ("assunto principal", "assuntos secundários"):  # sem o código: avisa antes de abrir o PJe
            try:
                robo.preparar(pasta_de_cliente(OBRIGATORIOS | {campo: "Dano Moral"}))
                assert False
            except SystemExit as e:
                assert "código" in str(e)


def test_regra_de_assunto_e_padrao_dao_os_secundarios():
    regra = [{"frases": ["fazenda"], "assunto": "9517 - Título Executivo", "secundarios": "10433 - Dano Moral; 7780", "materia": "M"}]
    assert robo.identificar(TEXTO_INICIAL, "X.pdf")[0]["assuntos secundários"] is None  # ninguém disse: fica vazio
    with mock.patch.object(robo, "DICIONARIO", regra):
        d, motivos = robo.identificar(TEXTO_INICIAL, "X.pdf")
        assert d["assuntos secundários"] == "10433 - Dano Moral; 7780" and motivos["assuntos secundários"].startswith("dicionário")
    with mock.patch.object(robo, "PADRAO", {"assuntos secundários": "1 - Outro"}):
        # os secundários do padrão vão com o principal do padrão: a regra que achou o principal, sem secundários, vale
        assert robo.identificar(TEXTO_INICIAL, "X.pdf")[0]["assuntos secundários"] is None
        with mock.patch.object(robo, "PADRAO_SEMPRE", {"assuntos secundários"}):  # "Usar este": vale mesmo assim
            assert robo.identificar(TEXTO_INICIAL, "X.pdf")[0]["assuntos secundários"] == "1 - Outro"
        with mock.patch.object(robo, "DICIONARIO", []):  # nenhuma regra serviu: vale o padrão
            d, motivos = robo.identificar(TEXTO_INICIAL, "X.pdf")
            assert d["assuntos secundários"] == "1 - Outro" and motivos["assuntos secundários"] == "padrão do escritório"


class PJeFalso:
    """Login do PJe (Keycloak) de mentira: tela de login -> código, ou página do QR (dispositivo novo pedido) -> painel."""
    SEGREDO = "abcdefghij0123456789"  # o campo escondido totpSecret: a chave é o base32 disso

    def __init__(self, depois_da_senha):
        self.tela, self.depois_da_senha, self.url, self.clicados, self.preenchido = "painel", depois_da_senha, "", [], {}

    def elementos(self):
        return {"login": ["#username", "#password", "#kc-login"],
                "codigo": ["#otp", "#kc-login", "a:Configurar novo dispositivo"],
                "pedido": [],
                "qr": ["#kc-totp-settings-form", "#totp", "#saveTOTPBtn", "input[name='totpSecret']", "img[alt*='Barcode']"],
                "painel": ["a[href*='logout.seam']"]}[self.tela]

    def query_selector_all(self, seletor):
        pedidos = [s.strip() for s in seletor.split(",")]
        return [ElementoDoLogin(self, n) for n in self.elementos()
                if n in pedidos or (n.startswith("a:") and "a" in pedidos) or (n == "img[alt*='Barcode']" and n in seletor)]

    def query_selector(self, seletor):
        return next(iter(self.query_selector_all(seletor)), None)

    def goto(self, url):
        self.url = url
        if "logout" in url:
            self.tela = "login"
        elif url == robo.URL_LOGIN:
            self.tela = "painel" if self.tela == "painel" else "login"
        elif "action-token" in url:
            self.tela = "qr"

    def clicar(self, nome):
        self.clicados.append(nome)
        if nome == "#kc-login" and self.tela == "login":
            self.tela = self.depois_da_senha
        elif nome.startswith("a:"):
            self.tela = "pedido"  # o PJe manda o e-mail
        elif nome == "#saveTOTPBtn":
            chave = robo.base64.b32encode(self.SEGREDO.encode()).decode()
            assert self.preenchido["#totp"] == robo.pyotp.TOTP(chave).now()
            self.tela = "painel"

    def wait_for_timeout(self, ms):
        pass

    def evaluate(self, js, *args):
        return True


class ElementoDoLogin:
    def __init__(self, pagina, nome):
        self.pagina, self.nome = pagina, nome

    def is_visible(self):
        return True

    def fill(self, valor):
        self.pagina.preenchido[self.nome] = valor

    def click(self, **k):
        self.pagina.clicar(self.nome)

    def inner_text(self):
        return self.nome[2:] if self.nome.startswith("a:") else ""

    def get_attribute(self, atributo):
        return {"value": PJeFalso.SEGREDO, "src": "data:image/png;base64,QR", "href": "/pje/logout.seam"}.get(atributo)


def configurar(pagina, link="https://sso.cloud.pje.jus.br/auth/realms/pje/login-actions/action-token?key=x"):
    """configurar_codigo() na página falsa. Devolve (resultado, guardado antes de concluir, links pedidos)."""
    guardado, pedidos = [], []

    def guardar(chave, qr):
        guardado.append((chave, qr, list(pagina.clicados)))

    def pedir_link(pediu):
        pedidos.append(pediu)
        return link
    with mock.patch.multiple(robo, ler_config=lambda: {"cpf": "111.444.777-35", "senha": "x"}, saida=lambda linha: None):
        return robo.configurar_codigo(pagina, pedir_link, guardar), guardado, pedidos


def test_link_que_leva_para_fora_da_justica_para_sem_deixar_a_pagina_na_tela():
    """O link é da Justiça, mas redireciona para outro lugar (ex.: o robô de outro escritório, em 127.0.0.1): o robô
    para e sai da página, para ela não ir para a foto da parada."""
    class Redireciona(PJeFalso):
        def goto(self, url):
            super().goto(url)
            if "action-token" in url:
                self.url, self.tela = "http://127.0.0.1:8802/api/autenticador/qr", "pedido"
    pagina = Redireciona("codigo")
    try:
        configurar(pagina)
        assert False, "devia parar"
    except SystemExit as e:
        assert "fora do PJe" in str(e)
    assert pagina.url == "about:blank"


def test_chave_do_texto():
    assert robo.chave_do_texto(["Abra o aplicativo", "MFRG GZDF MZTW Q2LK GAYT EMZU GQ2T MNZY"]) == "MFRGGZDFMZTWQ2LKGAYTEMZUGQ2TMNZY"
    assert robo.chave_do_texto(["ABCD EFGH", "texto qualquer"]) is None


def test_configurar_codigo_direto_na_pagina_do_qr():
    """Pediram dispositivo novo: o PJe já mostra o QR depois da senha. Guarda a chave ANTES de concluir."""
    pagina = PJeFalso("qr")
    (chave, qr), guardado, pedidos = configurar(pagina)
    assert chave == robo.base64.b32encode(PJeFalso.SEGREDO.encode()).decode() and qr == "data:image/png;base64,QR"
    assert guardado == [(chave, qr, ["#kc-login"])] and not pedidos  # guardou antes do CADASTRAR; sem e-mail
    assert pagina.clicados[-1] == "#saveTOTPBtn" and pagina.tela == "painel"


def test_configurar_codigo_pede_dispositivo_novo_e_espera_o_link():
    pagina = PJeFalso("codigo")
    (chave, _), guardado, pedidos = configurar(pagina)
    assert pedidos == [True] and "a:Configurar novo dispositivo" in pagina.clicados and pagina.tela == "painel"
    assert guardado[0][0] == chave


def test_login_nao_conclui_dispositivo_novo_sozinho():
    """No meio do cadastro o robô NÃO cadastra autenticador (trocaria o código do celular do advogado): para e explica."""
    pagina = PJeFalso("qr")
    pagina.tela = "login"
    with mock.patch.multiple(robo, ler_config=lambda: {"cpf": "111.444.777-35", "senha": "x", "totp_key": "ABC"},
                             saida=lambda linha: None):
        try:
            robo.entrar(pagina)
            assert False, "devia parar"
        except SystemExit as e:
            assert "Configurar o código pelo robô" in str(e)
    assert "#saveTOTPBtn" not in pagina.clicados


class PaginaParaFoto:
    """Página do Chrome para guardar_tela(): passa pelos endereços de `urls`, um a cada foto ou leitura do HTML."""
    def __init__(self, *urls):
        self.urls = list(urls)

    @property
    def url(self):
        return self.urls[0]

    def screenshot(self, path=None):
        self.urls = self.urls[1:] or self.urls
        if path:
            with open(path, "wb") as f:
                f.write(b"PNG")
        return b"PNG"

    def content(self):
        return "<html>dados de quem estiver nesta página</html>"


def fotografar(*urls):
    """guardar_tela() numa pasta vazia. Devolve (o que a função devolveu, arquivos gravados em erros/)."""
    tmp = tempfile.mkdtemp()
    with mock.patch.multiple(robo, DADOS=tmp, navegador_atual=PaginaParaFoto(*urls)):
        foto = robo.guardar_tela("Fulana", 3)
    erros = os.path.join(tmp, "erros")
    return foto, sorted(os.listdir(erros)) if os.path.isdir(erros) else []


RASCUNHO_NO_PJE = "https://pje.tjmt.jus.br/pje/Processo/update.seam?idProcesso=1"
OUTRO_ROBO = "http://127.0.0.1:8802/api/autenticador/qr"


def test_foto_da_parada_guarda_a_pagina_do_pje():
    foto, gravados = fotografar(RASCUNHO_NO_PJE)
    assert foto.endswith(".png") and [os.path.splitext(g)[1] for g in gravados] == [".html", ".png"]


def test_foto_da_parada_nao_guarda_pagina_de_fora_da_justica():
    """O Chrome foi levado para outro lugar (ex.: o robô de outro escritório): nada vai para erros/, que o usuário baixa."""
    assert fotografar(OUTRO_ROBO) == ("", [])
    assert fotografar("https://golpe.com/p") == ("", [])
    assert fotografar("about:blank") == ("", [])


def test_foto_da_parada_nao_guarda_se_a_pagina_trocou_durante_a_foto():
    assert fotografar(RASCUNHO_NO_PJE, OUTRO_ROBO) == ("", [])


def test_historico_do_relatorio():
    """O que vai para a tela Relatório: o engasgo que o robô resolveu sozinho e a pausa com a resposta."""
    open(robo.ARQUIVO_HISTORICO, "w").close()
    rodar(seis(e2=etapa(TimeoutException("lento"))))
    resultado, _, _ = rodar(seis(e4=etapa(robo.Problema("CPF de outra pessoa"))), respostas=["pular"])
    assert isinstance(resultado, robo.Pulado)
    with open(robo.ARQUIVO_HISTORICO, encoding="utf-8") as f:
        ev = [json.loads(linha) for linha in f]
    assert [(e["tipo"], e["etapa"], e["cliente"]) for e in ev] == [("sozinho", "E2", "Fulana"), ("pausa", "E4", "Fulana")]
    assert ev[0]["vezes"] == 1 and "lento" in ev[0]["problema"]
    assert ev[1]["resposta"] == "pular" and ev[1]["problema"] == "CPF de outra pessoa"


def test_etapa1_cai_depois_de_criar_o_rascunho_nao_cria_outro():
    chamadas = []
    pend, recuperou, perguntas = rodar(seis(e1=etapa(cria_e_cai, chamadas=chamadas)))
    assert chamadas == [False] and not perguntas  # não refez a etapa 1
    assert recuperou == ["123"]                    # a etapa 2 começou reabrindo o rascunho


def depois_de_outro_cliente(etapas, respostas=()):
    """cadastrar() numa fila: o Chrome ainda está na página do rascunho 111, do cliente anterior.
    Devolve (pendências ou SystemExit, rascunho guardado na pasta deste cliente)."""
    pasta, chrome, respostas = tempfile.mkdtemp(), ChromeFalso(), list(respostas)
    chrome.url = "https://pje.tjmt.jus.br/pje/Processo/update.seam?idProcesso=111"
    with mock.patch.multiple(robo, ETAPAS=etapas, navegador=lambda: chrome, navegador_atual=chrome,
                             recuperar=lambda id_: None, guardar_tela=lambda *a: "",
                             pedir_ajuda=lambda *a, **k: respostas.pop(0), saida=lambda linha: None):
        try:
            resultado = robo.cadastrar(dict(CLIENTE, pasta=pasta))
        except SystemExit as e:
            resultado = e
    return resultado, robo.rascunho_salvo(pasta)


def test_etapa1_que_falha_nao_adota_o_rascunho_do_cliente_anterior():
    """O PJe não abriu o Novo processo e a página continua sendo a do cliente anterior: o robô refaz a etapa 1."""
    chamadas = []
    _, guardado = depois_de_outro_cliente(seis(e1=etapa(TimeoutException("PJe não abriu"), cria_rascunho, chamadas=chamadas)))
    assert chamadas == [False, True] and guardado == "123"


def test_continuar_na_etapa1_sem_rascunho_novo_nao_adota_o_do_cliente_anterior():
    """'Continuar' na pausa da etapa 1 sem ter clicado em Incluir: para com erro, não segue no rascunho de outro."""
    resultado, guardado = depois_de_outro_cliente(seis(e1=etapa(robo.Problema("a matéria não existe"))), respostas=["continuar"])
    assert isinstance(resultado, SystemExit) and "número do rascunho" in str(resultado) and guardado is None


def test_continua_o_rascunho_que_ja_existe():
    """Cadastro que parou (Pular, programa fechado): o próximo continua do rascunho salvo na pasta, sem criar outro,
    e toda etapa confere o que já existe (os documentos não sobem de novo)."""
    pasta = tempfile.mkdtemp()
    cliente, chrome, chamadas, refazendo = dict(CLIENTE, pasta=pasta), ChromeFalso(), [], []
    etapas = seis(e1=etapa(cria_rascunho, chamadas=chamadas), e6=lambda d, c, r: refazendo.append(r))
    with mock.patch.multiple(robo, ETAPAS=etapas, navegador=lambda: chrome, navegador_atual=chrome,
                             recuperar=lambda id_: None, guardar_tela=lambda *a: "", saida=lambda linha: None):
        robo.cadastrar(cliente)  # 1ª vez: cria o rascunho 123 e guarda na pasta
        assert robo.rascunho_salvo(pasta) == "123" and chamadas == [False] and refazendo == [False]
        robo.cadastrar(cliente)  # 2ª vez: não refaz a etapa 1; a etapa 6 confere o que já subiu
        assert chamadas == [False] and refazendo == [False, True]


def test_rascunho_salvo_que_nao_abre_mais_cria_outro():
    pasta = tempfile.mkdtemp()
    robo.salvar_rascunho(pasta, "999")
    chrome = ChromeFalso()

    def nao_abre(id_):
        chrome.url = "https://pje.tjmt.jus.br/pje/errorUnexpected.seam"
        raise TimeoutException("não abriu")
    with mock.patch.multiple(robo, ETAPAS=seis(), navegador=lambda: chrome, navegador_atual=chrome, recuperar=nao_abre,
                             guardar_tela=lambda *a: "", saida=lambda linha: None):
        robo.cadastrar(dict(CLIENTE, pasta=pasta))
    assert robo.rascunho_salvo(pasta) == "123"  # criou outro e guardou


def test_rascunho_salvo_que_falha_uma_vez_ao_abrir_nao_cria_outro():
    """Um 'Erro inesperado' ao reabrir o rascunho pode ser só um soluço do PJe: o robô tenta de novo antes de criar outro."""
    pasta = tempfile.mkdtemp()
    robo.salvar_rascunho(pasta, "999")
    chrome, etapa1, tentativas = ChromeFalso(), [], []

    def abre_na_segunda(id_):
        tentativas.append(id_)
        if len(tentativas) == 1:
            chrome.url = "https://pje.tjmt.jus.br/pje/errorUnexpected.seam"
            raise TimeoutException("não abriu")
        chrome.url = "https://pje.tjmt.jus.br/pje/Processo/update.seam?idProcesso=999"
    with mock.patch.multiple(robo, ETAPAS=seis(e1=etapa(cria_rascunho, chamadas=etapa1)), navegador=lambda: chrome,
                             navegador_atual=chrome, recuperar=abre_na_segunda, guardar_tela=lambda *a: "",
                             saida=lambda linha: None):
        robo.cadastrar(dict(CLIENTE, pasta=pasta))
    assert tentativas == ["999", "999"] and etapa1 == [] and robo.rascunho_salvo(pasta) == "999"


class TelaNovoProcesso:
    """Tela Novo processo em que, depois do Incluir, a tela do rascunho não aparece."""
    url = ""

    def goto(self, url):
        self.url = url

    def query_selector(self, seletor):
        return seletor == "[id='form_lbl']"  # a aba Dados iniciais está; a de Assuntos nunca chega


def incluir_sem_abrir_o_rascunho(url_depois_do_incluir):
    """dados_iniciais() até o Incluir, que deixa o Chrome em url_depois_do_incluir. Devolve o erro que sair."""
    def sem_espera(condicao, *a):
        return condicao() or (_ for _ in ()).throw(robo.TempoEsgotado("x"))
    with mock.patch.multiple(robo, escolher=lambda *a: None, competencia=lambda *a: None, esperar_ate=sem_espera,
                             clicar=lambda d, seletor: setattr(d, "url", url_depois_do_incluir)):
        try:
            robo.dados_iniciais(TelaNovoProcesso(), {"matéria": "x", "jurisdição": "y", "classe judicial": "PROCEDIMENTO (7)"})
        except Exception as e:
            return e


def test_incluir_que_nao_abre_o_rascunho_pausa_em_vez_de_clicar_de_novo():
    """Sem o número do rascunho na página não dá para saber se o Incluir criou: pausa (falha técnica refaria o clique)."""
    erro = incluir_sem_abrir_o_rascunho("https://pje.tjmt.jus.br/pje/Processo/cadastrar.seam")
    assert type(erro) is robo.Problema and "Incluir" in str(erro)


def test_incluir_que_criou_o_rascunho_e_demorou_continua_falha_tecnica():
    """Com o número na página, a demora segue como falha técnica: cadastrar() continua desse rascunho."""
    assert isinstance(incluir_sem_abrir_o_rascunho(URL_COM_RASCUNHO), robo.TempoEsgotado)


def test_parar_nao_vira_falha():
    resultado, recuperou, perguntas = rodar(seis(e2=etapa(SystemExit("Parado pelo usuário."))))
    assert isinstance(resultado, SystemExit) and not recuperou and not perguntas


def test_navegador_reabre_quando_a_janela_foi_fechada():
    class Fechado:  # a janela do Chrome do robô foi fechada
        context = mock.Mock()

        def is_closed(self):
            return True
    novo = object()
    with mock.patch.multiple(robo, navegador_atual=Fechado(), abrir_navegador=lambda: novo,
                             entrar=lambda d: d, saida=lambda linha: None):
        assert robo.navegador() is novo


def test_limpar_chave():
    assert robo.limpar_chave("jbsw y3dp-ehpk 3pxp") == "JBSWY3DPEHPK3PXP"  # copiada da tela, em grupos de 4
    assert robo.limpar_chave("JBSW1Y3DP") == ""  # '1' não existe em base32 (era um I ou L)
    assert robo.limpar_chave("") == ""


def exportacao_do_authenticator(*contas):
    """Texto do QR de 'Transferir contas' do Google Authenticator com as contas (chave base32, nome, emissor)."""
    import base64 as b64
    def campo(n, valor):
        return bytes([n << 3 | 2, len(valor)]) + valor
    corpo = b"".join(campo(1, campo(1, b64.b32decode(k)) + campo(2, nome.encode()) + campo(3, emissor.encode())
                               + bytes([4 << 3, 1, 5 << 3, 1, 6 << 3, 2])) for k, nome, emissor in contas)
    from urllib.parse import quote
    return "otpauth-migration://offline?data=" + quote(b64.b64encode(corpo).decode())


def test_contas_do_texto_qr():
    pje, gmail = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert robo.contas_do_texto_qr(f"otpauth://totp/PDPJ:Escritorio?secret={pje.lower()}&issuer=PDPJ") == \
        [{"chave": pje, "emissor": "PDPJ", "nome": "Escritorio"}]
    contas = robo.contas_do_texto_qr(exportacao_do_authenticator((pje, "Escritório", "PDPJ"), (gmail, "a@b.com", "Google")))
    assert [(c["chave"], c["emissor"]) for c in contas] == [(pje, "PDPJ"), (gmail, "Google")]
    assert robo.contas_do_texto_qr("https://pje.tjmt.jus.br") == []


def test_conta_do_pje_no_qr():
    import io
    import zxingcpp
    from PIL import Image
    pje, gmail = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"

    def imagem(texto):  # um QR de verdade, em JPG (como o print que chega pelo WhatsApp)
        m = memoryview(zxingcpp.create_barcode(texto, zxingcpp.BarcodeFormat.QRCode).to_image(scale=6))
        saida = io.BytesIO()
        Image.frombytes("L", (m.shape[1], m.shape[0]), m.tobytes()).save(saida, "JPEG", quality=70)
        return saida.getvalue()
    # duas contas: escolhe a do PJe pelo emissor
    assert robo.conta_do_pje_no_qr(imagem(exportacao_do_authenticator((gmail, "a@b.com", "Google"),
                                                                     (pje, "Escritório", "PDPJ"))))["chave"] == pje
    for img, msg in [(imagem("https://exemplo.com"), "não é de um app autenticador"), (b"nada", "abrir a imagem"),
                     (imagem(exportacao_do_authenticator((gmail, "a", "Google"), (pje, "b", "Banco"))), "2 contas")]:
        try:
            robo.conta_do_pje_no_qr(img)
            assert False, msg
        except ValueError as e:
            assert msg in str(e), e


def test_login_com_chave_invalida_explica():
    pagina = mock.Mock()
    with mock.patch.multiple(robo, ler_config=lambda: {"cpf": "1", "senha": "s", "totp_key": "ABC1 DEFG"},
                             logado=lambda d: False, cpf_e_senha=lambda d, c: "codigo", saida=lambda linha: None):
        try:
            robo.entrar(pagina)
            assert False, "devia ter parado"
        except SystemExit as e:
            assert "I por 1" in str(e)


def test_navegador_reaproveita_o_chrome_quando_o_login_parou():
    """Login parou com o Chrome aberto (perfil travado): a próxima tentativa usa o mesmo Chrome, não abre outro."""
    pagina = mock.Mock(is_closed=lambda: False)
    abertos = []

    def abrir():
        abertos.append(pagina)
        return pagina

    def entrar_falha(d):
        sys.exit("O PJe recusou o código do autenticador")
    with mock.patch.multiple(robo, navegador_atual=None, abrir_navegador=abrir, entrar=entrar_falha,
                             saida=lambda linha: None):
        try:
            robo.navegador()
            assert False, "devia ter parado no login"
        except SystemExit:
            pass
        with mock.patch.object(robo, "entrar", lambda d: d):
            assert robo.navegador() is pagina
    assert len(abertos) == 1


class AbaProtocolarInicial:
    """Aba Protocolar inicial: o contador da lista de documentos só aparece na olhada nº `aparece_na` (nunca, se 0)."""
    def __init__(self, texto, aparece_na):
        self.texto, self.aparece_na, self.olhadas = texto, aparece_na, 0

    def query_selector_all(self, seletor):
        if "resultados encontrados" not in seletor:
            return [mock.Mock()]  # o resto da aba ('Detalhes do processo') já está na tela
        self.olhadas += 1
        return [mock.Mock(inner_text=lambda: self.texto)] if 0 < self.aparece_na <= self.olhadas else []

    def query_selector(self, seletor):
        return next(iter(self.query_selector_all(seletor)), None)


def test_contador_de_documentos_que_demora_a_aparecer_nao_conta_como_zero():
    """Contar 0 com o contador ainda por desenhar faria a etapa reenviar a inicial e todos os anexos."""
    with mock.patch.multiple(robo, clicar=lambda d, s: None, saida=lambda linha: None):
        assert robo.documentos_no_rascunho(AbaProtocolarInicial("16 resultados encontrados", aparece_na=2)) == 16
        # rascunho sem documento: o PJe mostra o contador com 0 (página real guardada numa pausa)
        assert robo.documentos_no_rascunho(AbaProtocolarInicial("0 resultados encontrados", aparece_na=1)) == 0


def test_contador_de_documentos_que_nao_aparece_e_falha_e_nao_zero():
    na_hora = lambda condicao, *a, **k: condicao() or (_ for _ in ()).throw(robo.TempoEsgotado("não apareceu"))
    with mock.patch.multiple(robo, clicar=lambda d, s: None, esperar_ate=na_hora, saida=lambda linha: None):
        try:
            contou = robo.documentos_no_rascunho(AbaProtocolarInicial("", aparece_na=0))
            assert False, f"devia falhar, e contou {contou}"
        except robo.TempoEsgotado:
            pass


def test_documentos_parciais_continua_de_onde_parou():
    anexos = [f"DOC {n:02d}].pdf" for n in range(1, 16)]
    enviados = []
    contagem = iter([5, 16])  # antes: inicial + DOC 01..04; depois: todos
    pagina = mock.Mock(query_selector_all=lambda s: [mock.Mock()] * (3 if s == ".dz-preview" else 1))
    with mock.patch.multiple(robo, documentos_no_rascunho=lambda d: next(contagem), clicar=lambda d, s: None,
                             visivel=lambda d, s: mock.Mock(evaluate=lambda js: "Assinar documento(s)"),
                             adicionar_anexo=lambda d, i, a, linha: enviados.append((i, a, linha)),
                             saida=lambda linha: None):
        robo.documentos(pagina, "inicial.pdf", anexos, refazendo=True)
    # DOC 05 é o anexo nº 4 (tipo 'comprovação'); na tela entra depois das 3 linhas que já estavam lá
    assert enviados[0] == (4, "DOC 05].pdf", 3) and enviados[-1] == (14, "DOC 15].pdf", 13) and len(enviados) == 11


def test_rascunho_reaberto_em_editor_de_texto_volta_para_arquivo_pdf():
    # TRF1: reaberto, o rascunho mostra "Editor de texto"; o ADICIONAR dos anexos só aparece em "Arquivo PDF"
    estado = {"pdf": False}
    radio = mock.Mock(is_checked=lambda: estado["pdf"])
    pagina = mock.Mock(query_selector=lambda s: radio if s == "[id='raTipoDocPrincipal:0']" else None,
                       query_selector_all=lambda s: ([mock.Mock()] if estado["pdf"] else []) if s == "input.dz-hidden-input"
                       else [mock.Mock()] if s == ".dz-preview" else [])
    enviados, contagem = [], iter([2, 3])
    clicar = lambda d, s: estado.update(pdf=True) if s == "[id='raTipoDocPrincipal:0']" else None
    with mock.patch.multiple(robo, documentos_no_rascunho=lambda d: next(contagem), clicar=clicar,
                             aguardar=lambda d: None, visivel=lambda d, s: mock.Mock(evaluate=lambda js: "Assinar documento(s)"),
                             adicionar_anexo=lambda d, i, a, linha: enviados.append(a), saida=lambda linha: None):
        robo.documentos(pagina, "inicial.pdf", ["DOC 01].pdf", "DOC 02].pdf"], refazendo=True)
    assert estado["pdf"] and enviados == ["DOC 02].pdf"]


def test_cep_que_o_pje_nao_conhece_nao_e_sugestao():
    linha = lambda texto: mock.Mock(is_visible=lambda: True, inner_text=lambda: texto)
    pagina = lambda *textos: mock.Mock(query_selector_all=lambda s: [linha(t) for t in textos])
    with mock.patch.object(robo, "esperar_ate", lambda condicao, *a: condicao() or (_ for _ in ()).throw(robo.TempoEsgotado("x"))):
        assert robo.sugestao_do_cep(pagina("Termo não encontrado")) is None  # TRF1, 18/12/2026: CEP que não existe
        assert robo.sugestao_do_cep(pagina()) is None
        assert robo.sugestao_do_cep(pagina("", "78205-515 Rua X, Cáceres")).inner_text().startswith("78205")


def test_documentos_parciais_pausa():
    def na_hora(condicao, *a, **k):  # sem esperar 30 s: a aba não tem onde anexar
        return condicao() or (_ for _ in ()).throw(TimeoutException("não apareceu"))
    with mock.patch.multiple(robo, documentos_no_rascunho=lambda d: 5, clicar=lambda d, s: None,
                             esperar_ate=na_hora, saida=lambda linha: None):
        try:  # aba sem lugar para anexar: pausa dizendo o que falta
            robo.documentos(mock.Mock(query_selector_all=lambda s: []), "inicial.pdf",
                            [f"DOC {n:02d}].pdf" for n in range(1, 16)], refazendo=True)
            assert False, "devia pausar"
        except (robo.Problema, TimeoutException) as e:
            assert isinstance(e, robo.Problema) and "Faltam 11: DOC 05].pdf;" in str(e) and "DOC 04]" not in str(e)
    with mock.patch.multiple(robo, documentos_no_rascunho=lambda d: 16, saida=lambda linha: None):
        robo.documentos(None, "inicial.pdf", ["a.pdf"] * 15, refazendo=True)  # tudo lá: não faz nada


# ---------- modo servidor ----------

from types import SimpleNamespace
from google.api_core.exceptions import NotFound


class SegredosFalsos:
    """Imita o SecretManagerServiceClient: versões [nome, dados, estado]."""
    def __init__(self):
        self.versoes = []

    def access_secret_version(self, request):
        ativas = [v for v in self.versoes if v[2] == "ENABLED"]
        if not ativas:
            raise NotFound("sem versão")
        return SimpleNamespace(payload=SimpleNamespace(data=ativas[-1][1]))

    def add_secret_version(self, request):
        nome = f"{request['parent']}/versions/{len(self.versoes) + 1}"
        self.versoes.append([nome, request["payload"]["data"], "ENABLED"])
        return SimpleNamespace(name=nome)

    def list_secret_versions(self, request):
        return [SimpleNamespace(name=v[0]) for v in self.versoes if v[2] == "ENABLED"]

    def destroy_secret_version(self, request):
        for v in self.versoes:
            if v[0] == request["name"]:
                v[2] = "DESTROYED"


def test_config_local():
    tmp = tempfile.mkdtemp()
    with mock.patch.object(robo, "SERVIDOR", False), mock.patch.object(robo, "ARQUIVO_CONFIG", os.path.join(tmp, "config.json")):
        assert robo.ler_config() == {}
        robo.gravar_config({"cpf": "11144477735"})
        assert robo.ler_config() == {"cpf": "11144477735"}
        assert os.listdir(tmp) == ["config.json"]  # gravação atômica não deixa .tmp


def test_config_no_servidor():
    falso = SegredosFalsos()
    with mock.patch.object(robo, "SERVIDOR", True), mock.patch.object(robo, "cliente_segredos", lambda: falso), \
         mock.patch.object(robo, "SEGREDO", "projects/p/secrets/pje-login-x"):
        assert robo.ler_config() == {}  # escritório novo: ainda sem login
        robo.gravar_config({"cpf": "1", "senha": "a"})
        robo.gravar_config({"cpf": "1", "senha": "b"})
        assert robo.ler_config() == {"cpf": "1", "senha": "b"}
        assert [v[2] for v in falso.versoes] == ["DESTROYED", "ENABLED"]  # a senha velha não fica guardada
        assert falso.versoes[1][0] == "projects/p/secrets/pje-login-x/versions/2"


def test_fechar_navegador():
    fechou = []
    pagina = SimpleNamespace(context=SimpleNamespace(close=lambda: fechou.append(1)))
    with mock.patch.object(robo, "navegador_atual", pagina):
        robo.fechar_navegador()
        assert robo.navegador_atual is None and fechou == [1]
        robo.fechar_navegador()  # já fechado: não dá erro


def test_chrome_do_servidor_sem_janela():
    chamado, liberados = {}, []
    contexto = SimpleNamespace(set_default_timeout=lambda t: None, pages=[SimpleNamespace(on=lambda *a: None)],
                               grant_permissions=lambda p, origin: liberados.append((p, origin)))

    def abrir(perfil, **kw):
        chamado.update(kw)
        return contexto
    pw = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=abrir))
    with mock.patch.object(robo, "SERVIDOR", True), mock.patch.object(robo, "_playwright", pw):
        robo.abrir_navegador()
    assert chamado["headless"] is True and chamado["viewport"] == {"width": 1366, "height": 768}
    assert "no_viewport" not in chamado and "--start-maximized" not in chamado["args"]
    # sem isso o PJe responde em inglês e o robô não reconhece "Código inválido" (tentaria de novo e bloquearia a conta)
    assert chamado["locale"] == "pt-BR" and chamado["timezone_id"] == "America/Cuiaba"
    # o PJe chama o PJeOffice sem o Chrome perguntar a cada assinatura; só os endereços do PJe
    assert liberados == [(["local-network-access"], o) for o in robo.ORIGENS_PJEOFFICE]


def test_lixeira_e_concluido_fora_da_lista():
    raiz = tempfile.mkdtemp()
    for p in ("Fulana", "Lixeira", "Concluído"):
        os.makedirs(os.path.join(raiz, p))
        open(os.path.join(raiz, p, "Fulana [Ação].pdf"), "wb").close()
    assert [os.path.basename(p) for p in robo.pastas_de_clientes(raiz)] == ["Fulana"]


# ---------- leitura da petição pela IA (Gemini no Vertex AI, só no servidor) ----------

def test_leitura_ia_entra_por_cima_das_regras():
    pasta = tempfile.mkdtemp()
    pdf = os.path.join(pasta, "Fulana [Ação].pdf")
    with open(pdf, "wb") as f:
        f.write(b"%PDF-1.4 teste")
    regras = {"nome completo": "FULANA DE TAL", "cpf": "", "entidade": "ESTADO DE MATO GROSSO", "cnpj": "",
              "valor da causa": "1.000,00", "jurisdição": "CUIABÁ JUIZADOS"}
    robo.gravar_leitura_ia(pdf, {"autor_nome": "FULANA DE TAL SOUZA", "autor_cpf": "111.444.777-35",
                                 "autor_tipo_pessoa": "FÍSICA", "reu_nome": "ESTADO DE MATO GROSSO",
                                 "reu_cpf_cnpj": "03.507.415/0007-30", "reu_tipo_pessoa": "ÓRGÃO PÚBLICO",
                                 "valor_da_causa": "R$ 2.500,50", "justica_gratuita": True, "liminar_ou_tutela": False,
                                 "autor_endereco": "Rua A, 10, Centro, Cuiabá/MT, CEP 78.000-000"})
    with mock.patch.object(robo, "identificar", lambda t, n: (dict(regras), {"jurisdição": "pelo endereçamento"})), \
         mock.patch.object(robo, "texto_da_inicial", lambda c: "texto"), \
         mock.patch.dict(robo.CNPJ_CONHECIDO, {"ESTADO DE MATO GROSSO": "03.507.415/0002-25"}, clear=True):
        d = robo.dados_da_inicial(pdf)
        assert d["nome completo"] == "FULANA DE TAL SOUZA" and d["cpf"] == "111.444.777-35"
        assert d["valor da causa"] == "2.500,50" and d["endereço"].startswith("Rua A, 10")
        assert d["justiça gratuita"] == "SIM" and d["pedido de liminar ou antecipação de tutela"] == "NÃO"
        assert d["cnpj"] == "03.507.415/0007-30"  # o CNPJ da petição vale mais que o do réu conhecido
        assert d["pessoa ativo"] == "FÍSICA" and d["pessoa passivo"] == "ÓRGÃO PÚBLICO"
        assert d["jurisdição"] == "CUIABÁ JUIZADOS"  # o que a IA não lê continua com as regras
        motivos = robo.motivos_da_inicial(pdf)
        assert motivos["nome completo"].startswith("lido pela IA") and motivos["jurisdição"] == "pelo endereçamento"
        assert robo.estado_ia(pasta) == "lida"
        robo.gravar_leitura_ia(pdf, {"autor_nome": "FULANA", "autor_cpf": "111.444.777-00"})  # CPF inválido
        assert robo.dados_da_inicial(pdf)["cpf"] == ""  # não entra: fica o que as regras acharam
        with open(pdf, "ab") as f:  # o PDF mudou: a leitura antiga não vale mais
            f.write(b" outra versao")
        assert robo.dados_da_inicial(pdf)["nome completo"] == "FULANA DE TAL" and robo.estado_ia(pasta) == "pendente"


def test_ler_com_ia_manda_o_pdf_para_o_gemini():
    pasta = tempfile.mkdtemp()
    pdf = os.path.join(pasta, "Inicial.pdf")
    with open(pdf, "wb") as f:
        f.write(b"%PDF-1.4 x")
    pedidos = []

    class Resposta:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *a):
            return json.dumps({"candidates": [{"content": {"parts": [{"text": '{"autor_nome": "FULANA"}'}]}}]}).encode()

    def abrir(pedido, timeout=None):
        pedidos.append(pedido)
        return Resposta()
    with mock.patch.object(robo, "token_do_google", lambda: "TOKEN"), mock.patch.object(robo.urllib.request, "urlopen", abrir), \
         mock.patch.object(robo, "PROJETO", "proj"), mock.patch.object(robo, "MODELO_IA", "gemini-3.8-flash"):
        assert robo.ler_com_ia(pdf) == {"autor_nome": "FULANA"}
    pedido = pedidos[0]
    corpo = json.loads(pedido.data)
    assert pedido.full_url.endswith("/projects/proj/locations/global/publishers/google/models/gemini-3.8-flash:generateContent")
    assert pedido.get_header("Authorization") == "Bearer TOKEN"
    assert corpo["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "application/pdf"
    assert "autor_cpf" in corpo["generationConfig"]["responseSchema"]["properties"]
    with mock.patch.object(robo, "token_do_google", lambda: None):  # fora da máquina do Google: avisa, não chama
        try:
            robo.ler_com_ia(pdf)
            assert False
        except SystemExit:
            pass


def test_usar_tribunal_troca_enderecos_e_mapa():
    try:
        robo.usar_tribunal("TRF1")
        assert robo.TRIBUNAL["sigla"] == "TRF1" and robo.URL_NOVO_PROCESSO.startswith("https://pje1g.trf1.jus.br/pje/")
        assert robo.URL_RASCUNHO.format(5).endswith("idProcesso=5") and robo.ARQUIVO_MAPA.endswith("mapa_pje_trf1.json")
        robo.usar_tribunal("TJMT")
        assert robo.URL_NOVO_PROCESSO == "https://pje.tjmt.jus.br/pje/Processo/cadastrar.seam?newInstance=true"
        assert robo.ARQUIVO_MAPA == os.path.join(robo.SISTEMA, "mapa_pje.json")
    finally:
        robo.usar_tribunal("TJMT")


def test_sessao_do_outro_tribunal_nao_vale_e_trf1_entra_com_certificado():
    pagina = mock.Mock(url="https://pje.tjmt.jus.br/pje/Painel/painel_usuario/advogado.seam")
    usados = []
    with mock.patch.multiple(robo, logado=lambda d: True, com_certificado=lambda d: usados.append("certificado"),
                             com_senha=lambda d: usados.append("senha"), sair_do_pje=lambda d: usados.append("sair"),
                             esperar_ate=lambda *a, **k: True, saida=lambda l: None, LOGIN_CERTIFICADO=False):
        try:
            robo.usar_tribunal("TRF1")
            robo.entrar(pagina)
        finally:
            robo.usar_tribunal("TJMT")
    assert usados == ["certificado"]  # não sai do TJMT nem aproveita a sessão dele


def _entrar_em(url_da_pagina, tribunal, entrou_com_certificado):
    """Roda entrar() com a página em url_da_pagina e o robô no tribunal; devolve o que foi usado para entrar."""
    pagina, usados = mock.Mock(url=url_da_pagina), []
    with mock.patch.multiple(robo, logado=lambda d: True, com_certificado=lambda d: usados.append("certificado"),
                             com_senha=lambda d: usados.append("senha"), sair_do_pje=lambda d: usados.append("sair"),
                             esperar_ate=lambda *a, **k: True, saida=lambda l: None, LOGIN_CERTIFICADO=False,
                             entrou_com_certificado=entrou_com_certificado):
        try:
            robo.usar_tribunal(tribunal)
            robo.entrar(pagina)
        finally:
            robo.usar_tribunal("TJMT")
    return usados


def test_sessao_do_trf1_nao_vale_no_tjmt():
    assert _entrar_em("https://pje1g.trf1.jus.br/pje/Painel/painel_usuario/advogado.seam", "TJMT", False) == ["senha"]


def test_sessao_do_trf1_vale_no_trf1_com_certificado():
    assert _entrar_em("https://pje1g.trf1.jus.br/pje/Painel/painel_usuario/advogado.seam", "TRF1", True) == []


def test_historico_anota_o_tribunal():
    robo.anotar("teste", cliente="x")
    with open(robo.ARQUIVO_HISTORICO, encoding="utf-8") as f:
        assert json.loads(f.readlines()[-1])["tribunal"] == "TJMT"


def test_tribunal_desconhecido_da_erro():
    try:
        robo.usar_tribunal("XXXX")
        assert False
    except ValueError:
        pass


REGRAS_DO_ESCRITORIO = ("DICIONARIO", "PADRAO", "PADRAO_SEMPRE", "CNPJ_CONHECIDO", "CNPJ_SEMPRE", "ORGAOS_PUBLICOS")


@contextlib.contextmanager
def guardando_regras():
    """Devolve ao robô as regras (e o tribunal) que ele tinha, para o teste não vazar estado nos outros."""
    antes = {n: copy.deepcopy(getattr(robo, n)) for n in REGRAS_DO_ESCRITORIO if hasattr(robo, n)}
    try:
        yield
    finally:
        robo.usar_tribunal("TJMT")
        for n, v in antes.items():
            setattr(robo, n, v)


def test_regras_do_trf1_separadas_das_do_tjmt():
    tmp = tempfile.mkdtemp()
    arq = os.path.join(tmp, "escritorio.json")
    with open(arq, "w", encoding="utf-8") as f:
        json.dump({"padrao": {"jurisdição": "CUIABÁ CÍVEL"}, "partes_conhecidas": {"ESTADO DE MATO GROSSO": "03507415000144"},
                   "tribunais": {"TRF1": {"padrao": {"matéria": "DIREITO PREVIDENCIÁRIO"}}}}, f)
    with guardando_regras(), mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arq):
        robo.usar_tribunal("TRF1")
        assert robo.PADRAO == {"matéria": "DIREITO PREVIDENCIÁRIO"} and robo.CNPJ_CONHECIDO == {} and robo.DICIONARIO == []
        assert robo.ORGAOS_PUBLICOS["INSS"] == "INSTITUTO NACIONAL DO SEGURO SOCIAL"  # vem pronto
        assert robo.orgao_publico("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]") == "INSTITUTO NACIONAL DO SEGURO SOCIAL"
        assert robo.orgao_publico("ASSOCIAÇÃO EXEMPLO [AEA]") is None
        assert robo.identificar_pessoa("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]", "29979036044270") == "ÓRGÃO PÚBLICO"
        robo.usar_tribunal("TJMT")
        assert robo.PADRAO == {"jurisdição": "CUIABÁ CÍVEL"} and "ESTADO DE MATO GROSSO" in robo.CNPJ_CONHECIDO
        assert robo.orgao_publico("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]") is None


def test_tipos_de_anexo_por_tribunal():
    """O PJe do TRF1 não tem 'Documento de comprovação' (o do TJMT): lá é 'Documento Comprobatório'."""
    arq = os.path.join(tempfile.mkdtemp(), "escritorio.json")
    with open(arq, "w", encoding="utf-8") as f:
        json.dump({"anexo_demais": "Outros documentos"}, f)  # o do TJMT, na raiz
    with guardando_regras(), mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arq):
        robo.usar_tribunal("TRF1")  # não herda o do TJMT
        assert (robo.tipo_do_anexo(0), robo.tipo_do_anexo(1)) == ("Documento de Identificação", "Documento Comprobatório")
        robo.usar_tribunal("TJMT")
        assert (robo.tipo_do_anexo(0), robo.tipo_do_anexo(1)) == ("Documento de Identificação", "Outros documentos")
        with open(arq, "w", encoding="utf-8") as f:
            json.dump({"tribunais": {"TRF1": {"anexo_demais": "Documentos Diversos"}}}, f)
        robo.usar_tribunal("TRF1")
        assert robo.tipo_do_anexo(1) == "Documentos Diversos"
        robo.usar_tribunal("TJMT")
        assert robo.tipo_do_anexo(1) == "Documento de comprovação"  # sem nada na raiz: o de sempre


def test_tjmt_ignora_orgaos_publicos_na_raiz():
    """Arquivo editado à mão (ou de uma versão de antes): o TJMT não tem órgãos públicos, nem que a chave esteja lá."""
    arq = os.path.join(tempfile.mkdtemp(), "escritorio.json")
    with open(arq, "w", encoding="utf-8") as f:
        json.dump({"orgaos_publicos": {"BANCO": "BANCO X"}}, f)
    with guardando_regras(), mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arq):
        robo.usar_tribunal("TJMT")
        assert robo.ORGAOS_PUBLICOS == {} and robo.identificar_pessoa("BANCO X", "11222333000181") == "JURÍDICA"


def test_orgao_publico_ignora_linha_vazia_da_lista():
    with guardando_regras(), mock.patch.object(robo, "ORGAOS_PUBLICOS", {"": "INSS", "UNIAO": "", "INSS": "INSTITUTO NACIONAL DO SEGURO SOCIAL"}):
        assert robo.orgao_publico("FULANO DE TAL") is None
        assert robo.orgao_publico("UNIAO FEDERAL") is None
        assert robo.orgao_publico("INSS") == "INSTITUTO NACIONAL DO SEGURO SOCIAL"


def test_sem_escritorio_json_tjmt_volta_as_regras_de_fabrica():
    falta = os.path.join(tempfile.mkdtemp(), "nao_existe.json")
    with guardando_regras(), mock.patch.object(robo, "ARQUIVO_ESCRITORIO", falta):
        robo.usar_tribunal("TJMT")
        fabrica = {n: copy.deepcopy(getattr(robo, n)) for n in REGRAS_DO_ESCRITORIO}
        assert robo.CNPJ_CONHECIDO == {"ESTADO DE MATO GROSSO": "03507415000144"} and robo.DICIONARIO
        robo.usar_tribunal("TRF1")
        assert robo.CNPJ_CONHECIDO == {} and robo.DICIONARIO == []
        robo.usar_tribunal("TJMT")
        assert {n: getattr(robo, n) for n in REGRAS_DO_ESCRITORIO} == fabrica


TEXTO_TRF1 = ("EXCELENTÍSSIMA SENHORA DOUTORA JUÍZA FEDERAL DO JUIZADO ESPECIAL CÍVEL DA SUBSEÇÃO JUDICIÁRIA FEDERAL "
              "DE CÁCERES ESTADO DE MATO GROSSO FULANA DE TAL SOUZA, brasileira, ... inscrita no Cadastro Pessoas Físicas "
              "[CPF] sob o nº 529.982.247-25, residente e domiciliada na Rua Um, n° 1, Bairro Centro, Cáceres/Mato Grosso, "
              "Código Endereçamento Postal [CEP]: 78200-000, ... propor AÇÃO DECLARATÓRIA INEXISTÊNCIA DE DÉBITO em desfavor "
              "de ASSOCIAÇÃO EXEMPLO DE APOSENTADOS [AEA], pessoa jurídica de direito privado, inscrita no Cadastro Nacional "
              "Pessoas Jurídicas [CNPJ] sob o nº 11.222.333/0001-81, com endereço na Rua Dois, e INSTITUTO NACIONAL DO "
              "SEGURO SOCIAL [INSS], Autarquia Federal, inscrita no Cadastro Nacional Pessoas Jurídicas [CNPJ] sob o n° "
              "29979.036.0442-70, com endereço na Avenida Três, o que faz pelos motivos ... a Requerente ... justiça "
              "gratuita ... Do Valor da Causa Dá-se ... o valor de R$ 8.000,00 [Oito mil reais]")
JURISDICOES_MT_TRF1 = ["Seção Judiciária de Mato Grosso", "Subseção Judiciária de Barra do Garças-MT",
                       "Subseção Judiciária de Cáceres-MT", "Subseção Judiciária de Diamantino-MT",
                       "Subseção Judiciária de Juína-MT", "Subseção Judiciária de Rondonópolis-MT",
                       "Subseção Judiciária de Sinop-MT"]  # as 7 de Mato Grosso, como o PJe do TRF1 escreve
MAPA_TRF1 = {"DIREITO DO CONSUMIDOR": {"jurisdicoes": {j: ["JEF"] for j in JURISDICOES_MT_TRF1},
                                       "classes": {"JEF": ["PROCEDIMENTO DO JUIZADO ESPECIAL CÍVEL (436)"]}}}


def test_inicial_do_trf1_com_dois_reus():
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        with mock.patch.object(robo, "mapa_pje", lambda: MAPA_TRF1):
            d, motivos = robo.identificar(TEXTO_TRF1, "X.pdf")
    assert d["nome completo"] == "FULANA DE TAL SOUZA" and d["cpf"] == "529.982.247-25"
    assert d["jurisdição"] == "Subseção Judiciária de Cáceres-MT" and d["valor da causa"] == "8.000,00"
    assert (d["entidade"], d["cnpj"]) == ("ASSOCIAÇÃO EXEMPLO DE APOSENTADOS [AEA]", "11.222.333/0001-81")
    assert d["entidade 2"] == "INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]" and d["cnpj 2"] == "29.979.036/0442-70"
    assert d["pessoa passivo 2"] == "ÓRGÃO PÚBLICO" and "INSTITUTO NACIONAL DO SEGURO SOCIAL' e escolhe a linha do CNPJ" in motivos["cnpj 2"]
    assert (d["tipo ativo"], d["tipo passivo"], d["juízo 100% digital"]) == ("AUTOR", "REU", "SIM")


def test_trf1_reu_conhecido_marcado_sempre_usa_o_cnpj_cadastrado():
    """Como no TJMT, para cada réu: "Sempre" nos Réus conhecidos vence o CNPJ da peça, e o motivo diz isso."""
    conhecidos = {"ASSOCIAÇÃO EXEMPLO DE APOSENTADOS [AEA]": "11222333000181",
                  "INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]": "29979036044270"}
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        with mock.patch.multiple(robo, mapa_pje=lambda: MAPA_TRF1, CNPJ_CONHECIDO=conhecidos, CNPJ_SEMPRE=set(conhecidos)):
            d, motivos = robo.identificar(TEXTO_TRF1, "X.pdf")
            assert d["cnpj"] is None and d["cnpj 2"] is None  # preparar() e parte() usam o cadastrado
            assert "marcado para usar sempre" in motivos["cnpj"] and "11.222.333/0001-81" in motivos["cnpj"]
            assert "marcado para usar sempre" in motivos["cnpj 2"] and "29.979.036/0442-70" in motivos["cnpj 2"]
            assert d["pessoa passivo 2"] == "ÓRGÃO PÚBLICO"
            robo.CNPJ_SEMPRE = {"INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]"}
            d, motivos = robo.identificar(TEXTO_TRF1, "X.pdf")
            assert d["cnpj"] == "11.222.333/0001-81" and "cnpj" not in motivos and d["cnpj 2"] is None


def test_jurisdicao_do_trf1_tira_subsecao_e_uf_e_nao_confunde_com_mato_grosso():
    assert robo.escolher_jurisdicao("JUÍZA FEDERAL DA SUBSEÇÃO JUDICIÁRIA FEDERAL DE CÁCERES ESTADO DE MATO GROSSO",
                                    JURISDICOES_MT_TRF1) == "Subseção Judiciária de Cáceres-MT"
    assert robo.escolher_jurisdicao("JUÍZO DA SUBSEÇÃO JUDICIÁRIA DE BARRA DO GARÇAS", JURISDICOES_MT_TRF1) == \
        "Subseção Judiciária de Barra do Garças-MT"
    assert robo.escolher_jurisdicao("JUÍZO FEDERAL ESTADO DE MATO GROSSO", JURISDICOES_MT_TRF1) is None
    assert robo.escolher_jurisdicao("COMARCA DE CÁCERES", ["CÁCERES CÍVEL", "CÁCERES JUIZADOS"]) == "CÁCERES CÍVEL"


def test_inicial_do_trf1_no_mapa_real():
    with guardando_regras():
        robo.usar_tribunal("TRF1")  # carrega sistema/mapa_pje_trf1.json
        d, _ = robo.identificar(TEXTO_TRF1, "X.pdf")
    assert d["jurisdição"] == "Subseção Judiciária de Cáceres-MT"
    assert d["classe judicial"] == "PROCEDIMENTO DO JUIZADO ESPECIAL CÍVEL (436)"


def test_inicial_do_trf1_com_tres_reus():
    tres = TEXTO_TRF1.replace(", o que faz", ", e UNIÃO FEDERAL, pessoa jurídica de direito público, o que faz")
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        d, _ = robo.identificar(tres, "X.pdf")
    assert d["entidade 3"] == "UNIÃO FEDERAL" and d["pessoa passivo 3"] == "ÓRGÃO PÚBLICO"


def test_trf1_sem_reu_achado_ainda_e_autor_reu_e_digital():
    sem_reu = TEXTO_TRF1.replace("em desfavor de", "contra")
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        d, motivos = robo.identificar(sem_reu, "X.pdf")
    assert d["entidade"] is None and "entidade 2" not in d
    assert (d["tipo ativo"], d["tipo passivo"], d["juízo 100% digital"]) == ("AUTOR", "REU", "SIM")
    assert motivos["tipo ativo"] == "no TRF1 é sempre AUTOR e REU"


def test_tjmt_continua_com_um_reu():
    d, _ = robo.identificar(TEXTO_TRF1, "X.pdf")  # chave em TJMT
    assert "entidade 2" not in d and "juízo 100% digital" not in d and d.get("tipo ativo") != "AUTOR"


# ---------- cliente com vários réus (TRF1) ----------

AEA = {"entidade": "ASSOCIAÇÃO EXEMPLO AEA", "cnpj": "11.222.333/0001-81"}
INICIAL_DOIS_REUS = {**AEA, "entidade 2": "INSTITUTO NACIONAL DO SEGURO SOCIAL - INSS", "cnpj 2": None,
                     "tipo ativo": "AUTOR", "tipo passivo": "REU", "juízo 100% digital": "SIM"}


def preparar_trf1(correcoes=None, inicial=INICIAL_DOIS_REUS):
    """prepara uma pasta do TRF1 (docx com tipo ativo REQUERENTE) e devolve o cliente; usa a pasta e as regras fora do teste"""
    pasta = pasta_de_cliente(OBRIGATORIOS | AEA | {"tipo ativo": "REQUERENTE"})
    if correcoes:
        robo.salvar_correcoes(pasta, correcoes)
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        with mock.patch.object(robo, "dados_da_inicial", lambda c: dict(inicial)):
            return robo.preparar(pasta)


def test_reu_tirado_nao_aparece_nas_pendencias():
    """Réu 2 tirado na ficha: o CNPJ e o tipo de pessoa dele, que vieram da inicial, não entram no "confira"."""
    cliente = {**CLIENTE, "dados": {"entidade 2": "", "cnpj 2": "11.222.333/0001-81", "pessoa passivo 2": "JURÍDICA",
                                    "valor da causa": "1.000,00"},
               "origem": {"entidade 2": "corrigido", "cnpj 2": "inicial", "pessoa passivo 2": "regra", "valor da causa": "inicial"}}
    with mock.patch.multiple(robo, ETAPAS=[], ASSINAR=False, continuar_rascunho=lambda p: None, log=lambda t: None):
        pendencias = robo.cadastrar(cliente)
    assert "Tirado da inicial, confira: valor da causa (1.000,00)." in pendencias
    assert not any("cnpj 2" in p or "pessoa passivo 2" in p for p in pendencias), pendencias


def test_preparar_trf1_com_dois_reus():
    dados = preparar_trf1()["dados"]
    assert dados["tipo ativo"] == "AUTOR" and dados["tipo passivo"] == "REU"
    assert robo.numeros_dos_reus(dados) == [1, 2]
    assert dados["pessoa passivo 2"] == "ÓRGÃO PÚBLICO" and dados["pessoa passivo"] == "JURÍDICA"
    assert robo.chaves_do_reu(1) == ("pessoa passivo", "entidade", "cnpj")
    assert robo.chaves_do_reu(3) == ("pessoa passivo 3", "entidade 3", "cnpj 3")


def test_correcao_vale_mais_que_autor_reu():
    assert preparar_trf1({"tipo ativo": "LITISCONSORTE"})["dados"]["tipo ativo"] == "LITISCONSORTE"


def test_reu_tirado_na_ficha_nao_volta():
    assert robo.numeros_dos_reus(preparar_trf1({"entidade 2": ""})["dados"]) == [1]


def test_reu_acrescentado_na_ficha():
    dados = preparar_trf1({"entidade 3": "EMPRESA X", "cnpj 3": "11.222.333/0001-81"})["dados"]
    assert robo.numeros_dos_reus(dados) == [1, 2, 3] and dados["pessoa passivo 3"] == "JURÍDICA"
    try:
        preparar_trf1({"entidade 3": "EMPRESA X", "cnpj 3": "123"})
        assert False, "devia parar: CNPJ do réu 3 inválido"
    except SystemExit as e:
        assert "CNPJ" in str(e)


def test_reu_sem_cnpj_so_vale_para_orgao_publico_no_trf1():
    try:
        preparar_trf1({"entidade 3": "EMPRESA X"})
        assert False, "devia parar: réu 3 sem CNPJ"
    except SystemExit as e:
        assert "EMPRESA X" in str(e)


def test_erro_no_valor_reus_e_juizo_digital():
    assert "inválido" in robo.erro_no_valor("cnpj 2", "11.222.333/0001-80")
    assert robo.erro_no_valor("cnpj 2", "11.222.333/0001-81") == ""
    assert robo.erro_no_valor("juízo 100% digital", "TALVEZ") != ""
    assert robo.erro_no_valor("juízo 100% digital", "SIM") == ""


def test_pessoas_do_processo_no_tjmt_sao_so_as_duas_partes():
    assert robo.pessoas_do_processo({"entidade 2": "ALGUÉM"}) == [("pessoa ativo", "nome completo", "cpf"),
                                                                    ("pessoa passivo", "entidade", "cnpj")]


# ---------- vincular no PJe do TRF1 (réus a mais, órgão público pelo nome, juízo 100% digital) ----------

class PaginaDeOrgaos:
    """A tabela de resultado do órgão público do TRF1: `paginas` = lista de páginas, cada uma com linhas (nome, cnpj)."""
    def __init__(self, paginas, total=None):
        self.paginas, self.atual = paginas, 0
        self.total = total or sum(len(p) for p in paginas)

    def linha(self, i, nome, cnpj):
        celulas = [mock.Mock(inner_text=lambda c=c: c) for c in ("", nome, "Jurídica", cnpj)]
        radio = mock.Mock(**{"get_attribute.return_value": f"preCadastroPessoaFisicaForm:orgaoPublicoList:{i}:radionButtonOrgao"})
        return mock.Mock(**{"query_selector_all.return_value": celulas, "query_selector.return_value": radio})

    def query_selector_all(self, seletor):
        assert seletor == robo.SEL_ORGAO_RESULTADO
        return [self.linha(i, n, c) for i, (n, c) in enumerate(self.paginas[self.atual], self.atual * 5)]

    def inner_text(self, seletor):
        return f"{self.total} resultados encontrados"


def rodar_orgao(paginas, busca="INSTITUTO NACIONAL DO SEGURO SOCIAL", cnpj=None, total=None, esperas=None):
    """orgao_publico_pelo_nome() com o PJe trocado. Devolve (ações, Problema ou None). A seta de página é clicada
    direto (("seta",)), sem clicar(); `esperas` recebe o tempo de cada espera."""
    pagina, acoes = PaginaDeOrgaos(paginas, total), []
    def proxima():
        acoes.append(("seta",))
        pagina.atual = min(pagina.atual + 1, len(paginas) - 1)  # na última página a seta não muda nada
    def esperar_ate(condicao, timeout=30, intervalo=0.25):
        if esperas is not None:
            esperas.append(timeout)
        if not condicao():
            raise robo.TempoEsgotado("sem mudança")
        return True
    campo = mock.Mock(**{"fill.side_effect": lambda v: acoes.append(("fill", v))})
    seta = mock.Mock(**{"click.side_effect": proxima})
    with mock.patch.multiple(robo, clicar=lambda d, s: acoes.append(("clicar", s)), esperar_ate=esperar_ate,
                             visivel=lambda d, s: seta if s == robo.SEL_ORGAO_PROXIMA else campo,
                             log=lambda texto: acoes.append(("log", texto)),
                             vincular=lambda d, *a: acoes.append(("vincular",) + a)):
        try:
            robo.orgao_publico_pelo_nome(pagina, busca, "gridPartesPoloPassivoList", cnpj)
            return acoes, None
        except robo.Problema as e:
            return acoes, e


def test_orgao_do_trf1_passa_as_paginas_ate_o_cnpj():
    paginas = [[("INSS A", "29.979.036/0001-40"), ("INSS B", "29.979.036/0002-21")],
               [("INSS C", "29.979.036/0100-00"), ("INSS D", "29.979.036/0442-70")]]
    acoes, problema = rodar_orgao(paginas, cnpj="29.979.036/0442-70")
    assert problema is None
    assert acoes == [("fill", "INSTITUTO NACIONAL DO SEGURO SOCIAL"), ("clicar", robo.SEL_ORGAO_PESQUISAR),
                     ("seta",),
                     ("clicar", "[id='preCadastroPessoaFisicaForm:orgaoPublicoList:6:radionButtonOrgao'] a"),
                     ("vincular", robo.SEL_ORGAO_INSERIR, "gridPartesPoloPassivoList", "29.979.036/0442-70")]


def test_orgao_do_trf1_cnpj_na_primeira_pagina_nao_passa_pagina():
    acoes, problema = rodar_orgao([[("INSS A", "29.979.036/0001-40")], [("INSS B", "1")]], cnpj="29.979.036/0001-40")
    assert problema is None and ("seta",) not in acoes


def test_orgao_do_trf1_cnpj_que_nao_aparece_pausa():
    paginas = [[("INSS A", "29.979.036/0001-40")], [("INSS B", "29.979.036/0002-21")]]
    acoes, problema = rodar_orgao(paginas, cnpj="29.979.036/0442-70", total=652)
    assert "Não achei o CNPJ 29.979.036/0442-70 entre os 652 resultados de 'INSTITUTO NACIONAL DO SEGURO SOCIAL'" in str(problema)
    assert "clique em Inserir e depois em Continuar" in str(problema)
    assert acoes.count(("seta",)) == 2 and not any(a[0] == "vincular" for a in acoes)


def test_orgao_do_trf1_para_no_limite_de_paginas():
    class SemFim(PaginaDeOrgaos):
        def query_selector_all(self, seletor):
            return [self.linha(0, "INSS", f"00.000.000/{self.atual:04d}-00")]
    pagina, cliques = SemFim([[]]), []
    def proxima():
        cliques.append(robo.SEL_ORGAO_PROXIMA)
        pagina.atual += 1
    seta = mock.Mock(**{"click.side_effect": proxima})
    with mock.patch.multiple(robo, clicar=lambda d, s: None, esperar_ate=lambda c, *a, **k: c(), MAX_PAGINAS_ORGAO=3,
                             visivel=lambda d, s: seta if s == robo.SEL_ORGAO_PROXIMA else mock.Mock(),
                             vincular=lambda *a: None, log=lambda t: None):
        try:
            robo.orgao_publico_pelo_nome(pagina, "INSS", "grade", "99.999.999/9999-99")
            assert False, "devia pausar"
        except robo.Problema:
            pass
    assert cliques.count(robo.SEL_ORGAO_PROXIMA) <= 3


def test_orgao_do_trf1_passa_pagina_sem_pausa_e_avisa_a_cada_10():
    """O INSS tem 131 páginas: a seta vai direto (sem o destaque e a pausa de clicar), espera até 10 s a tabela mudar
    e o log ganha uma linha a cada 10 páginas. A linha escolhida e o Inserir continuam com clicar()."""
    paginas = [[(f"INSS {i}", f"29.979.036/{i:04d}-00")] for i in range(24)] + [[("INSS D", "29.979.036/0442-70")]]
    esperas = []
    acoes, problema = rodar_orgao(paginas, cnpj="29.979.036/0442-70", esperas=esperas)
    assert problema is None and acoes.count(("seta",)) == 24 and ("clicar", robo.SEL_ORGAO_PROXIMA) not in acoes
    assert set(esperas) == {10}
    assert [a[1] for a in acoes if a[0] == "log"] == [
        "    Procurando o CNPJ 29.979.036/0442-70: página 10 (25 resultados)...",
        "    Procurando o CNPJ 29.979.036/0442-70: página 20 (25 resultados)..."]
    assert acoes[-2] == ("clicar", "[id='preCadastroPessoaFisicaForm:orgaoPublicoList:120:radionButtonOrgao'] a")
    with mock.patch.object(robo, "parar", True):  # Parar no meio das páginas
        try:
            rodar_orgao(paginas, cnpj="29.979.036/0442-70")
            assert False, "devia parar"
        except SystemExit as e:
            assert "Parado" in str(e)


def test_orgao_do_trf1_compara_so_os_digitos_do_cnpj():
    acoes, problema = rodar_orgao([[("INSS A", "29.979.036/0001-40")], [("INSS D", "29979036044270\u00a0")]],
                                  cnpj="29.979.036/0442-70")  # a tabela sem máscara (e com espaço do HTML)
    assert problema is None
    assert acoes[-1] == ("vincular", robo.SEL_ORGAO_INSERIR, "gridPartesPoloPassivoList", "29.979.036/0442-70")


def test_orgao_do_trf1_sem_cnpj_so_pega_se_for_um():
    acoes, problema = rodar_orgao([[("INSTITUTO NACIONAL DO SEGURO SOCIAL - INSS", "29.979.036/0001-40")]], busca="INSS")
    # a grade confere pelo CNPJ da linha escolhida: refazer a etapa não vincula o mesmo órgão duas vezes
    assert problema is None and acoes[-1] == ("vincular", robo.SEL_ORGAO_INSERIR, "gridPartesPoloPassivoList", "29.979.036/0001-40")
    assert ("seta",) not in acoes
    acoes, problema = rodar_orgao([[("UNIAO FEDERAL (FAZENDA NACIONAL)", "00.394.460/0001-41"),
                                    ("UNIÃO FEDERAL", "26.994.558/0001-23")]], busca="UNIÃO FEDERAL")
    assert "UNIAO FEDERAL (FAZENDA NACIONAL)" in str(problema) and "26.994.558/0001-23" in str(problema)
    assert "Escolha o certo, clique em Inserir e depois em Continuar" in str(problema)
    acoes, problema = rodar_orgao([[]], busca="NADA")
    assert problema and not any(a[0] == "vincular" for a in acoes)


def rodar_parte_trf1(dados, n=1, ja=False):
    """parte() no TRF1 com o PJe trocado. Devolve (ações, o que ja_vinculado procurou)."""
    acoes, procurou = [], []
    grava = lambda tipo: (lambda d, *a: acoes.append((tipo,) + a))
    with guardando_regras():
        robo.usar_tribunal("TRF1")
        with mock.patch.multiple(robo, ja_vinculado=lambda d, g, nome: procurou.append(nome) or ja,
                                 abrir_modal_parte=grava("modal"), escolher_pessoa=grava("pessoa"), clicar=grava("clicar"),
                                 digitar=grava("digitar"), vincular=grava("vincular"), saida=lambda l: None,
                                 orgao_publico_pelo_nome=grava("orgao"), pessoa_juridica=grava("empresa")):
            robo.parte(None, dados, "P", n)
    return acoes, procurou


def test_orgao_publico_no_trf1_pelo_nome():
    dados = {"tipo passivo": "REU", "pessoa passivo 2": "ÓRGÃO PÚBLICO", "entidade 2": "INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]",
             "cnpj 2": "29.979.036/0442-70"}
    acoes, procurou = rodar_parte_trf1(dados, 2)
    assert procurou == ["29.979.036/0442-70"]  # a grade mostra "... - CNPJ: 29.979.036/0442-70 (REU)"
    assert ("clicar", "input[id$='isOrgaoPublico1SelectOneRadio:0']") in acoes
    assert acoes[-1] == ("orgao", "INSTITUTO NACIONAL DO SEGURO SOCIAL", "gridPartesPoloPassivoList", "29.979.036/0442-70")
    assert not any(a[0] == "digitar" for a in acoes)
    acoes, procurou = rodar_parte_trf1({**dados, "cnpj 2": None}, 2)  # sem CNPJ: confere pelo nome da busca
    assert procurou == ["INSTITUTO NACIONAL DO SEGURO SOCIAL"] and acoes[-1][-1] is None
    acoes, _ = rodar_parte_trf1(dados, 2, ja=True)
    assert not any(a[0] in ("modal", "orgao") for a in acoes)


def test_parte_passiva_usa_os_campos_do_reu_n():
    dados = {"tipo passivo": "REU", "pessoa passivo": "JURÍDICA", "entidade": "A", "cnpj": "11.222.333/0001-81",
             "pessoa passivo 2": "ÓRGÃO PÚBLICO", "entidade 2": "IBAMA", "cnpj 2": None}
    acoes, procurou = rodar_parte_trf1(dados, 1)
    assert procurou == ["11.222.333/0001-81"] and acoes[-1] == ("empresa", "A", "11222333000181", "gridPartesPoloPassivoList", "")
    acoes, procurou = rodar_parte_trf1(dados, 2)
    assert procurou == ["IBAMA"] and acoes[-1][:2] == ("orgao", "IBAMA")


def test_partes_passivas_vincula_cada_reu():
    dados = {"entidade": "A", "entidade 2": "B", "entidade 3": ""}
    chamadas = []
    with guardando_regras(), mock.patch.object(robo, "parte", lambda d, dd, polo, n=1: chamadas.append((polo, n))):
        robo.usar_tribunal("TRF1")
        robo.partes_passivas(None, dados)
        assert chamadas == [("P", 1), ("P", 2)]
        chamadas.clear()
        robo.usar_tribunal("TJMT")  # no TJMT só existe um réu
        robo.partes_passivas(None, dados)
        assert chamadas == [("P", 1)]


def test_etapa_do_polo_passivo_chama_partes_passivas():
    chamadas = []
    with mock.patch.object(robo, "partes_passivas", lambda d, dados: chamadas.append(dados)):
        etapa = next(f for nome, f in robo.ETAPAS if nome == "Partes - polo passivo")
        etapa(None, {"dados": {"x": 1}}, False)
    assert chamadas == [{"x": 1}]


def test_orgaos_padrao_do_trf1_sao_os_nomes_que_o_pje_acha():
    padrao = robo.tribunais.TRIBUNAIS["TRF1"]["orgaos_padrao"]
    assert padrao["INSS"] == "INSTITUTO NACIONAL DO SEGURO SOCIAL"
    assert padrao["FAZENDA NACIONAL"] == "UNIAO FEDERAL (FAZENDA NACIONAL)"
    assert padrao["CEF"] == "CAIXA ECONOMICA FEDERAL" and padrao["UNIÃO FEDERAL"] == "UNIÃO FEDERAL" and padrao["IBAMA"] == "IBAMA"


def test_juizo_digital_marca_sim_e_nao():
    def rodar(tribunal, valor):
        cliques = []
        with guardando_regras(), mock.patch.object(robo, "clicar", lambda d, s: cliques.append(s)):
            robo.usar_tribunal(tribunal)
            robo.juizo_digital(None, {"juízo 100% digital": valor})
        return cliques
    assert rodar("TRF1", "SIM") == ["input[id$='solicitadoJuizo100PorCentoDigitalSelectOneRadio:0']"]
    assert rodar("TRF1", "NÃO") == ["input[id$='solicitadoJuizo100PorCentoDigitalSelectOneRadio:1']"]
    assert rodar("TJMT", "SIM") == []


def test_assunto_com_varios_codigos_entra_na_ordem():
    """TRF1: o 7779 é complementar e o PJe só aceita depois de um que não seja (ex.: "7780, 7779")."""
    def rodar(texto, ja_no_processo=()):
        digitados, no_processo = [], list(ja_no_processo)
        campo = mock.Mock(**{"fill.side_effect": lambda c: (digitados.append(c), no_processo.append(c))})
        d = mock.Mock(**{"query_selector_all.side_effect":
                         lambda s: [1] if "l_processoAssunto" in s and any(f"'{c}'" in s for c in no_processo) else []})
        with mock.patch.object(robo, "clicar", lambda d, s: None), mock.patch.object(robo, "aguardar", lambda d: None), \
             mock.patch.object(robo, "visivel", lambda d, s, timeout=30: campo), \
             mock.patch.object(robo, "esperar_ate", lambda c, *a, **k: c()):
            robo.assunto(d, {"assunto principal": texto})
        return digitados
    assert rodar("1156 - DIREITO DO CONSUMIDOR, 7779 - Indenização por Dano Moral") == ["1156", "7779"]
    assert rodar("1156; 7779") == ["1156", "7779"]
    assert rodar("10433 - Indenização por Dano Moral") == ["10433"]
    assert rodar("1156, 7779", ja_no_processo=["1156"]) == ["7779"]  # refazendo a etapa: não repete


def test_assunto_que_o_pje_nao_acha_pausa_dizendo_o_codigo():
    """1156 é só a categoria (DIREITO DO CONSUMIDOR): a pesquisa dá 0 resultados. Pausa direto com o código,
    em vez de 3 tentativas de 30 s com 'tempo esgotado'."""
    def visivel(d, s, timeout=30):
        if "Adicionar" in s:
            raise robo.TempoEsgotado("sem linha")
        return mock.Mock()
    d = mock.Mock(**{"query_selector_all.return_value": []})
    with mock.patch.object(robo, "clicar", lambda d, s: None), mock.patch.object(robo, "visivel", visivel):
        try:
            robo.assunto(d, {"assunto principal": "1156 - DIREITO DO CONSUMIDOR"})
            assert False, "devia pausar"
        except robo.Problema as e:
            assert "1156" in str(e) and "Ajustes" in str(e)


def test_trf1_marca_o_endereco_para_usar_no_processo():
    """No TRF1 o 'Usar no processo' do endereço vem desmarcado (o PJe recusa vincular); no TJMT já vem marcado."""
    def rodar(tribunal, marcado):
        caixa = mock.Mock(**{"is_checked.return_value": marcado})
        linha = mock.Mock(**{"inner_text.return_value": "78216-581 Rua Inventada", "query_selector.return_value": caixa})
        d = mock.Mock(**{"query_selector_all.return_value": [linha]})
        with guardando_regras(), mock.patch.object(robo, "aguardar", lambda d: None), \
             mock.patch.object(robo, "destacar", lambda e: None):
            robo.usar_tribunal(tribunal)
            robo.usar_endereco_no_processo(d)
        return caixa.click.call_count
    assert rodar("TRF1", marcado=False) == 1
    assert rodar("TRF1", marcado=True) == 0
    assert rodar("TJMT", marcado=False) == 0  # TJMT: clicar desmarca/dá erro, não mexe


def test_empresa_e_vinculada_sozinha():
    """Pessoa jurídica (não órgão público): pesquisa o CNPJ, Confirmar, razão social, endereço e Vincular.
    Antes o robô pausava depois de pesquisar (TRF1, 18/12/2026)."""
    feito = []
    def esperar(condicao, *a):
        r = condicao()
        return r if r else (_ for _ in ()).throw(robo.TempoEsgotado("x"))
    nome_pj = mock.Mock(is_visible=lambda: True)
    d = mock.Mock(query_selector_all=lambda s: [nome_pj] if s.endswith("dsNomePJ']") else [],
                  query_selector=lambda s: mock.Mock() if "enderecoUsuario_lbl" in s or s == robo.SEL_RAZAO_SOCIAL else None)
    with mock.patch.multiple(robo, clicar=lambda d, s: feito.append(re.search(r"[\w:]+(?='\])", s)[0].split(":")[-1]),
                             digitar=lambda d, s, t: feito.append(("digitar", t)), esperar_ate=esperar,
                             valor=lambda e: "EMPRESA INVENTADA LTDA", aguardar=lambda d: None,
                             opcoes_validas=lambda d, s: ["EMPRESA INVENTADA LTDA", "OUTRA"],
                             escolher=lambda d, s, t: feito.append(("razão social", t)),
                             conferir_endereco=lambda d, nome, endereco="": feito.append("endereço"), avisos=[],
                             vincular=lambda d, b, g, n: feito.append(("vincular", n)), saida=lambda linha: None):
        robo.pessoa_juridica(d, "EMPRESA INVENTADA", "11222333000181", "gridPolo")
    assert feito == ["1", ("digitar", "11222333000181"), "pesquisarDocumentoPrincipal", "btnConfirmarCadastro",
                     ("razão social", "EMPRESA INVENTADA LTDA"),
                     "endereço", ("vincular", "11.222.333/0001-81")], feito


def test_endereco_de_cada_reu_vem_da_inicial():
    trecho = ("EMPRESA INVENTADA LTDA, pessoa jurídica de direito privado, inscrita no Cadastro Nacional de Pessoas "
              "Jurídicas [CNPJ] sob o nº 11.222.333/0001-81, com endereço na Quadra Inventada, nº 05 [Bloco F. Sala nº 2], "
              "Bairro Centro, Brasília/Distrito Federal, Código Endereçamento Postal [CEP]: 70.040-010, e INSTITUTO "
              "NACIONAL DO SEGURO SOCIAL [INSS], autarquia federal, o que faz pelos motivos")
    reus = robo.reus_da_inicial(trecho)
    assert reus[0] == ("EMPRESA INVENTADA LTDA", "11.222.333/0001-81",
                       "Quadra Inventada, nº 05 [Bloco F. Sala nº 2], Bairro Centro, Brasília/Distrito Federal, CEP 70040-010")
    assert reus[1][0] == "INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]" and reus[1][2] is None


def test_trf1_usa_o_endereco_com_o_cep_da_inicial():
    """Empresa ré (TRF1, 18/12/2026): o PJe tinha 5 endereços e o robô usou o 1º; a inicial dava outro (CEP 70040-010)."""
    def rodar(tribunal, linhas, endereco):
        caixas = [mock.Mock(**{"is_checked.return_value": False}) for _ in linhas]
        lista = [mock.Mock(**{"inner_text.return_value": t, "query_selector.return_value": c}) for t, c in zip(linhas, caixas)]
        cadastrou = []
        def cadastrar(d, nome, end):
            cadastrou.append(end)
            novo = mock.Mock(**{"is_checked.return_value": False})
            caixas.append(novo)
            lista.append(mock.Mock(**{"inner_text.return_value": "70040-010 Quadra Inventada Centro 05", "query_selector.return_value": novo}))
        d = mock.Mock(query_selector_all=lambda s: list(lista))
        with guardando_regras(), mock.patch.multiple(robo, clicar=lambda d, s: None, aguardar=lambda d: None,
                                                     destacar=lambda e: None, cadastrar_endereco=cadastrar,
                                                     avisos=[], saida=lambda linha: None):
            robo.usar_tribunal(tribunal)
            robo.conferir_endereco(d, "EMPRESA", endereco)
        return cadastrou, [c.click.call_count for c in caixas]
    end = "Quadra Inventada, nº 05, Bairro Centro, Brasília/DF, CEP 70040-010"
    assert rodar("TRF1", ["74063-010 Avenida X", "70040-010 Quadra Inventada"], end) == ([], [0, 1])  # a do CEP
    assert rodar("TRF1", ["74063-010 Avenida X"], end) == ([end], [0, 1])  # não tem: cadastra e usa o novo
    assert rodar("TRF1", ["74063-010 Avenida X"], "") == ([], [1])  # inicial sem endereço: o 1º, como antes
    assert rodar("TJMT", ["74063-010 Avenida X"], end) == ([], [0])  # TJMT: não mexe no que já está lá


def test_alerta_de_excluir_e_recusado():
    """O robô aceitava todo alerta do navegador, inclusive 'Deseja confirmar a exclusão deste documento anexo?'
    (18/12/2026, cadastro real no TRF1). Excluir nunca é com ele: recusa."""
    for msg, aceita in (("Deseja confirmar a exclusão deste documento anexo?", False), ("Deseja excluir o assunto?", False),
                        ("Remover a parte do processo?", False), ("O aplicativo PJeOffice não está disponível!", True)):
        dialogo = mock.Mock(message=msg)
        with mock.patch.object(robo, "alertas", []):
            robo.responder_alerta(dialogo)
        assert (dialogo.accept.called, dialogo.dismiss.called) == (aceita, not aceita), msg


def test_rascunho_com_mais_documentos_que_a_pasta_pausa():
    """Retomando o envio: o rascunho tem 10 e a pasta 9. Antes: IndexError (3 tentativas que recarregam a página)."""
    with mock.patch.object(robo, "documentos_no_rascunho", lambda d: 10):
        try:
            robo.documentos(None, "inicial.pdf", [f"DOC 0{i}.pdf" for i in range(1, 9)], refazendo=True)
            assert False, "devia pausar"
        except robo.Problema as e:
            assert "10" in str(e) and "9" in str(e)


if __name__ == "__main__":
    testes = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for t in testes:
        t()
        print("ok ", t.__name__)
    print(f"{len(testes)} testes passaram")
