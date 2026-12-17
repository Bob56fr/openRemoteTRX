# Colocar em serviço uma estação openRemoteTRX: guia do operador

Este guia acompanha você, em ordem, do desembalar à primeira conexão de fora. Ele vale para qualquer transceptor
conhecido pelo Hamlib; o que é próprio de um modelo (driver USB, menus, portas) está na sua **ficha do transceptor**:

- [Icom IC-7300MK2](postes/ic7300mk2.md): **validado** em um transceptor real;
- [Yaesu FTDX10](postes/ftdx10.md): preparado, **validação em andamento**.

Para outro transceptor: o manual dele, a tabela “Conforme a sua marca” do [início rápido](demarrage-rapide.md), e os
testes da parte 3, que servem de validação: faça todos, em carga fantasma, e relate o resultado
(parte 8, “Pedir ajuda”). Situação de cada transceptor testado: https://bob56fr.github.io/openRemoteTRX/postes/

> **Com pressa?** O [início rápido](demarrage-rapide.md) leva do transceptor conectado à página web em quinze minutos,
> TOT do transceptor incluído. Volte às partes abaixo no primeiro problema.

## O percurso

| Parte | O que você faz | Duração aproximada |
|---|---|---|
| [Início rápido](demarrage-rapide.md) | o essencial para os apressados, testes de segurança incluídos | 15 min |
| [0. Antes de começar](00-avant-de-commencer.md) | equipamento, regulamentação, escolha entre Debian, Raspberry Pi ou Windows | 15 min de leitura |
| [1. Preparar o transceptor](01-preparer-le-poste.md) | cabeamento, driver USB, menus do transceptor | 30 min |
| [2. Instalar a estação](02-installer-la-station.md) | software no PC ou no Raspberry Pi | 20 min (Pi: 1 h com o cartão SD) |
| [3. Integrar o TRX e testá-lo](03-integrer-et-essayer-le-trx.md) | assistente, testes em recepção e depois em transmissão, testes de segurança | 1 h 30 |
| [4. Usar na rede local](04-utilisation-sur-le-lan.md) | página web, celular, aplicativo Android | 30 min |
| [5. Usar a distância](05-utilisation-a-distance.md) | VPN ou porta exposta, teste em 4G | 1 h |
| [6. Estação sem supervisão](06-station-sans-surveillance.md) | alertas, reinício após queda de energia, proteções | 30 min |
| [7. Operação no dia a dia](07-exploitation-au-quotidien.md) | iniciar, monitorar, atualizar, fazer backup | para ler |
| [8. Solução de problemas](08-depannage.md) | códigos de erro, problemas frequentes, pedir ajuda | quando precisar |
| [9. Funções opcionais](09-fonctions-facultatives.md) | visitantes, DX Cluster, FreeDV, SELCALL, ROE… | à escolha |
| [Glossário](glossaire.md) | as palavras do projeto: quem é o quê | quando precisar |
| [10. Checklist](10-recapitulatif.md) | saber em que ponto você está | |

Fichas de transceptor: [Icom IC-7300MK2](postes/ic7300mk2.md), [Yaesu FTDX10](postes/ftdx10.md). Diagrama dos blocos
da estação: parte 0, “Como está organizado”.

## Como ler este guia

- Os **menus do openRemoteTRX Console** são indicados pelo número: “menu 2.1” = tema 2 (Transceptor e hardware), menu 1. No Windows, o
  atalho menu Iniciar > **openRemoteTRX** abre o mesmo console (parte 2). O console abre em **tela cheia**:
  temas à esquerda com o seu ícone (setas e Enter), ajuda do menu escolhido à direita; também é possível digitar o
  número no console de texto (`trx-console --texte`).
- Um quadro **“Segurança”** indica um ponto que envolve a transmissão: não o pule.
- O que muda conforme o sistema fica em **abas** Debian / Raspberry Pi / Windows: escolha a sua
  uma vez, ela fica guardada para a página inteira. No GitHub, as abas aparecem uma abaixo da outra.
- Este guia também existe como página web, com uma checklist para marcar online, e em **PDF** para imprimir
  (link “Baixar em PDF” no topo da página): https://bob56fr.github.io/openRemoteTRX/guide/pt/
