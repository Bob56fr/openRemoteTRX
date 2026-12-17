# Ficha do transceptor: Yaesu FTDX10

> **Preparado, ainda não validado em um transceptor real.** Ajustes tirados do *CAT Operation Reference Manual* do FTDX10
> (Yaesu, edição 2308-F), das instruções do driver USB (2205-E) e das capacidades do Hamlib. O primeiro operador
> que fizer os testes da [parte 3](../03-integrer-et-essayer-le-trx.md) valida esta ficha: obrigado por
> relatar o resultado.

## Identidade para a estação

| | |
|---|---|
| Número Hamlib | **1042** (“FTDX10”) |
| Conexão | USB, porta “**Enhanced COM Port**”, **38400** bauds |
| PTT | por **CAT** (a estação envia o comando de transmissão pela porta USB) |
| Placa de som | “USB Audio CODEC” (recepção e transmissão) |
| Lido pela estação | frequência, modo, filtros, S-meter, potência, ALC, ROE, tensão, VFO A / B, split, clarificador |
| Não disponível | espectro HF do transceptor (a Yaesu não envia os dados da tela por CAT: só o espectro de áudio é mostrado); temperatura do transceptor (o limite de temperatura da estação não tem efeito) |

## Driver USB (Windows)

1. **Cabo USB desconectado.** Baixe o driver “CP210x Universal Windows Driver” (link no site da Yaesu, ou
   direto na Silicon Labs) e descompacte-o.
2. Clique com o botão direito no arquivo **`silabser.inf`** > (Windows 11: “Mostrar mais opções”) > **Instalar**.
3. Conecte o cabo USB, ligue o transceptor: o Windows termina a instalação (às vezes pede para reiniciar). O driver
   da placa de som é o do Windows, nada a fazer.
4. Gerenciador de Dispositivos > Portas (COM e LPT): duas linhas “Silicon Labs Dual CP210x USB to UART Bridge”:
   **Enhanced COM Port (COMx)** para a estação, Standard COM Port (COMy) não usada. Um “!” ou uma cruz em uma
   linha: desinstale e reinstale o driver.

No Debian: nenhum driver. Os nomes estáveis das portas estão em `/dev/serial/by-id/` (`…CP2105…-if00-port0` =
Enhanced, `…-if01-port0` = Standard); o assistente já propõe a certa.

## Menus a ajustar

Caminhos tal como aparecem no menu de ajustes do transceptor (veja o manual de operação do FTDX10 para
abri-lo). Os ajustes “MODE” são feitos **para cada modo** que você quer usar em fonia.

### Conexão CAT: OPERATION SETTING > GENERAL

| Menu | Valor | Por quê |
|---|---|---|
| CAT RATE | **38400 bps** | mesma velocidade que na estação (proposta pelo assistente) |
| CAT TIME OUT TIMER | **1000 msec** | valor proposto pelo assistente |
| CAT RTS | **ENABLE** | o Hamlib usa o controle de fluxo RTS/CTS neste transceptor |
| TX TIME OUT TIMER | **3** (minutos) | segunda segurança do próprio transceptor, além do tempo máximo da estação (90 s) |

(`232C RATE` e `232C TIME OUT TIMER` referem-se ao conector RS-232C: sem efeito pela USB.)

### Voz pela USB: RADIO SETTING > MODE SSB, MODE AM, MODE FM, MODE PSK/DATA

| Menu (em cada modo) | Valor | Por quê |
|---|---|---|
| SSB / AM / FM / DATA **MOD SOURCE** | **REAR** | a modulação vem da traseira do transceptor, não do microfone do painel |
| **REAR SELECT** | **USB** | a traseira = a USB (e não o conector DATA) |
| **RPTT SELECT** | **DAKY** | o PTT “traseiro” fica no conector DATA, onde nada está conectado; **nunca RTS nem DTR** |
| RPORT GAIN | a ajustar (parte 3) | nível da voz que chega pela USB: ajuste com o ALC |
| SSB / AM / FM / DATA OUT LEVEL | valor de fábrica | nível apenas do conector RTTY/DATA da traseira: **sem efeito no áudio USB** (teste de 2026-11-19). Áudio recebido fraco demais: ganho do menu **2.9** do openRemoteTRX Console |

Sem “MOD SOURCE = REAR” em SSB, o assistente limita a transmissão aos modos de dados (DATA-U, DATA-L): a página não
poderá transmitir em USB / LSB.

> **Segurança: RPTT SELECT e PC KEYING.** A Yaesu avisa que, quando o PTT passa pelas linhas da porta USB, *“o
> transceptor pode entrar em transmissão quando o computador inicia”*. A estação não usa essas linhas: deixe
> **RPTT SELECT = DAKY** em cada modo e **CW SETTING > MODE CW > PC KEYING = OFF**.

### Outros ajustes recomendados

| Menu | Valor | Por quê |
|---|---|---|
| Tecla **VOX** do painel | **desligada** | com a voz pela USB, um som parasita do PC poderia fazer o transceptor transmitir |
| OPERATION SETTING > TX GENERAL > HF MAX POWER (e 50M, 70M, AM) | a potência que você se permite | teto do próprio transceptor, que a estação não pode ultrapassar |
| OPERATION SETTING > TX GENERAL > EMERGENCY FREQ TX | **DISABLE** | nenhuma transmissão na frequência de emergência |

## Correspondência dos modos

| Página web / Hamlib | Tela do FTDX10 |
|---|---|
| USB / LSB | USB / LSB |
| PKTUSB / PKTLSB | DATA-U / DATA-L |
| FM / PKTFM | FM / DATA-FM |
| AM | AM |
| CW / CWR | CW-U / CW-L |

## Pontos a verificar nos testes (validação desta ficha)

Anote no relatório da [parte 3](../03-integrer-et-essayer-le-trx.md):

1. O diagnóstico (menu 6.1) encontra o transceptor; frequência e modo acompanham quando você gira o VFO.
2. Indicador **VFO A / VFO B** da página quando você aperta A/B no transceptor.
3. Transmissão em carga fantasma: a página vê potência, **ALC** e ROE; o nível de ALC com a voz no máximo (o limite
   de alerta do ALC ainda não foi medido em um Yaesu).
4. Split ativado no transceptor: a página o mostra, a transmissão sai na frequência certa.
5. Transmissão pelo microfone do transceptor: a página mostra “operador local” e bloqueia o PTT remoto.
6. Nenhuma entrada em transmissão na inicialização do PC nem ao conectar o cabo.
