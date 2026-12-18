# Chave TJMT | TRF1: cadastrar também no PJe do TRF1

Data: 18/12/2026. Situação: aprovado pelo escritório em 18/12/2026.

## Por que

Alguns processos do escritório são da Justiça Federal e precisam ser cadastrados no PJe do TRF1, não no PJe do
TJMT. Hoje o Autus só sabe cadastrar no TJMT, e o endereço, as listas, as regras e a leitura da inicial estão todos
fixos nele. O escritório quer usar o mesmo Autus para os dois tribunais e escolher qual deles com uma chave no
topo da tela.

## O que é

Uma chave **TJMT | TRF1** no topo do Autus. A tela inteira passa a trabalhar no tribunal escolhido: a lista de
clientes, a ficha, as regras de Ajustes, as listas do PJe, o login e o cadastro. Mudar a chave é como entrar em
outra sala: tudo o que é de um tribunal fica separado do outro.

```
┌─ Autus ──────────────── [ TJMT | TRF1 ] ─────── Cadastro  Ajustes  Relatório ─┐
│  Cadastro                                                                      │
│  Fulano da Silva · Ação previdenciária · TRF1 1º grau                          │
│  ...                                                                           │
```

## Objetivos

- Cadastrar no PJe do TRF1, 1º grau, deixando o processo como rascunho, como já acontece no TJMT.
- Trocar de tribunal pela chave, com o Autus aberto, sem reiniciar.
- Cada tribunal com as suas pastas de clientes, as suas regras (dicionário, padrões, réus conhecidos) e as suas
  listas do PJe.

## Não objetivos

- **Nuvem.** O TRF1 é acessado só com o certificado digital (PJeOffice), que só existe no computador do
  escritório. A chave só aparece no modo local; no servidor, o Autus continua só no TJMT.
- **Fila misturada.** Uma fila é sempre de um tribunal só.
- **Outros tribunais e 2º grau.** Fazer o TRF1 1º grau. A estrutura deve permitir acrescentar outro tribunal
  depois só com uma entrada nova de configuração, mas sem construir nada para isso agora.
- **Vários réus no TJMT.** A leitura de vários réus entra só no TRF1. O TJMT continua com um réu, até o escritório
  pedir (decisão do construtor, pelo anti-objetivo de não mexer no TJMT).
- **Leitura pela IA no TRF1.** A leitura pela IA está pensada para o TJMT. Com a chave em TRF1, ela fica
  desligada e não lê as pastas do TRF1, mesmo que esteja ligada no modo local (decisão do construtor: evitar
  palpites do TJMT na ficha do TRF1).

## Anti-objetivos (seria um fracasso mesmo funcionando)

- Mudar qualquer comportamento do TJMT. Com a chave em TJMT, o Autus tem de fazer exatamente o que faz hoje, com
  os mesmos arquivos.
- Um cliente ser cadastrado no tribunal errado. A chave não pode trocar com o robô trabalhando, e uma pasta de
  cliente pertence a um tribunal só (o da pasta de clientes onde ela está).
- Uma regra de um tribunal valer no outro (por exemplo, o padrão "CUIABÁ CÍVEL" do TJMT indo para o TRF1).

## Diferenças do TRF1 em relação ao TJMT (vistas pelo escritório em 18/12/2026)

| | TJMT (hoje) | TRF1 |
|---|---|---|
| Endereço | `pje.tjmt.jus.br` | `pje1g.trf1.jus.br` (a confirmar no primeiro acesso) |
| Login | CPF, senha e código, ou certificado (Ajustes) | Sempre o certificado digital (PJeOffice) |
| Tipo da parte | Pela palavra da inicial ou pela classe: REQUERENTE/REQUERIDO, EXEQUENTE/EXECUTADO | AUTOR no polo ativo, REU no polo passivo (a lista não tem "requerente"). Prints: polo ativo oferece ASSISTENTE, TESTEMUNHA, TERCEIRO INTERESSADO, AUTOR, LITISCONSORTE; o passivo, TESTEMUNHA, TERCEIRO INTERESSADO, REU, LITISCONSORTE |
| Juízo 100% digital | Não existe | Pergunta "Deseja solicitar juízo 100% digital?" (Sim/Não), com Sim marcado nos prints |
| Endereçamento da inicial | "... COMARCA DE CÁCERES" | "... SUBSEÇÃO JUDICIÁRIA DE CÁCERES" (Justiça Federal) |
| Listas (matéria, jurisdição, competência, classe) | `mapa_pje.json` já lido | Ainda não lidas |
| Réus | Um só | Um ou mais (varia). Exemplo real: uma associação (APDAP) **e** o INSS |
| Órgão público no "Associar parte" | Jurídica + Órgão público "Sim" + **busca pelo CNPJ** | Jurídica + Órgão público "Sim" + **busca pelo Nome** (botão PESQUISAR). O PJe avisa: "As principais entidades já se encontram cadastradas no sistema com o CNPJ nacional, tais como UNIÃO FEDERAL, INSS, FAZENDA NACIONAL, CEF, IBAMA, ENTIDADES DE ENSINO e etc" |

