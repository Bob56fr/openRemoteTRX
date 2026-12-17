# Glossário

As palavras do guia, organizadas por tema. O esquema dos blocos está na
[parte 0](00-avant-de-commencer.md#como-tudo-se-organiza).

## O equipamento

| Termo | O que é |
|---|---|
| **Transceptor**, **TRX**, **rádio** | o seu transmissor-receptor de rádio |
| **PC da estação** | o computador ao lado do transceptor, sempre ligado, que roda a estação: um PC com Debian ou Windows, ou um Raspberry Pi |
| **Raspberry Pi** | pequeno computador em uma única placa, de baixo consumo; o Pi 4 (4 GB) ou o Pi 5 com Raspberry Pi OS 64 bits pode servir de PC da estação |
| **Watchdog de hardware** | um chip do Raspberry Pi que o reinicia se o sistema travar por mais de 15 s; ativado pela instalação |
| **Estação** | o conjunto transceptor + PC + software openRemoteTRX; “iniciar a estação” = iniciar os serviços dela |
| **CAT** | *Computer Aided Transceiver*: o controle do transceptor pelo computador (frequência, modo, transmissão…) |
| **Enhanced COM Port** / **Standard COM Port** | as duas portas seriais que alguns Yaesu (FTDX10…) criam no PC pelo cabo USB: a primeira serve para o CAT, a segunda (linhas RTS/DTR) não é usada pela estação |
| **Placa de som do transceptor** | a placa de som embutida no transceptor, vista pelo PC pelo cabo USB (“USB Audio CODEC” nos Yaesu, “USB Audio Device” no IC-7300MK2): áudio recebido para o PC, voz para o transceptor |
| **Carga fantasma** | resistor de 50 Ω que substitui a antena: o transceptor transmite sem irradiar. Obrigatória em todos os testes |
| **ALC** | indicador do transceptor que mostra se a modulação está forte demais; serve para ajustar o nível da voz |
| **ROE** (SWR) | relação de ondas estacionárias: casamento de impedância da antena. A estação sabe medi-la em uma banda |
| **VFO A / VFO B** | as duas frequências de trabalho do transceptor; a página mostra qual está ativo |
| **Split** | recepção em uma frequência, transmissão em outra |

## O software da estação

| Termo | O que é |
|---|---|
| **openRemoteTRX** | o nome do projeto; o aplicativo Android tem esse nome, a estação também se chama “openRemoteTRX” |
| **Hamlib** | a biblioteca livre que sabe conversar com cerca de 300 modelos de transceptores; cada modelo tem um **número** (IC-7300MK2 = 3094, FTDX10 = 1042) |
| **rigctld** | o programa do Hamlib que mantém o enlace com o transceptor; ele só escuta no próprio PC, nunca na rede |
| **Gateway** (`trx-gateway`) | o coração da estação: serve a página web, verifica as contas, transporta o áudio e **decide a transmissão** |
| **Supervisor** (`trx-supervisor`) | o guardião independente: vigia o gateway, o rigctld e o PC; ele pode **somente cortar** uma transmissão, reiniciar um serviço ou colocar a estação em bloqueio de segurança; envia os alertas |
| **openRemoteTRX Console** (`trx-console`) | o painel de comando da estação em um terminal: instalar, configurar, iniciar, testar, atualizar, diagnosticar (menus numerados “2.1”, “2.2”…) |
| **Assistente de configuração** (`trx-setup`) | as perguntas que criam a configuração (menu 2.1); ele só consulta o transceptor para leitura |
| **Painel** (`trx-monitor`) | o estado ao vivo em um terminal (menu 1.3); uma única ação: STOP TX |
| **Painel de sinais vitais** | página somente para leitura (porta 8450, Debian e Raspberry Pi) para uma telinha perto do transceptor ou um celular |
| **Indicador** | a luz de estado da estação na barra superior (Debian) ou perto do relógio (Windows); somente para leitura |
| **Teste guiado** (`trx-hwtest`) | o teste passo a passo do transceptor real (menu 2.2) |
| **Qualificação** (`trx-qualif`) | a exploração completa do que o Hamlib declara para um transceptor (menu 8.3), para especialistas |
| **`station.toml`** | o arquivo de configuração da estação: transceptor, portas, contas, bandas permitidas, seguranças |
| **Perfil do transceptor** | uma configuração de transceptor salva com um nome, para trocar de transceptor (menu 2.3) |
| **Módulo** | uma função opcional que roda ao lado do gateway (DX Cluster, presença de grupo…) |
| **Atualização assinada** | os pacotes Debian são assinados: a atualização pela Internet (menu 7.1) recusa um pacote cuja assinatura não confere; um zip não assinado (menu 7.3) pede uma confirmação |

## Do lado do usuário

| Termo | O que é |
|---|---|
| **Página web** | a interface da estação em um navegador, no endereço `https://<endereco-da-estacao>:8443` |
| **Aplicativo Android** | o aplicativo openRemoteTRX: o mesmo que a página, mais a transmissão com a tela desligada, o fone, o carro |
| **Android Auto** | a exibição do aplicativo na tela do carro: escuta, memórias, PTT, sem gráficos |
| **Modo direção** | a tela reduzida do aplicativo no carro: sem PTT pelo toque |
| **Conta de operador** | usuário + senha que permitem controlar o transceptor e transmitir; **uma por aparelho** (`PC`, `S25`…), gerenciadas no menu 4.3 |
| **Visitante** | conta somente de recepção: escuta e vê a tela, nenhum comando |
| **Pareamento** | a inclusão da estação no aplicativo, pelo **QR code** do menu 4.1 |

## A segurança de transmissão

| Termo | O que é |
|---|---|
| **PTT** | *Push To Talk*: a passagem para transmissão |
| **PTT em alternância** | um toque para transmitir, um toque para voltar à recepção (nunca “enquanto você pressiona”) |
| **STOP** | volta imediata à recepção, sempre disponível |
| **TOT** | *Time Out Timer* (temporizador de TX): duração máxima de uma transmissão (90 s por padrão, 120 s no máximo), com um bipe 10 s antes do corte |
| **TOT absoluto** | duração além da qual o supervisor corta qualquer transmissão, mesmo a feita pelo microfone do transceptor (135 s; 5 minutos se o operador mexeu no transceptor logo antes ou durante) |
| **Heartbeat** | o sinal de vida que o celular envia duas vezes por segundo durante a transmissão; se faltar por 2 s, volta à recepção |
| **Bandas permitidas** | as faixas de frequência em que a estação aceita transmitir; lista vazia = somente recepção |
| **Operador local** | alguém que usa o transceptor diante dele: a transmissão remota fica bloqueada durante a transmissão dele e por mais 2 minutos |
| **Comporta de áudio de transmissão** (gate) | a passagem do áudio para o transceptor, aberta pelo gateway somente durante uma transmissão autorizada |
| **Bloqueio de segurança** | o estado em que o supervisor coloca a estação após falhas repetidas: parada sem perigo (recepção, acesso cortado), ela aguarda uma intervenção; reative-a pelo menu 1.4 (“Reactivate the station”, reativar a estação) |
| **Temporizador do transceptor** (TX TIME OUT TIMER) | o corte próprio do transceptor, independente da estação: a última barreira |

## A rede

| Termo | O que é |
|---|---|
| **Rede local** (LAN) | a rede de casa, atrás do roteador |
| **Porta 8443** | a porta em que o gateway recebe a página e o aplicativo |
| **HTTPS**, **certificado** | a criptografia do enlace; a estação cria o próprio certificado (“autoassinado”): o navegador avisa na primeira vez |
| **Impressão digital do certificado** | o resumo do certificado que o aplicativo guarda para recusar uma estação falsa |
| **WebRTC** | a técnica que transporta o áudio ao vivo, por **UDP** |
| **VPN** | um túnel criptografado que coloca o celular “dentro” da rede de casa, de qualquer lugar (WireGuard, Tailscale…) |
| **Perfil VPN** | as chaves de um aparelho na VPN: um perfil por aparelho, nunca compartilhado |
| **Porta aberta** | o roteador deixando entrar tráfego da Internet para a estação; exige um certificado de verdade e uma senha forte |
| **SSH** | a conexão criptografada que abre um terminal de outra máquina a partir do seu PC: `ssh -l <conta> <endereco>`; serve para controlar um Raspberry Pi sem tela |
| **CGNAT** | endereço compartilhado pela operadora entre vários clientes: nenhuma porta pode ser aberta, é preciso uma VPN |
| **ntfy** | o serviço de notificações que leva os alertas da estação ao seu celular |
| **Código ORT** | o número de uma mensagem da estação (“ORT-5031”); cada código tem sua página de explicação |
