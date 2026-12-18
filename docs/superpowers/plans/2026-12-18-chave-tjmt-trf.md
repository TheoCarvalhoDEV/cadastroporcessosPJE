# Chave TJMT | TRF1: plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou
> superpowers:executing-plans para executar este plano tarefa por tarefa. Os passos usam checkbox (`- [ ]`).

**Objetivo:** uma chave TJMT | TRF1 no topo do Autus (modo local) que faz a tela inteira trabalhar no tribunal
escolhido, e o robô cadastrar no PJe do TRF1 1º grau (vários réus, órgão público pelo nome, AUTOR/REU, Juízo 100%
digital, sempre com certificado).

**Arquitetura:** um arquivo novo, `sistema/tribunais.py`, guarda o que muda de um tribunal para o outro (endereços,
arquivo de listas, regras fixas). `robo.usar_tribunal(sigla)` troca os globais do robô, como `carregar_escritorio()`
já faz com as regras. As regras do TJMT continuam na raiz do `escritorio.json`. As do TRF1 ficam em
`"tribunais": {"TRF1": {...}}`. Os réus a partir do 2º são chaves numeradas (`entidade 2`, `cnpj 2`,
`pessoa passivo 2`), que cabem sem mudança no `correcoes.json` e na `origem`.

**Tecnologia:** Python 3.14, Flask, Playwright (Chrome do computador), HTML/JS sem framework (`sistema/web/index.html`).

**Desenho:** [docs/superpowers/specs/2026-12-18-chave-tjmt-trf-design.md](../specs/2026-12-18-chave-tjmt-trf-design.md).
Quem executa lê os dois documentos.

## Restrições globais

- **Repositório público:** nenhum nome, CPF ou inicial de cliente em código, teste ou documento. Os testes usam
  dados inventados (CPF 529.982.247-25, CNPJ 11.222.333/0001-81). O CNPJ 29.979.036/0442-70 é do INSS e é público.
- **TJMT intocado:** com a chave em TJMT, mesmos arquivos (`escritorio.json` raiz, `sistema/mapa_pje.json`), mesmas
  URLs e mesmos resultados. Todo teste que já existe continua passando sem mudar o que ele afirma.
- A chave só existe no modo local (`robo.SERVIDOR` falso). No servidor, tudo fica como hoje.
- Siglas: `"TJMT"` e `"TRF1"`. Nome na tela: `"TJMT 1º grau"` e `"TRF1 1º grau"`.
- Busca do INSS no PJe do TRF1: `"INSTITUTO NACIONAL DO SEGURO SOCIAL"` (com o "DO"; corrigido em 18/12/2026: sem o DO o PJe não acha).
- Juízo 100% digital: chave do campo `"juízo 100% digital"`, valores `"SIM"`/`"NÃO"`, padrão `"SIM"`, só no TRF1.
- Tipo da parte no TRF1: `"AUTOR"` (ativo) e `"REU"` (passivo), sem acento, como a lista do PJe.
- Testes: sem pytest. Dentro de `testes/`, rode `python test_novo_processo.py` e `python test_app_web.py`. Cada
  arquivo para na primeira falha. O `test_novo_processo.py` precisa de `google-cloud-secret-manager` (ver Tarefa 0).
- Mensagens na tela e nos erros em português simples, no tom das que já existem no código.
- Commits no formato `feat:`/`fix:`/`test:`/`docs:` em português, terminando com
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Foco da revisão

1. **Trocar a chave com o robô trabalhando ou pausado** (pausa aberta conta como trabalhando): o servidor recusa
   com 409 e nada muda. O teste fica na Tarefa 3.
2. **Salvar Ajustes com a chave em TRF1** não pode apagar nem mudar as regras do TJMT na raiz do `escritorio.json`,
   e o contrário também vale. O teste fica na Tarefa 3.
3. **Réu tirado na ficha** (correção `entidade 2` = `""`) não volta da inicial e não é vinculado no PJe. O teste
   fica na Tarefa 6.
4. **Chrome ainda logado no TJMT com a chave em TRF1:** `entrar()` não pode aproveitar a sessão do outro tribunal.
   O teste fica na Tarefa 1.
5. **Pasta de clientes:** a pasta do TRF1 igual à do TJMT é recusada ao salvar, e o TRF1 sem pasta mostra a lista
   vazia com um aviso, nunca a pasta do TJMT. O teste fica na Tarefa 3.

---

### Task 0 (Tarefa 0): Preparação

- [ ] **Passo 1: Ramo e cópia de trabalho.** O ramo atual (`correcao-lista-e-cnpj-do-reu`) tem 9 commits que o
  `main` não tem, inclusive o login com certificado, de que o TRF1 depende. Ele também tem mudanças não salvas,
  que **não** podem ser tocadas. Crie uma cópia separada a partir do commit atual (use
  superpowers:using-git-worktrees):
  `git worktree add ../Autus-trf1 -b trf1-chave 6cf7742`
- [ ] **Passo 2: Python dos testes.** Em `C:\Users\assis\AppData\Local\Temp\claude\s\809858566976\scratchpad`, rode
  `python -m venv --system-site-packages venv` e depois
  `venv\Scripts\python -m pip install google-cloud-secret-manager`. Use esse Python em todos os testes.
- [ ] **Passo 3: Ponto de partida.** Dentro de `../Autus-trf1/testes`, rode os dois arquivos de teste. Esperado:
  `N testes passaram` nos dois. Anote os dois N.