A janela de vincular parte ("1 Passo → Tipo de Vinculação") é a mesma nos dois, e as outras telas foram tratadas
como iguais porque o escritório apontou só essas diferenças. A primeira leitura das listas do TRF1 e o primeiro
cadastro real confirmam isso.

## Abordagens consideradas

1. **Dois atalhos, "Autus TJMT" e "Autus TRF1"**, cada um com a sua pasta de dados. Era a mais barata e a que
   menos mexia no TJMT. Não foi a escolhida: o escritório prefere uma janela só.
2. **Chave no topo da mesma tela (escolhida pelo escritório).** A mesma separação da opção 1, trocada com o
   programa aberto.
3. **Tribunal escolhido por cliente, com fila misturada.** Era a mais cara: padrões por tribunal dentro da mesma
   tela de Ajustes e tribunal guardado em cada cliente. Não foi a escolhida.

## Como funciona (decidido)

### A chave
- Fica no topo, ao lado da marca do Autus, no mesmo formato do seletor de período do Relatório (`.seg`).
- Só aparece no modo local (`ROBO_SERVIDOR` desligado).
- Com o robô trabalhando (cadastrando, lendo o PJe, configurando o código), a chave fica travada. O servidor
  também recusa a troca nessa hora (409), como já faz com duas tarefas ao mesmo tempo.
- O Autus abre no último tribunal escolhido. A escolha fica gravada no `escritorio.json` (`"tribunal"`). Sem
  nada gravado, abre em TJMT.
- Ao trocar, a página recarrega tudo: lista de clientes, ficha, Ajustes. Onde hoje está fixo "TJMT 1º grau" (ficha,
  concluído, cartão de pronto) passa a aparecer o tribunal da chave.

### O que é de cada tribunal e o que é compartilhado

| De cada tribunal | Compartilhado |
|---|---|
| Endereços do PJe (login, novo processo, rascunho, origens do PJeOffice) | Nome, cor e logo do escritório |
| Listas do PJe (`mapa_pje.json` do TJMT; um arquivo próprio do TRF1) | Login do TJMT (`config.json`) |
| Regras: dicionário, padrões e "usar sempre", réus conhecidos e "CNPJ sempre" | Perfil do Chrome (sessões de domínios diferentes convivem) |
| Pasta de clientes | Pausa, prefixo e tipos dos anexos, raça padrão, rótulos do .docx, assinar no fim |
| Como entra no PJe (TRF1: sempre certificado) | Histórico e fotos de erro, com o tribunal anotado em cada linha |

- As regras do TRF1 ficam no próprio `escritorio.json`, num bloco separado (por exemplo
  `"tribunais": {"TRF1": {dicionario, padrao, padrao_sempre, partes_conhecidas, cnpj_sempre, pasta_clientes}}`).
  As regras de hoje, na raiz do arquivo, continuam sendo as do TJMT, sem migração.
- O TRF1 começa sem regras: dicionário vazio, nenhum padrão, nenhum réu conhecido. O escritório preenche em Ajustes
  com a chave em TRF1. Não se copia nada do TJMT.
- A pasta de clientes do TRF1 é escolhida em Ajustes com a chave em TRF1, como a do TJMT é hoje. Enquanto não for
  escolhida, a lista do TRF1 aparece vazia com um aviso para escolher a pasta, e nunca mostra a pasta do TJMT.

