# Início rápido

Para os apressados: seu transceptor no navegador em quinze minutos. O resto do guia explica cada etapa em
detalhe; volte a ele no primeiro problema.

## Você precisa de

- um transceptor conhecido pelo Hamlib, ligado ao PC: um cabo USB para a maioria dos transceptores recentes (controle e
  áudio); senão, uma interface do tipo Digirig ou SignaLink;
- um PC com **Debian 12 ou 13** ou **Windows 10 / 11** 64 bits, ou um **Raspberry Pi 4 ou 5** (Raspberry Pi OS
  64 bits, fonte oficial), sempre ligado perto do transceptor, conectado ao roteador;
- uma **carga fantasma** para a primeira transmissão;
- um celular ou um PC com um navegador recente.

## 0. Primeiro, o TOT do transceptor (2 min)

> **Segurança.** O **TOT** (*Time Out Timer*) é o temporizador que corta a transmissão após um tempo máximo.
> Ajuste o do transceptor **antes de qualquer outra coisa**.

**Por quê?** A distância, você não vê o seu transceptor. Se o PC da estação travar, se o cabo USB se soltar ou
se um programa falhar durante uma transmissão, ninguém mais consegue voltar o transceptor para recepção: ele
continuaria transmitindo uma portadora, interferiria na frequência, esquentaria, e você continuaria responsável.

**Para que serve.** A estação tem o seu próprio TOT (90 s por padrão) e um supervisor que a vigia. O TOT do transceptor
é a **última barreira**: ele fica dentro do próprio transceptor e corta mesmo quando o PC, o cabo ou a estação estão
com defeito.

**Como.** No menu do transceptor, procure “Time-Out Timer” (“Time-Out Timer (CI-V)” na Icom) ou “TX TIME OUT TIMER” e escolha **3 minutos**:
mais longo que o TOT da estação, ele nunca corta uma transmissão normal.

O caminho do menu de cada marca está na tabela abaixo. No IC-7300MK2, a estação relê esse ajuste a
cada conexão e avisa você se ele estiver em OFF.

## Conforme a sua marca

O que muda de um transceptor para outro, em uma linha; o detalhe está na ficha do transceptor, quando existe.

| | Icom | Yaesu | Kenwood | Xiegu |
|---|---|---|---|---|
| Driver USB (Windows) | “Icom USB Driver”, versão **1.80 ou superior** | Silicon Labs **CP210x**; porta “Enhanced” para o controle | driver do fabricante | driver do fabricante |
| TOT do transceptor | MENU > SET > Function > Time-Out Timer (CI-V) | OPERATION SETTING > GENERAL > TX TIME OUT TIMER | manual do transceptor | manual do transceptor |
| Voz pelo USB | MENU > SET > Connectors > DATA MOD = **USB** (transmissão em USB-D / LSB-D) | MOD SOURCE = **REAR** e REAR SELECT = **USB**, em cada modo | manual do transceptor | manual do transceptor |
| Situação | **validado** (IC-7300MK2) | **em andamento** (FTDX10) | ainda não testado | ainda não testado |
| Ficha | [IC-7300MK2](postes/ic7300mk2.md) | [FTDX10](postes/ftdx10.md) | — | — |

No Linux (Debian, Raspberry Pi), nenhum driver a instalar. Para um transceptor ainda não testado: instale o driver USB do site do
fabricante e faça os três testes da etapa 5 com cuidado redobrado.

## 1. Instalar (5 min)

Baixe o pacote da última versão: https://github.com/Bob56fr/openRemoteTRX/releases

<!-- onglets -->
#### Debian

Extraia `trx-remote-debian-X.Y.Z.zip`, abra um terminal na pasta obtida e depois

```
sudo bash install.sh
```

No final, saia da sessão e entre de novo.

#### Raspberry Pi

Cartão preparado com o Raspberry Pi Imager (Raspberry Pi OS 64 bits, SSH ativado) e sistema atualizado: parte 2, aba
Raspberry Pi. Depois, o **mesmo pacote do Debian**: com área de trabalho, exatamente como no Debian; sem área de
trabalho, a partir do seu PC:

```
scp -o User=<conta> trx-remote-debian-X.Y.Z.zip <endereco-do-pi>:
ssh -t -l <conta> <endereco-do-pi>
```