- [ ] **Passo 4: Commit do desenho e do plano.** Copie da cópia principal
  `docs/superpowers/specs/2026-12-18-chave-tjmt-trf-design.md` e este plano para a cópia nova. Faça o commit
  `docs: desenho e plano da chave TJMT | TRF1`.

---

### Task 1 (Tarefa 1): O robô sabe em que tribunal está

**Arquivos:**
- Criar: `sistema/tribunais.py`
- Modificar: `sistema/novo_processo.py` (URLs nas linhas 40-45, `ARQUIVO_MAPA` na 69, `abrir_navegador` na 852, `entrar` na 1140, `anotar` na 1280)
- Modificar: `sistema/mapear_pje.py` (`ARQUIVO`, linhas 16, 21, 22 e 29: passar a ler `robo.ARQUIVO_MAPA` na hora)
- Teste: `testes/test_novo_processo.py`

**Interfaces:**
- Produz `tribunais.TRIBUNAIS: dict[str, dict]` com as chaves `sigla`, `nome`, `url_login`, `url_novo`, `url_rascunho`
  (com `{}` para o idProcesso), `origens` (tupla), `mapa` (nome do arquivo em `sistema/`), `certificado` (bool),
  `tipos_parte` (`None` ou `("AUTOR", "REU")`), `varios_reus` (bool), `juizo_digital` (bool) e `orgaos_padrao`
  (`dict[str, str]`).
  - TJMT: os valores de hoje, `mapa="mapa_pje.json"`, `certificado=False`, `tipos_parte=None`, `varios_reus=False`,
    `juizo_digital=False`, `orgaos_padrao={}`.
  - TRF1: base `https://pje1g.trf1.jus.br`, os mesmos caminhos `/pje/...` do TJMT, origens
    `("https://pje1g.trf1.jus.br", "https://sso.cloud.pje.jus.br")`, `mapa="mapa_pje_trf1.json"`,
    `certificado=True`, `tipos_parte=("AUTOR", "REU")`, `varios_reus=True`, `juizo_digital=True` e
    `orgaos_padrao={"INSS": "INSTITUTO NACIONAL SEGURO SOCIAL", "UNIÃO FEDERAL": "UNIÃO FEDERAL", "FAZENDA NACIONAL": "FAZENDA NACIONAL", "CEF": "CAIXA ECONÔMICA FEDERAL", "IBAMA": "IBAMA"}`.
    A Tarefa 4 confere o endereço e os nomes de busca.
- Produz `tribunais.CHAVES_DO_TRIBUNAL = ("dicionario", "padrao", "padrao_sempre", "partes_conhecidas", "cnpj_sempre", "pasta_clientes", "orgaos_publicos")`.
- Produz `robo.TRIBUNAL: dict` (começa no TJMT) e `robo.usar_tribunal(sigla: str) -> dict`. Ela troca
  `TRIBUNAL`, `URL_LOGIN`, `URL_NOVO_PROCESSO`, `URL_RASCUNHO` e `ARQUIVO_MAPA`, chama `mapa_pje.cache_clear()` e
  `carregar_escritorio()`, e devolve o que `carregar_escritorio()` devolver. Sigla desconhecida: `ValueError`.

- [ ] **Passo 1: Testes que falham**

```python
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

def test_historico_anota_o_tribunal():
    robo.anotar("teste", cliente="x")
    with open(robo.ARQUIVO_HISTORICO, encoding="utf-8") as f:
        assert json.loads(f.readlines()[-1])["tribunal"] == "TJMT"
```

- [ ] **Passo 2:** Rode `python test_novo_processo.py`. Esperado: falha com `AttributeError: ... 'usar_tribunal'`.
- [ ] **Passo 3: Implementação.**
  - `tribunais.py` conforme as Interfaces.
  - `usar_tribunal` em `novo_processo.py`.
  - `entrar()`: só confia na sessão quando `d.url.startswith(<base do TRIBUNAL>)`. Fora disso, não chama
    `sair_do_pje` e faz o login. Usa o certificado quando `LOGIN_CERTIFICADO or TRIBUNAL["certificado"]`.
  - `abrir_navegador()`: dá a permissão do PJeOffice às origens de **todos** os tribunais.
  - `anotar()`: acrescenta `tribunal=TRIBUNAL["sigla"]`.
  - `mapear_pje.py`: troque o `ARQUIVO` fixo por `robo.ARQUIVO_MAPA` lido em cada uso.
- [ ] **Passo 4:** Rode os dois arquivos de teste. Esperado: todos passam (N + 3 e N).
- [ ] **Passo 5: Commit** `feat: robô sabe em que tribunal está (TJMT ou TRF1)`.

---

### Task 2 (Tarefa 2): Regras do escritório por tribunal

**Arquivos:** modificar `sistema/novo_processo.py` (`carregar_escritorio`, linhas 109-133; `identificar_pessoa`,
linha 626). Teste em `testes/test_novo_processo.py`.

**Interfaces:**
- Consome `usar_tribunal` e `CHAVES_DO_TRIBUNAL` (Tarefa 1).
- Produz `robo.ORGAOS_PUBLICOS: dict[str, str]` (nome na inicial → nome que o robô digita na busca).
- Produz `robo.orgao_publico(nome: str) -> str | None`, que devolve o nome de busca ou `None`. O nome bate quando a
  chave aparece como palavra inteira em `parecido(nome)` ou quando `parecido(busca)` está contido em
  `parecido(nome)`. Exemplo: `"INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]"` → `"INSTITUTO NACIONAL SEGURO SOCIAL"`.
  Fora do TRF1 (com `ORGAOS_PUBLICOS` vazio), sempre `None`.

