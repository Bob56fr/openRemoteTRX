# 1. Preparar o transceptor

Estação **desligada**, nada conectado: é a hora de ajustar o transceptor. O detalhe dos menus do seu transceptor está
na ficha dele ([Icom IC-7300MK2](postes/ic7300mk2.md), [Yaesu FTDX10](postes/ftdx10.md)); para outro transceptor,
veja o manual dele e a tabela “Conforme a sua marca” do [início rápido](demarrage-rapide.md). Esta parte diz em que
ordem fazer as coisas.

## 1.1 Instalar o driver USB (somente Windows)

No Windows, o driver USB do transceptor (o do fabricante: “Icom USB Driver”, Silicon Labs CP210x na
Yaesu…) é instalado **antes** de conectar o cabo USB; senão o Windows pode instalar um driver errado. O nome, a
versão mínima e o procedimento estão na ficha do transceptor, em “Driver USB”, ou então no site do fabricante.

No Debian e em um Raspberry Pi, não há nada a instalar: o kernel reconhece o transceptor sozinho.

## 1.2 Conectar

1. Antena desconectada, **carga fantasma** no conector de antena usado.
2. Cabo USB entre o transceptor e o PC.
3. Ligue o transceptor (pressão longa em ON/OFF).

O PC passa a ver uma ou duas **portas seriais** e uma **placa de som**. A ficha do transceptor diz qual delas serve
para o comando (IC-7300MK2: a primeira, a segunda serve para o espectro HF; FTDX10: a “Enhanced COM Port”, a
“Standard” não é usada).

<!-- onglets -->
#### Debian

Nada a anotar: o assistente reconhece sozinho a porta certa. Para vê-la: `ls -l /dev/serial/by-id/` em um
terminal (um nome estável por porta, que não muda de uma tomada USB para outra).

#### Raspberry Pi

Como no Debian. Conecte o cabo do transceptor **diretamente** em uma porta USB do Pi (as portas azuis USB 3 também
servem); um hub, somente se tiver alimentação própria: o Pi não fornece corrente suficiente para vários aparelhos.

#### Windows

Gerenciador de Dispositivos > Portas (COM e LPT): anote o número COM da porta de comando.
<!-- /onglets -->

## 1.3 Ajustar os menus do transceptor

Ajuste os menus listados na ficha do seu transceptor, seção “Menus a ajustar” (senão, no manual dele). Eles são
indispensáveis:

- **velocidade do CAT** igual à da estação (escolhida no assistente);
- **voz pela USB**: senão o transceptor modula com o próprio microfone, ou seja, com o ruído do ambiente. Em um Icom
  (IC-7300MK2): MENU > SET > Connectors > MOD Input > **DATA MOD = USB** (a estação só transmite em modo de dados);
  o transceptor só aceita a entrada USB em DATA MOD **ou** DATA OFF MOD. Com a segunda porta configurada, a estação
  verifica isso a cada conexão e avisa você se não estiver em USB. Em **MIC** ou **MIC,USB** (o microfone do
  transceptor fica aberto), a estação **se recusa a transmitir** (código ORT-5119) e tanto a página quanto o
  aplicativo abrem a janela “Ajustar o transceptor para operação remota”. O menu 2.11 do console (nível Expert)
  escolhe o que a estação faz com esses ajustes: nunca, perguntar ao operador, ou automático (ajustados e depois
  restaurados como antes, no fim);
- **nenhuma linha RTS/DTR** para o PTT nem para o CW: senão o transceptor pode entrar em transmissão quando o PC inicia;
- **VOX desligado**: um VOX ligado faz o transceptor transmitir com um ruído do ambiente, sem nenhum comando. A estação verifica isso a cada conexão de um operador e o **desliga** se estiver ligado (mensagem no registro da página, código ORT-5034). Em alguns transceptores ele fica ligado em um modo enquanto está desligado em outro (visto no IC-7300MK2: desligado em modo de dados, ainda ligado em fonia);
- **acoplador de antena interno** (se a antena passar por ele): a sintonia deve começar sozinha no acionamento do TX
  em uma nova frequência. No IC-7300MK2: MENU > SET > Function > Tuner, **[TUNER] Switch = Auto** (estado do
  acoplador memorizado por banda) e **PTT Start = ON**. Responda “sim” à pergunta do assistente sobre o acoplador: a
  estação verificará esses ajustes a cada conexão e avisará você se estiverem errados (ela nunca os altera). Fora
  das bandas de radioamador, o transceptor não garante a sintonia no PTT. Durante uma transmissão, se a ROE passar de 2
  por mais de um segundo, a página mostra uma faixa vermelha e emite um bipe (ela não corta);
- **temporizador de transmissão do transceptor** (TX TIME OUT TIMER): uma segunda segurança, independente da estação.
  Ajuste-o (3 min recomendado): se a estação, a rede ou o PC caírem durante uma transmissão, é ele que corta.
  Para um transceptor cuja leitura é qualificada (IC-7300MK2), a estação o lê a cada conexão e avisa você se ele
  estiver em OFF; para os outros, ela não consegue verificá-lo.

> **Segurança.** Uma segurança a mais não custa nada: ajuste também uma **potência máxima** razoável no
> transceptor (HF MAX POWER). A estação não pode ultrapassá-la, aconteça o que acontecer.

## 1.4 Áudio do PC

A placa de som do transceptor **nunca** deve ser o dispositivo de som padrão do PC, senão os sons da área de trabalho
vão para o transceptor (e a área de trabalho ocupa a placa):

<!-- onglets -->
#### Debian

*Configurações > Som*: na saída, os alto-falantes do PC; na entrada, o microfone dele.

#### Raspberry Pi

Sem ambiente gráfico (Raspberry Pi OS Lite): nada a fazer, nenhum programa pega a placa do transceptor. Com ambiente
gráfico: como no Debian, nas configurações de som da barra superior. A placa de som do próprio Pi (“Headphones”,
“HDMI”) não é usada pela estação.

#### Windows

*Configurações > Sistema > Som*: na saída, os alto-falantes do PC; na entrada, o microfone dele; em “Mais
configurações de som”, a placa do transceptor não é nem “Dispositivo Padrão” nem “Dispositivo de Comunicação
Padrão”; esquema de som “Sem Sons”. O detalhe está no guia do Windows incluído no pacote.
<!-- /onglets -->