### Leitura da inicial no TRF1
Modelo de referência: uma inicial real que o escritório mandou de exemplo (associação APDAP + INSS, Juizado
Especial Cível federal de Cáceres, dezembro de 2026), que fica só no computador do escritório: o repositório é
público e não recebe nome nem dados de cliente. Ela segue o modelo do TJMT na qualificação da autora (nome logo depois de "ESTADO DE MATO
GROSSO", "[CPF] sob o nº", endereço até "[CEP]"), no "em desfavor de", no valor da causa e na justiça gratuita.
Os testes usam um texto com a mesma estrutura e dados inventados: a inicial real tem dados pessoais e não entra
no repositório.

- Jurisdição: a mesma busca de hoje, aceitando também "SUBSEÇÃO JUDICIÁRIA [FEDERAL] DE <cidade>" onde hoje
  procura "COMARCA DE <cidade>", entre as jurisdições do mapa do TRF1.
- **Vários réus.** O robô lê todos os réus de "em desfavor de A, ..., e B, ..., e C, ..." até "o que faz pelos
  motivos" (ou o fim da qualificação), cada um com o CPF/CNPJ do próprio trecho. A ficha mostra Réu 1, Réu 2...,
  cada um com nome, tipo de pessoa e CPF/CNPJ, e permite corrigir, tirar e acrescentar um réu que a leitura não
  achou. Na etapa de partes, o robô vincula todos no polo passivo, conferindo pelo documento (ou pelo nome, no
  órgão público) quem já está vinculado, como faz hoje com um.
- **Órgãos públicos do TRF1.** Uma lista em Ajustes (TRF1), que já vem com UNIÃO FEDERAL, INSS, FAZENDA NACIONAL,
  CEF e IBAMA (as que o próprio PJe cita), cada uma com o nome que o robô digita na busca, e que o escritório
  pode aumentar. O INSS é pesquisado como **"INSTITUTO NACIONAL DO SEGURO SOCIAL"** (com o "DO"; corrigido em 18/12/2026: sem o DO o PJe não acha), como o
  escritório informou. Os nomes de busca dos outros órgãos são conferidos na leitura das telas. Um réu cujo nome bate com um desses ("INSTITUTO NACIONAL DO SEGURO SOCIAL [INSS]" bate com INSS)
  vira órgão público. O CNPJ da peça é ignorado nesse caso, porque o PJe usa o CNPJ nacional. O robô pesquisa pelo
  nome e escolhe o resultado que bate. Com nenhum ou mais de um resultado, pausa mostrando a lista para escolher.
  (Decisão do construtor: no TRF1 esta lista faz o papel dos "réus conhecidos" do TJMT.)
- Competência, classe e matéria: a mesma escolha de hoje, entre as opções do mapa do TRF1.
- Tipo da parte: sempre AUTOR e REU, mesmo que um .docx diga REQUERENTE (no TRF1 essa opção não existe). Uma
  correção feita na ficha do cliente vale mais. Se o PJe não oferecer o tipo (outra classe), o robô pausa
  mostrando as opções, como já faz quando falta um tipo. (Decisão do construtor.)
- Juízo 100% digital: campo novo na ficha, só no TRF1, com "SIM" já preenchido e editável por cliente.

### Ler as listas do PJe
O botão de hoje ("Ler do PJe", em Ajustes) passa a ler as listas do tribunal da chave e grava no arquivo dele.
O TRF1 precisa dessa leitura (cerca de 40 min) antes do primeiro cadastro. Sem ela, a ficha deixa jurisdição,
competência e classe para escolher, como o TJMT fazia antes do mapa.

## Riscos e o que conferir no primeiro acesso ao TRF1
- Endereço do PJe do TRF1 e a tela de login: se o botão do certificado tiver outro identificador que o
  `#kc-pje-office` do TJMT, é preciso ajustar o login.
- Em que aba fica a pergunta do Juízo 100% digital, e se ela é obrigatória.
- Se as demais telas (assuntos, endereço, características, documentos, assinatura) usam os mesmos campos do TJMT.
  O texto de sucesso da assinatura (`PJE_ASSINOU`) foi visto só no TJMT.
- A conferência é o **primeiro passo da construção**: um roteiro avulso, rodado neste computador (o que tem o
  certificado), com o Autus fechado, que só entra e lê as telas, como já se faz para ver as telas do PJe. O
  PJeOffice pode pedir a senha do certificado nessa hora, por isso alguém do escritório precisa estar perto. As
  etapas do robô que dependem dessas telas (login, Juízo 100% digital, assinatura) só são escritas depois.

### Relatório
Mostra só o tribunal da chave, como o resto da tela. As linhas antigas do histórico, sem tribunal anotado, contam
como TJMT. (Decisão do construtor.)

## Como saber que deu certo
- Com a chave em TJMT, todos os testes de hoje continuam passando, e um cadastro real no TJMT sai igual ao de antes.
- Testes novos: a troca da chave (inclusive a recusa com o robô trabalhando); regras e pasta separadas por
  tribunal; o tipo da parte AUTOR/REU; o endereçamento "SUBSEÇÃO JUDICIÁRIA FEDERAL"; o campo Juízo 100% digital;
  a leitura de dois e de três réus; o INSS reconhecido como órgão público pelo nome.
- A inicial de exemplo lida pelo Autus com a chave em TRF1 mostra na ficha: a autora com CPF e endereço, Réu 1
  APDAP (Jurídica, com o CNPJ da peça), Réu 2 INSS (órgão público, sem CNPJ), AUTOR/REU, o valor da causa e a
  justiça gratuita. Conferido no computador do escritório, sem copiar a inicial para o repositório.
- Um cadastro real no TRF1, acompanhado pelo escritório, terminando em rascunho.

## Deixado para quem constrói
- Como o tribunal atual chega ao `novo_processo.py` (variável do módulo trocada por uma função, como
  `carregar_escritorio()` já faz com as regras), desde que o TJMT continue usando os mesmos arquivos.
- O nome do arquivo de listas do TRF1 e o nome das chaves no `escritorio.json`.
- O texto dos avisos e da chave na tela, seguindo o tom das mensagens que já existem.