- [ ] **Passo 1: Testes que falham**

```python
def test_regras_do_trf1_separadas_das_do_tjmt():
    tmp = tempfile.mkdtemp()
    arq = os.path.join(tmp, "escritorio.json")
    with open(arq, "w", encoding="utf-8") as f:
        json.dump({"padrao": {"jurisdição": "CUIABÁ CÍVEL"}, "partes_conhecidas": {"ESTADO DE MATO GROSSO": "03507415000144"},
                   "tribunais": {"TRF1": {"padrao": {"matéria": "DIREITO PREVIDENCIÁRIO"}}}}, f)
    with mock.patch.object(robo, "ARQUIVO_ESCRITORIO", arq):
        try:
            robo.usar_tribunal("TRF1")
            assert robo.PADRAO == {"matéria": "DIREITO PREVIDENCIÁRIO"} and robo.CNPJ_CONHECIDO == {} and robo.DICIONARIO == []
            assert robo.ORGAOS_PUBLICOS["INSS"] == "INSTITUTO NACIONAL SEGURO SOCIAL"  # vem pronto
            assert robo.orgao_publico("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]") == "INSTITUTO NACIONAL SEGURO SOCIAL"
            assert robo.orgao_publico("ASSOCIAÇÃO EXEMPLO [AEA]") is None
            assert robo.identificar_pessoa("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]", "29979036044270") == "ÓRGÃO PÚBLICO"
            robo.usar_tribunal("TJMT")
            assert robo.PADRAO == {"jurisdição": "CUIABÁ CÍVEL"} and "ESTADO DE MATO GROSSO" in robo.CNPJ_CONHECIDO
            assert robo.orgao_publico("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]") is None
        finally:
            robo.usar_tribunal("TJMT")
```

- [ ] **Passo 2:** Rode. Esperado: falha (o padrão do TJMT vaza para o TRF1, ou `ORGAOS_PUBLICOS` não existe).
- [ ] **Passo 3: Implementação.**
  - `carregar_escritorio()` lê as regras de `e` no TJMT e de `e.get("tribunais", {}).get(sigla, {})` nos outros.
  - Fora do TJMT, a regra que falta volta ao **vazio** (`[]`, `{}`, `set()`), e não ao global anterior.
  - Identidade, pausa, anexos, raça, assinar e certificado continuam vindo da raiz.
  - `ORGAOS_PUBLICOS` vem de `regras.get("orgaos_publicos", TRIBUNAL["orgaos_padrao"])`.
  - `identificar_pessoa()` devolve `"ÓRGÃO PÚBLICO"` quando `orgao_publico(nome)` acha um nome de busca.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam.
- [ ] **Passo 5: Commit** `feat: regras do escritório separadas por tribunal`.

---

### Task 3 (Tarefa 3): A chave na API

**Arquivos:** modificar `sistema/app_web.py`: início (linha 52), `raiz` (74), `ler_pendentes_ia` (144),
`ver_escritorio` (346), `salvar_escritorio` (360), `ver_mapa` (422), `clientes` (451) e relatório e histórico
(815-880). Teste em `testes/test_app_web.py`.

**Interfaces:**
- Consome `usar_tribunal`, `TRIBUNAL`, `CHAVES_DO_TRIBUNAL` e `ORGAOS_PUBLICOS`.
- Produz `POST /api/tribunal` com corpo `{"sigla": "TRF1"}`. Respostas:
  - 403 no servidor;
  - 409 com `estado["tarefa"]` ou `estado["pausa"]`;
  - 400 para sigla desconhecida;
  - 200 `{"ok": true, "tribunal": "TRF1"}` no caso normal: grava `"tribunal"` na raiz do `escritorio.json`, chama
    `usar_tribunal`, atualiza o global `escritorio` e limpa `estado["resultados"]`.
- `GET /api/escritorio` ganha `tribunal` (sigla), `tribunal_nome`, `tribunais` (`[{"sigla", "nome"}]`) e
  `orgaos_publicos`. As regras e `pasta_clientes` passam a ser as do tribunal atual.
- `GET /api/clientes` com o TRF1 sem pasta devolve
  `{"clientes": [], "raiz": "", "aviso": "Escolha em Ajustes a pasta de clientes do TRF1."}`.