e no Pi: `unzip -q trx-remote-debian-X.Y.Z.zip && cd trx-remote-debian-X.Y.Z && sudo bash install.sh`.
No final, conecte-se de novo.

#### Windows

**O mais simples**: o instalador EXE, depois de ler a página dele (SmartScreen, Smart App Control):
https://bob56fr.github.io/openRemoteTRX/telecharger/en/ ; senão, com o zip:

1. Instale primeiro o **Hamlib 64 bits** 4.7 ou mais recente (`hamlib-w64-X.Y.Z.exe`):
   https://github.com/Hamlib/Hamlib/releases
2. Clique com o botão direito em `trx-remote-windows-X.Y.Z.zip` > Propriedades > **Desbloquear**, depois Extrair Tudo e
   clique duas vezes em **`installer.cmd`**.
3. Rede de casa no perfil **Privado**, **suspensão desativada**.
<!-- /onglets -->

## 2. Configurar (5 min)

Abra o **openRemoteTRX Console** (Debian: menu de aplicativos ou `trx-console`; Raspberry Pi sem área de trabalho:
`ssh -t -l <conta> <endereco-do-pi> trx-console`; Windows: menu Iniciar > **openRemoteTRX**),
depois o **menu 2.1** (o assistente). O transceptor é apenas lido: nenhuma transmissão. O que importa:

| Pergunta | Resposta |
|---|---|
| Modelo | digite o nome do transceptor (ex.: `ic-7300`, `ftdx10`), escolha na lista |
| Porta e velocidade | a porta do transceptor; a velocidade ajustada no menu CAT do transceptor |
| PTT | **CAT** se o assistente oferecer |
| Placas de som | a do transceptor, em recepção e em transmissão |
| Bandas permitidas | as bandas da **sua licença**, nada mais. Lista vazia = somente recepção |
| Duração máxima de uma transmissão (TOT da estação) | **90** segundos (sugerido; 120 no máximo) |
| Acesso à rede | “Rede local ou VPN, em HTTPS” (sugerido) |
| Conta | um usuário; Enter na senha gera uma senha forte: **anote-a** |

Para o resto, Enter mantém o valor sugerido.

## 3. Iniciar e verificar (2 min)

1. **Menu 1.1**: a estação inicia, transceptor em recepção.
2. **Menu 6.1** (diagnóstico): corrija cada linha em **falha** antes de continuar; a linha diz o que fazer.

## 4. Conectar-se (1 min)

1. No celular ou em um PC de casa: `https://<endereco-da-estacao>:8443` (endereço exibido no topo do openRemoteTRX
   Console).
2. Aviso do certificado: “Avançado” e depois “Continuar”. É normal (certificado feito pela sua estação); para
   não vê-lo mais: menu 4.4.
3. Entre com a conta do assistente. Sem áudio: toque no botão de áudio, o navegador o tinha bloqueado.

Reserve o endereço do PC no seu roteador (reserva DHCP): se ele mudar, o certificado deixa de valer.

## 5. Antes da primeira transmissão: três testes (3 min)

> **Segurança.** Carga fantasma ligada, potência reduzida, uma banda da sua licença. O **PTT é alternado (toggle)**:
> um toque para transmitir, um toque para voltar à recepção. Depois de cada teste, olhe o **display do transceptor**,
> não só a página.

| Teste | Esperado |
|---|---|
| Durante uma transmissão, botão **STOP** | recepção imediata |
| Durante uma transmissão, feche a aba (ou desligue o Wi-Fi do celular) | recepção em cerca de 2 s |
| Frequência fora das suas bandas, depois PTT | transmissão **recusada**, mensagem na página |

Um único teste falhou: **não transmita**, pare a estação (menu 1.2) e leia a parte 8. Os nove testes completos estão
na parte 3.5: faça-os antes de transmitir em uma antena.

## E depois

- **Aplicativo Android**: menu 4.1, QR code a escanear (aplicativo em teste, somente por convite, parte 0).
- **De fora** (4G, outra rede): VPN ou porta aberta, parte 5.
- **Alertas no celular**: menu 3.5, com um alerta de teste.
- **Um problema**: menu 6.1, depois o relatório do menu 6.3 para anexar a um pedido de ajuda (parte 8).
- **Todos os menus do console**: https://bob56fr.github.io/openRemoteTRX/console/pt/
