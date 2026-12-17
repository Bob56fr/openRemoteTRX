# 6. Uma estação sem supervisão

Uma estação controlada a distância funciona quase sempre sem ninguém ao lado. Esta parte prepara esse caso.

## 6.1 Os alertas no seu celular (ntfy)

O supervisor da estação pode enviar notificações a você: transmissão cortada por segurança, falha, bloqueio de
segurança, memória ou disco quase cheio, queda do enlace, e uma mensagem “Estação em serviço”
sem toque a cada hora (se ela parar de chegar, a estação ou a conexão dela está com falha).

1. Instale o aplicativo **ntfy** no celular.
2. Escolha um **nome de tópico longo e impossível de adivinhar** (por exemplo, 20 letras e números aleatórios):
   no servidor público ntfy.sh, qualquer pessoa que saiba o nome lê as mensagens.
3. Inscreva-se nesse tópico no aplicativo ntfy.
4. Na estação, menu **3.5** “Alertas no celular”: opção 1, cole o endereço
   `https://ntfy.sh/<seu-topico>`, salve, aceite a reinicialização. A tela nunca mostra o endereço inteiro.
5. Verifique: opção 4, “Enviar um alerta de teste agora”; o celular deve tocar na hora
   (código ORT-8025). Depois, a mensagem “Station in service” chega a cada hora (opção 3 para mudar esse ritmo).

Cada alerta traz um código “ORT-NNNN” com um link para a explicação dele (parte 8). Dois alertas chegam na
reinicialização depois de um desligamento que não foi limpo: **ORT-8030** (Debian, Raspberry Pi: a máquina parou
bruscamente, queda de energia ou travamento) e **ORT-8031** (só o supervisor parou); cada um dá a hora do último
sinal de vida. Um desligamento normal (menu 1.2, desligamento do PC) não envia nada.

## 6.2 O bloqueio de segurança

Depois de falhas repetidas que as reinicializações não resolveram, o supervisor **coloca a estação em bloqueio de
segurança**: transceptor em recepção, acesso cortado, alerta enviado. O bloqueio de segurança **sobrevive às
reinicializações**: encontre a causa (menus 6.1 e 6.2), depois suspenda-o pelo menu **1.4**.

## 6.3 Depois de uma queda de energia

| Elemento | O que ajustar |
|---|---|
| PC | na BIOS / UEFI: “Restore on AC power loss” = **Power On** (o nome varia conforme a placa-mãe) |
| Raspberry Pi | nada: ele reinicia assim que a energia volta |
| Estação Debian ou Raspberry Pi | nada: ela inicia com a máquina, sem abrir sessão |
| Estação Windows | ela inicia na **abertura de sessão**: sem login automático da sua sessão, ela fica parada |
| Transceptor | a maioria dos transceptores **não** liga sozinha. A estação sabe ligá-lo pelo CAT (menu **2.8**, desativado por padrão, com um teste de desligar / religar): a sua conexão pela página ou pelo aplicativo o liga |
| Roteador | religa sozinho; verifique se a VPN também |

Um **nobreak** para o PC, o roteador e a fonte do transceptor evita a maioria desses casos.

## 6.4 Proteções do equipamento

- **Raios**: uma estação longe de qualquer presença humana fica exposta. Para-raios no cabo de antena, e
  antena aterrada ou desconectada quando houver previsão de tempestade.
- **Potência**: o limite máximo do transceptor (HF MAX POWER, parte 1) continua sendo a última barreira.
- **Temporizador do transceptor** (TX TIME OUT TIMER): ajustado em 3 min, ele corta mesmo se todo o resto falhou.
- **Suspensão e reinicialização**: a instalação (Debian, Raspberry Pi) desativa a suspensão do computador:
  sem sessão de área de trabalho aberta, a tela de login o suspendia depois de 15 min. E, enquanto está em
  execução, a estação também a impede (inclusive no Windows).
  A linha “Inicialização e suspensão” do painel (menu 1.3) aponta o que a impediria de responder
  ou de reiniciar sozinha: suspensão possível antes da inicialização dela, inicialização automática desativada,
  Windows esperando a abertura de sessão depois de uma reinicialização, endereço mudado pelo roteador, rede do
  Windows “Pública”, relógio errado. O detalhe e o que fazer estão no diagnóstico (menu 6.1).
- **Temperatura**: o supervisor vigia o processador do PC e alerta quando ele fica acima de 70 °C
  durante um minuto (um pico de alguns segundos não conta); o alerta diz quais programas estavam esquentando.
  No Debian e em um Pi, o histórico das últimas 24 h (uma medida a cada 10 s) vai junto no relatório de
  diagnóstico (menu 6.3). Em um Pi, ventoinha indispensável. A temperatura do transceptor não pode ser lida pela
  estação nos transceptores testados (IC-7300MK2, FTDX10): ventilação adequada em volta do transceptor.
- **Operador local**: se alguém usa o transceptor no local, a transmissão a distância fica bloqueada durante
  a transmissão dele e depois por 2 minutos; a estação nunca o corta por esse motivo. Uma transmissão no microfone é
  cortada pelo TOT absoluto (135 s), a não ser que o operador tenha mexido no transceptor (volume, frequência, modo,
  saída do modo DATA…) nos 2 minutos antes de falar ou enquanto fala: a estação sabe que ele está presente e o deixa
  falar por até 5 minutos (`local_tx_max_s`), com um simples alerta entre os dois limites. O temporizador do
  transceptor, se ajustado mais curto, corta antes. Esses ajustes ficam no menu **3.4** “Operator on site”
  (operador local): mantenha “Estação compartilhada”; senão, um microfone mantido apertado leva ao
  bloqueio de segurança.

## 6.5 Desligar ou reiniciar o computador a distância

- Menu **1.6** “Reiniciar o computador da estação”: a estação é parada de forma
  limpa, o computador reinicia e a estação volta sozinha em alguns minutos. É a escolha certa a distância.
- Menu **1.5** “Desligar o computador da estação”: o computador **se desliga**.
  Depois disso, mais nenhum acesso remoto nem console: o computador é religado no local (botão) ou por outro
  aparelho (Wake-on-LAN, tomada inteligente com o ajuste da BIOS da parte 6.3; Raspberry Pi: desligar e religar a
  fonte). Se o acionamento remoto do transceptor estiver ativo (menu 2.8), o console oferece desligar também o TRX.

Os dois menus são recusados durante uma transmissão, avisam os terminais conectados e enviam um alerta
(ORT-8032, ORT-8033). Uma contagem regressiva vermelha de 5 segundos permite cancelar: qualquer tecla no terminal,
o botão **CANCEL** (cancelar) no console web. No Windows, a estação só volta na abertura da sessão.