- [ ] **Passo 1: Testes que falham.** Siga o modelo do `test_modo_servidor` (linhas 291-312): `GLOBAIS`
  restaurados no `finally`, `ARQUIVO_ESCRITORIO` num `tempfile.mkdtemp()` e `app_web.escritorio` recarregado.
  Acrescente `"TRIBUNAL", "URL_LOGIN", "URL_NOVO_PROCESSO", "URL_RASCUNHO", "ARQUIVO_MAPA", "ORGAOS_PUBLICOS"` à
  tupla `GLOBAIS`. Os testes:
  - `test_chave_troca_o_tribunal_e_lembra`: o POST com `TRF1` dá 200, `GET /api/escritorio` traz
    `tribunal == "TRF1"` e `tribunal_nome == "TRF1 1º grau"`, e o arquivo guarda `"tribunal": "TRF1"`.
  - `test_chave_recusa_com_robo_trabalhando_ou_pausado`: com `estado["tarefa"] = "cadastrar"`, o POST dá 409 e
    `robo.TRIBUNAL["sigla"]` continua `"TJMT"`. Com `estado["pausa"] = {...}`, também 409.
  - `test_chave_nao_existe_no_servidor`: com `SERVIDOR=True`, o POST dá 403.
  - `test_salvar_ajustes_no_trf1_nao_mexe_nas_regras_do_tjmt`: grave na raiz o padrão
    `{"jurisdição": "CUIABÁ CÍVEL"}`. Troque para TRF1 e salve `padrao = {"matéria": "X"}`. Depois:
    - a raiz continua com `{"jurisdição": "CUIABÁ CÍVEL"}`;
    - `tribunais.TRF1.padrao == {"matéria": "X"}`;
    - de volta ao TJMT, `GET /api/escritorio` traz `padrao == {"jurisdição": "CUIABÁ CÍVEL"}`.
  - `test_pasta_do_trf1`:
    - sem pasta, `GET /api/clientes` traz `clientes == []` e `aviso` com "TRF1";
    - salvar `pasta_clientes` igual à do TJMT dá 400 com "outra pasta";
    - uma pasta diferente dá 200, e `raiz()` passa a ser ela.
  - `test_relatorio_conta_so_o_tribunal_da_chave`: um histórico com uma linha `cadastro` sem `tribunal` (antiga) e
    uma com `"tribunal": "TRF1"`. O relatório no TJMT conta 1 e no TRF1 conta 1.
  - `test_ia_nao_le_pastas_do_trf1`: com `robo.IA=True` e a chave em TRF1, `ler_pendentes_ia()` não chama
    `robo.ler_com_ia` (troque-o por um gravador).
- [ ] **Passo 2:** Rode `python test_app_web.py`. Esperado: falha 404 em `/api/tribunal`.
- [ ] **Passo 3: Implementação.**
  - **Início:** fora do servidor, `escritorio = robo.usar_tribunal(<"tribunal" do arquivo ou "TJMT">)`, logo depois
    do `carregar_escritorio()`.
  - **Salvar fora do TJMT:**
    1. Mova as `CHAVES_DO_TRIBUNAL` do corpo para `tribunais[sigla]`.
    2. Copie da gravação anterior as mesmas chaves da raiz, para a raiz não mudar.
    3. Recuse `pasta_clientes` igual à do TJMT: "Use outra pasta para os clientes do TRF1: essa é a do TJMT."
  - **Mapa:** `ver_mapa` serve `robo.ARQUIVO_MAPA` (o cache passa a guardar também o caminho).
  - **Relatório:** `ler_historico` ou `relatorio` filtram por `linha.get("tribunal", "TJMT") == robo.TRIBUNAL["sigla"]`
    (só fora do servidor). A aba Erros do administrador não muda.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam.
- [ ] **Passo 5: Commit** `feat: chave TJMT | TRF1 na API (Ajustes, pasta, relatório e mapa por tribunal)`.

---

### Task 4 (Tarefa 4): Ler as telas do TRF1 (com alguém do escritório no computador)

Esta tarefa não pode ser delegada: o certificado e o PJeOffice só estão no computador do escritório, e o
PJeOffice pode pedir a senha do certificado. Quem conduz é a sessão principal, com o usuário avisado antes.

**Arquivos:**
- Criar: `docs/superpowers/specs/2026-12-18-telas-trf1.md` (anotações, sem dados de cliente).
- Criar: `sistema/mapa_pje_trf1.json` (gerado pela leitura das listas).
- Fotos e HTML ficam fora do repositório, em `dados_do_escritorio/telas_trf1/`.

- [ ] **Passo 1:** Confirme em `http://127.0.0.1:8766/api/estado` que `tarefa` está vazia e peça ao usuário para
  fechar o Autus (o perfil do Chrome só abre em um processo por vez).
- [ ] **Passo 2: Roteiro avulso, só leitura, no scratchpad.** Ele importa o `novo_processo` da cópia `Autus-trf1`
  com `ROBO_DADOS` apontando para `Autus/dados_do_escritorio`, chama `robo.usar_tribunal("TRF1")` e depois
  `robo.navegador()` (que faz o login). Depois `d.goto(robo.URL_NOVO_PROCESSO)`, e salva `d.content()` e
  `d.screenshot()` do login e da tela Novo processo. **Não clica em Incluir.**
- [ ] **Passo 3: Anote em `telas-trf1.md`:**
  - o endereço real e se o botão do certificado é `#kc-pje-office`;
  - os ids das listas Matéria, Jurisdição, Competência e Classe (iguais aos do `mapear_pje.py`?);
  - onde fica "Deseja solicitar juízo 100% digital?" (aba e id dos dois botões).
- [ ] **Passo 4: Se o Juízo 100% digital e o "Associar parte" não aparecem sem rascunho,** peça ao usuário o
  número de um rascunho do TRF1 criado à mão (só rascunho). Abra com `robo.abrir_rascunho` e anote:
  - os ids da busca de órgão público pelo Nome (campo, botão PESQUISAR, linhas do resultado, botão de inserir);
  - como a grade do polo passivo mostra o INSS;
  - o texto de sucesso da assinatura, se a tela aparecer.
  Teste a busca com "INSTITUTO NACIONAL SEGURO SOCIAL" e anote quantos resultados ela traz. Confira também os
  nomes de busca de União Federal, Fazenda Nacional, CEF e IBAMA, e corrija `orgaos_padrao` se preciso.
