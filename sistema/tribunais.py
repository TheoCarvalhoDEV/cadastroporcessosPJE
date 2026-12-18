"""Dados de cada tribunal em que o robô cadastra processos (TJMT e TRF1). Só dados: quem troca é robo.usar_tribunal()."""

_CAMINHOS = {"url_login": "/pje/login.seam", "url_novo": "/pje/Processo/cadastrar.seam?newInstance=true",
             "url_rascunho": "/pje/Processo/update.seam?idProcesso={}"}
_SSO = "https://sso.cloud.pje.jus.br"


def _tribunal(sigla, nome, base, **resto):
    # base: endereço do PJe (esquema + servidor); a sessão só vale se a página estiver nele
    return {"sigla": sigla, "nome": nome, "base": base, **{k: base + v for k, v in _CAMINHOS.items()},
            "origens": (base, _SSO), **resto}


TRIBUNAIS = {
    "TJMT": _tribunal("TJMT", "TJMT 1º grau", "https://pje.tjmt.jus.br", mapa="mapa_pje.json", certificado=False,
                      tipos_parte=None, varios_reus=False, juizo_digital=False, orgao_pelo_nome=False, orgaos_padrao={},
                      marcar_endereco=False, pesquisar_endereco=False, tipos_anexo=("Documento de Identificação", "Documento de comprovação")),
    "TRF1": _tribunal("TRF1", "TRF1 1º grau", "https://pje1g.trf1.jus.br", mapa="mapa_pje_trf1.json",
                      certificado=True, tipos_parte=("AUTOR", "REU"), varios_reus=True, juizo_digital=True,
                      orgao_pelo_nome=True, marcar_endereco=True,  # "Usar no processo" do endereço vem desmarcado
                      pesquisar_endereco=True,  # parte sem endereço: aba "Pesquisar endereço" pelo CEP
                      tipos_anexo=("Documento de Identificação", "Documento Comprobatório"),
                      orgaos_padrao={"INSS": "INSTITUTO NACIONAL DO SEGURO SOCIAL", "UNIÃO FEDERAL": "UNIÃO FEDERAL",
                                     "FAZENDA NACIONAL": "UNIAO FEDERAL (FAZENDA NACIONAL)",
                                     "CEF": "CAIXA ECONOMICA FEDERAL", "IBAMA": "IBAMA"}),
}

# o que o escritório personaliza e vale só para um tribunal (a Tarefa 2 guarda estas chaves por tribunal)
CHAVES_DO_TRIBUNAL = ("dicionario", "padrao", "padrao_sempre", "partes_conhecidas", "cnpj_sempre", "pasta_clientes",
                      "orgaos_publicos", "anexo_primeiro", "anexo_demais")