- [ ] **Passo 5: Ler as listas.** Com o Autus aberto na chave TRF1, use Ajustes > "Ler do PJe" (cerca de 40 min).
  Esperado: `sistema/mapa_pje_trf1.json` com matérias. Anote 3 nomes de jurisdição (por exemplo, a de Cáceres).
- [ ] **Passo 6:** Se o endereço ou os caminhos forem outros, corrija `tribunais.py` e rode os testes. **Commit**
  `docs: telas do PJe do TRF1 e listas lidas`.

---

### Task 5 (Tarefa 5): Leitura da inicial no TRF1

**Arquivos:** modificar `sistema/novo_processo.py` (`escolher_jurisdicao`, linha 428; `identificar`, linha 462).
Teste em `testes/test_novo_processo.py`.

**Interfaces:**
- Consome `TRIBUNAL`, `orgao_publico` e `identificar_pessoa`.
- Produz `robo.reus_da_inicial(trecho: str) -> list[tuple[str, str | None]]`: `(nome, documento formatado ou None)`
  de cada réu.
  - O trecho começa no nome do 1º réu (logo depois de "em desfavor de") e termina em "o que faz pelos motivos",
    "pelos motivos de fato" ou depois de 3000 caracteres.
  - Os réus são separados por `,\s+e\s+` seguido de duas maiúsculas.
  - O nome vai até a primeira vírgula. O documento é o `[CNPJ] sob o nº`, ou senão o `[CPF] sob o nº`, do próprio
    pedaço, ou `primeiro_documento` do pedaço (14 e depois 11).
- No TRF1, `identificar()` acrescenta aos dados:
  - réu 1 em `entidade`/`cnpj`, tirado do próprio pedaço;
  - réus seguintes em `entidade N`/`cnpj N`;
  - `pessoa passivo N` por `identificar_pessoa`;
  - órgão público com `cnpj`/`cnpj N` = `None` e motivo "órgão público do TRF1: o robô pesquisa pelo nome '<busca>'";
  - `tipo ativo`/`tipo passivo` = `AUTOR`/`REU`, com motivo "no TRF1 é sempre AUTOR e REU";
  - `juízo 100% digital` = `"SIM"`.
  Fora do TRF1, a saída de `identificar()` não muda em nada.

- [ ] **Passo 1: Testes que falham** (dados inventados, mesma estrutura da inicial de exemplo)

```python
TEXTO_TRF1 = ("EXCELENTÍSSIMA SENHORA DOUTORA JUÍZA FEDERAL DO JUIZADO ESPECIAL CÍVEL DA SUBSEÇÃO JUDICIÁRIA FEDERAL "
              "DE CÁCERES ESTADO DE MATO GROSSO FULANA DE TAL SOUZA, brasileira, ... inscrita no Cadastro Pessoas Físicas "
              "[CPF] sob o nº 529.982.247-25, residente e domiciliada na Rua Um, n° 1, Bairro Centro, Cáceres/Mato Grosso, "
              "Código Endereçamento Postal [CEP]: 78200-000, ... propor AÇÃO DECLARATÓRIA INEXISTÊNCIA DE DÉBITO em desfavor "
              "de ASSOCIAÇÃO EXEMPLO DE APOSENTADOS [AEA], pessoa jurídica de direito privado, inscrita no Cadastro Nacional "
              "Pessoas Jurídicas [CNPJ] sob o nº 11.222.333/0001-81, com endereço na Rua Dois, e INSTITUTO NACIONAL DO "
              "SEGURO SOCIAL [INSS], Autarquia Federal, inscrita no Cadastro Nacional Pessoas Jurídicas [CNPJ] sob o n° "
              "29979.036.0442-70, com endereço na Avenida Três, o que faz pelos motivos ... a Requerente ... justiça "
              "gratuita ... Do Valor da Causa Dá-se ... o valor de R$ 8.000,00 [Oito mil reais]")
MAPA_TRF1 = {"DIREITO DO CONSUMIDOR": {"jurisdicoes": {"CÁCERES": ["JEF"], "CUIABÁ": ["JEF"]},
                                       "classes": {"JEF": ["PROCEDIMENTO DO JUIZADO ESPECIAL CÍVEL (436)"]}}}

def test_inicial_do_trf1_com_dois_reus():
    try:
        robo.usar_tribunal("TRF1")
        with mock.patch.object(robo, "mapa_pje", lambda: MAPA_TRF1):
            d, motivos = robo.identificar(TEXTO_TRF1, "X.pdf")
        assert d["nome completo"] == "FULANA DE TAL SOUZA" and d["cpf"] == "529.982.247-25"
        assert d["jurisdição"] == "CÁCERES" and d["valor da causa"] == "8.000,00"
        assert (d["entidade"], d["cnpj"]) == ("ASSOCIAÇÃO EXEMPLO DE APOSENTADOS [AEA]", "11.222.333/0001-81")
        assert d["entidade 2"] == "INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]" and d["cnpj 2"] is None
        assert d["pessoa passivo 2"] == "ÓRGÃO PÚBLICO" and "INSTITUTO NACIONAL SEGURO SOCIAL" in motivos["cnpj 2"]
        assert (d["tipo ativo"], d["tipo passivo"], d["juízo 100% digital"]) == ("AUTOR", "REU", "SIM")
    finally:
        robo.usar_tribunal("TJMT")

def test_inicial_do_trf1_com_tres_reus():
    tres = TEXTO_TRF1.replace(", o que faz", ", e UNIÃO FEDERAL, pessoa jurídica de direito público, o que faz")
    try:
        robo.usar_tribunal("TRF1")
        d, _ = robo.identificar(tres, "X.pdf")
        assert d["entidade 3"] == "UNIÃO FEDERAL" and d["pessoa passivo 3"] == "ÓRGÃO PÚBLICO"
    finally:
        robo.usar_tribunal("TJMT")

def test_tjmt_continua_com_um_reu():
    d, _ = robo.identificar(TEXTO_TRF1, "X.pdf")  # chave em TJMT
    assert "entidade 2" not in d and "juízo 100% digital" not in d and d["tipo ativo"] != "AUTOR"
```

- [ ] **Passo 2:** Rode. Esperado: falha em `d["entidade 2"]` (KeyError) ou na jurisdição.
- [ ] **Passo 3: Implementação.**
  - `reus_da_inicial`, como nas Interfaces.
  - `escolher_jurisdicao` procura a cidade também depois de `SUBSECAOJUDICIARIAFEDERALDE` e
    `SUBSECAOJUDICIARIADE` (texto já sem espaço e sem acento), além do `COMARCADE` de hoje.
  - Os acréscimos do TRF1 em `identificar()` ficam num bloco `if TRIBUNAL["varios_reus"]:`.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam.
- [ ] **Passo 5: Commit** `feat: lê vários réus, AUTOR/REU e Juízo 100% digital nas iniciais do TRF1`.

---

### Task 6 (Tarefa 6): Vários réus na preparação do cliente

**Arquivos:** modificar `sistema/novo_processo.py`: `completar_com_inicial` (637), `erro_no_valor` (736),
`valores_para_corrigir` (782) e `preparar` (794). Teste em `testes/test_novo_processo.py`.

**Interfaces:**
- Produz `robo.chaves_do_reu(n: int) -> tuple[str, str, str]`. Para `n == 1`:
  `("pessoa passivo", "entidade", "cnpj")`. Para os outros: `(f"pessoa passivo {n}", f"entidade {n}", f"cnpj {n}")`.
- Produz `robo.numeros_dos_reus(dados: dict) -> list[int]`: `[1]` mais os `n >= 2` com `dados.get(f"entidade {n}")`
  preenchido, em ordem.
- Produz `robo.pessoas_do_processo(dados: dict) -> list[tuple[str, str, str]]`: `(c_pessoa, c_nome, c_doc)` do polo
  ativo e de cada réu de `numeros_dos_reus`. Substitui o `for ... in POLOS.values()` nas três funções.
- `erro_no_valor` aceita `cnpj N` como `cnpj` e `juízo 100% digital` só com `SIM`/`NÃO`.
- `preparar`, no TRF1:
  - `tipo ativo`/`tipo passivo` = `AUTOR`/`REU`, a não ser que haja correção na ficha (origem `"regra"`);
  - um réu que é órgão público (`orgao_publico(nome)`) não precisa de CNPJ.

- [ ] **Passo 1: Testes que falham.** Siga `pasta_de_cliente()` e troque `dados_da_inicial` com
  `mock.patch.object(robo, "dados_da_inicial", lambda c: {...})`. Os testes:
  - `test_preparar_trf1_com_dois_reus`: com a inicial trazendo `entidade` (AEA, CNPJ 11.222.333/0001-81),
    `entidade 2` INSS sem CNPJ e o .docx com `tipo ativo` = `REQUERENTE`:
    - `dados["tipo ativo"] == "AUTOR"`;
    - `numeros_dos_reus(dados) == [1, 2]`;
    - `dados["pessoa passivo 2"] == "ÓRGÃO PÚBLICO"`;
    - `preparar` não para.
  - `test_correcao_vale_mais_que_autor_reu`: a correção `{"tipo ativo": "LITISCONSORTE"}` resulta em
    `dados["tipo ativo"] == "LITISCONSORTE"`.
  - `test_reu_tirado_na_ficha_nao_volta`: a correção `{"entidade 2": ""}` resulta em
    `numeros_dos_reus(dados) == [1]`, mesmo com a inicial trazendo o INSS.
  - `test_reu_acrescentado_na_ficha`: as correções `{"entidade 3": "EMPRESA X", "cnpj 3": "11.222.333/0001-81"}`
    resultam em `[1, 2, 3]` e `pessoa passivo 3 == "JURÍDICA"`. Com `"cnpj 3": "123"`, `preparar` para com
    "CNPJ" na mensagem.
  - `test_erro_no_valor_reus_e_juizo_digital`: `erro_no_valor("cnpj 2", "11.222.333/0001-80")` contém "inválido";
    `erro_no_valor("juízo 100% digital", "TALVEZ")` não é vazio; `"SIM"` dá `""`.
- [ ] **Passo 2:** Rode. Esperado: falha `AttributeError: ... 'numeros_dos_reus'`.
- [ ] **Passo 3:** Implemente como nas Interfaces.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam, inclusive os testes de hoje do TJMT.
- [ ] **Passo 5: Commit** `feat: cliente com vários réus (TRF1), AUTOR/REU e órgão público sem CNPJ`.

---

### Task 7 (Tarefa 7): Vincular no PJe do TRF1

**Arquivos:** modificar `sistema/novo_processo.py`: `parte` (1527), `ETAPAS` (2028) e mais uma função perto de
`pessoa_juridica` (1605). O Juízo 100% digital fica onde a Tarefa 4 achou: `caracteristicas` (1719) ou
`dados_iniciais` (1427). Teste em `testes/test_novo_processo.py`.

**Interfaces:**
- Consome `chaves_do_reu`, `numeros_dos_reus` e `orgao_publico`, além dos ids anotados em `telas-trf1.md`.
- `parte(d, dados, polo, n=1)`: no polo `"P"`, usa `chaves_do_reu(n)`. O polo `"A"` não muda.
- Produz `robo.partes_passivas(d, dados) -> None`, que chama `parte(d, dados, "P", n)` para cada
  `numeros_dos_reus(dados)`. A etapa "Partes - polo passivo" passa a chamá-la.
- Produz `robo.orgao_publico_pelo_nome(d, busca: str, grid: str) -> None`. Ela:
  1. digita `busca` no campo Nome e clica em PESQUISAR;
  2. com exatamente 1 resultado, clica nele e vincula;
  3. com nenhum ou mais de um, levanta `Problema` com os nomes do resultado (até 10) e a instrução "Escolha o
     certo, clique em Inserir e depois em Continuar".
  Os seletores ficam em constantes `SEL_ORGAO_NOME`, `SEL_ORGAO_PESQUISAR`, `SEL_ORGAO_RESULTADO` e
  `SEL_ORGAO_INSERIR`, com os valores da Tarefa 4.
- No TRF1, `parte()` com `"ÓRGÃO PÚBLICO"` usa `orgao_publico_pelo_nome`. No TJMT, continua indo pelo CNPJ.
  `ja_vinculado` procura pela busca do órgão (palavras de `parecido`).
- Produz `robo.juizo_digital(d, dados) -> None`: marca Sim ou Não conforme `dados["juízo 100% digital"]`. Só roda no
  TRF1.

- [ ] **Passo 1: Testes que falham.** Use `rodar_parte` (linha 471) como modelo e acrescente `n` e `dados`. Os testes:
  - `test_parte_passiva_vincula_cada_reu`: `partes_passivas` com 2 réus chama `parte` com `n=1` e com `n=2`.
  - `test_orgao_publico_no_trf1_pelo_nome`: no TRF1, réu 2 INSS órgão público. As ações gravadas têm
    `("digitar"/"fill", SEL_ORGAO_NOME, "INSTITUTO NACIONAL SEGURO SOCIAL")` e o clique em `SEL_ORGAO_PESQUISAR`,
    e nenhuma digitação de CNPJ.
  - `test_orgao_com_varios_resultados_pausa`: um resultado falso com 2 linhas levanta `Problema` com os dois nomes.
  - `test_orgao_publico_no_tjmt_continua_pelo_cnpj`: o `test_parte_orgao_publico_pelo_cnpj` de hoje continua
    passando sem mudança.
  - `test_juizo_digital_marca_sim_e_nao`: com `"SIM"` clica no seletor de Sim, com `"NÃO"` no de Não, e no TJMT não
    clica em nada.
- [ ] **Passo 2:** Rode. Esperado: falha `AttributeError: ... 'partes_passivas'`.
- [ ] **Passo 3:** Implemente com os seletores de `telas-trf1.md`.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam.
- [ ] **Passo 5: Commit** `feat: vincula vários réus e órgão público pelo nome no PJe do TRF1`.

---

### Task 8 (Tarefa 8): Ficha na API com vários réus e Juízo 100% digital

**Arquivos:** modificar `sistema/app_web.py`: `CAMPOS` (30), `campos_para_corrigir` (473) e `corrigir` (533).
Teste em `testes/test_app_web.py`.

**Interfaces:**
- Produz `app_web.campos_da_ficha(valores: dict) -> list[tuple[str, str]]`, que devolve `CAMPOS` mais:
  - `("juízo 100% digital", "Juízo 100% digital")` quando `TRIBUNAL["juizo_digital"]`;
  - `(f"entidade {n}", f"Réu {n}: nome")`, `(f"cnpj {n}", f"Réu {n}: CPF/CNPJ")` e
    `(f"pessoa passivo {n}", f"Réu {n}: tipo de pessoa")` para cada `n >= 2` que aparece em `valores`.
  `campos_para_corrigir` passa a usar essa lista.
- `/corrigir` confere cada réu com `erro_documento`, pulando o órgão público do TRF1. Um réu `n >= 2` com nome
  vazio é aceito: quer dizer que foi tirado.

- [ ] **Passo 1: Testes que falham.**
  - `test_ficha_trf1_mostra_reu_2_e_juizo_digital`: chave em TRF1, uma pasta com
    `valores_para_corrigir` trocado para trazer `entidade 2`. `GET /api/clientes/<nome>` traz nos `campos` as
    chaves `"entidade 2"` e `"juízo 100% digital"`. Na chave TJMT, nenhuma das duas.
  - `test_corrigir_reu_2_confere_o_cnpj`: o POST com `"cnpj 2": "11.222.333/0001-80"` e `pessoa passivo 2` =
    `JURÍDICA` dá 400 com "inválido". Com `"entidade 2": ""`, dá 200.
- [ ] **Passo 2:** Rode. Esperado: falha nas chaves ausentes.
- [ ] **Passo 3:** Implemente.
- [ ] **Passo 4:** Rode os dois arquivos. Esperado: todos passam.
- [ ] **Passo 5: Commit** `feat: ficha com vários réus e Juízo 100% digital (TRF1)`.

---

### Task 9 (Tarefa 9): A tela

**Arquivo:** modificar `sistema/web/index.html`. Os números de linha abaixo são do mapeamento de 18/12/2026.

**Interfaces:** consome `GET /api/escritorio` (`tribunal`, `tribunal_nome`, `tribunais`, `orgaos_publicos`),
`POST /api/tribunal` e os `campos` da Tarefa 8.

- [ ] **Passo 1: Chave no topo.**
  - Um `div.seg#tribunal` (`role="group"`, `aria-label="Tribunal"`) depois da `.vsep` do topbar (723-748). Monte-o
    em `aplicarServidor()` (3003), escondido quando `cfg.servidor`, com um botão por `cfg.tribunais` e
    `aria-pressed` no atual.
  - Com `est.tarefa` ou `est.pausa`, os botões ficam `disabled` e o `title` diz "Espere o robô terminar para trocar
    de tribunal". Atualize isso em `atualizarEstado()` (2313).
  - O clique faz o POST `/api/tribunal`. Com sucesso, `location.reload()`; com erro, `avisar(msg)`.
- [ ] **Passo 2: Nome do tribunal.** Troque `"TJMT 1º grau"` por `cfg.tribunal_nome` nas linhas 1554, 1877 e 2246.
- [ ] **Passo 3: Ficha.**
  - Em `desenharFicha` (1489), depois do bloco "Polo passivo" de `BLOCOS` (1405-1410), acrescente um bloco
    `"Réu N"` (nome, CPF/CNPJ, tipo de pessoa) para cada `entidade N` presente em `ficha.campos`.
  - Inclua essas chaves em `CHAVES_FICHA`, para o `salvarCampo` (1718) enviar.
  - No TRF1, o bloco de características ganha "Juízo 100% digital" (pílulas SIM/NÃO).
  - O botão "Acrescentar réu" abre o editor do nome em `entidade <maior N + 1>`. O "Tirar este réu" salva
    `entidade N` = `""` (com confirmação).
  - `desenharResumo` (1587) mostra "Réu" com o 1º nome e "+ N" quando houver mais.
- [ ] **Passo 4: Ajustes no TRF1.**
  - `cfgAvancado` (2421) ganha o `grupoDeRegras("Órgãos públicos", ...)` (só quando `cfg.tribunal === "TRF1"`),
    com linhas "nome na inicial → nome que o robô pesquisa" salvas em `orgaos_publicos`, no mesmo formato de
    `partes_conhecidas`.
  - `cartaoAcesso` (2370) no TRF1 troca os campos de CPF/senha/código pelo texto "No TRF1 o robô entra com o
    certificado digital (PJeOffice deste computador)."
  - `salvarConfig` (3460) envia `orgaos_publicos`.
  - A lista de clientes mostra `aviso` quando vier.
- [ ] **Passo 5: Conferir no navegador.**
  1. Rode o Autus da cópia `Autus-trf1` com `ROBO_DADOS` numa cópia descartável de `dados_do_escritorio` no
     scratchpad, para nunca gravar no escritório de verdade.
  2. Abra `http://127.0.0.1:8766`, troque para TRF1 e confira:
     - a chave marcada;
     - a lista com o aviso da pasta;
     - Ajustes com "Órgãos públicos" e o INSS já preenchido;
     - o login com o texto do certificado.
  3. Troque de volta para TJMT e confira que Ajustes mostra as regras de antes.
  4. Tire uma foto de cada tela.
- [ ] **Passo 6: Commit** `feat: chave TJMT | TRF1 na tela, réus a mais na ficha e Ajustes do TRF1`.

---

### Task 10 (Tarefa 10): Aceite (com o escritório)

- [ ] **Passo 1: Testes.** Rode os quatro arquivos de teste (`test_novo_processo`, `test_app_web`,
  `test_porteiro`, `test_servidor`). Esperado: todos passam.
- [ ] **Passo 2: Revisão do ramo inteiro.** Use superpowers:requesting-code-review ou o agente `ecc:python-reviewer`
  sobre `git diff 6cf7742...trf1-chave` e corrija o que for CRITICAL ou HIGH.
- [ ] **Passo 3: TJMT sem mudança.** Com a chave em TJMT, leia 3 pastas reais de `C:\Users\assis\Desktop\CADASTRO`,
  só lendo. Esperado: as fichas iguais às do ramo de partida (compare `GET /api/clientes/<nome>` antes e depois).
- [ ] **Passo 4: Inicial de exemplo.** Com o usuário, ponha a inicial de exemplo numa pasta de clientes do TRF1 e
  confira a ficha contra o item "Como saber que deu certo" do desenho.
- [ ] **Passo 5: Cadastro real.** Com o usuário acompanhando: um cadastro no TRF1 até o rascunho. Toda pausa nova
  vira uma correção com teste antes de seguir.
- [ ] **Passo 6: Documentação.** Em `docs/ESTADO-DO-PROJETO.md`, a seção 1 passa a dizer "TJMT e TRF1 (este só no
  computador do escritório)", e a seção 3 ganha um item. **Commit** `docs: estado do projeto com o TRF1`.
- [ ] **Passo 7:** Use superpowers:finishing-a-development-branch para decidir com o usuário como juntar o ramo.
